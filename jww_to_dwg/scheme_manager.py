from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

from jww_to_dwg.config_manager import DEFAULT_CONFIG


SCHEME_STORE_VERSION = 1
SCHEME_SETTING_KEYS = (
    "line_circle_arc",
    "text_settings",
    "dimension_settings",
    "titleblock_settings",
    "dwg_split_settings",
    "dwg_merge_settings",
    "pdf_print_settings",
)
UI_SCHEME_KEYS = (
    "oda_exe",
    "oda_version",
    "keep_dxf",
    "overwrite_same_name",
    "hide_oda_ui",
    "output_dir",
    "same_as_jww",
    "convert_name_mode",
)


def empty_scheme_store() -> dict[str, Any]:
    return {
        "version": SCHEME_STORE_VERSION,
        "current": "",
        "schemes": [],
    }


def normalize_scheme_name(value: str) -> str:
    return " ".join(str(value or "").strip().split())


def extract_scheme_settings(config: dict[str, Any] | None) -> dict[str, Any]:
    """Copy user parameters from the live app config, excluding window and file lists."""
    source = config if isinstance(config, dict) else {}
    ui_source = source.get("ui") if isinstance(source.get("ui"), dict) else {}
    ui_default = DEFAULT_CONFIG.get("ui", {})
    extracted: dict[str, Any] = {
        "ui": {
            key: deepcopy(ui_source[key]) if key in ui_source else deepcopy(ui_default.get(key))
            for key in UI_SCHEME_KEYS
        }
    }
    for key in SCHEME_SETTING_KEYS:
        value = source.get(key)
        if isinstance(value, dict):
            extracted[key] = deepcopy(value)
        else:
            extracted[key] = deepcopy(DEFAULT_CONFIG.get(key, {}))
    return extracted


def apply_scheme_to_config(config: dict[str, Any], settings: dict[str, Any] | None) -> dict[str, Any]:
    """Merge a scheme snapshot into the live config. Window geometry and file lists stay."""
    if not isinstance(config, dict):
        raise TypeError("config must be a dict")
    incoming = settings if isinstance(settings, dict) else {}
    ui_in = incoming.get("ui") if isinstance(incoming.get("ui"), dict) else {}
    ui_out = config.get("ui")
    if not isinstance(ui_out, dict):
        ui_out = deepcopy(DEFAULT_CONFIG.get("ui", {}))
        config["ui"] = ui_out
    for key in UI_SCHEME_KEYS:
        if key in ui_in:
            ui_out[key] = deepcopy(ui_in[key])
    for key in SCHEME_SETTING_KEYS:
        value = incoming.get(key)
        if isinstance(value, dict):
            config[key] = deepcopy(value)
    return config


def parse_scheme_store(data: Any) -> dict[str, Any]:
    store = empty_scheme_store()
    if not isinstance(data, dict):
        return store
    try:
        store["version"] = int(data.get("version") or SCHEME_STORE_VERSION)
    except (TypeError, ValueError):
        store["version"] = SCHEME_STORE_VERSION
    store["current"] = normalize_scheme_name(str(data.get("current") or ""))
    raw_schemes = data.get("schemes")
    schemes: list[dict[str, Any]] = []
    seen: set[str] = set()
    if isinstance(raw_schemes, list):
        items = raw_schemes
    elif isinstance(raw_schemes, dict):
        items = list(raw_schemes.values())
    else:
        items = []
    for item in items:
        parsed = _parse_scheme_item(item)
        if parsed is None or parsed["name"] in seen:
            continue
        seen.add(parsed["name"])
        schemes.append(parsed)
    store["schemes"] = schemes
    names = {item["name"] for item in schemes}
    if store["current"] not in names:
        store["current"] = schemes[0]["name"] if schemes else ""
    return store


def _parse_scheme_item(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    name = normalize_scheme_name(str(item.get("name") or ""))
    if not name:
        return None
    settings = item.get("settings")
    if not isinstance(settings, dict):
        settings = extract_scheme_settings(item)
    return {
        "name": name,
        "saved_at": str(item.get("saved_at") or ""),
        "settings": extract_scheme_settings(settings),
    }


def load_scheme_store(path: str | Path) -> dict[str, Any]:
    file_path = Path(path)
    if not file_path.is_file():
        return empty_scheme_store()
    try:
        with file_path.open("r", encoding="utf-8") as handle:
            loaded = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        store = empty_scheme_store()
        store["_load_error"] = (
            f"无法读取方案文件 {file_path.name}：{exc}。"
            "本次使用空方案列表，不会覆盖原文件。"
        )
        return store
    return parse_scheme_store(loaded)


class SchemeStoreUnreadable(RuntimeError):
    """Raised when save would overwrite a scheme file that failed to load."""


def scheme_store_load_error(store: dict[str, Any] | None) -> str:
    if not isinstance(store, dict):
        return ""
    return str(store.get("_load_error") or "").strip()


def save_scheme_store(path: str | Path, store: dict[str, Any]) -> None:
    error = scheme_store_load_error(store)
    if error:
        raise SchemeStoreUnreadable(error)
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    payload = parse_scheme_store(store)
    with file_path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)


def list_scheme_names(store: dict[str, Any]) -> list[str]:
    return [str(item.get("name") or "") for item in parse_scheme_store(store)["schemes"]]


def get_scheme(store: dict[str, Any], name: str) -> dict[str, Any] | None:
    wanted = normalize_scheme_name(name)
    if not wanted:
        return None
    for item in parse_scheme_store(store)["schemes"]:
        if item["name"] == wanted:
            return deepcopy(item)
    return None


def upsert_scheme(
    store: dict[str, Any],
    name: str,
    settings: dict[str, Any],
    *,
    saved_at: str | None = None,
) -> dict[str, Any]:
    parsed = parse_scheme_store(store)
    wanted = normalize_scheme_name(name)
    if not wanted:
        raise ValueError("方案名称不能为空。")
    stamp = saved_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = {
        "name": wanted,
        "saved_at": stamp,
        "settings": extract_scheme_settings(settings),
    }
    schemes = parsed["schemes"]
    for index, item in enumerate(schemes):
        if item["name"] == wanted:
            schemes[index] = entry
            break
    else:
        schemes.append(entry)
    parsed["current"] = wanted
    parsed["schemes"] = schemes
    return parsed


def delete_scheme(store: dict[str, Any], name: str) -> dict[str, Any]:
    parsed = parse_scheme_store(store)
    wanted = normalize_scheme_name(name)
    parsed["schemes"] = [item for item in parsed["schemes"] if item["name"] != wanted]
    names = {item["name"] for item in parsed["schemes"]}
    if parsed["current"] not in names:
        parsed["current"] = parsed["schemes"][0]["name"] if parsed["schemes"] else ""
    return parsed
