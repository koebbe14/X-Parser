from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

CONFIG_VERSION = "1.0"
CONFIG_FILENAME = "XParser_Config.json"


def app_config_dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home())
    else:
        base = str(Path.home() / ".config")
    return os.path.join(base, "XParser")


def app_config_path() -> str:
    return os.path.join(app_config_dir(), CONFIG_FILENAME)


def default_config_data() -> dict[str, Any]:
    return {
        "version": CONFIG_VERSION,
        "dark_mode": False,
        "custom_colors_light": {},
        "custom_colors_dark": {},
        "keyword_lists": {"Default": {"whole_word": False, "keywords": []}},
        "keyword_highlight": ["Default"],
        "keyword_search": ["Default"],
        "table_prefs": {
            "review_table": {
                "order_names": [],
                "widths_by_name": {
                    "Conversation ID /Participants": 539,
                    "Message ID": 426,
                    "Date / Time": 470,
                    "sender": 470,
                    "recipient": 470,
                    "media": 470,
                },
                "hidden_names": [],
            },
            "records_table": {"order_names": [], "widths_by_name": {}, "hidden_names": []},
            "users_directory_table": {"order_names": [], "widths_by_name": {}, "hidden_names": []},
            "tweets_table": {
                "widths": {},
                "order": [],
                "hidden": [],
                "order_names": [],
                "widths_by_name": {},
                # Default hides: verbose/low-signal columns for most workflows.
                "hidden_names": [
                    "media_urls",
                ],
            },
        },
    }


def _deep_merge_defaults(dst: dict[str, Any], defaults: dict[str, Any]) -> None:
    for k, v in defaults.items():
        if k not in dst:
            dst[k] = json.loads(json.dumps(v)) if isinstance(v, (dict, list)) else v
        elif isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge_defaults(dst[k], v)


def _migrate_from_qsettings() -> dict[str, Any]:
    from PyQt5.QtCore import QSettings

    s = QSettings("XParser", "UI")
    data = default_config_data()
    try:
        if s.contains("dark_mode"):
            data["dark_mode"] = bool(s.value("dark_mode", False, type=bool))
        light = s.value("custom_colors_light", {}, type=dict)
        dark = s.value("custom_colors_dark", {}, type=dict)
        if isinstance(light, dict):
            data["custom_colors_light"] = {str(k): str(v) for k, v in light.items()}
        if isinstance(dark, dict):
            data["custom_colors_dark"] = {str(k): str(v) for k, v in dark.items()}
        raw_kw = s.value("keyword_lists_json", "", type=str)
        if raw_kw:
            try:
                o = json.loads(raw_kw)
                if isinstance(o, dict):
                    data["keyword_lists"] = {str(k): v for k, v in o.items() if isinstance(v, dict)}
            except Exception:
                pass
        for name, qkey in (
            ("keyword_highlight", "keyword_highlight_json"),
            ("keyword_search", "keyword_search_json"),
        ):
            raw = s.value(qkey, "", type=str)
            if raw:
                try:
                    lst = json.loads(raw)
                    if isinstance(lst, list):
                        data[name] = [str(x) for x in lst if x]
                except Exception:
                    pass
        if not data["keyword_lists"]:
            data["keyword_lists"] = {"Default": {"whole_word": False, "keywords": []}}

        rt = data["table_prefs"]["review_table"]
        for sub, qk in (
            ("order_names", "review_table/order_names"),
            ("widths_by_name", "review_table/widths_by_name"),
            ("hidden_names", "review_table/hidden_names"),
        ):
            v = s.value(qk, None)
            if sub == "widths_by_name" and isinstance(v, dict) and v:
                clean: dict[str, int] = {}
                for k in v:
                    try:
                        clean[str(k)] = int(v[k])
                    except (TypeError, ValueError, KeyError):
                        pass
                if clean:
                    rt[sub] = clean
            elif isinstance(v, list) and v:
                rt[sub] = [str(x) for x in v]

        tw = data["table_prefs"]["tweets_table"]
        w = s.value("tweets_table/widths", {}, type=dict)
        if isinstance(w, dict) and w:
            clean_w: dict[str, int] = {}
            for k in w:
                try:
                    clean_w[str(k)] = int(w[k])
                except (TypeError, ValueError, KeyError):
                    pass
            if clean_w:
                tw["widths"] = clean_w
        o = s.value("tweets_table/order", [], type=list)
        if isinstance(o, list):
            tw["order"] = [str(x) for x in o]
        h = s.value("tweets_table/hidden", [], type=list)
        if isinstance(h, list):
            tw["hidden"] = [str(x) for x in h]
    except Exception:
        pass
    return data


