from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .json_flatten import flatten_json
from .record_registry import MARKER_STEMS


@dataclass(frozen=True)
class SearchDocument:
    doc_id: str
    record_type: str  # stem or timeline kind
    context: str  # e.g. "Records:account" or "Review:dm"
    source_path: str
    stable_key: str
    text_blob: str
    view_kind: str = "records"  # records | threads | tweets | users | media
    preview_columns: tuple[str, ...] = ()
    preview_values: tuple[str, ...] = ()
    media_paths: tuple[str, ...] = ()  # For view_kind media: abs paths in grid row
    extras_json: str = "{}"  # Optional serialized keys for preview (e.g. _media_paths)


@dataclass(frozen=True)
class SearchHit:
    doc_id: str
    record_type: str
    context: str
    source_path: str
    stable_key: str
    snippet: str
    view_kind: str = "records"
    preview_columns: tuple[str, ...] = ()
    preview_values: tuple[str, ...] = ()
    matched_term: str = ""
    media_paths: tuple[str, ...] = ()
    extras_json: str = "{}"


def build_documents_from_datasets(datasets: dict[str, object]) -> list[SearchDocument]:
    docs: list[SearchDocument] = []
    for stem, ds in datasets.items():
        # Omit datasets that Global Search already exposes under Threads / Tweets buckets.
        if stem in MARKER_STEMS:
            continue
        data = getattr(ds, "data", None) if not isinstance(ds, dict) else ds.get("data")
        if isinstance(ds, dict):
            source_path = str(ds.get("source_relpath") or ds.get("source_path", "") or "")
        else:
            source_path = getattr(ds, "source_relpath", "") or getattr(ds, "source_path", "")
        rows: list[dict] = []
        if isinstance(data, list):
            rows = [x for x in data if isinstance(x, dict)]
        elif isinstance(data, dict):
            rows = [data]

        for idx, row in enumerate(rows):
            flat = flatten_json(row)
            blob_parts = []
            for k, v in flat.items():
                if not v:
                    continue
                blob_parts.append(f"{k}: {v}")
            blob = "\n".join(blob_parts)
            doc_id = f"{stem}:{idx}"
            keys = sorted(k for k in flat if k and not str(k).startswith("_"))[:80]
            prev_cols = tuple(str(k) for k in keys)
            prev_vals = tuple(str(flat.get(k, "") or "") for k in keys)
            docs.append(
                SearchDocument(
                    doc_id=doc_id,
                    record_type=stem,
                    context=f"Records:{stem}",
                    source_path=source_path,
                    stable_key=str(idx),
                    text_blob=blob,
                    view_kind="records",
                    preview_columns=prev_cols,
                    preview_values=prev_vals,
                )
            )
    return docs


def _extras_for_timeline_row(row: dict) -> str:
    ex: dict = {}
    paths = row.get("_media_paths")
    if paths:
        if isinstance(paths, str):
            paths = [paths]
        ex["_media_paths"] = [str(p) for p in paths]
    tg = row.get("_tags")
    if tg:
        if isinstance(tg, (set, frozenset)):
            ex["_tags"] = sorted(str(x) for x in tg)
        elif isinstance(tg, list):
            ex["_tags"] = [str(x) for x in tg]
        else:
            ex["_tags"] = [str(tg)]
    return json.dumps(ex) if ex else "{}"


def build_thread_message_documents(
    flat_rows: list[dict],
    display_columns: list[str],
) -> list[SearchDocument]:
    """Index flat DM table rows (same shape as Threads all-messages export)."""
    out: list[SearchDocument] = []
    for i, row in enumerate(flat_rows):
        parts = [f"{c}: {row.get(c, '')}" for c in display_columns]
        blob = "\n".join(parts)
        prev_cols = tuple(display_columns)
        prev_vals = tuple(str(row.get(c, "") or "") for c in display_columns)
        sk = str(row.get("_stable_key", "") or i)
        out.append(
            SearchDocument(
                doc_id=f"thread:{i}",
                record_type="thread_message",
                context="Threads:DM",
                source_path="",
                stable_key=sk,
                text_blob=blob,
                view_kind="threads",
                preview_columns=prev_cols,
                preview_values=prev_vals,
                extras_json=_extras_for_timeline_row(row),
            )
        )
    return out


def build_tweet_timeline_documents(
    table_rows: list[dict],
    display_columns: list[str],
) -> list[SearchDocument]:
    out: list[SearchDocument] = []
    for i, row in enumerate(table_rows):
        parts = [f"{c}: {row.get(c, '')}" for c in display_columns]
        blob = "\n".join(parts)
        prev_cols = tuple(display_columns)
        prev_vals = tuple(str(row.get(c, "") or "") for c in display_columns)
        tid = str(row.get("tweet_id", "") or row.get("_stable_key", "") or i)
        out.append(
            SearchDocument(
                doc_id=f"tweet:{tid}",
                record_type="tweet",
                context="Tweets",
                source_path="",
                stable_key=tid,
                text_blob=blob,
                view_kind="tweets",
                preview_columns=prev_cols,
                preview_values=prev_vals,
                extras_json=_extras_for_timeline_row(row),
            )
        )
    return out


