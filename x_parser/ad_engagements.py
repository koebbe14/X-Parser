"""
Ad engagement records: one table row per engagement event.

Aligned with `# X Ad Engagement Parser Schema.md`; column tooltips follow
`# X Ad Engagement Data Glossary.txt`.
"""

from __future__ import annotations

from .export_datetime import format_x_export_datetime
from .matched_targeting_display import TARGETING_CRITERIA_COLUMN, format_matched_targeting_criteria
from .value_format import bool_display

# Column id matches on-screen header ("Media URL").
MEDIA_URLS_COLUMN = "Media URL"


def _media_urls_cell(media_urls: object) -> str:
    """promotedTweetInfo.mediaUrls -> one URL per line, or empty."""
    if not isinstance(media_urls, list) or not media_urls:
        return ""
    lines: list[str] = []
    for x in media_urls:
        if isinstance(x, str):
            s = x.strip()
            if s:
                lines.append(s)
        elif isinstance(x, dict):
            u = x.get("url") or x.get("mediaUrl") or x.get("expandedUrl") or x.get("expanded_url")
            if u is not None:
                s = str(u).strip()
                if s:
                    lines.append(s)
        elif x is not None:
            s = str(x).strip()
            if s:
                lines.append(s)
    return "\n".join(lines)


# (column_key, header_tooltip) - tooltips align with `# X Ad Engagement Data Glossary.txt`
AD_ENGAGEMENT_COLUMNS: list[tuple[str, str]] = [
    (
        "Impression Date/Time",
        "When the ad was displayed on the user's screen",
    ),
    (
        "Engagement Date/Time",
        "When this specific engagement occurred: a user action or interaction after the ad was impressed",
    ),
    (
        "engagement_type",
        "Type of engagement after the impression. Examples: ChargeableImpression (billable display); "
        "VideoContentPlaybackStart / 25 / 50 / 75 / 95 / Complete",
    ),
    (
        "is_video_engagement",
        "True when this event is video-related: playback progress, view thresholds, completion, MRC/short-form views, or a continuous VideoSession — includes both VideoContent* and VideoAd* types.",
    ),
    (
        "advertiser_name",
        "Display name of the advertiser who paid for the ad.",
    ),
    (
        "advertiser_handle",
        "The advertiser's X @handle.",
    ),
    (
        "tweet_id",
        "Unique ID of the promoted tweet (ad creative).",
    ),
    (
        "tweet_text",
        "Full text body of the promoted tweet.",
    ),
    (
        "display_location",
        "Where the ad appeared (e.g. Timeline home, conversation thread, Spotlight).",
    ),
    (
        "device_os",
        "Operating system from deviceInfo (e.g. Ios, Android).",
    ),
    (
        "device_id",
        "X-assigned hashed device identifier",
    ),
    (
        TARGETING_CRITERIA_COLUMN,
        "Targeting that matched this impression",
    ),
    (
        "publisher_name",
        "Display name of the X account whose content this ad appeared",
    ),
    (
        "trend_name",
        "Promoted trend label associated with the ad",
    ),
    (
        MEDIA_URLS_COLUMN,
        "Image/video URLs from promotedTweetInfo.mediaUrls",
    ),
    (
        "link_url_count",
        "Number of external link entries on the promoted tweet.",
    ),
    (
        "engagement_event_count",
        "Total count of engagement actions recorded for this single impression",
    ),
]


def explode_ad_engagements(impression_rows: list[dict]) -> list[tuple[dict, dict]]:
    """
    Input: raw X ad-engagements items (each with impressionAttributes + engagementAttributes).
    Output: (flat display dict, raw dict for JSON view) per engagement event.
    """
    out: list[tuple[dict, dict]] = []
    for raw in impression_rows:
        if not isinstance(raw, dict):
            continue
        ia = raw.get("impressionAttributes")
        if not isinstance(ia, dict):
            continue

        engagements = raw.get("engagementAttributes")
        if not isinstance(engagements, list):
            engagements = []

        device = ia.get("deviceInfo") if isinstance(ia.get("deviceInfo"), dict) else {}
        adv = ia.get("advertiserInfo") if isinstance(ia.get("advertiserInfo"), dict) else {}
        tw = ia.get("promotedTweetInfo") if isinstance(ia.get("promotedTweetInfo"), dict) else {}
        pub = ia.get("publisherInfo") if isinstance(ia.get("publisherInfo"), dict) else {}
        tr = ia.get("promotedTrendInfo") if isinstance(ia.get("promotedTrendInfo"), dict) else {}

        imp_time = str(ia.get("impressionTime") or "")
        urls = tw.get("urls")
        media_urls = tw.get("mediaUrls")
        n_links = len(urls) if isinstance(urls, list) else 0
        media_urls_s = _media_urls_cell(media_urls)

        crit = ia.get("matchedTargetingCriteria")
        crit_s = format_matched_targeting_criteria(crit)

        evt_objs = [e for e in engagements if isinstance(e, dict)]
        evt_count = len(evt_objs)

        base_impression = {
            "Impression Date/Time": format_x_export_datetime(imp_time),
            "advertiser_name": str(adv.get("advertiserName") or ""),
            "advertiser_handle": str(adv.get("screenName") or ""),
            "tweet_id": str(tw.get("tweetId") or ""),
            "tweet_text": str(tw.get("tweetText") or ""),
            "display_location": str(ia.get("displayLocation") or ""),
            "device_os": str(device.get("osType") or ""),
            "device_id": str(device.get("deviceId") or ""),
            TARGETING_CRITERIA_COLUMN: crit_s,
            "publisher_name": str(pub.get("publisherName") or ""),
            "trend_name": str(tr.get("name") or ""),
            MEDIA_URLS_COLUMN: media_urls_s,
            "link_url_count": str(n_links),
            "engagement_event_count": str(evt_count),
        }

        if evt_count == 0:
            row = dict(base_impression)
            row["Engagement Date/Time"] = ""
            row["engagement_type"] = ""
            row["is_video_engagement"] = bool_display(False)
            out.append((row, raw))
            continue

        for e in evt_objs:
            eng_time = str(e.get("engagementTime") or "")
            eng_type = str(e.get("engagementType") or "")
            row = dict(base_impression)
            row["Engagement Date/Time"] = format_x_export_datetime(eng_time)
            row["engagement_type"] = eng_type
            row["is_video_engagement"] = bool_display(eng_type.startswith("Video"))
            out.append((row, raw))

    return out


def group_ad_engagements_by_impression(
    erupted: list[tuple[dict, dict]],
) -> list[list[tuple[dict, dict]]]:
    """
    Group exploded (flat, raw) rows that share the same raw impression dict.

    Output order follows `erupted`: the first row of each group is the first event
    from that impression in export order.
    """
    groups: list[list[tuple[dict, dict]]] = []
    key_to_i: dict[int, int] = {}
    for pair in erupted:
        if not isinstance(pair, tuple) or len(pair) != 2:
            continue
        raw = pair[1]
        rid = id(raw)
        if rid in key_to_i:
            groups[key_to_i[rid]].append(pair)
        else:
            key_to_i[rid] = len(groups)
            groups.append([pair])
    return groups
