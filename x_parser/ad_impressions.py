"""
Ad impression records: one table row per impression.

Aligned with project doc `# X Ad Impression Parser Schema.md`.
"""

from __future__ import annotations

from .ad_engagements import MEDIA_URLS_COLUMN, _media_urls_cell
from .export_datetime import format_x_export_datetime
from .matched_targeting_display import TARGETING_CRITERIA_COLUMN, format_matched_targeting_criteria
from .value_format import bool_display

# (column_key, header_tooltip)
AD_IMPRESSION_COLUMNS: list[tuple[str, str]] = [
    ("Impression Date/Time", "When the ad was shown (MM-DD-YYYY HH:MM:SS)"),
    ("advertiser_name", "Advertiser display name"),
    ("advertiser_handle", "Advertiser @handle"),
    ("tweet_id", "Promoted tweet ID"),
    ("tweet_text", "Promoted tweet body"),
    ("display_location", "Where the ad was shown, e.g. TimelineHome, TweetConversation"),
    ("device_os", "Operating system from deviceInfo"),
    ("device_id", "Hashed device identifier"),
    ("device_type", "Device model from deviceInfo"),
    (TARGETING_CRITERIA_COLUMN, "Targeting that matched this impression"),
    ("has_targeting_criteria", "True if matchedTargetingCriteria is non-empty"),
    ("publisher_name", "Name of account associated with ad"),
    ("has_publisher", "True if publisher context is present"),
    ("trend_name", "Trend name"),
    ("trend_id", "Trend ID"),
    ("has_promoted_trend", "True if this is a promoted trend ad"),
    (MEDIA_URLS_COLUMN, "Image/video URLs from promotedTweetInfo.mediaUrls"),
    ("link_url_count", "Count of urls on promoted tweet"),
]


def _impression_attributes_dict(raw: dict) -> dict | None:
    ia = raw.get("impressionAttributes")
    if isinstance(ia, dict):
        return ia
    if any(
        k in raw
        for k in ("impressionTime", "advertiserInfo", "promotedTweetInfo", "deviceInfo", "displayLocation")
    ):
        return raw
    return None


def flatten_ad_impressions(impression_rows: list[dict]) -> list[tuple[dict, dict]]:
    """
    Input: rows after records_browser expansion (often {impressionAttributes: {...}} per impression).
    Output: (flat display dict, raw dict for JSON view) per impression.
    """
    out: list[tuple[dict, dict]] = []
    for raw in impression_rows:
        if not isinstance(raw, dict):
            continue
        ia = _impression_attributes_dict(raw)
        if not isinstance(ia, dict):
            continue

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
        has_crit = bool(isinstance(crit, list) and crit)
        crit_s = format_matched_targeting_criteria(crit)

        publisher_name = str(pub.get("publisherName") or "")
        has_pub = bool(publisher_name.strip())

        trend_name = str(tr.get("name") or "")
        trend_id = str(tr.get("trendId") or "")
        has_trend = bool(trend_name.strip() or trend_id.strip())

        flat = {
            "Impression Date/Time": format_x_export_datetime(imp_time),
            "advertiser_name": str(adv.get("advertiserName") or ""),
            "advertiser_handle": str(adv.get("screenName") or ""),
            "tweet_id": str(tw.get("tweetId") or ""),
            "tweet_text": str(tw.get("tweetText") or ""),
            "display_location": str(ia.get("displayLocation") or ""),
            "device_os": str(device.get("osType") or ""),
            "device_id": str(device.get("deviceId") or ""),
            "device_type": str(device.get("deviceType") or ""),
            TARGETING_CRITERIA_COLUMN: crit_s,
            "has_targeting_criteria": bool_display(has_crit),
            "publisher_name": publisher_name,
            "has_publisher": bool_display(has_pub),
            "trend_name": trend_name,
            "trend_id": trend_id,
            "has_promoted_trend": bool_display(has_trend),
            MEDIA_URLS_COLUMN: media_urls_s,
            "link_url_count": str(n_links),
        }
        out.append((flat, raw))
    return out