def build_user_directory_documents(
    table_rows: list[dict],
    display_columns: list[str],
) -> list[SearchDocument]:
    out: list[SearchDocument] = []
    for i, row in enumerate(table_rows):
        parts = [f"{c}: {row.get(c, '')}" for c in display_columns]
        blob = "\n".join(parts)
        prev_cols = tuple(display_columns)
        prev_vals = tuple(str(row.get(c, "") or "") for c in display_columns)
        uid = str(row.get("UserID", "") or row.get("_uid", "") or i)
        out.append(
            SearchDocument(
                doc_id=f"user:{uid}",
                record_type="user",
                context="Users",
                source_path="",
                stable_key=uid,
                text_blob=blob,
                view_kind="users",
                preview_columns=prev_cols,
                preview_values=prev_vals,
            )
        )
    return out


def build_media_grid_documents(
    *,
    production_root: str | None,
    show_empty: bool,
    thumbs_per_row: int,
) -> list[SearchDocument]:
    """
    One SearchDocument per Media tab grid row (same shape as MediaTab._load_source).
    doc_id: media:{stem}:{row_index}
    """
    from pathlib import Path

    from .ui.media_tab import MEDIA_SOURCE_STEMS, MediaItem, _resolve_media_folder

    out: list[SearchDocument] = []
    root = str(production_root or "").strip()
    if not root:
        return out
    per_row = max(1, int(thumbs_per_row))

    for stem in MEDIA_SOURCE_STEMS:
        folder = _resolve_media_folder(root, stem)
        ok = False
        if folder:
            if show_empty:
                ok = True
            else:
                try:
                    ok = any(Path(folder).iterdir())
                except Exception:
                    ok = True
        if not ok and not show_empty:
            continue

        files: list[Path] = []
        try:
            base = Path(folder)
            for child in base.iterdir():
                if child.is_file():
                    files.append(child)
                elif child.is_dir():
                    for gc in child.iterdir():
                        if gc.is_file():
                            files.append(gc)
        except Exception:
            files = []
        files = sorted(files, key=lambda p: (p.name.lower(), str(p)))
        items: list[MediaItem] = []
        for fp in files:
            try:
                rel = str(fp.resolve().relative_to(Path(root).resolve())).replace("\\", "/")
            except Exception:
                rel = fp.name
            items.append(MediaItem(abs_path=str(fp), rel_path=rel, source_stem=stem))

        for ri in range(0, len(items), per_row):
            chunk = items[ri : ri + per_row]
            paths_abs = [c.abs_path for c in chunk]
            rels = [c.rel_path for c in chunk]
            blob = f"stem: {stem}\n" + "\n".join(paths_abs + rels)
            paths_t = tuple(paths_abs)
            stable = f"media|{stem}|{ri//per_row}"
            out.append(
                SearchDocument(
                    doc_id=f"media:{stem}:{ri//per_row}",
                    record_type=f"media/{stem}",
                    context="Media",
                    source_path=stem,
                    stable_key=stable,
                    text_blob=blob,
                    view_kind="media",
                    preview_columns=("media",),
                    preview_values=("",),
                    media_paths=paths_t,
                )
            )
    return out


def _match_query_in_text(
    text: str,
    query: str,
    *,
    case_sensitive: bool,
    whole_word: bool,
) -> int:
    q = query if case_sensitive else query.lower()
    t = text if case_sensitive else text.lower()
    if whole_word:
        m = re.search(rf"\b{re.escape(q)}\b", t)
        return -1 if not m else m.start()
    return t.find(q)


def search_documents(
    docs: list[SearchDocument],
    query: str | None = None,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
    record_types: set[str] | None = None,
    term_specs: list[tuple[str, bool]] | None = None,
) -> list[SearchHit]:
    hits: list[SearchHit] = []
    use_terms = term_specs and any(t[0].strip() for t in term_specs)
    if not use_terms:
        q = (query or "").strip()
        if not q:
            return hits
    else:
        q = ""

    for d in docs:
        if record_types is not None and d.record_type not in record_types:
            continue
        pos = -1
        match_len = 0
        matched_kw = ""
        if use_terms:
            assert term_specs is not None
            for kw, _ww in term_specs:
                kw = kw.strip()
                if not kw:
                    continue
                p = _match_query_in_text(d.text_blob, kw, case_sensitive=False, whole_word=True)
                if p != -1 and (pos == -1 or p < pos):
                    pos = p
                    match_len = len(kw)
                    matched_kw = kw
        else:
            pos = _match_query_in_text(d.text_blob, q, case_sensitive=False, whole_word=True)
            match_len = len(q)
            matched_kw = q
        if pos == -1:
            continue
        start = max(0, pos - 60)
        end = min(len(d.text_blob), pos + max(match_len, len(q)) + 120)
        snippet = d.text_blob[start:end].replace("\n", " ")
        hits.append(
            SearchHit(
                doc_id=d.doc_id,
                record_type=d.record_type,
                context=d.context,
                source_path=d.source_path,
                stable_key=d.stable_key,
                snippet=snippet,
                view_kind=d.view_kind,
                preview_columns=d.preview_columns,
                preview_values=d.preview_values,
                matched_term=matched_kw,
                media_paths=d.media_paths,
                extras_json=d.extras_json,
            )
        )
    return hits

