"""
Personalization (p13nData) — one flat row per export record.

Aligned with project doc `# X Personalization  Profile Data S.md`
(`X Personalization / Profile Data Schema`).
"""

from __future__ import annotations

import json

from .value_format import bool_display

# (column_key, header_tooltip) — order matches schema
PERSONALIZATION_COLUMNS: list[tuple[str, str]] = [
    ("gender", "Inferred gender"),
    ("languages", "Preferred languages"),
    ("inferred_age_range", "Inferred age"),
    ("inferred_birth_date", "Inferred birth date"),
    ("location_history", "Location History entries"),
    ("num_audiences", "audienceAndAdvertisers.numAudiences"),
    ("advertisers_count", "Number of entries in audienceAndAdvertisers.advertisers"),
    ("has_interests", "True if interests.interests is non-empty"),
    ("has_partner_interests", "True if partnerInterests is non-empty"),
    ("has_audience_advertisers", "True if any audience/advertiser targeting data is present"),
    ("shows_count", "Number of TV/show interests"),
    ("raw_p13n_data", "Full p13nData object as compact JSON"),
]


def _extract_p13n_pairs(rows: list[dict]) -> list[tuple[dict, dict]]:
    """Each item is (p13n_inner_dict, raw_wrapper_for_json_view)."""
    out: list[tuple[dict, dict]] = []
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        p13n = raw.get("p13nData")
        if isinstance(p13n, dict):
            out.append((p13n, raw))
            continue
        if any(k in raw for k in ("demographics", "inferredAgeInfo", "interests", "locationHistory")):
            out.append((raw, {"p13nData": raw}))
    return out


def _format_languages(languages_raw: object) -> str:
    if not isinstance(languages_raw, list):
        return ""
    parts: list[str] = []
    for item in languages_raw:
        if isinstance(item, dict):
            s = item.get("language")
            if s is not None and str(s).strip():
                parts.append(str(s).strip())
        elif isinstance(item, str) and item.strip():
            parts.append(item.strip())
    return "; ".join(parts)


def _format_age_range(age_raw: object) -> str:
    if isinstance(age_raw, list):
        return "; ".join(str(x) for x in age_raw if x is not None and str(x).strip())
    if age_raw is None:
        return ""
    return str(age_raw).strip()


def _format_location_history(loc_raw: object) -> str:
    if isinstance(loc_raw, list):
        return "; ".join(str(x) for x in loc_raw if str(x).strip())
    if loc_raw is None:
        return ""
    return str(loc_raw).strip()


def flatten_personalization(rows: list[dict]) -> list[tuple[dict, dict]]:
    """
    Input: top-level JSON rows (e.g. [{"p13nData": {...}}]).
    Output: (flat display dict, raw dict for JSON view) per p13n record.
    """
    out: list[tuple[dict, dict]] = []
    for p13n, raw_wrap in _extract_p13n_pairs(rows):
        demographics = p13n.get("demographics") if isinstance(p13n.get("demographics"), dict) else {}
        gender_info = demographics.get("genderInfo") if isinstance(demographics.get("genderInfo"), dict) else {}
        gender = str(gender_info.get("gender") or "").strip()
        languages = _format_languages(demographics.get("languages"))

        inferred = p13n.get("inferredAgeInfo") if isinstance(p13n.get("inferredAgeInfo"), dict) else {}
        inferred_age_range = _format_age_range(inferred.get("age"))
        inferred_birth_date = str(inferred.get("birthDate") or "").strip()

        location_history = _format_location_history(p13n.get("locationHistory"))

        interests_block = p13n.get("interests") if isinstance(p13n.get("interests"), dict) else {}
        core_interests = interests_block.get("interests")
        if not isinstance(core_interests, list):
            core_interests = []
        partner = interests_block.get("partnerInterests")
        if not isinstance(partner, list):
            partner = []
        shows = interests_block.get("shows")
        if not isinstance(shows, list):
            shows = []

        aud = (
            interests_block.get("audienceAndAdvertisers")
            if isinstance(interests_block.get("audienceAndAdvertisers"), dict)
            else {}
        )
        num_raw = aud.get("numAudiences", 0)
        try:
            num_audiences = int(str(num_raw).strip())
        except Exception:
            num_audiences = 0

        advertisers = aud.get("advertisers")
        if not isinstance(advertisers, list):
            advertisers = []
        lookalike = aud.get("lookalikeAdvertisers")
        if not isinstance(lookalike, list):
            lookalike = []
        dnr = aud.get("doNotReachAdvertisers")
        if not isinstance(dnr, list):
            dnr = []
        catalog = aud.get("catalogAudienceAdvertisers")
        if not isinstance(catalog, list):
            catalog = []

        advertisers_count = len(advertisers)
        has_interests = len(core_interests) > 0
        has_partner = len(partner) > 0
        has_audience_adv = (
            num_audiences > 0
            or len(advertisers) > 0
            or len(lookalike) > 0
            or len(dnr) > 0
            or len(catalog) > 0
        )
        shows_count = len(shows)

        try:
            raw_json = json.dumps(p13n, ensure_ascii=False, separators=(",", ":"))
        except Exception:
            raw_json = str(p13n)

        flat = {
            "gender": gender,
            "languages": languages,
            "inferred_age_range": inferred_age_range,
            "inferred_birth_date": inferred_birth_date,
            "location_history": location_history,
            "num_audiences": str(num_audiences),
            "advertisers_count": str(advertisers_count),
            "has_interests": bool_display(has_interests),
            "has_partner_interests": bool_display(has_partner),
            "has_audience_advertisers": bool_display(has_audience_adv),
            "shows_count": str(shows_count),
            "raw_p13n_data": raw_json,
        }
        out.append((flat, raw_wrap))
    return out
