"""Restore DXF \\U+XXXX tag keys in app_config.json to normal Chinese."""

from __future__ import annotations

import json
import re
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / "app_config.json"
_ESCAPE_RE = re.compile(r"\\U\+([0-9A-Fa-f]{4})")


def decode_tag(text: str) -> str:
    if r"\U+" not in text:
        return text
    return _ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), text)


def fix_mapping(data: dict[str, object]) -> dict[str, object]:
    return {decode_tag(str(key)): value for key, value in data.items()}


def fix_list(items: list[object]) -> list[object]:
    return [decode_tag(str(item)) for item in items]


def main() -> None:
    payload = json.loads(CONFIG.read_text(encoding="utf-8"))
    titleblock = payload.get("titleblock_settings")
    if not isinstance(titleblock, dict):
        raise ValueError("app_config.json 缺少 titleblock_settings 节点。")

    if isinstance(titleblock.get("all_attrib_tags"), list):
        titleblock["all_attrib_tags"] = fix_list(titleblock["all_attrib_tags"])
    if isinstance(titleblock.get("selected_attrib_tags"), list):
        titleblock["selected_attrib_tags"] = fix_list(titleblock["selected_attrib_tags"])
    if isinstance(titleblock.get("attrib_tag_styles"), dict):
        titleblock["attrib_tag_styles"] = fix_mapping(titleblock["attrib_tag_styles"])

    CONFIG.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"已修复 {CONFIG}")


if __name__ == "__main__":
    main()