@runtime_checkable
class SettingsLike(Protocol):
    def value(self, key: str, defaultValue: Any = None, type: Any = None) -> Any: ...

    def setValue(self, key: str, value: Any) -> None: ...


def _as_bool(v: Any, default: bool = False) -> bool:
    if isinstance(v, bool):
        return v
    if v in (None, "", 0):
        return default
    if str(v).lower() in ("true", "1", "yes"):
        return True
    if str(v).lower() in ("false", "0", "no"):
        return False
    return default


class AppConfigStore:
    """JSON file in %APPDATA%\\XParser (Windows) mirroring SnapchatParser-style config."""

    def __init__(self, data: dict[str, Any]):
        self._data = data
        self._path = app_config_path()

    @classmethod
    def load(cls) -> AppConfigStore:
        path = app_config_path()
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    data = raw
                    defaults = default_config_data()
                    _deep_merge_defaults(data, defaults)
                    if data.get("version") != CONFIG_VERSION:
                        data["version"] = CONFIG_VERSION
                    return cls(data)
            except Exception:
                pass
        os.makedirs(app_config_dir(), exist_ok=True)
        data = _migrate_from_qsettings()
        store = cls(data)
        store._flush()
        return store

    def _table_get(self, group: str, field: str) -> Any:
        tp = self._data.get("table_prefs") or {}
        g = tp.get(group) or {}
        return g.get(field)

    def _table_set(self, group: str, field: str, value: Any) -> None:
        self._data.setdefault("table_prefs", {})
        self._data["table_prefs"].setdefault(group, {})
        self._data["table_prefs"][group][field] = value
        self._flush()

    def value(self, key: str, defaultValue: Any = None, type: Any = None) -> Any:
        if key == "dark_mode":
            return _as_bool(self._data.get("dark_mode", defaultValue), _as_bool(defaultValue, False))
        if key == "custom_colors_light":
            v = self._data.get("custom_colors_light", defaultValue)
            return v if isinstance(v, dict) else (defaultValue if defaultValue is not None else {})
        if key == "custom_colors_dark":
            v = self._data.get("custom_colors_dark", defaultValue)
            return v if isinstance(v, dict) else (defaultValue if defaultValue is not None else {})
        if key == "keyword_lists_json":
            lists = self._data.get("keyword_lists", {})
            if not isinstance(lists, dict):
                lists = {}
            return json.dumps(lists, indent=2)
        if key == "keyword_highlight_json":
            hl = self._data.get("keyword_highlight", ["Default"])
            if not isinstance(hl, list):
                hl = ["Default"]
            return json.dumps(hl)
        if key == "keyword_search_json":
            sr = self._data.get("keyword_search", ["Default"])
            if not isinstance(sr, list):
                sr = ["Default"]
            return json.dumps(sr)
        if key == "tag_hotkeys":
            if "tag_hotkeys" not in self._data:
                return defaultValue
            v = self._data["tag_hotkeys"]
            return v if isinstance(v, dict) else defaultValue
        if key == "tag_colors":
            if "tag_colors" not in self._data:
                return defaultValue
            v = self._data["tag_colors"]
            return v if isinstance(v, dict) else defaultValue
        if "/" in key:
            grp, field = key.split("/", 1)
            if grp == "review_table" and field in ("order_names", "widths_by_name", "hidden_names"):
                v = self._table_get("review_table", field)
                if v is None:
                    return defaultValue
                return v
            if grp == "records_table" and field in ("order_names", "widths_by_name", "hidden_names"):
                v = self._table_get("records_table", field)
                if v is None:
                    return defaultValue
                return v
            if grp == "users_directory_table" and field in ("order_names", "widths_by_name", "hidden_names"):
                v = self._table_get("users_directory_table", field)
                if v is None:
                    return defaultValue
                return v
            if grp == "tweets_table" and field in (
                "widths",
                "order",
                "hidden",
                "order_names",
                "widths_by_name",
                "hidden_names",
            ):
                v = self._table_get("tweets_table", field)
                if v is None:
                    return defaultValue
                return v

        return defaultValue

    def setValue(self, key: str, value: Any) -> None:
        if key == "dark_mode":
            self._data["dark_mode"] = _as_bool(value, False)
            self._flush()
            return
        if key == "custom_colors_light":
            if isinstance(value, dict):
                self._data["custom_colors_light"] = dict(value)
                self._flush()
            return
        if key == "custom_colors_dark":
            if isinstance(value, dict):
                self._data["custom_colors_dark"] = dict(value)
                self._flush()
            return
        if key == "keyword_lists_json":
            if isinstance(value, str) and value.strip():
                try:
                    o = json.loads(value)
                    if isinstance(o, dict):
                        self._data["keyword_lists"] = {str(k): v for k, v in o.items() if isinstance(v, dict)}
                        self._flush()
                except Exception:
                    pass
            return
        if key == "keyword_highlight_json":
            if isinstance(value, str) and value.strip():
                try:
                    o = json.loads(value)
                    if isinstance(o, list):
                        self._data["keyword_highlight"] = [str(x) for x in o if x]
                        self._flush()
                except Exception:
                    pass
            return
        if key == "keyword_search_json":
            if isinstance(value, str) and value.strip():
                try:
                    o = json.loads(value)
                    if isinstance(o, list):
                        self._data["keyword_search"] = [str(x) for x in o if x]
                        self._flush()
                except Exception:
                    pass
            return
        if key == "tag_hotkeys":
            if isinstance(value, dict):
                self._data["tag_hotkeys"] = {str(k): str(v) for k, v in value.items()}
                self._flush()
            return
        if key == "tag_colors":
            if isinstance(value, dict):
                self._data["tag_colors"] = {str(k): str(v) for k, v in value.items()}
                self._flush()
            return
        if "/" in key:
            grp, field = key.split("/", 1)
            if grp == "review_table" and field in ("order_names", "widths_by_name", "hidden_names"):
                if isinstance(value, list) and field != "widths_by_name":
                    self._table_set("review_table", field, [str(x) for x in value])
                elif isinstance(value, dict) and field == "widths_by_name":
                    clean = {}
                    for k, v in value.items():
                        try:
                            clean[str(k)] = int(v)
                        except (TypeError, ValueError):
                            pass
                    self._table_set("review_table", field, clean)
                return
            if grp == "records_table" and field in ("order_names", "widths_by_name", "hidden_names"):
                if isinstance(value, list) and field != "widths_by_name":
                    self._table_set("records_table", field, [str(x) for x in value])
                elif isinstance(value, dict) and field == "widths_by_name":
                    clean = {}
                    for k, v in value.items():
                        try:
                            clean[str(k)] = int(v)
                        except (TypeError, ValueError):
                            pass
                    self._table_set("records_table", field, clean)
                return
            if grp == "users_directory_table" and field in ("order_names", "widths_by_name", "hidden_names"):
                if isinstance(value, list) and field != "widths_by_name":
                    self._table_set("users_directory_table", field, [str(x) for x in value])
                elif isinstance(value, dict) and field == "widths_by_name":
                    clean = {}
                    for k, v in value.items():
                        try:
                            clean[str(k)] = int(v)
                        except (TypeError, ValueError):
                            pass
                    self._table_set("users_directory_table", field, clean)
                return
            if grp == "tweets_table" and field in (
                "widths",
                "order",
                "hidden",
                "order_names",
                "widths_by_name",
                "hidden_names",
            ):
                if field == "widths" and isinstance(value, dict):
                    clean = {}
                    for k, v in value.items():
                        try:
                            clean[str(k)] = int(v)
                        except (TypeError, ValueError):
                            pass
                    self._table_set("tweets_table", field, clean)
                elif field == "widths_by_name" and isinstance(value, dict):
                    clean = {}
                    for k, v in value.items():
                        try:
                            clean[str(k)] = int(v)
                        except (TypeError, ValueError):
                            pass
                    self._table_set("tweets_table", field, clean)
                elif isinstance(value, list) and field != "widths_by_name":
                    self._table_set("tweets_table", field, [str(x) for x in value])
                return

    def _flush(self) -> None:
        self._data["version"] = CONFIG_VERSION
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
        except Exception:
            pass

    def sync(self) -> None:
        self._flush()
