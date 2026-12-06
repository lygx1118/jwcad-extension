from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

JWW_TEXT_DEFS: list[dict[str, str]] = [
    {"id": "F1", "label": "F1"},
    {"id": "F2", "label": "F2"},
    {"id": "F3", "label": "F3"},
    {"id": "F4", "label": "F4"},
    {"id": "F5", "label": "F5"},
    {"id": "F6", "label": "F6"},
    {"id": "F7", "label": "F7"},
    {"id": "F8", "label": "F8"},
    {"id": "F9", "label": "F9"},
    {"id": "F10", "label": "F10"},
    {"id": "Free1", "label": "Free1"},
    {"id": "Free2", "label": "Free2"},
    {"id": "Free3", "label": "Free3"},
    {"id": "Free4", "label": "Free4"},
    {"id": "Free5", "label": "Free5"},
]

_FIXED_FONT_IDS = {f"F{index}" for index in range(1, 11)}
_FREE_FONT_IDS = {f"Free{index}" for index in range(1, 6)}
_HEIGHT_TOLERANCE = 0.05

DEFAULT_CAD_STYLE_NAME = "Standard"
DEFAULT_SHX_FONT = "romans.shx"
DEFAULT_BIG_FONT = "@~!hztxt.shx"


def _default_jww_height(font_id: str) -> str:
    fixed_heights = {
        "F1": "1.5",
        "F2": "2.0",
        "F3": "2.5",
        "F4": "3.0",
        "F5": "3.5",
        "F6": "4.0",
        "F7": "5.0",
        "F8": "6.0",
        "F9": "8.0",
        "F10": "10.0",
        "Free1": "2.5",
        "Free2": "3.0",
        "Free3": "3.5",
        "Free4": "4.0",
        "Free5": "5.0",
    }
    return fixed_heights.get(font_id, "3.0")


DEFAULT_TEXT_MAPPINGS: list[dict[str, str]] = [
    {
        "font_id": item["id"],
        "jww_height": _default_jww_height(item["id"]),
        "cad_color": "7",
        "cad_height": _default_jww_height(item["id"]),
        "width_ratio": "1",
    }
    for item in JWW_TEXT_DEFS
]


@dataclass
class TextMapping:
    font_id: str = ""
    jww_height: str = ""
    cad_color: str = ""
    cad_height: str = ""
    width_ratio: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "font_id": self.font_id,
            "jww_height": self.jww_height,
            "cad_color": self.cad_color,
            "cad_height": self.cad_height,
            "width_ratio": self.width_ratio,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "TextMapping":
        if not isinstance(data, dict):
            return cls()
        return cls(
            font_id=str(data.get("font_id", "") or ""),
            jww_height=str(data.get("jww_height", "") or ""),
            cad_color=str(data.get("cad_color", "") or ""),
            cad_height=str(data.get("cad_height", "") or ""),
            width_ratio=str(data.get("width_ratio", "") or ""),
        )


@dataclass
class TextReplacement:
    enabled: bool = True
    find: str = ""
    replace: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "find": self.find,
            "replace": self.replace,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "TextReplacement":
        if not isinstance(data, dict):
            return cls()
        find = data.get("find")
        replace = data.get("replace")
        if find is None and replace is None:
            parsed = parse_text_replacement_pattern(str(data.get("pattern", "") or ""))
            if parsed is not None:
                find, replace = parsed
            else:
                find = str(data.get("pattern", "") or "")
                replace = ""
        return cls(
            enabled=bool(data.get("enabled", True)),
            find=str(find or ""),
            replace=str(replace if replace is not None else ""),
        )


def parse_text_replacement_pattern(pattern: str) -> tuple[str, str] | None:
    text = str(pattern or "")
    if "=" not in text:
        return None
    left, right = text.split("=", 1)
    find = left.strip()
    if not find:
        return None
    return find, right


