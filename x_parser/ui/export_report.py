"""Unified export: CSV/HTML for Threads, Tweets, Records, Media, Users."""

from __future__ import annotations

import csv
import hashlib
import html as html_module
import os
import re
import shutil
from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import QApplication, QFileDialog, QProgressDialog

from .media_blur import apply_snapchat_blur
from .media_delegate import IMAGE_EXT, VIDEO_EXT
from .review_tab import ALL_CONVERSATIONS_ID, CONVERSATION_COLUMN, DM_TIMELINE_COLUMNS
from .tweet_timeline import TWEET_TIMELINE_COLUMNS, row_sort_key
from .qt_chrome import message_information, message_warning

try:
    from PIL import Image, ImageFilter
except Exception:  # pragma: no cover
    Image = None  # type: ignore
    ImageFilter = None  # type: ignore


# ---------------------------------------------------------------------------
# Column lists
# ---------------------------------------------------------------------------

THREAD_EXPORT_COLS = [CONVERSATION_COLUMN] + list(DM_TIMELINE_COLUMNS) + ["Tags", "Notes"]
TWEET_EXPORT_COLS = list(TWEET_TIMELINE_COLUMNS) + ["Tags"]


# ---------------------------------------------------------------------------
# Helpers (shared across sections)
# ---------------------------------------------------------------------------

def _esc(s: object) -> str:
    return html_module.escape(str(s if s is not None else ""), quote=True)


def _tags_str(tags: object) -> str:
    if not tags:
        return ""
    if isinstance(tags, set):
        return ", ".join(sorted(tags))
    if isinstance(tags, list):
        return ", ".join(sorted(str(t) for t in tags))
    return str(tags)


def _blur_for_row(row: dict, options: dict, blur_all_ui: bool, blurred_paths_ui: set[str]) -> bool:
    tags = row.get("_tags") or set()
    if isinstance(tags, list):
        tags = set(tags)
    if options.get("blur_all"):
        return True
    if options.get("blur_csam") and "CSAM" in tags:
        return True
    if options.get("blur_child_notable") and "Child Notable/Age Difficult" in tags:
        return True
    if options.get("blur_currently_blurred"):
        paths = row.get("_media_paths") or []
        for p in paths:
            if p in blurred_paths_ui:
                return True
        if blur_all_ui and paths:
            return True
    return False


def _sort_rows(rows: list[dict], sort_by: str, *, threads: bool) -> None:
    ts_mode = bool(sort_by and "Timestamp" in sort_by)
    if threads:
        if ts_mode:
            rows.sort(key=lambda r: str(r.get("Date / Time", "")))
        else:
            rows.sort(
                key=lambda r: (str(r.get(CONVERSATION_COLUMN, "")), str(r.get("Date / Time", "")))
            )
    else:
        if ts_mode:
            def uk(r):
                u = str(r.get("created_at_unix", ""))
                return int(u) if u.isdigit() else 0
            rows.sort(key=uk)
        else:
            def uk2(r):
                u = str(r.get("created_at_unix", ""))
                tu = int(u) if u.isdigit() else 0
                return (str(r.get("sender", "")), str(r.get("retweeted_from_username", "")), tu)
            rows.sort(key=uk2)


