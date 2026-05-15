from __future__ import annotations

import json
from dataclasses import dataclass, field


@dataclass
class ProgressState:
    dark_mode: bool
    custom_colors_light: dict[str, str]
    custom_colors_dark: dict[str, str]
    blur_all: bool
    blurred_media_paths: list[str]
    show_empty_record_types: bool
    keyword_list: list[str]
    keyword_whole_word: bool
    reviewed_conversations: list[str]
    conversation_notes: dict[str, str]
    tweet_notes: dict[str, str] = field(default_factory=dict)
    tagged_messages: dict[str, list[str]] = field(default_factory=dict)
    cell_borders: list[list] = field(default_factory=list)
    # Legacy: [[min_r, max_r, min_c, max_c], ...]; v2: [[["sk", col], ...], ...] per region.
    selection_borders: list = field(default_factory=list)
    tag_hotkeys: dict[str, str] = field(default_factory=dict)
    tag_colors: dict[str, str] = field(default_factory=dict)
    records_tagged_rows: dict[str, list[str]] = field(default_factory=dict)
    records_cell_borders: list[list] = field(default_factory=list)
    records_selection_borders: list = field(default_factory=list)
    media_tagged_paths: dict[str, list[str]] = field(default_factory=dict)


def save_progress(path: str, state: ProgressState) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "version": "0.3",
                "dark_mode": state.dark_mode,
                "custom_colors_light": state.custom_colors_light,
                "custom_colors_dark": state.custom_colors_dark,
                "blur_all": state.blur_all,
                "blurred_media_paths": state.blurred_media_paths,
                "show_empty_record_types": state.show_empty_record_types,
                "keyword_list": state.keyword_list,
                "keyword_whole_word": state.keyword_whole_word,
                "reviewed_conversations": state.reviewed_conversations,
                "conversation_notes": state.conversation_notes,
                "tweet_notes": state.tweet_notes,
                "tagged_messages": state.tagged_messages,
                "cell_borders": state.cell_borders,
                "selection_borders": state.selection_borders,
                "tag_hotkeys": state.tag_hotkeys,
                "tag_colors": state.tag_colors,
                "records_tagged_rows": state.records_tagged_rows,
                "records_cell_borders": state.records_cell_borders,
                "records_selection_borders": state.records_selection_borders,
                "media_tagged_paths": state.media_tagged_paths,
            },
            f,
            indent=2,
        )


def load_progress(path: str) -> ProgressState:
    with open(path, "r", encoding="utf-8") as f:
        obj = json.load(f)
    return ProgressState(
        dark_mode=bool(obj.get("dark_mode", False)),
        custom_colors_light=dict(obj.get("custom_colors_light", {})),
        custom_colors_dark=dict(obj.get("custom_colors_dark", {})),
        blur_all=bool(obj.get("blur_all", False)),
        blurred_media_paths=list(obj.get("blurred_media_paths", [])),
        show_empty_record_types=bool(obj.get("show_empty_record_types", False)),
        keyword_list=list(obj.get("keyword_list", [])),
        keyword_whole_word=bool(obj.get("keyword_whole_word", False)),
        reviewed_conversations=list(obj.get("reviewed_conversations", [])),
        conversation_notes=dict(obj.get("conversation_notes", {})),
        tweet_notes=dict(obj.get("tweet_notes", {})),
        tagged_messages=dict(obj.get("tagged_messages", {})),
        cell_borders=list(obj.get("cell_borders", [])),
        selection_borders=list(obj.get("selection_borders", [])),
        tag_hotkeys=dict(obj.get("tag_hotkeys", {})),
        tag_colors=dict(obj.get("tag_colors", {})),
        records_tagged_rows=dict(obj.get("records_tagged_rows", {})),
        records_cell_borders=list(obj.get("records_cell_borders", [])),
        records_selection_borders=list(obj.get("records_selection_borders", [])),
        media_tagged_paths=dict(obj.get("media_tagged_paths", {})),
    )