def enabled_text_replacement_pairs(replacements: list[TextReplacement]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for item in replacements:
        if not item.enabled:
            continue
        find = str(item.find or "").strip()
        if not find:
            continue
        pairs.append((find, str(item.replace or "")))
    return pairs


def apply_text_content_replacements(
    entities: list[dict[str, Any]],
    settings: TextSettings,
) -> int:
    """Apply enabled substring replacements to TEXT content.

    Dimension rebuild copies text into CAD dimension objects and drops the
    source TEXT, so this must run before that copy.
    """
    pairs = enabled_text_replacement_pairs(settings.text_replacements)
    if not pairs:
        return 0
    replaced = 0
    for entity in entities:
        if str(entity.get("type", "")).upper() != "TEXT":
            continue
        if _apply_content_replacements(entity, pairs):
            replaced += 1
    return replaced


def _apply_content_replacements(entity: dict[str, Any], pairs: list[tuple[str, str]]) -> bool:
    if not pairs:
        return False
    content = str(entity.get("content", ""))
    if not content:
        return False
    updated = content
    for find, replacement in pairs:
        if find in updated:
            updated = updated.replace(find, replacement)
    if updated == content:
        return False
    entity["content"] = updated
    return True


@dataclass
class TextSettings:
    text_mappings: list[TextMapping] = field(
        default_factory=lambda: [TextMapping.from_dict(item) for item in DEFAULT_TEXT_MAPPINGS]
    )
    style_name: str = DEFAULT_CAD_STYLE_NAME
    shx_font: str = DEFAULT_SHX_FONT
    use_big_font: bool = True
    big_font: str = DEFAULT_BIG_FONT
    skip_layers: str = ""
    skip_layers_enabled: bool = False
    text_replacements: list[TextReplacement] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "style_name": self.style_name,
            "shx_font": self.shx_font,
            "use_big_font": bool(self.use_big_font),
            "big_font": self.big_font,
            "skip_layers": self.skip_layers,
            "skip_layers_enabled": bool(self.skip_layers_enabled),
            "text_replacements": [item.to_dict() for item in self.text_replacements],
            "text_mappings": [item.to_dict() for item in self.text_mappings],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "TextSettings":
        if not isinstance(data, dict):
            return cls()
        mappings_raw = data.get("text_mappings")
        if isinstance(mappings_raw, list) and mappings_raw:
            mappings = normalize_text_mappings(
                [TextMapping.from_dict(item) for item in mappings_raw if isinstance(item, dict)]
            )
        else:
            mappings = normalize_text_mappings(
                [TextMapping.from_dict(item) for item in DEFAULT_TEXT_MAPPINGS]
            )
        style_name = str(data.get("style_name", "") or "").strip() or DEFAULT_CAD_STYLE_NAME
        shx_font = str(data.get("shx_font", "") or "").strip() or DEFAULT_SHX_FONT
        if "use_big_font" in data:
            use_big_font = bool(data.get("use_big_font"))
        else:
            use_big_font = True
        big_font = str(data.get("big_font", "") or "").strip()
        if "big_font" not in data:
            big_font = DEFAULT_BIG_FONT
        skip_layers = str(data.get("skip_layers", "") or "")
        if "skip_layers_enabled" in data:
            skip_layers_enabled = bool(data.get("skip_layers_enabled"))
        else:
            skip_layers_enabled = bool(skip_layers.strip())
        replacements_raw = data.get("text_replacements", [])
        replacements: list[TextReplacement] = []
        if isinstance(replacements_raw, list):
            for item in replacements_raw:
                if isinstance(item, dict):
                    replacements.append(TextReplacement.from_dict(item))
        return cls(
            text_mappings=mappings,
            style_name=style_name,
            shx_font=shx_font,
            use_big_font=use_big_font,
            big_font=big_font,
            skip_layers=skip_layers,
            skip_layers_enabled=skip_layers_enabled,
            text_replacements=replacements,
        )


def normalize_text_mappings(mappings: list[TextMapping] | None) -> list[TextMapping]:
    defaults = {item["font_id"]: TextMapping.from_dict(item) for item in DEFAULT_TEXT_MAPPINGS}
    saved = {
        item.font_id.strip(): item
        for item in (mappings or [])
        if item.font_id.strip()
    }
    normalized: list[TextMapping] = []
    for definition in JWW_TEXT_DEFS:
        font_id = definition["id"]
        default = defaults[font_id]
        if font_id in saved:
            item = saved[font_id]
            normalized.append(
                TextMapping(
                    font_id=font_id,
                    jww_height=item.jww_height if item.jww_height != "" else default.jww_height,
                    cad_color=item.cad_color or default.cad_color,
                    cad_height=item.cad_height if item.cad_height != "" else default.cad_height,
                    width_ratio=item.width_ratio if item.width_ratio != "" else default.width_ratio,
                )
            )
        else:
            normalized.append(default)
    return normalized


def _parse_color(value: str, *, label: str) -> int:
    text = value.strip()
    if not text:
        raise ValueError(f"{label}不能为空。")
    color = int(text)
    if color < 0 or color > 256:
        raise ValueError(f"{label}必须是 0 到 256 之间的整数。")
    return color


def _parse_non_negative(value: str, *, label: str) -> float:
    text = value.strip()
    if not text:
        raise ValueError(f"{label}不能为空。")
    number = float(text)
    if number < 0:
        raise ValueError(f"{label}不能为负数。")
    return number


def _parse_positive(value: str, *, label: str) -> float:
    number = _parse_non_negative(value, label=label)
    if number <= 0:
        raise ValueError(f"{label}必须大于 0。")
    return number


def _parse_cad_height(value: str, *, label: str) -> float:
    return _parse_non_negative(value, label=label)


def _font_id_from_text_type(text_type: Any) -> str | None:
    try:
        slot = int(text_type) % 10000
    except (TypeError, ValueError):
        return None
    if 1 <= slot <= 10:
        return f"F{slot}"
    if 11 <= slot <= 15:
        return f"Free{slot - 10}"
    return None


def _jww_height_of(entity: dict[str, Any]) -> float | None:
    for key in ("jww_height", "size_y", "height"):
        if key not in entity:
            continue
        try:
            return float(entity.get(key))
        except (TypeError, ValueError):
            continue
    return None


def _match_text_mapping(
    entity: dict[str, Any],
    by_font: dict[str, TextMapping],
    free_by_height: list[tuple[float, TextMapping]],
) -> TextMapping | None:
    font_id = _font_id_from_text_type(entity.get("text_type"))
    if font_id and font_id in by_font:
        return by_font[font_id]
    height = _jww_height_of(entity)
    if height is None:
        return None
    for mapped_height, mapping in free_by_height:
        if abs(mapped_height - height) <= _HEIGHT_TOLERANCE:
            return mapping
    if font_id is None:
        for mapping in by_font.values():
            if mapping.font_id not in _FIXED_FONT_IDS:
                continue
            try:
                mapped_height = float(mapping.jww_height)
            except (TypeError, ValueError):
                continue
            if abs(mapped_height - height) <= _HEIGHT_TOLERANCE:
                return mapping
    return None


_WILDCARD_TOKENS = {"?", "？", "*"}
_SKIP_LAYER_SPLIT = re.compile(r"[,，;；\s]+")


def parse_skip_layer_patterns(value: str) -> list[str]:
    text = str(value or "").strip()
    if not text:
        return []
    return [part.strip() for part in _SKIP_LAYER_SPLIT.split(text) if part.strip()]


def _is_wildcard(token: str) -> bool:
    return token.strip() in _WILDCARD_TOKENS


def _split_group_layer(name: str) -> tuple[str | None, str]:
    text = str(name or "").strip()
    if "-" in text:
        group, layer = text.split("-", 1)
        return group.strip(), layer.strip()
    return None, text


def layer_matches_skip_pattern(layer: str, pattern: str) -> bool:
    layer_name = str(layer or "").strip()
    spec = str(pattern or "").strip()
    if not spec:
        return False
    if layer_name.lower() == spec.lower():
        return True
    if "-" not in spec:
        return False
    p_group, p_layer = _split_group_layer(spec)
    l_group, l_layer = _split_group_layer(layer_name)
    if not p_layer:
        return False
    layer_ok = _is_wildcard(p_layer) or l_layer.lower() == p_layer.lower()
    if not layer_ok:
        return False
    if p_group is None or _is_wildcard(p_group):
        return True
    if l_group is None:
        return False
    return l_group.lower() == p_group.lower()


def text_layer_should_skip(layer: str, patterns: list[str]) -> bool:
    return any(layer_matches_skip_pattern(layer, pattern) for pattern in patterns)


def apply_text_settings(
    entities: list[dict[str, Any]],
    settings: TextSettings,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    stats = {
        "text_kept": 0,
        "text_removed": 0,
        "text_mapped": 0,
        "text_skipped_layer": 0,
        "text_replaced": 0,
    }
    skip_patterns = (
        parse_skip_layer_patterns(settings.skip_layers) if settings.skip_layers_enabled else []
    )
    replace_pairs = enabled_text_replacement_pairs(settings.text_replacements)
    by_font = {item.font_id: item for item in settings.text_mappings if item.font_id.strip()}
    free_by_height: list[tuple[float, TextMapping]] = []
    for item in settings.text_mappings:
        if item.font_id not in _FREE_FONT_IDS:
            continue
        try:
            height = float(item.jww_height)
        except (TypeError, ValueError):
            continue
        if height <= 0:
            continue
        free_by_height.append((height, item))

    output_entities: list[dict[str, Any]] = []
    for entity in entities:
        if str(entity.get("type", "")).upper() != "TEXT":
            output_entities.append(copy.deepcopy(entity))
            continue
        if text_layer_should_skip(str(entity.get("layer", "") or ""), skip_patterns):
            stats["text_removed"] += 1
            stats["text_skipped_layer"] += 1
            continue
        mapping = _match_text_mapping(entity, by_font, free_by_height)
        if mapping is None:
            kept = copy.deepcopy(entity)
            kept["style"] = settings.style_name or DEFAULT_CAD_STYLE_NAME
            if _apply_content_replacements(kept, replace_pairs):
                stats["text_replaced"] += 1
            output_entities.append(kept)
            stats["text_kept"] += 1
            continue
        cad_height = _parse_cad_height(mapping.cad_height, label=f"{mapping.font_id} 的 CAD 高度")
        if cad_height <= 0:
            stats["text_removed"] += 1
            continue
        new_entity = copy.deepcopy(entity)
        new_entity["height"] = cad_height
        new_entity["style"] = settings.style_name or DEFAULT_CAD_STYLE_NAME
        if mapping.cad_color.strip():
            new_entity["color"] = _parse_color(mapping.cad_color, label=f"{mapping.font_id} 的 CAD 颜色")
        new_entity["width_factor"] = _parse_positive(mapping.width_ratio, label=f"{mapping.font_id} 的宽高比")
        if _apply_content_replacements(new_entity, replace_pairs):
            stats["text_replaced"] += 1
        output_entities.append(new_entity)
        stats["text_kept"] += 1
        stats["text_mapped"] += 1
    return output_entities, stats


def cad_style_font_filename(path_or_name: str, *, default: str = "") -> str:
    """Return SHX filename for DXF TEXTSTYLE (CAD stores name, not full path)."""
    text = str(path_or_name or "").strip() or default
    if not text:
        return default
    name = Path(text).name
    if name.lower().endswith((".shx", ".shp")):
        return name
    if text.lower().endswith((".shx", ".shp")):
        return text
    return f"{text}.shx"


def _validate_shx_font_spec(spec: str, label: str) -> None:
    from jww_to_dwg.pdf_fonts import find_shx_font

    text = str(spec or "").strip()
    if not text:
        raise ValueError(f"{label}不能为空。")
    if find_shx_font(text) is None:
        raise ValueError(f"{label}文件不存在或无法解析：{text}")


def validate_text_settings(settings: TextSettings) -> None:
    _validate_shx_font_spec(settings.shx_font, "SHX 字体")
    if settings.use_big_font:
        _validate_shx_font_spec(settings.big_font, "大字体")
    for mapping in settings.text_mappings:
        label = mapping.font_id or "文字"
        _parse_non_negative(mapping.jww_height, label=f"{label} 的 JWW 高度")
        if mapping.cad_color.strip():
            _parse_color(mapping.cad_color, label=f"{label} 的 CAD 颜色")
        cad_height = _parse_cad_height(mapping.cad_height, label=f"{label} 的 CAD 高度")
        if cad_height <= 0:
            continue
        _parse_positive(mapping.width_ratio, label=f"{label} 的宽高比")