def _md5_file(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _thumbnail_pil(src: str, dest_thumb: str, max_side: int = 120) -> bool:
    if Image is None:
        return False
    try:
        im = Image.open(src)
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGBA") if "A" in im.mode else im.convert("RGB")
        else:
            im = im.convert("RGB")
        im.thumbnail((max_side, max_side))
        im.save(dest_thumb, "JPEG", quality=85)
        return os.path.isfile(dest_thumb)
    except Exception:
        return False


_BLUR_RADIUS = 60


def _blur_image_file(path: str) -> None:
    if Image is None or ImageFilter is None:
        return
    try:
        im = Image.open(path)
        im = im.filter(ImageFilter.GaussianBlur(radius=_BLUR_RADIUS))
        im.save(path)
    except Exception:
        pass


def _blur_thumbnail_file(thumb_path: str) -> None:
    """Apply a strong blur to an already-generated thumbnail file."""
    try:
        pm = QPixmap(thumb_path)
        if not pm.isNull():
            pm = apply_snapchat_blur(pm)
            pm.save(thumb_path, "JPG")
    except Exception:
        pass
    if Image is not None and ImageFilter is not None:
        try:
            im = Image.open(thumb_path)
            im = im.filter(ImageFilter.GaussianBlur(radius=_BLUR_RADIUS))
            im.save(thumb_path)
        except Exception:
            pass


def _process_media_cell(
    row: dict,
    *,
    media_dir: str,
    thumb_dir: str,
    report_dir: str,
    blur: bool,
    used_names: dict[str, int],
    hash_list: list[tuple[str, str]],
) -> str:
    paths = list(row.get("_media_paths") or [])
    if not paths:
        return ""
    chunks: list[str] = []
    for p in paths:
        if not p or not os.path.isfile(p):
            chunks.append('<span class="na">No file</span>')
            continue
        base = os.path.basename(p)
        stem, ext = os.path.splitext(base)
        key = base
        if key not in used_names:
            used_names[key] = 0
        else:
            used_names[key] += 1
            base = f"{stem}_{used_names[key]}{ext}"
        dest = os.path.join(media_dir, base)
        try:
            shutil.copy2(p, dest)
        except Exception:
            chunks.append('<span class="na">Copy failed</span>')
            continue
        if blur and ext.lower() in IMAGE_EXT:
            _blur_image_file(dest)
        digest = _md5_file(dest)
        hash_list.append((base, digest))
        thumb_name = f"{os.path.splitext(base)[0]}_thumb.jpg"
        thumb_path = os.path.join(thumb_dir, thumb_name)
        ok_thumb = False
        if ext.lower() in IMAGE_EXT:
            ok_thumb = _thumbnail_pil(dest, thumb_path)
        elif ext.lower() in VIDEO_EXT:
            sidecar = p + "_thumb.jpg"
            if os.path.isfile(sidecar):
                try:
                    shutil.copy2(sidecar, thumb_path)
                    ok_thumb = True
                except Exception:
                    ok_thumb = False
        if ok_thumb and blur:
            _blur_thumbnail_file(thumb_path)
        rel_m = os.path.relpath(dest, report_dir).replace("\\", "/")
        if ok_thumb:
            rel_t = os.path.relpath(thumb_path, report_dir).replace("\\", "/")
            label = "VID" if ext.lower() in VIDEO_EXT else "IMG"
            chunks.append(
                f'<div class="mc"><a href="{_esc(rel_m)}" target="_blank"><img src="{_esc(rel_t)}" width="100" alt=""></a>'
                f'<span class="mt">{label}</span></div>'
            )
        else:
            chunks.append(f'<a href="{_esc(rel_m)}" target="_blank">Open media</a>')
    return " ".join(chunks)


def _tag_row_style(tags_s: str, tag_colors: dict[str, str]) -> str:
    if not tags_s:
        return ""
    parts = [t.strip() for t in tags_s.split(",") if t.strip()]
    for t in ["CSAM", "Evidence", "Child Notable/Age Difficult", "Of Interest"]:
        if t in parts and t in tag_colors:
            c = tag_colors[t]
            if re.match(r"^#[0-9a-fA-F]{6}$", c or ""):
                return f"background-color:{c};"
    for t in sorted(parts):
        if t in tag_colors:
            c = tag_colors[t]
            if re.match(r"^#[0-9a-fA-F]{6}$", c or ""):
                return f"background-color:{c};"
    return ""


def write_file_hashes_csv(path: str, entries: list[tuple[str, str]]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["File Name", "MD5"])
        for name, md in sorted(entries, key=lambda x: x[0].lower()):
            w.writerow([name, md])


def _hash_production_source_files(
    datasets: dict, sections: list[tuple[str, list[dict], list[str]]]
) -> list[tuple[str, str]]:
    """Hash production source files (.txt / .js) that contributed to exported data."""
    hashes: list[tuple[str, str]] = []
    seen: set[str] = set()
    stems_used: set[str] = set()

    for title, rows, _fields in sections:
        if title == "Records":
            for row in rows:
                rt = str(row.get("Record Type", "") or "")
                if rt:
                    stems_used.add(rt)
        elif title == "Threads":
            for s in ("direct-messages", "direct-messages-group",
                       "deleted-direct-messages", "deleted-direct-messages-group"):
                stems_used.add(s)
        elif title == "Tweets":
            stems_used.add("tweets")

    for stem_name, ds in (datasets or {}).items():
        sp = getattr(ds, "source_path", "") or ""
        if not sp or sp.startswith("(not present"):
            continue
        if not os.path.isfile(sp):
            continue
        if sp in seen:
            continue
        relevant = stem_name in stems_used
        if not relevant:
            for used in stems_used:
                if used in stem_name or stem_name in used:
                    relevant = True
                    break
        if not relevant and not stems_used:
            relevant = True
        if not relevant:
            continue
        seen.add(sp)
        try:
            digest = _md5_file(sp)
            label = f"[source] {os.path.basename(sp)}"
            hashes.append((label, digest))
        except Exception:
            pass
    return hashes


# ---------------------------------------------------------------------------
# Row collection — Threads
# ---------------------------------------------------------------------------

def collect_threads_rows(review, scope: str, selected_convs: list[str] | None = None) -> list[dict]:
    if scope == "all":
        return review.collect_flat_dm_rows()
    if scope == "tagged":
        return [r for r in review.collect_flat_dm_rows() if r.get("_tags")]
    if scope == "selected" and selected_convs:
        return review.collect_flat_dm_rows_for_convs(selected_convs)
    if scope == "filtered":
        return review.collect_visible_dm_rows()
    return []


# ---------------------------------------------------------------------------
# Row collection — Tweets
# ---------------------------------------------------------------------------

def collect_tweets_rows(tweets_tab, scope: str) -> list[dict]:
    from .tweet_timeline import normalize_tweet_wrapper

    cols = list(TWEET_TIMELINE_COLUMNS)

    if scope == "tagged":
        return [
            dict(tweets_tab.model.rowObject(i) or {})
            for i in range(tweets_tab.model.rowCount())
            if (tweets_tab.model.rowObject(i) or {}).get("_tags")
        ]

    if scope == "visible":
        return [dict(tweets_tab.model.rowObject(i) or {}) for i in range(tweets_tab.model.rowCount())]

    model_tags: dict[str, set] = {}
    try:
        for i in range(tweets_tab.model.rowCount()):
            obj = tweets_tab.model.rowObject(i) or {}
            sk = str(obj.get("_stable_key", "") or obj.get("tweet_id", "") or "")
            tg = obj.get("_tags")
            if sk and tg:
                model_tags[sk] = set(tg) if not isinstance(tg, set) else tg
    except Exception:
        pass

    base: list[dict] = []
    for raw in tweets_tab._tweet_items:
        r = normalize_tweet_wrapper(raw, tweets_tab._media_index)
        if r:
            base.append(r)
    base.sort(key=row_sort_key)
    out: list[dict] = []
    for r in base:
        rr = {c: str(r.get(c, "") or "") for c in cols}
        rr["_media_paths"] = list(r.get("_media_paths") or [])
        rr["_raw"] = r.get("_raw")
        tg = r.get("_tags", set())
        rr["_tags"] = set(tg) if not isinstance(tg, set) else tg
        rr["created_at_unix"] = str(r.get("created_at_unix", "") or "")
        rr["sender"] = str(r.get("sender", "") or "")
        sk = str(rr.get("tweet_id", "") or r.get("id", "") or "")
        rr["_stable_key"] = sk
        if sk in model_tags:
            rr["_tags"] = set(model_tags[sk])
        out.append(rr)
    return out


# ---------------------------------------------------------------------------
# Row collection — Records (returns per-stem dict for separate tables)
# ---------------------------------------------------------------------------

def collect_records_rows(
    records_browser, scope: str, selected_stems: list[str] | None = None,
) -> tuple[list[dict], list[str]]:
    """Returns (rows, columns).  A 'Record Type' column is prepended."""
    if scope == "tagged":
        tagged_keys = set(records_browser._tag_map.keys())
        by_stem = records_browser.collect_tagged_records_by_stem(tagged_keys)
    elif scope == "selected" and selected_stems:
        by_stem = records_browser.collect_all_stems_rows(selected_stems)
    else:
        by_stem = records_browser.collect_all_stems_rows(None)

    if not by_stem:
        return [], []

    all_cols_set: set[str] = set()
    for _stem, (_rows, cols, _tips) in by_stem.items():
        all_cols_set.update(c for c in cols if not c.startswith("_"))
    union_cols = ["Record Type"] + sorted(all_cols_set)

    combined: list[dict] = []
    for stem in sorted(by_stem.keys()):
        rows, _cols, _tips = by_stem[stem]
        for row in rows:
            rr: dict[str, object] = {"Record Type": stem}
            for c in union_cols:
                if c == "Record Type":
                    continue
                rr[c] = str(row.get(c, "") or "")
            for kk, vv in row.items():
                if str(kk).startswith("_"):
                    rr[kk] = vv
            combined.append(rr)
    return combined, union_cols


def collect_records_by_stem(
    records_browser, scope: str, selected_stems: list[str] | None = None,
) -> dict[str, tuple[list[dict], list[str]]]:
    """Returns {stem: (rows, columns)} for per-type table rendering."""
    if scope == "tagged":
        tagged_keys = set(records_browser._tag_map.keys())
        by_stem = records_browser.collect_tagged_records_by_stem(tagged_keys)
    elif scope == "selected" and selected_stems:
        by_stem = records_browser.collect_all_stems_rows(selected_stems)
    else:
        by_stem = records_browser.collect_all_stems_rows(None)

    if not by_stem:
        return {}

    result: dict[str, tuple[list[dict], list[str]]] = {}
    for stem in sorted(by_stem.keys()):
        rows, cols, _tips = by_stem[stem]
        visible_cols = [c for c in cols if not c.startswith("_")]
        clean_rows: list[dict] = []
        for row in rows:
            rr: dict[str, object] = {}
            for c in visible_cols:
                rr[c] = str(row.get(c, "") or "")
            for kk, vv in row.items():
                if str(kk).startswith("_"):
                    rr[kk] = vv
            clean_rows.append(rr)
        if clean_rows:
            result[stem] = (clean_rows, visible_cols)
    return result


# ---------------------------------------------------------------------------
# Row collection — Media
# ---------------------------------------------------------------------------

def collect_media_rows(media_tab, scope: str) -> tuple[list[dict], list[str]]:
    """Returns (rows, columns) for standalone media files."""
    from .media_tab import MEDIA_SOURCE_STEMS, MediaItem, _resolve_media_folder

    cols = ["Thumbnail", "File Path", "Source Stem", "Tags"]
    root = media_tab._production_root
    if not root:
        return [], cols

    tagged_basenames: set[str] = set()
    if scope == "tagged":
        for canon_key in media_tab._media_tag_map:
            tags = media_tab._media_tag_map.get(canon_key) or set()
            if tags:
                tagged_basenames.add(os.path.basename(str(canon_key)).lower())

    all_items: list[MediaItem] = []
    for stem in MEDIA_SOURCE_STEMS:
        folder = _resolve_media_folder(root, stem)
        if not folder:
            continue
        try:
            base = Path(folder)
            for child in base.iterdir():
                if child.is_file():
                    try:
                        rel = str(child.resolve().relative_to(Path(root).resolve())).replace("\\", "/")
                    except Exception:
                        rel = child.name
                    all_items.append(MediaItem(abs_path=str(child), rel_path=rel, source_stem=stem))
                elif child.is_dir():
                    for gc in child.iterdir():
                        if gc.is_file():
                            try:
                                rel = str(gc.resolve().relative_to(Path(root).resolve())).replace("\\", "/")
                            except Exception:
                                rel = gc.name
                            all_items.append(MediaItem(abs_path=str(gc), rel_path=rel, source_stem=stem))
        except Exception:
            continue

    rows: list[dict] = []
    for item in sorted(all_items, key=lambda m: (m.source_stem, m.rel_path.lower())):
        canon = media_tab._media_path_key(item.abs_path) if hasattr(media_tab, "_media_path_key") else item.abs_path
        tags = set(media_tab._media_tag_map.get(canon, set()) or set())
        if scope == "tagged":
            if not tags:
                bn = os.path.basename(item.abs_path).lower()
                if bn not in tagged_basenames:
                    continue
                tags_by_bn = set()
                for ck, tv in media_tab._media_tag_map.items():
                    if os.path.basename(str(ck)).lower() == bn and tv:
                        tags_by_bn |= set(tv)
                if not tags_by_bn:
                    continue
                tags = tags_by_bn
        rows.append({
            "Thumbnail": "",
            "File Path": item.rel_path,
            "Source Stem": item.source_stem,
            "Tags": _tags_str(tags),
            "_tags": tags,
            "_media_paths": [item.abs_path],
        })
    return rows, cols


# ---------------------------------------------------------------------------
# Row collection — Users
# ---------------------------------------------------------------------------

def collect_users_rows(users_tab) -> tuple[list[dict], list[str]]:
    """Returns (rows, columns) from the user directory model."""
    cols = ["UserID", "Handle", "Source", "Occurrences"]
    rows: list[dict] = []
    for i in range(users_tab.model.rowCount()):
        obj = users_tab.model.rowObject(i) or {}
        rows.append({c: str(obj.get(c, "") or "") for c in cols})
    return rows, cols


# ---------------------------------------------------------------------------
# HTML section builder (one <h2> + <table> per category)
# ---------------------------------------------------------------------------

_ZEBRA_A = "#f3f6f4"
_ZEBRA_B = "#9fc5e8"


def _build_conv_label_map(
    conversation_info: list[tuple[str, bool, str]] | None,
) -> dict[str, str]:
    """Build conv_id -> display label mapping from conversation_info."""
    if not conversation_info:
        return {}
    return {cid: label for cid, _is_group, label in conversation_info}


def _build_html_section(
    *,
    title: str,
    rows: list[dict],
    fields: list[str],
    tag_colors: dict[str, str],
    options: dict,
    review=None,
    is_threads: bool = False,
    include_media: bool = False,
    media_html_by_row: list[str] | None = None,
    include_url_data: bool = False,
    border_c: str = "#1565c0",
    conversation_info: list[tuple[str, bool, str]] | None = None,
    section_id: str = "",
) -> str:
    url_field = "url_data_json"
    full_cols_threads = [CONVERSATION_COLUMN] + list(DM_TIMELINE_COLUMNS)
    conv_labels = _build_conv_label_map(conversation_info)

    body_rows: list[str] = []
    seen_note_conv: set[str] = set()
    last_sender = ""
    alt = False
    all_tags: set[str] = set()

    for i, row in enumerate(rows):
        tags_s = _tags_str(row.get("_tags"))
        if tags_s:
            for t in tags_s.split(","):
                t = t.strip()
                if t:
                    all_tags.add(t)
        tag_style = _tag_row_style(tags_s, tag_colors)
        sender = str(row.get("sender", "") or row.get("retweeted_from_username", "") or "")
        conv_raw = str(row.get(CONVERSATION_COLUMN, "")) if is_threads else ""
        row_bg = tag_style
        if not row_bg:
            if is_threads:
                if sender != last_sender:
                    alt = not alt if last_sender else False
                    last_sender = sender
                elif not last_sender:
                    alt = False
                else:
                    alt = not alt
            else:
                alt = not alt
            row_bg = f"background-color:{_ZEBRA_A if alt else _ZEBRA_B};"

        if is_threads and review is not None:
            cid = str(row.get(CONVERSATION_COLUMN) or row.get("_conv_id") or "")
            if (
                cid
                and cid not in seen_note_conv
                and cid in review.conversation_notes
                and str(review.conversation_notes.get(cid, "")).strip()
            ):
                seen_note_conv.add(cid)
                note_label = conv_labels.get(cid, cid)
                body_rows.append(
                    f'<tr class="note"><td colspan="{len(fields)}" '
                    'style="background:#e3f2fd;border-left:4px solid #1976d2;padding:10px;">'
                    f"<b>Conversation note</b> ({_esc(note_label)}): {_esc(review.conversation_notes[cid])}</td></tr>"
                )

        sk = str(row.get("_stable_key", ""))
        tds = []
        for j, field in enumerate(fields):
            cell_extra = ""
            if is_threads and sk and review is not None:
                try:
                    mc = full_cols_threads.index(field)
                except ValueError:
                    mc = -1
                if mc >= 0 and (sk, mc) in getattr(review, "cell_borders", set()):
                    cell_extra = f"border:3px solid {border_c};"
            if field == "Tags":
                val = _esc(tags_s)
            elif field == CONVERSATION_COLUMN and is_threads and conv_labels:
                raw_cid = str(row.get(field, "") or "")
                display = conv_labels.get(raw_cid, raw_cid)
                val = _esc(display)
            elif field == "Notes" and is_threads and review is not None:
                ncid = str(row.get(CONVERSATION_COLUMN) or row.get("_conv_id") or "")
                val = _esc(review.conversation_notes.get(ncid, ""))
            elif field == "media" and include_media and media_html_by_row is not None:
                val = media_html_by_row[i] if i < len(media_html_by_row) else ""
            elif field == "Thumbnail" and media_html_by_row is not None:
                val = media_html_by_row[i] if i < len(media_html_by_row) else ""
            elif field == url_field and include_url_data:
                from .url_inspector import url_breakdown_json
                val = _esc(url_breakdown_json(row.get("_raw")))
            elif field == "tweet_url" and str(row.get(field, "")).startswith("http"):
                u = str(row.get(field, ""))
                val = f'<a href="{_esc(u)}" target="_blank">{_esc(u)}</a>'
            else:
                val = _esc(row.get(field, ""))
            is_media_col = field in ("media", "Thumbnail")
            cls = ' class="col-media"' if is_media_col else ""
            st = cell_extra
            if st:
                tds.append(f'<td{cls} style="{st}">{val}</td>')
            else:
                tds.append(f"<td{cls}>{val}</td>")

        tr_st = row_bg or ""
        data_tags_attr = f' data-tags="{_esc(tags_s)}"' if tags_s else ' data-tags=""'
        body_rows.append(
            f'<tr style="{tr_st}" data-conv="{_esc(conv_raw)}"{data_tags_attr}>{"".join(tds)}</tr>'
        )

    _MEDIA_FIELDS = {"media", "Thumbnail"}
    thead = "".join(
        f'<th data-col="{j}" class="col-media">{_esc(h)}</th>' if h in _MEDIA_FIELDS
        else f'<th data-col="{j}">{_esc(h)}</th>'
        for j, h in enumerate(fields)
    )
    n_rows = len(rows)
    n_tagged = sum(1 for r in rows if r.get("_tags"))
    summary_parts = [f"<b>Rows:</b> {n_rows}", f"<b>Tagged:</b> {n_tagged}"]

    conv_selector_html = ""
    if is_threads and conversation_info:
        dm_opts: list[str] = []
        grp_opts: list[str] = []
        for conv_id, is_group, label in conversation_info:
            opt = f'<option value="{_esc(conv_id)}">{_esc(label)}</option>'
            if is_group:
                grp_opts.append(opt)
            else:
                dm_opts.append(opt)
        groups_html = ""
        if dm_opts:
            groups_html += f'<optgroup label="Direct Messages">{"".join(dm_opts)}</optgroup>'
        if grp_opts:
            groups_html += f'<optgroup label="Group Conversations">{"".join(grp_opts)}</optgroup>'
        conv_selector_html = (
            f'<p><label><b>Conversation:</b> '
            f'<select class="conv-sel" data-section="{_esc(section_id)}" style="min-width:300px;padding:3px;">'
            f'<option value="">All conversations</option>{groups_html}</select></label></p>'
        )

    tag_filter_html = ""
    if all_tags:
        tag_opts = "".join(
            f'<option value="{_esc(t)}">{_esc(t)}</option>' for t in sorted(all_tags)
        )
        tag_filter_html = (
            f'<label style="margin-left:16px;"><b>Tag filter:</b> '
            f'<select class="tag-filter" data-section="{_esc(section_id)}" style="padding:3px;">'
            f'<option value="">All tags</option>{tag_opts}</select></label>'
            f' <button class="tag-sort-btn" data-section="{_esc(section_id)}" '
            f'style="padding:3px 8px;cursor:pointer;">Sort by tag</button>'
        )

    col_vis_id = f"colvis-{section_id}"
    col_vis_cbs = "".join(
        f'<label style="display:block;"><input type="checkbox" checked data-colidx="{j}" '
        f'class="colvis-cb" data-section="{_esc(section_id)}"> {_esc(h)}</label>'
        for j, h in enumerate(fields)
    )
    col_vis_html = (
        f'<span style="margin-left:16px;position:relative;display:inline-block;">'
        f'<button class="colvis-btn" data-target="{col_vis_id}" '
        f'style="padding:3px 8px;cursor:pointer;">Columns &#9660;</button>'
        f'<div id="{col_vis_id}" class="colvis-panel" style="display:none;position:absolute;'
        f'background:#fff;border:1px solid #999;padding:6px;z-index:100;max-height:300px;'
        f'overflow-y:auto;min-width:180px;">{col_vis_cbs}</div></span>'
    )

    summary = f"<p>{' — '.join(summary_parts)}{tag_filter_html}{col_vis_html}</p>"
    table_id = f"tbl-{section_id}"
    anchor = f"section-{title.lower()}"
    table_inner = f'<thead><tr>{thead}</tr></thead><tbody>\n{chr(10).join(body_rows)}\n</tbody>'
    header = (
        f'<div class="section-header" id="{anchor}">'
        f'<h2>{_esc(title)}</h2>'
        f'<a href="#top-nav" class="back-to-top">\u2191 Back to top</a>'
        f'</div>'
    )
    footer = '<div class="section-footer"><a href="#top-nav" class="back-to-top">\u2191 Back to top</a></div>'
    data_type = title.lower()
    return (
        f'{header}\n{conv_selector_html}{summary}\n'
        f'<table class="xt" id="{table_id}" data-section="{_esc(section_id)}" data-type="{data_type}">'
        f'{table_inner}</table>\n'
        f'{footer}\n'
    )


def _build_records_html(
    *,
    records_by_stem: dict[str, tuple[list[dict], list[str]]],
    tag_colors: dict[str, str],
    options: dict,
    include_url_data: bool = False,
    border_c: str = "#1565c0",
) -> str:
    """Build per-stem tables for Records, wrapped in a Records section with a type selector."""
    from ..readme_catalog import categorize_stem

    cats: dict[str, list[str]] = {}
    for stem in sorted(records_by_stem.keys()):
        cat = categorize_stem(stem)
        cats.setdefault(cat, []).append(stem)

    selector_opts: list[str] = []
    for cat in sorted(cats.keys()):
        opts = "".join(
            f'<option value="{_esc(s)}">{_esc(s)}</option>' for s in cats[cat]
        )
        selector_opts.append(f'<optgroup label="{_esc(cat)}">{opts}</optgroup>')

    total_rows = sum(len(rows) for rows, _cols in records_by_stem.values())
    total_tagged = sum(
        sum(1 for r in rows if r.get("_tags"))
        for rows, _cols in records_by_stem.values()
    )

    selector_html = (
        '<p><label><b>Record type:</b> '
        '<select id="records-type-sel" style="min-width:300px;padding:3px;">'
        f'<option value="">All record types ({len(records_by_stem)})</option>'
        f'{"".join(selector_opts)}</select></label></p>'
    )

    summary = f"<p><b>Total rows:</b> {total_rows} — <b>Tagged:</b> {total_tagged} — <b>Types:</b> {len(records_by_stem)}</p>"

    tables_html: list[str] = []
    for stem in sorted(records_by_stem.keys()):
        rows, cols = records_by_stem[stem]
        if not rows:
            continue

        all_tags: set[str] = set()
        body_rows: list[str] = []
        alt = False
        last_sender = ""
        for i, row in enumerate(rows):
            tags_s = _tags_str(row.get("_tags"))
            if tags_s:
                for t in tags_s.split(","):
                    t = t.strip()
                    if t:
                        all_tags.add(t)
            tag_style = _tag_row_style(tags_s, tag_colors)
            sender = str(row.get("sender", "") or "")
            row_bg = tag_style
            if not row_bg:
                if sender != last_sender:
                    alt = not alt if last_sender else False
                    last_sender = sender
                elif not last_sender:
                    alt = not alt
                row_bg = f"background-color:{_ZEBRA_A if alt else _ZEBRA_B};"

            tds = []
            for j, field in enumerate(cols):
                if field == "Tags":
                    val = _esc(tags_s)
                else:
                    val = _esc(row.get(field, ""))
                tds.append(f"<td>{val}</td>")

            data_tags_attr = f' data-tags="{_esc(tags_s)}"' if tags_s else ' data-tags=""'
            body_rows.append(f'<tr style="{row_bg}"{data_tags_attr}>{"".join(tds)}</tr>')

        thead = "".join(f'<th data-col="{j}">{_esc(h)}</th>' for j, h in enumerate(cols))

        tag_filter_html = ""
        if all_tags:
            tag_opts = "".join(
                f'<option value="{_esc(t)}">{_esc(t)}</option>' for t in sorted(all_tags)
            )
            tag_filter_html = (
                f' <label><b>Tag filter:</b> '
                f'<select class="tag-filter" data-section="rec-{_esc(stem)}" style="padding:3px;">'
                f'<option value="">All</option>{tag_opts}</select></label>'
                f' <button class="tag-sort-btn" data-section="rec-{_esc(stem)}" '
                f'style="padding:3px 8px;cursor:pointer;">Sort by tag</button>'
            )

        col_vis_id = f"colvis-rec-{stem}"
        col_vis_cbs = "".join(
            f'<label style="display:block;"><input type="checkbox" checked data-colidx="{j}" '
            f'class="colvis-cb" data-section="rec-{_esc(stem)}"> {_esc(h)}</label>'
            for j, h in enumerate(cols)
        )
        col_vis_html = (
            f'<span style="margin-left:16px;position:relative;display:inline-block;">'
            f'<button class="colvis-btn" data-target="{col_vis_id}" '
            f'style="padding:3px 8px;cursor:pointer;">Columns &#9660;</button>'
            f'<div id="{col_vis_id}" class="colvis-panel" style="display:none;position:absolute;'
            f'background:#fff;border:1px solid #999;padding:6px;z-index:100;max-height:300px;'
            f'overflow-y:auto;min-width:180px;">{col_vis_cbs}</div></span>'
        )

        stem_summary = (
            f'<p><b>Rows:</b> {len(rows)} — <b>Tagged:</b> '
            f'{sum(1 for r in rows if r.get("_tags"))}{tag_filter_html}{col_vis_html}</p>'
        )

        table_inner = f'<thead><tr>{thead}</tr></thead><tbody>\n{chr(10).join(body_rows)}\n</tbody>'
        tables_html.append(
            f'<div class="rec-stem-block" data-stem="{_esc(stem)}">'
            f'<h3>{_esc(stem)}</h3>\n{stem_summary}\n'
            f'<table class="xt" data-section="rec-{_esc(stem)}">{table_inner}</table></div>\n'
        )

    header = (
        '<div class="section-header" id="section-records">'
        '<h2>Records</h2>'
        '<a href="#top-nav" class="back-to-top">\u2191 Back to top</a>'
        '</div>'
    )
    footer = '<div class="section-footer"><a href="#top-nav" class="back-to-top">\u2191 Back to top</a></div>'
    return (
        f'{header}\n{selector_html}{summary}\n'
        f'{"".join(tables_html)}'
        f'{footer}\n'
    )


# ---------------------------------------------------------------------------
# CSV writer helpers
# ---------------------------------------------------------------------------

def _write_csv_section(
    writer,
    rows: list[dict],
    fields: list[str],
    *,
    review=None,
    is_threads: bool = False,
    include_url_data: bool = False,
):
    url_field = "url_data_json"
    for row in rows:
        line = []
        for field in fields:
            if field == "Tags":
                line.append(_tags_str(row.get("_tags")))
            elif field == "Notes" and is_threads and review is not None:
                cid = str(row.get(CONVERSATION_COLUMN) or row.get("_conv_id") or "")
                line.append(str(review.conversation_notes.get(cid, "")))
            elif field == url_field and include_url_data:
                from .url_inspector import url_breakdown_json
                line.append(url_breakdown_json(row.get("_raw")))
            elif field == "Thumbnail":
                line.append("")
            else:
                line.append(str(row.get(field, "") or ""))
        writer.writerow(line)


# ---------------------------------------------------------------------------
# Embedded JS for interactive HTML export
# ---------------------------------------------------------------------------

_EXPORT_JS = r"""
(function(){
"use strict";

/* --- Enhanced Search --- */
var searchInput = document.getElementById("search-input");
var searchMode = document.getElementById("search-mode");
var searchCol = document.getElementById("search-col");
var searchCount = document.getElementById("search-count");
var searchClear = document.getElementById("search-clear");

function doSearch(){
  var q = searchInput.value;
  var mode = searchMode.value;
  var colIdx = parseInt(searchCol.value, 10);
  var isAll = isNaN(colIdx) || colIdx < 0;
  var total = 0, shown = 0;

  document.querySelectorAll("mark.sh").forEach(function(m){
    var p = m.parentNode;
    p.replaceChild(document.createTextNode(m.textContent), m);
    p.normalize();
  });

  var re = null;
  if(q){
    try{
      if(mode === "regex") re = new RegExp(q, "gi");
      else if(mode === "exact") re = new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g,"\\$&"), "g");
      else re = new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g,"\\$&"), "gi");
    }catch(e){ re = null; }
  }

  document.querySelectorAll(".xt tbody tr").forEach(function(tr){
    if(tr.classList.contains("note")){tr.style.display="";return;}
    total++;
    if(!q){tr.style.display="";shown++;return;}
    var cells = tr.querySelectorAll("td");
    var match = false;
    cells.forEach(function(td, ci){
      if(!isAll && ci !== colIdx) return;
      if(re && re.test(td.textContent)){match=true;re.lastIndex=0;}
    });
    tr.style.display = match ? "" : "none";
    if(match) shown++;
    if(match && re){
      cells.forEach(function(td, ci){
        if(!isAll && ci !== colIdx) return;
        highlightCell(td, re);
      });
    }
  });
  searchCount.textContent = q ? "Showing " + shown + " of " + total + " rows" : "";
}

function highlightCell(td, re){
  var walker = document.createTreeWalker(td, NodeFilter.SHOW_TEXT, null, false);
  var nodes = [];
  while(walker.nextNode()) nodes.push(walker.currentNode);
  nodes.forEach(function(node){
    var txt = node.textContent;
    re.lastIndex = 0;
    if(!re.test(txt)) return;
    re.lastIndex = 0;
    var frag = document.createDocumentFragment();
    var last = 0, m;
    while((m = re.exec(txt)) !== null){
      if(m.index > last) frag.appendChild(document.createTextNode(txt.substring(last, m.index)));
      var mark = document.createElement("mark");
      mark.className = "sh";
      mark.textContent = m[0];
      frag.appendChild(mark);
      last = re.lastIndex;
      if(m[0].length === 0) { re.lastIndex++; }
    }
    if(last < txt.length) frag.appendChild(document.createTextNode(txt.substring(last)));
    node.parentNode.replaceChild(frag, node);
  });
}

if(searchInput){
  searchInput.addEventListener("input", doSearch);
  searchMode.addEventListener("change", doSearch);
  searchCol.addEventListener("change", doSearch);
  searchClear.addEventListener("click", function(){
    searchInput.value = "";
    doSearch();
  });
}

/* --- Conversation selector --- */
document.querySelectorAll(".conv-sel").forEach(function(sel){
  sel.addEventListener("change", function(){
    var sec = this.dataset.section;
    var val = this.value;
    var tbl = document.querySelector('table[data-section="'+sec+'"]');
    if(!tbl) return;
    tbl.querySelectorAll("tbody tr").forEach(function(tr){
      if(tr.classList.contains("note")){tr.style.display="";return;}
      if(!val){tr.style.display="";return;}
      tr.style.display = tr.getAttribute("data-conv") === val ? "" : "none";
    });
  });
});

/* --- Tag filter: show only rows with chosen tag, or show all --- */
document.querySelectorAll(".tag-filter").forEach(function(sel){
  sel.addEventListener("change", function(){
    var sec = this.dataset.section;
    var val = this.value;
    var tbl = document.querySelector('table[data-section="'+sec+'"]');
    if(!tbl) return;
    tbl.querySelectorAll("tbody tr").forEach(function(tr){
      if(tr.classList.contains("note")){tr.style.display="";return;}
      if(!val){tr.style.display="";return;}
      var tags = (tr.getAttribute("data-tags")||"").split(",").map(function(s){return s.trim();});
      tr.style.display = tags.indexOf(val) >= 0 ? "" : "none";
    });
  });
});

/* --- Sort by tag type: group tagged rows by tag name, untagged at end --- */
document.querySelectorAll(".tag-sort-btn").forEach(function(btn){
  btn.addEventListener("click", function(){
    var sec = btn.dataset.section;
    var tbl = document.querySelector('table[data-section="'+sec+'"]');
    if(!tbl) return;
    var tbody = tbl.querySelector("tbody");
    if(!tbody) return;
    var rows = Array.from(tbody.querySelectorAll("tr:not(.note)"));
    rows.sort(function(a, b){
      var at = (a.getAttribute("data-tags")||"").trim();
      var bt = (b.getAttribute("data-tags")||"").trim();
      if(!at && !bt) return 0;
      if(!at) return 1;
      if(!bt) return -1;
      return at.localeCompare(bt);
    });
    rows.forEach(function(r){tbody.appendChild(r);});
  });
});

/* --- Sortable columns --- */
function thText(th){
  for(var n=th.firstChild;n;n=n.nextSibling){
    if(n.nodeType===3) return n;
  }
  var t=document.createTextNode("");
  th.insertBefore(t,th.firstChild);
  return t;
}
document.querySelectorAll(".xt th").forEach(function(th){
  th.style.userSelect = "none";
  th.addEventListener("click", function(e){
    if(th.classList.contains("col-resizing")) return;
    var table = th.closest("table");
    if(!table) return;
    var tbody = table.querySelector("tbody");
    if(!tbody) return;
    var idx = Array.prototype.indexOf.call(th.parentNode.children, th);
    var asc = th.dataset.sortDir !== "asc";
    th.parentNode.querySelectorAll("th").forEach(function(h){
      h.dataset.sortDir = "";
      var tn = thText(h);
      tn.textContent = tn.textContent.replace(/ [\u25B2\u25BC]$/, "");
    });
    th.dataset.sortDir = asc ? "asc" : "desc";
    thText(th).textContent += asc ? " \u25B2" : " \u25BC";
    var rows = Array.from(tbody.querySelectorAll("tr:not(.note)"));
    rows.sort(function(a, b){
      var at = (a.children[idx]||{}).textContent||"";
      var bt = (b.children[idx]||{}).textContent||"";
      var an = parseFloat(at), bn = parseFloat(bt);
      if(!isNaN(an) && !isNaN(bn)) return asc ? an - bn : bn - an;
      return asc ? at.localeCompare(bt) : bt.localeCompare(at);
    });
    rows.forEach(function(r){tbody.appendChild(r);});
  });
});

/* --- Column visibility --- */
document.querySelectorAll(".colvis-btn").forEach(function(btn){
  btn.addEventListener("click", function(e){
    e.stopPropagation();
    var panel = document.getElementById(btn.dataset.target);
    if(panel) panel.style.display = panel.style.display === "none" ? "block" : "none";
  });
});
document.addEventListener("click", function(){
  document.querySelectorAll(".colvis-panel").forEach(function(p){p.style.display="none";});
});
document.querySelectorAll(".colvis-panel").forEach(function(p){
  p.addEventListener("click",function(e){e.stopPropagation();});
});
document.querySelectorAll(".colvis-cb").forEach(function(cb){
  cb.addEventListener("change", function(){
    var sec = cb.dataset.section;
    var ci = parseInt(cb.dataset.colidx, 10);
    var show = cb.checked;
    var tbl = document.querySelector('table[data-section="'+sec+'"]');
    if(!tbl) return;
    tbl.querySelectorAll("tr").forEach(function(tr){
      var cell = tr.children[ci];
      if(cell) cell.style.display = show ? "" : "none";
    });
  });
});

/* --- Records type selector --- */
var recSel = document.getElementById("records-type-sel");
if(recSel){
  recSel.addEventListener("change", function(){
    var val = this.value;
    document.querySelectorAll(".rec-stem-block").forEach(function(div){
      if(!val){div.style.display="";return;}
      div.style.display = div.getAttribute("data-stem") === val ? "" : "none";
    });
  });
}

/* --- Resizable columns (drag right edge of <th>) --- */
document.querySelectorAll(".xt").forEach(function(tbl){
  tbl.style.tableLayout = "fixed";
  var ths = tbl.querySelectorAll("thead th");
  ths.forEach(function(th){
    th.style.overflow = "hidden";
    var grip = document.createElement("div");
    grip.style.cssText = "position:absolute;top:0;right:0;width:5px;height:100%;cursor:col-resize;z-index:10;";
    th.appendChild(grip);
    var startX, startW;
    grip.addEventListener("mousedown", function(e){
      e.stopPropagation();
      th.classList.add("col-resizing");
      startX = e.pageX;
      startW = th.offsetWidth;
      function onMove(ev){
        var w = Math.max(30, startW + (ev.pageX - startX));
        th.style.width = w + "px";
        th.style.minWidth = w + "px";
      }
      function onUp(){
        document.removeEventListener("mousemove", onMove);
        document.removeEventListener("mouseup", onUp);
        setTimeout(function(){th.classList.remove("col-resizing");},50);
      }
      document.addEventListener("mousemove", onMove);
      document.addEventListener("mouseup", onUp);
    });
  });
});

/* --- Default column widths per section type --- */
var defaultWidths = {
  "threads": {
    "Conversation ID /Participants":240,"Message ID":170,"Date / Time":170,
    "sender":170,"recipient":170,"text":300,"media":460,
    "Source":220,"Tags":100,"Notes":120
  },
  "tweets": {
    "tweet_id":170,"created_at":145,"is_retweet":75,
    "retweeted_from_username":160,"retweeted_from_user_id":155,
    "original_tweet_id":170,"full_text":320,"media_type":80,
    "media_urls":260,"source_app":140,"favorite_count":70,
    "retweet_count":70,"Edited?":65,"media":460,"Tags":100
  },
  "media": {
    "Thumbnail":460,"File Path":350,"Source Stem":180,"Tags":120
  },
  "users": {
    "UserID":200,"Handle":160,"Source":120,"Occurrences":100
  }
};
document.querySelectorAll(".xt").forEach(function(tbl){
  var dtype = (tbl.getAttribute("data-type")||"").toLowerCase();
  var wMap = defaultWidths[dtype] || null;
  if(!wMap) return;
  tbl.querySelectorAll("thead th").forEach(function(th){
    var name = (th.textContent||"").replace(/ [\u25B2\u25BC]$/,"").trim();
    if(wMap[name]){
      th.style.width = wMap[name]+"px";
      th.style.minWidth = wMap[name]+"px";
    }
  });
});

/* --- Navigation: highlight active section on scroll --- */
(function(){
  var navLinks = document.querySelectorAll("#top-nav .nav-link");
  if(!navLinks.length) return;
  var sections = [];
  navLinks.forEach(function(a){
    var t = a.getAttribute("data-target");
    var el = document.getElementById(t);
    if(el) sections.push({el:el, link:a});
  });
  function updateActive(){
    var scrollY = window.scrollY || document.documentElement.scrollTop;
    var active = null;
    for(var i=sections.length-1;i>=0;i--){
      if(sections[i].el.offsetTop - 80 <= scrollY){active=sections[i];break;}
    }
    navLinks.forEach(function(a){a.classList.remove("active");});
    if(active) active.link.classList.add("active");
  }
  window.addEventListener("scroll", updateActive, {passive:true});
  updateActive();

  document.querySelectorAll('a[href^="#"]').forEach(function(a){
    a.addEventListener("click", function(e){
      var target = document.getElementById(a.getAttribute("href").substring(1));
      if(target){
        e.preventDefault();
        target.scrollIntoView({behavior:"smooth",block:"start"});
      }
    });
  });
})();

/* --- Resizable rows (drag bottom edge of <td>) --- */
document.querySelectorAll(".xt").forEach(function(tbl){
  var dragging = null, startY = 0, startH = 0;
  tbl.addEventListener("mousedown", function(e){
    var td = e.target.closest("td");
    if(!td) return;
    var rect = td.getBoundingClientRect();
    if(e.clientY > rect.bottom - 5){
      dragging = td.parentNode;
      startY = e.clientY;
      startH = dragging.offsetHeight;
      e.preventDefault();
    }
  });
  document.addEventListener("mousemove", function(e){
    if(!dragging) return;
    var newH = Math.max(20, startH + (e.clientY - startY));
    dragging.style.height = newH + "px";
  });
  document.addEventListener("mouseup", function(){dragging=null;});
});

})();
"""


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def perform_export(
    *,
    parent_window,
    options: dict,
    review,
    tweets_tab,
    records_browser=None,
    media_tab=None,
    users_tab=None,
    tag_colors: dict[str, str],
    theme_manager,
) -> None:
    sort_by = options.get("sort_by") or ""
    include_url_data = bool(options.get("include_url_data"))
    url_field = "url_data_json"
    fmt = options.get("format") or "HTML"

    # -- Collect data for each enabled category -------------------------------
    sections: list[tuple[str, list[dict], list[str]]] = []
    records_by_stem: dict[str, tuple[list[dict], list[str]]] = {}

    if options.get("threads_enabled"):
        scope = options.get("threads_scope", "all")
        convs = options.get("threads_selected_convs")
        t_rows = collect_threads_rows(review, scope, selected_convs=convs)
        _sort_rows(t_rows, sort_by, threads=True)
        t_fields = options.get("threads_fields") or list(THREAD_EXPORT_COLS)
        if include_url_data and url_field not in t_fields:
            t_fields.append(url_field)
        sections.append(("Threads", t_rows, t_fields))

    if options.get("tweets_enabled"):
        scope = options.get("tweets_scope", "all")
        tw_rows = collect_tweets_rows(tweets_tab, scope)
        _sort_rows(tw_rows, sort_by, threads=False)
        tw_fields = options.get("tweets_fields") or list(TWEET_EXPORT_COLS)
        if include_url_data and url_field not in tw_fields:
            tw_fields.append(url_field)
        sections.append(("Tweets", tw_rows, tw_fields))

    if options.get("records_enabled") and records_browser is not None:
        scope = options.get("records_scope", "all")
        stems = options.get("records_selected_stems")
        records_by_stem = collect_records_by_stem(records_browser, scope, selected_stems=stems)
        r_rows, r_cols = collect_records_rows(records_browser, scope, selected_stems=stems)
        sections.append(("Records", r_rows, r_cols))

    if options.get("media_enabled") and media_tab is not None:
        scope = options.get("media_scope", "all")
        m_rows, m_cols = collect_media_rows(media_tab, scope)
        m_fields = options.get("media_fields") or list(m_cols)
        if "Thumbnail" not in m_fields:
            m_fields.insert(0, "Thumbnail")
        sections.append(("Media", m_rows, m_fields))

    if options.get("users_enabled") and users_tab is not None:
        u_rows, u_cols = collect_users_rows(users_tab)
        u_fields = options.get("users_fields") or list(u_cols)
        sections.append(("Users", u_rows, u_fields))

    total_rows = sum(len(rows) for _, rows, _ in sections)
    if total_rows == 0:
        message_warning(parent_window, "Export", "No data selected for export.")
        return

    # -- Determine output path ------------------------------------------------
    multi = len(sections) > 1

    if fmt == "CSV" and multi:
        out_dir = QFileDialog.getExistingDirectory(parent_window, "Select export folder")
        if not out_dir:
            return
    else:
        ext = ".html" if fmt == "HTML" else ".csv"
        path, _ = QFileDialog.getSaveFileName(
            parent_window,
            "Export Report",
            "",
            "HTML Files (*.html)" if fmt == "HTML" else "CSV Files (*.csv)",
        )
        if not path:
            return
        if not path.lower().endswith(ext):
            path += ext

    export_dark = (options.get("export_color_mode") or "Light Mode") == "Dark Mode"

    # -- CSV export -----------------------------------------------------------
    if fmt == "CSV":
        saved: list[str] = []
        for title, rows, fields in sections:
            if multi:
                csv_path = os.path.join(out_dir, f"{title.lower()}.csv")
            else:
                csv_path = path
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                csv_fields = [fld for fld in fields if fld != "Thumbnail"]
                w.writerow(csv_fields)
                is_threads = title == "Threads"
                _write_csv_section(
                    w, rows, csv_fields,
                    review=review if is_threads else None,
                    is_threads=is_threads,
                    include_url_data=include_url_data,
                )
            saved.append(csv_path)
        message_information(parent_window, "Export", "Saved:\n" + "\n".join(saved))
        return

    # -- HTML export ----------------------------------------------------------
    report_dir = os.path.dirname(os.path.abspath(path))
    media_dir = os.path.join(report_dir, "media")
    thumb_dir = os.path.join(media_dir, "thumbs")
    os.makedirs(thumb_dir, exist_ok=True)
    used_names: dict[str, int] = {}
    hash_entries: list[tuple[str, str]] = []

    blur_all_ui = bool(getattr(review, "blur_all", False))
    blurred_ui = set(getattr(review, "blurred_media_paths", set()))

    all_media_rows = []
    for title, rows, fields in sections:
        if "media" in fields or "Thumbnail" in fields:
            all_media_rows.extend(rows)
        elif title == "Media":
            all_media_rows.extend(rows)

    total_media_ops = sum(len(r.get("_media_paths") or []) for r in all_media_rows)
    progress = QProgressDialog("Exporting\u2026", "Cancel", 0, max(1, total_media_ops + 1), parent_window)
    progress.setWindowModality(Qt.WindowModal)
    progress.setMinimumDuration(800)
    step = 0

    border_c = "#1565c0"
    try:
        border_c = theme_manager.get_color("cell_border")
    except Exception:
        pass

    conversation_info: list[tuple[str, bool, str]] = []
    try:
        conversation_info = review.conversation_info()
    except Exception:
        pass

    # Build column name list for search column dropdown
    all_col_names: list[str] = []
    seen_col: set[str] = set()
    for _title, _rows, fields in sections:
        for f in fields:
            if f not in seen_col:
                seen_col.add(f)
                all_col_names.append(f)

    html_sections: list[str] = []
    section_idx = 0
    for title, rows, fields in sections:
        if progress.wasCanceled():
            return

        if title == "Records" and records_by_stem:
            html_sections.append(
                _build_records_html(
                    records_by_stem=records_by_stem,
                    tag_colors=tag_colors,
                    options=options,
                    include_url_data=include_url_data,
                    border_c=border_c,
                )
            )
            section_idx += 1
            continue

        include_media = "media" in fields
        is_media_section = title == "Media"
        needs_media_processing = include_media or is_media_section or "Thumbnail" in fields

        media_html_by_row: list[str] = []
        if needs_media_processing:
            for row in rows:
                if progress.wasCanceled():
                    return
                blur = _blur_for_row(row, options, blur_all_ui, blurred_ui)
                media_html_by_row.append(
                    _process_media_cell(
                        row,
                        media_dir=media_dir,
                        thumb_dir=thumb_dir,
                        report_dir=report_dir,
                        blur=blur,
                        used_names=used_names,
                        hash_list=hash_entries,
                    )
                )
                step += len(row.get("_media_paths") or [])
                progress.setValue(min(step, total_media_ops))
                QApplication.processEvents()
        else:
            media_html_by_row = [""] * len(rows)

        section_id = f"sec-{section_idx}"
        html_sections.append(
            _build_html_section(
                title=title,
                rows=rows,
                fields=fields,
                tag_colors=tag_colors,
                options=options,
                review=review if title == "Threads" else None,
                is_threads=(title == "Threads"),
                include_media=include_media,
                media_html_by_row=media_html_by_row,
                include_url_data=include_url_data,
                border_c=border_c,
                conversation_info=conversation_info if title == "Threads" else None,
                section_id=section_id,
            )
        )
        section_idx += 1

    progress.setValue(progress.maximum())

    datasets = {}
    try:
        if records_browser is not None:
            datasets = getattr(records_browser, "_datasets", {}) or {}
    except Exception:
        pass
    source_hashes = _hash_production_source_files(datasets, sections)
    hash_entries.extend(source_hashes)

    hashes_path = os.path.join(report_dir, "file_hashes.csv")
    write_file_hashes_csv(hashes_path, hash_entries)

    dark = export_dark
    css_body = "background:#1a1a1a;color:#e8e8e8;" if dark else "background:#fafafa;color:#222;"
    css_th = "background:#333;color:#eee;" if dark else "background:#f0f0f0;color:#111;"
    css_tr_even = "background:#252525;" if dark else "background:#f5f5f5;"

    all_n = sum(len(rows) for _, rows, _ in sections)
    all_tagged = sum(sum(1 for r in rows if r.get("_tags")) for _, rows, _ in sections)

    search_col_opts = '<option value="-1">All columns</option>' + "".join(
        f'<option value="{i}">{_esc(c)}</option>' for i, c in enumerate(all_col_names)
    )
    search_bar = (
        '<div class="search-bar">'
        '<b>Search:</b> '
        '<input type="search" id="search-input" placeholder="Search rows\u2026" '
        'style="min-width:260px;padding:5px 8px;border:1px solid #bbb;border-radius:3px;"> '
        '<select id="search-mode" style="padding:4px;border:1px solid #bbb;border-radius:3px;">'
        '<option value="contains">Contains</option>'
        '<option value="exact">Exact match</option>'
        '<option value="regex">Regex</option></select> '
        f'<select id="search-col" style="padding:4px;border:1px solid #bbb;border-radius:3px;">{search_col_opts}</select> '
        '<button id="search-clear" style="padding:4px 12px;cursor:pointer;border:1px solid #bbb;border-radius:3px;background:#fff;">Clear</button> '
        '<span id="search-count" style="margin-left:8px;color:#666;"></span>'
        '</div>'
    )

    # Build navigation links from actual exported sections
    nav_links: list[str] = []
    nav_sec_idx = 0
    for title, rows, _fields in sections:
        anchor = f"section-{title.lower()}"
        count = len(rows)
        if title == "Records" and records_by_stem:
            count = sum(len(r) for r, _c in records_by_stem.values())
        nav_links.append(
            f'<a href="#{anchor}" class="nav-link" data-target="{anchor}">{_esc(title)}'
            f'<span class="nav-count">{count}</span></a>'
        )
        nav_sec_idx += 1

    nav_html = (
        '<nav id="top-nav">'
        '<span class="nav-brand">X Parser Export</span>'
        '<div class="nav-links">' + "".join(nav_links) + '</div>'
        '</nav>'
    )

    sections_html = "\n".join(html_sections)
    html_doc = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>X Parser Export</title>
<style>
*{{box-sizing:border-box;}}
body{{font-family:Segoe UI,Arial,sans-serif;margin:0;padding:0;{css_body}}}

/* --- Navigation bar --- */
#top-nav{{position:sticky;top:0;z-index:1000;display:flex;align-items:center;
  background:linear-gradient(135deg,#1a237e,#1565c0);color:#fff;
  padding:0 24px;height:48px;box-shadow:0 2px 8px rgba(0,0,0,0.18);}}
