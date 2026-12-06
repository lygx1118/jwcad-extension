from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any

from ezdxf.colors import aci2rgb

from jww_to_dwg.jww_reader import arc_dxf_ccw_sweep_radians, jww_raw_arc_to_dxf_span_degrees

AUXILIARY_LINE_TYPES = {
    "DOT2",
    "DOT",
    "DOTX2",
}

# JWW pen_style 9 is the auxiliary linetype in 00.jww (ezjww maps it to DOT2).
JWW_AUX_PEN_STYLE = 9
SKIP_WIDTH = -1.0

# JWW 固有线色（色 No.1–9），与 JWW 文件 base.pen_color 一致。
JWW_LINE_COLOR_DEFS: list[dict[str, str]] = [
    {"id": "1", "label": "线色 1", "swatch": "#00FFFF"},
    {"id": "2", "label": "线色 2", "swatch": "#FFFFFF"},
    {"id": "3", "label": "线色 3", "swatch": "#00FF00"},
    {"id": "4", "label": "线色 4", "swatch": "#FFFF00"},
    {"id": "5", "label": "线色 5", "swatch": "#FF00FF"},
    {"id": "6", "label": "线色 6", "swatch": "#B4B4FF"},
    {"id": "7", "label": "线色 7", "swatch": "#008080"},
    {"id": "8", "label": "线色 8", "swatch": "#A00000"},
    {"id": "9", "label": "辅助线色", "swatch": "#C0C0C0"},
]

CAD_COLOR_OPTIONS: list[tuple[str, str]] = [
    ("1", "1 红"),
    ("2", "2 黄"),
    ("3", "3 绿"),
    ("4", "4 青"),
    ("5", "5 蓝"),
    ("6", "6 洋红"),
    ("7", "7 白/黑"),
    ("8", "8 深灰"),
    ("9", "9 浅灰"),
    ("30", "30 橙"),
    ("40", "40 浅绿"),
    ("50", "50 浅青"),
    ("90", "90 浅黄"),
    ("130", "130 浅蓝"),
    ("140", "140 浅紫"),
    ("150", "150 蓝灰"),
    ("200", "200 浅红"),
    ("250", "250 浅灰"),
    ("256", "256 随层"),
]


def cad_color_hex(code: str) -> str:
    text = str(code or "").strip()
    if not text or text == "256":
        return "#A8A8A8"
    try:
        rgb = aci2rgb(int(text))
    except (TypeError, ValueError, IndexError, KeyError):
        return "#808080"
    return f"#{int(rgb[0]):02X}{int(rgb[1]):02X}{int(rgb[2]):02X}"


DEFAULT_POINT_DIAMETER_MAPPINGS: list[dict[str, Any]] = [
    {"jww_color": "1", "diameter": "1"},
    {"jww_color": "2", "diameter": "1"},
    {"jww_color": "3", "diameter": "1"},
    {"jww_color": "4", "diameter": "1"},
    {"jww_color": "5", "diameter": "1"},
    {"jww_color": "6", "diameter": "1"},
    {"jww_color": "7", "diameter": "1"},
    {"jww_color": "8", "diameter": "1"},
    {"jww_color": "9", "diameter": "1"},
]


DEFAULT_LINE_COLOR_MAPPINGS: list[dict[str, Any]] = [
    {"jww_color": "1", "cad_color": "4", "line_width": "0.35", "aux_line_width": "0.18"},
    {"jww_color": "2", "cad_color": "7", "line_width": "0.35", "aux_line_width": "0.18"},
    {"jww_color": "3", "cad_color": "3", "line_width": "0.35", "aux_line_width": "0.18"},
    {"jww_color": "4", "cad_color": "2", "line_width": "0.25", "aux_line_width": "0.13"},
    {"jww_color": "5", "cad_color": "6", "line_width": "0.35", "aux_line_width": "0.18"},
    {"jww_color": "6", "cad_color": "5", "line_width": "0.25", "aux_line_width": "0.13"},
    {"jww_color": "7", "cad_color": "4", "line_width": "0.25", "aux_line_width": "0.13"},
    {"jww_color": "8", "cad_color": "1", "line_width": "0.25", "aux_line_width": "0.13"},
    {"jww_color": "9", "cad_color": "9", "line_width": "0.18", "aux_line_width": "0.13"},
]


