from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any


@dataclass(frozen=True)
class UrlEntry:
    kind: str
    url: str
    meaning: str
    source: str


KIND_LABELS: dict[str, str] = {
    "SOURCE_APP_HREF": "Source app link",
    "TCO_TEXT": "t.co URL in tweet text",
    "TEXT_URL": "URL in tweet text",
    "TCO_ENTITY": "t.co URL in media entity",
    "XCOM_EXPANDED": "x.com expanded media/tweet URL",
    "MEDIA_HTTP": "Direct media file (HTTP)",
    "MEDIA_HTTPS": "Direct media file (HTTPS)",
    "DISPLAY_URL": "Display URL label",
    "ENTITY_URL": "Expanded/external URL entity",
    "DM_TEXT_URL": "URL in DM text",
}

KIND_MEANINGS: dict[str, str] = {
    "SOURCE_APP_HREF": "Link embedded in the tweet’s source field (app/client identifier).",
    "TCO_TEXT": "Shortened t.co URL found in the tweet text.",
    "TEXT_URL": "URL found in the tweet text (non-t.co).",
    "TCO_ENTITY": "t.co URL stored in a media entity (placeholder link).",
    "XCOM_EXPANDED": "Expanded x.com URL for viewing the tweet/media.",
    "MEDIA_HTTP": "Direct media file URL on pbs.twimg.com (HTTP).",
    "MEDIA_HTTPS": "Direct media file URL on pbs.twimg.com (HTTPS).",
    "DISPLAY_URL": "UI display string for the media link (not necessarily fetchable).",
    "ENTITY_URL": "Expanded/external URL stored in entities.urls.",
    "DM_TEXT_URL": "URL found in a DM message text.",
}


class _HrefParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.href: str | None = None
        self.text: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        for k, v in attrs:
            if k.lower() == "href" and v:
                self.href = v

    def handle_data(self, data: str) -> None:
        s = (data or "").strip()
        if s:
            self.text = s


_URL_RE = re.compile(r"https?://[^\s<>()\"']+", re.I)


def _dedupe(entries: list[UrlEntry]) -> list[UrlEntry]:
    seen: set[tuple[str, str]] = set()
    out: list[UrlEntry] = []
    for e in entries:
        k = (e.kind, e.url)
        if k in seen:
            continue
        seen.add(k)
        out.append(e)
    return out


def _parse_source_html(src: str) -> tuple[str, str]:
    """
    Return (href, label) from tweet.source HTML like:
      <a href="http://twitter.com/download/iphone" rel="nofollow">Twitter for iPhone</a>
    """
    p = _HrefParser()
    try:
        p.feed(str(src or ""))
    except Exception:
        return "", ""
    return str(p.href or ""), str(p.text or "")