.nav-brand{{font-weight:700;font-size:16px;margin-right:32px;white-space:nowrap;letter-spacing:0.3px;}}
.nav-links{{display:flex;gap:4px;}}
.nav-link{{color:#fff;text-decoration:none;padding:8px 18px;border-radius:4px;
  font-size:13px;font-weight:600;transition:background 0.15s;display:flex;align-items:center;gap:8px;}}
.nav-link:hover{{background:rgba(255,255,255,0.15);}}
.nav-link.active{{background:rgba(255,255,255,0.22);}}
.nav-count{{background:rgba(255,255,255,0.2);padding:1px 7px;border-radius:10px;font-size:11px;font-weight:400;}}

/* --- Main content --- */
.main-content{{padding:20px 24px 40px 24px;}}

/* --- Section headers --- */
.section-header{{display:flex;align-items:center;justify-content:space-between;
  border-bottom:3px solid #1565c0;padding-bottom:8px;margin-top:36px;margin-bottom:12px;}}
.section-header h2{{margin:0;font-size:22px;color:#1565c0;}}
.back-to-top{{font-size:12px;color:#666;text-decoration:none;padding:4px 10px;
  border:1px solid #ccc;border-radius:3px;transition:background 0.15s;}}
.back-to-top:hover{{background:#e3f2fd;border-color:#90caf9;}}

/* --- Search bar --- */
.search-bar{{margin-bottom:16px;padding:10px 14px;background:#e8eaf6;border:1px solid #c5cae9;border-radius:6px;display:flex;align-items:center;flex-wrap:wrap;gap:8px;}}
.search-bar b{{margin-right:4px;}}

/* --- Tables --- */
table.xt{{border-collapse:collapse;width:100%;font-size:13px;margin-bottom:12px;}}
.xt th,.xt td{{border:1px solid #bbb;padding:6px 8px;vertical-align:top;}}
.xt th{{{css_th}position:sticky;top:48px;cursor:pointer;user-select:none;z-index:10;overflow:hidden;}}
.xt tr:nth-child(even){{{css_tr_even}}}

/* --- Media cells --- */
.mc{{display:inline-block;margin:2px;text-align:center;}}
.col-media{{min-width:450px;}}
.mt{{font-size:10px;color:#666;display:block;}}
.na{{color:#c00;}}

/* --- Misc --- */
mark.sh{{background:#ffeb3b;padding:0 1px;}}
.colvis-panel label{{padding:2px 0;}}
.rec-stem-block{{margin-bottom:24px;border:1px solid #e0e0e0;border-radius:6px;padding:12px 16px;background:#fafafa;}}
.rec-stem-block h3{{margin:0 0 6px 0;color:#333;font-size:16px;border-bottom:1px solid #ddd;padding-bottom:4px;}}
.tag-sort-btn{{background:#e8e8e8;border:1px solid #aaa;border-radius:3px;cursor:pointer;padding:3px 8px;}}
.tag-sort-btn:hover{{background:#d0d0d0;}}

/* --- Section footer --- */
.section-footer{{text-align:right;padding:4px 0 24px 0;border-bottom:1px solid #e0e0e0;margin-bottom:8px;}}

/* --- Summary row --- */
.section-summary{{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px;}}
</style></head><body>
{nav_html}
<div class="main-content">
<p><b>Total rows:</b> {all_n} \u2014 <b>Tagged:</b> {all_tagged} \u2014 \
<b>MD5 hashes:</b> <a href="file_hashes.csv">file_hashes.csv</a></p>
{search_bar}
{sections_html}
</div>
<script>{_EXPORT_JS}</script>
</body></html>"""

    with open(path, "w", encoding="utf-8") as f:
        f.write(html_doc)

    message_information(
        parent_window,
        "Export",
        f"Saved:\n{path}\n\nMedia folder:\n{media_dir}\n\nHashes:\n{hashes_path}",
    )