@dataclass
class LineColorMapping:
    jww_color: str = ""
    cad_color: str = ""
    line_width: str = ""
    aux_line_width: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "jww_color": self.jww_color,
            "cad_color": self.cad_color,
            "line_width": self.line_width,
            "aux_line_width": self.aux_line_width,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "LineColorMapping":
        if not isinstance(data, dict):
            return cls()
        return cls(
            jww_color=str(data.get("jww_color", "") or ""),
            cad_color=str(data.get("cad_color", "") or ""),
            line_width=str(data.get("line_width", "") or ""),
            aux_line_width=str(data.get("aux_line_width", "") or ""),
        )


@dataclass
class PointDiameterMapping:
    jww_color: str = ""
    diameter: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "jww_color": self.jww_color,
            "diameter": self.diameter,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "PointDiameterMapping":
        if not isinstance(data, dict):
            return cls()
        return cls(
            jww_color=str(data.get("jww_color", "") or ""),
            diameter=str(data.get("diameter", "") or ""),
        )


@dataclass
class LineCircleArcSettings:
    line_color_mappings: list[LineColorMapping] = field(
        default_factory=lambda: [LineColorMapping.from_dict(item) for item in DEFAULT_LINE_COLOR_MAPPINGS]
    )
    point_diameter_mappings: list[PointDiameterMapping] = field(
        default_factory=lambda: [PointDiameterMapping.from_dict(item) for item in DEFAULT_POINT_DIAMETER_MAPPINGS]
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "line_color_mappings": [item.to_dict() for item in self.line_color_mappings],
            "point_diameter_mappings": [item.to_dict() for item in self.point_diameter_mappings],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "LineCircleArcSettings":
        if not isinstance(data, dict):
            return cls()

        mappings_raw = data.get("line_color_mappings")
        if isinstance(mappings_raw, list) and mappings_raw:
            mappings = normalize_line_color_mappings(
                [LineColorMapping.from_dict(item) for item in mappings_raw if isinstance(item, dict)]
            )
        else:
            mappings = normalize_line_color_mappings(
                [LineColorMapping.from_dict(item) for item in DEFAULT_LINE_COLOR_MAPPINGS]
            )

        points_raw = data.get("point_diameter_mappings")
        if isinstance(points_raw, list) and points_raw:
            point_mappings = normalize_point_diameter_mappings(
                [PointDiameterMapping.from_dict(item) for item in points_raw if isinstance(item, dict)]
            )
        else:
            point_mappings = normalize_point_diameter_mappings(
                [PointDiameterMapping.from_dict(item) for item in DEFAULT_POINT_DIAMETER_MAPPINGS]
            )
        return cls(line_color_mappings=mappings, point_diameter_mappings=point_mappings)


def default_line_circle_arc_settings() -> LineCircleArcSettings:
    return LineCircleArcSettings()


def cad_color_label(value: str) -> str:
    text = str(value or "").strip()
    for code, label in CAD_COLOR_OPTIONS:
        if code == text:
            return label
    return text


def cad_color_from_label(label: str) -> str:
    text = str(label or "").strip()
    for code, option_label in CAD_COLOR_OPTIONS:
        if option_label == text:
            return code
    if text.isdigit():
        return text
    leading = text.split(None, 1)[0] if text else ""
    return leading if leading.isdigit() else ""


def normalize_line_color_mappings(
    mappings: list[LineColorMapping] | None,
) -> list[LineColorMapping]:
    defaults = {item["jww_color"]: LineColorMapping.from_dict(item) for item in DEFAULT_LINE_COLOR_MAPPINGS}
    saved = {
        item.jww_color.strip(): item
        for item in (mappings or [])
        if item.jww_color.strip()
    }
    normalized: list[LineColorMapping] = []
    for definition in JWW_LINE_COLOR_DEFS:
        jww_color = definition["id"]
        if jww_color in saved:
            item = saved[jww_color]
            normalized.append(
                LineColorMapping(
                    jww_color=jww_color,
                    cad_color=item.cad_color or defaults[jww_color].cad_color,
                    line_width=item.line_width if item.line_width != "" else defaults[jww_color].line_width,
                    aux_line_width=item.aux_line_width if item.aux_line_width != "" else defaults[jww_color].aux_line_width,
                )
            )
        else:
            normalized.append(defaults[jww_color])
    return normalized


def normalize_point_diameter_mappings(
    mappings: list[PointDiameterMapping] | None,
) -> list[PointDiameterMapping]:
    defaults = {item["jww_color"]: PointDiameterMapping.from_dict(item) for item in DEFAULT_POINT_DIAMETER_MAPPINGS}
    saved = {
        item.jww_color.strip(): item
        for item in (mappings or [])
        if item.jww_color.strip()
    }
    normalized: list[PointDiameterMapping] = []
    for definition in JWW_LINE_COLOR_DEFS:
        jww_color = definition["id"]
        if jww_color in saved:
            item = saved[jww_color]
            normalized.append(
                PointDiameterMapping(
                    jww_color=jww_color,
                    diameter=item.diameter if item.diameter != "" else defaults[jww_color].diameter,
                )
            )
        else:
            normalized.append(defaults[jww_color])
    return normalized


def _parse_color(value: str, *, label: str) -> int:
    text = value.strip()
    if not text:
        raise ValueError(f"{label}不能为空。")
    color = int(text)
    if color < 0 or color > 256:
        raise ValueError(f"{label}必须是 0 到 256 之间的整数。")
    return color


def _parse_width(value: str) -> float | None:
    text = value.strip()
    if not text:
        return None
    width = float(text)
    if width < 0 and abs(width - SKIP_WIDTH) > 1e-9:
        raise ValueError("线宽只能是 -1（不转换）或大于等于 0 的数。")
    return width


def _is_auxiliary_line(entity: dict[str, Any]) -> bool:
    pen_style = entity.get("pen_style")
    if pen_style is not None:
        try:
            return int(pen_style) == JWW_AUX_PEN_STYLE
        except (TypeError, ValueError):
            pass
    line_type = str(entity.get("line_type", "") or "").upper()
    return line_type in AUXILIARY_LINE_TYPES


def _mapping_lookup(
    mappings: list[LineColorMapping],
) -> dict[int, LineColorMapping]:
    lookup: dict[int, LineColorMapping] = {}
    for item in mappings:
        jww_text = item.jww_color.strip()
        if not jww_text:
            continue
        lookup[_parse_color(jww_text, label="JWW 线色")] = item
    return lookup


def _source_pen_color(entity: dict[str, Any]) -> int | None:
    pen_color = entity.get("pen_color")
    if pen_color is not None:
        try:
            value = int(pen_color)
        except (TypeError, ValueError):
            return None
        if 1 <= value <= 9:
            return value
    return None


def _mapped_width(entity: dict[str, Any], mapping: LineColorMapping) -> float | None:
    auxiliary = _is_auxiliary_line(entity)
    width_text = mapping.aux_line_width if auxiliary else mapping.line_width
    return _parse_width(width_text)


def _apply_mapped_color(
    entity: dict[str, Any],
    mapping: LineColorMapping,
    *,
    label: str,
) -> None:
    cad_color_text = mapping.cad_color.strip()
    if cad_color_text:
        entity["color"] = _parse_color(cad_color_text, label=label)


def _should_skip_entity(entity: dict[str, Any], mapping: LineColorMapping) -> bool:
    width = _mapped_width(entity, mapping)
    return width is not None and abs(width - SKIP_WIDTH) <= 1e-9


def _all_aux_line_widths_skip(settings: LineCircleArcSettings) -> bool:
    widths: list[float] = []
    for mapping in settings.line_color_mappings:
        width = _parse_width(mapping.aux_line_width)
        if width is None:
            return False
        widths.append(width)
    return bool(widths) and all(abs(item - SKIP_WIDTH) <= 1e-9 for item in widths)


def _should_skip_unmapped_entity(entity: dict[str, Any], settings: LineCircleArcSettings) -> bool:
    """Arcs/blocks exploded to lines often lose pen_color; still honor all-skip aux."""
    return _is_auxiliary_line(entity) and _all_aux_line_widths_skip(settings)


def _effective_width(entity: dict[str, Any], mapping: LineColorMapping) -> float:
    width = _mapped_width(entity, mapping)
    if width is None or width < 0:
        return 0.0
    return float(width)


def _arc_ccw_sweep_degrees(start_deg: float, end_deg: float) -> float:
    return math.degrees(arc_dxf_ccw_sweep_radians(start_deg, end_deg))


def _faithful_jww_arc_span_degrees(
    start_rad: float,
    arc_rad: float,
    *,
    tilt_rad: float = 0.0,
    center_x: float = 0.0,
    center_y: float = 0.0,
) -> tuple[float, float]:
    """Interpret JWW start_angle + arc_angle as a DXF CCW span in degrees."""
    return jww_raw_arc_to_dxf_span_degrees(
        start_rad,
        arc_rad,
        tilt_rad=tilt_rad,
        center_x=center_x,
        center_y=center_y,
    )


def _arc_endpoint_dedup_key(
    cx: float,
    cy: float,
    radius: float,
    start_deg: float,
    end_deg: float,
) -> tuple[float, float, float, float, float]:
    return (
        round(cx, 4),
        round(cy, 4),
        round(abs(radius), 4),
        round(float(start_deg) % 360.0, 3),
        round(float(end_deg) % 360.0, 3),
    )


def _initial_arc_ccw_span(entity: dict[str, Any]) -> tuple[float, float]:
    jww_start = entity.get("jww_start_angle")
    jww_arc = entity.get("jww_arc_angle")
    if jww_start is not None and jww_arc is not None:
        try:
            return _faithful_jww_arc_span_degrees(
                float(jww_start),
                float(jww_arc),
                tilt_rad=float(entity.get("jww_tilt_angle", 0.0) or 0.0),
                center_x=float(entity.get("center_x", 0.0) or 0.0),
                center_y=float(entity.get("center_y", 0.0) or 0.0),
            )
        except (TypeError, ValueError):
            pass
    return float(entity["start_angle"]), float(entity["end_angle"])


def _resolve_arc_ccw_span(
    entity: dict[str, Any],
    line_anchors: list[tuple[float, float]] | None = None,
) -> tuple[float, float]:
    """Return the DXF CCW span for a JWW arc."""
    return _initial_arc_ccw_span(entity)


def _should_keep_resolved_arc(
    entity: dict[str, Any],
    start_deg: float,
    end_deg: float,
    arc_dedup_best: dict[tuple[float, float, float, float, float], float],
) -> bool:
    key = _arc_endpoint_dedup_key(
        float(entity["center_x"]),
        float(entity["center_y"]),
        float(entity["radius"]),
        start_deg,
        end_deg,
    )
    sweep_deg = _arc_ccw_sweep_degrees(start_deg, end_deg)
    best = arc_dedup_best.get(key)
    if best is None or sweep_deg + 1e-6 < best:
        arc_dedup_best[key] = sweep_deg
        return True
    return False



def _convert_line_entity(
    entity: dict[str, Any],
    mapping: LineColorMapping,
) -> dict[str, Any]:
    width = _effective_width(entity, mapping)
    new_entity = copy.deepcopy(entity)
    new_entity["line_width_mm"] = width
    _apply_mapped_color(new_entity, mapping, label="CAD 颜色")
    if width <= 0:
        new_entity["type"] = "LINE"
        new_entity.pop("constant_width", None)
        new_entity.pop("points", None)
        new_entity.pop("closed", None)
        return new_entity

    new_entity["type"] = "LWPOLYLINE"
    new_entity["points"] = [
        {"x": float(entity["x1"]), "y": float(entity["y1"])},
        {"x": float(entity["x2"]), "y": float(entity["y2"])},
    ]
    new_entity["constant_width"] = width
    return new_entity


def _convert_circle_entity(
    entity: dict[str, Any],
    mapping: LineColorMapping,
) -> dict[str, Any]:
    width = _effective_width(entity, mapping)
    new_entity = copy.deepcopy(entity)
    new_entity["line_width_mm"] = width
    _apply_mapped_color(new_entity, mapping, label="CAD 颜色")
    if width <= 0:
        new_entity["type"] = "CIRCLE"
        new_entity.pop("constant_width", None)
        new_entity.pop("points", None)
        new_entity.pop("closed", None)
        return new_entity

    cx = float(entity["center_x"])
    cy = float(entity["center_y"])
    radius = abs(float(entity["radius"]))
    bulge = math.tan(math.pi / 8.0)
    new_entity["type"] = "LWPOLYLINE"
    new_entity["closed"] = True
    new_entity["points"] = [
        {"x": cx + radius, "y": cy, "bulge": bulge},
        {"x": cx, "y": cy + radius, "bulge": bulge},
        {"x": cx - radius, "y": cy, "bulge": bulge},
        {"x": cx, "y": cy - radius, "bulge": bulge},
    ]
    new_entity["constant_width"] = width
    return new_entity


def _arc_to_thick_polyline_points(
    cx: float,
    cy: float,
    radius: float,
    start_deg: float,
    end_deg: float,
) -> list[dict[str, float]]:
    sweep = arc_dxf_ccw_sweep_radians(start_deg, end_deg)
    if sweep <= 1e-12:
        return []
    walk_deg = float(start_deg) % 360.0
    end_walk_deg = walk_deg + math.degrees(sweep)
    points: list[dict[str, float]] = []
    remaining = sweep
    while remaining > 1e-9:
        step = min(remaining, math.pi / 2.0)
        points.append(
            {
                "x": cx + radius * math.cos(math.radians(walk_deg)),
                "y": cy + radius * math.sin(math.radians(walk_deg)),
                "bulge": math.tan(step / 4.0),
            }
        )
        walk_deg += math.degrees(step)
        remaining -= step
    points.append(
        {
            "x": cx + radius * math.cos(math.radians(end_walk_deg)),
            "y": cy + radius * math.sin(math.radians(end_walk_deg)),
            "bulge": 0.0,
        }
    )
    return points


def _convert_arc_entity(
    entity: dict[str, Any],
    mapping: LineColorMapping,
) -> dict[str, Any]:
    width = _effective_width(entity, mapping)
    new_entity = copy.deepcopy(entity)
    new_entity["line_width_mm"] = width
    _apply_mapped_color(new_entity, mapping, label="CAD 颜色")
    start_deg = float(entity["start_angle"])
    end_deg = float(entity["end_angle"])
    new_entity["start_angle"] = start_deg
    new_entity["end_angle"] = end_deg
    if width <= 0:
        new_entity["type"] = "ARC"
        new_entity.pop("constant_width", None)
        new_entity.pop("points", None)
        new_entity.pop("closed", None)
        return new_entity

    cx = float(entity["center_x"])
    cy = float(entity["center_y"])
    radius = abs(float(entity["radius"]))
    points = _arc_to_thick_polyline_points(cx, cy, radius, start_deg, end_deg)
    if not points:
        new_entity["type"] = "ARC"
        new_entity.pop("constant_width", None)
        new_entity.pop("points", None)
        new_entity.pop("closed", None)
        return new_entity

    new_entity["type"] = "LWPOLYLINE"
    new_entity["closed"] = False
    new_entity["points"] = points
    new_entity["constant_width"] = width
    return new_entity


def apply_line_circle_arc_settings(
    entities: list[dict[str, Any]],
    settings: LineCircleArcSettings,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    stats = {
        "line_kept": 0,
        "line_removed": 0,
        "line_mapped": 0,
        "line_to_polyline": 0,
        "circle_kept": 0,
        "circle_removed": 0,
        "circle_mapped": 0,
        "circle_to_polyline": 0,
        "arc_kept": 0,
        "arc_removed": 0,
        "arc_deduped": 0,
        "arc_mapped": 0,
        "arc_to_polyline": 0,
    }
    line_lookup = _mapping_lookup(settings.line_color_mappings)
    output_entities: list[dict[str, Any]] = []
    arc_dedup_best: dict[tuple[float, float, float, float, float], float] = {}

    for entity in entities:
        entity_type = str(entity.get("type", "")).upper()
        source_pen_color = _source_pen_color(entity)
        mapping = line_lookup.get(source_pen_color) if source_pen_color is not None else None

        if entity_type == "LINE":
            if mapping is None:
                if _should_skip_unmapped_entity(entity, settings):
                    stats["line_removed"] += 1
                    continue
                output_entities.append(copy.deepcopy(entity))
                stats["line_kept"] += 1
                continue
            if _should_skip_entity(entity, mapping):
                stats["line_removed"] += 1
                continue
            converted = _convert_line_entity(entity, mapping)
            output_entities.append(converted)
            stats["line_kept"] += 1
            stats["line_mapped"] += 1
            if str(converted.get("type", "")).upper() == "LWPOLYLINE":
                stats["line_to_polyline"] += 1
            continue

        if entity_type == "CIRCLE":
            if mapping is None:
                if _should_skip_unmapped_entity(entity, settings):
                    stats["circle_removed"] += 1
                    continue
                output_entities.append(copy.deepcopy(entity))
                stats["circle_kept"] += 1
                continue
            if _should_skip_entity(entity, mapping):
                stats["circle_removed"] += 1
                continue
            converted = _convert_circle_entity(entity, mapping)
            output_entities.append(converted)
            stats["circle_kept"] += 1
            stats["circle_mapped"] += 1
            if str(converted.get("type", "")).upper() == "LWPOLYLINE":
                stats["circle_to_polyline"] += 1
            continue

        if entity_type == "ARC":
            start_deg, end_deg = _resolve_arc_ccw_span(entity)
            if not _should_keep_resolved_arc(entity, start_deg, end_deg, arc_dedup_best):
                stats["arc_deduped"] += 1
                continue
            if mapping is None:
                if _should_skip_unmapped_entity(entity, settings):
                    stats["arc_removed"] += 1
                    continue
                resolved = copy.deepcopy(entity)
                resolved["start_angle"] = start_deg
                resolved["end_angle"] = end_deg
                output_entities.append(resolved)
                stats["arc_kept"] += 1
                continue
            if _should_skip_entity(entity, mapping):
                stats["arc_removed"] += 1
                continue
            entity_for_convert = copy.deepcopy(entity)
            entity_for_convert["start_angle"] = start_deg
            entity_for_convert["end_angle"] = end_deg
            converted = _convert_arc_entity(entity_for_convert, mapping)
            output_entities.append(converted)
            stats["arc_kept"] += 1
            stats["arc_mapped"] += 1
            if str(converted.get("type", "")).upper() == "LWPOLYLINE":
                stats["arc_to_polyline"] += 1
            continue

        output_entities.append(copy.deepcopy(entity))

    return output_entities, stats


def _parse_diameter(value: str) -> float:
    text = value.strip()
    if not text:
        return 0.0
    diameter = float(text)
    if diameter < 0:
        raise ValueError("点直径不能为负数。")
    return diameter


def _convert_point_entity(
    entity: dict[str, Any],
    *,
    diameter: float,
    cad_color: str,
) -> dict[str, Any]:
    new_entity = copy.deepcopy(entity)
    new_entity["type"] = "SOLID_DISK"
    new_entity["diameter"] = diameter
    if cad_color.strip():
        new_entity["color"] = _parse_color(cad_color, label="点颜色")
    return new_entity


def apply_point_diameter_settings(
    entities: list[dict[str, Any]],
    settings: LineCircleArcSettings,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    stats = {
        "point_kept": 0,
        "point_removed": 0,
        "point_mapped": 0,
    }
    diameter_lookup = {
        _parse_color(item.jww_color, label="JWW 点颜色"): _parse_diameter(item.diameter)
        for item in settings.point_diameter_mappings
        if item.jww_color.strip()
    }
    color_lookup = {
        _parse_color(item.jww_color, label="JWW 线色"): item.cad_color.strip()
        for item in settings.line_color_mappings
        if item.jww_color.strip()
    }
    output_entities: list[dict[str, Any]] = []
    for entity in entities:
        if str(entity.get("type", "")).upper() != "POINT":
            output_entities.append(copy.deepcopy(entity))
            continue
        source_pen_color = _source_pen_color(entity)
        if source_pen_color is None or source_pen_color not in diameter_lookup:
            output_entities.append(copy.deepcopy(entity))
            stats["point_kept"] += 1
            continue
        diameter = diameter_lookup[source_pen_color]
        if diameter <= 0:
            stats["point_removed"] += 1
            continue
        cad_color = color_lookup.get(source_pen_color, "")
        output_entities.append(
            _convert_point_entity(entity, diameter=diameter, cad_color=cad_color)
        )
        stats["point_kept"] += 1
        stats["point_mapped"] += 1
    return output_entities, stats


def validate_line_circle_arc_settings(settings: LineCircleArcSettings) -> None:
    for index, mapping in enumerate(settings.line_color_mappings, start=1):
        label = JWW_LINE_COLOR_DEFS[index - 1]["label"] if index <= len(JWW_LINE_COLOR_DEFS) else f"第 {index} 行"
        if mapping.cad_color.strip():
            _parse_color(mapping.cad_color, label=f"{label} 的 CAD 颜色")
        _parse_width(mapping.line_width)
        _parse_width(mapping.aux_line_width)

    for index, mapping in enumerate(settings.point_diameter_mappings, start=1):
        label = JWW_LINE_COLOR_DEFS[index - 1]["label"] if index <= len(JWW_LINE_COLOR_DEFS) else f"第 {index} 行"
        _parse_diameter(mapping.diameter)