def extract_url_entries_from_tweet(tw: dict[str, Any]) -> list[UrlEntry]:
    entries: list[UrlEntry] = []

    href, label = _parse_source_html(str(tw.get("source", "") or ""))
    if href:
        entries.append(
            UrlEntry(
                kind="SOURCE_APP_HREF",
                url=href,
                meaning=KIND_MEANINGS["SOURCE_APP_HREF"] + (f' Label: "{label}".' if label else ""),
                source="source",
            )
        )

    # Scan full_text for URLs (t.co and others).
    full_text = str(tw.get("full_text", tw.get("text", "")) or "")
    for u in _URL_RE.findall(full_text):
        host = u.lower()
        if "://t.co/" in host:
            kind = "TCO_TEXT"
        else:
            kind = "TEXT_URL"
        entries.append(
            UrlEntry(
                kind=kind,
                url=u,
                meaning=KIND_MEANINGS[kind],
                source="full_text",
            )
        )

    def walk_media(block: object, *, source_prefix: str) -> None:
        if not isinstance(block, list):
            return
        for i, m in enumerate(block):
            if not isinstance(m, dict):
                continue
            src = f"{source_prefix}.media[{i}]"

            exp = m.get("expanded_url")
            if exp:
                entries.append(
                    UrlEntry(
                        kind="XCOM_EXPANDED",
                        url=str(exp),
                        meaning=KIND_MEANINGS["XCOM_EXPANDED"],
                        source=f"{src}.expanded_url",
                    )
                )
            tco = m.get("url")
            if tco:
                entries.append(
                    UrlEntry(
                        kind="TCO_ENTITY",
                        url=str(tco),
                        meaning=KIND_MEANINGS["TCO_ENTITY"],
                        source=f"{src}.url",
                    )
                )
            mu = m.get("media_url")
            if mu:
                entries.append(
                    UrlEntry(
                        kind="MEDIA_HTTP",
                        url=str(mu),
                        meaning=KIND_MEANINGS["MEDIA_HTTP"],
                        source=f"{src}.media_url",
                    )
                )
            muh = m.get("media_url_https")
            if muh:
                entries.append(
                    UrlEntry(
                        kind="MEDIA_HTTPS",
                        url=str(muh),
                        meaning=KIND_MEANINGS["MEDIA_HTTPS"],
                        source=f"{src}.media_url_https",
                    )
                )
            disp = m.get("display_url")
            if disp:
                entries.append(
                    UrlEntry(
                        kind="DISPLAY_URL",
                        url=str(disp),
                        meaning=KIND_MEANINGS["DISPLAY_URL"],
                        source=f"{src}.display_url",
                    )
                )

    ent = tw.get("entities") if isinstance(tw.get("entities"), dict) else {}
    ee = tw.get("extended_entities") if isinstance(tw.get("extended_entities"), dict) else {}
    walk_media(ent.get("media"), source_prefix="entities")
    walk_media(ee.get("media"), source_prefix="extended_entities")

    # entities.urls (external links)
    urls = ent.get("urls")
    if isinstance(urls, list):
        for i, uobj in enumerate(urls):
            if not isinstance(uobj, dict):
                continue
            src = f"entities.urls[{i}]"
            exp = uobj.get("expanded_url") or uobj.get("url")
            if exp:
                entries.append(
                    UrlEntry(
                        kind="ENTITY_URL",
                        url=str(exp),
                        meaning=KIND_MEANINGS["ENTITY_URL"],
                        source=f"{src}.expanded_url",
                    )
                )

    return _dedupe(entries)


def extract_url_entries_from_dm(raw: dict[str, Any]) -> list[UrlEntry]:
    entries: list[UrlEntry] = []
    # DM shapes vary; best-effort scan common text fields.
    text = ""
    if isinstance(raw.get("messageCreate"), dict):
        text = str(raw["messageCreate"].get("text", "") or "")
    else:
        text = str(raw.get("text", raw.get("body", "")) or "")
    for u in _URL_RE.findall(text):
        entries.append(
            UrlEntry(
                kind="DM_TEXT_URL",
                url=u,
                meaning=KIND_MEANINGS["DM_TEXT_URL"],
                source="messageCreate.text" if isinstance(raw.get("messageCreate"), dict) else "text",
            )
        )
    return _dedupe(entries)


def extract_url_entries(raw: Any) -> list[UrlEntry]:
    """
    Accepts either:
    - tweet-shaped dict (with fields like entities/extended_entities/source/full_text)
    - wrapper dict like {\"tweet\": {...}}
    - DM raw message dict (review_tab conversation message)
    """
    if not isinstance(raw, dict):
        return []
    if "tweet" in raw and isinstance(raw.get("tweet"), dict):
        return extract_url_entries_from_tweet(raw["tweet"])
    # Heuristic: tweet-like objects have entities or created_at/id_str.
    if "entities" in raw or "extended_entities" in raw or "created_at" in raw or "id_str" in raw:
        return extract_url_entries_from_tweet(raw)  # type: ignore[arg-type]
    return extract_url_entries_from_dm(raw)  # type: ignore[arg-type]


def url_breakdown_json(raw: Any) -> str:
    entries = extract_url_entries(raw)
    payload = [
        {"kind": e.kind, "url": e.url, "meaning": e.meaning, "source": e.source} for e in entries
    ]
    return json.dumps(payload, ensure_ascii=False)

