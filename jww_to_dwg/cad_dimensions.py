from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
import time
from typing import Any, Callable

from jww_to_dwg.dimension_arrows import (
    ENDPOINT_TOLERANCE_MM,
    PARALLEL_DOT_THRESHOLD,
    _arc_length_and_tangents,
    _distance,
    _entity_pen_color,
    _index_endpoint_points,
    _is_cyan_dimension_arc,
    _is_cyan_dimension_segment,
    _is_dimension_arc,
    _is_dimension_line,
    _line_endpoints,
    _point_segment_distance,
    _unit_vector,
    _position_key,
)
from jww_to_dwg.dimension_settings import (
    MODE_ARROW,
    MODE_DOT,
    MODE_TICK45,
    DimensionSettings,
    parse_arrow_angle,
    parse_arrow_color,
    parse_arrow_length,
    parse_dot_color,
    parse_dot_diameter,
    parse_optional_jww_text_cn,
    parse_tick_color,
    parse_tick_length,
    parse_tick_width,
)
from jww_to_dwg.lineweight_utils import mm_width_to_dxf_lineweight
from jww_to_dwg.text_settings import TextSettings, _font_id_from_text_type

CAD_DIMENSION_TYPE = "CAD_DIMENSION"
CAD_DIMSTYLE_TICK = "JWW_TICK"
CAD_DIMSTYLE_ARROW = "JWW_ARROW"
CAD_DIMSTYLE_DOT = "JWW_DOT"
CAD_TICK45_ARROW = "ARCHTICK"
CAD_TICK45_BLOCK = "_ARCHTICK"
CAD_ARROW_ARROW = "JWW_ARROWHEAD"
CAD_ARROW_BLOCK = "JWW_ARROWHEAD"
CAD_DOT_ARROW = "JWW_DOTHEAD"
CAD_DOT_BLOCK = "JWW_DOTHEAD"
DEFAULT_TICK_COLOR_ACI = 4
DEFAULT_ARROW_COLOR_ACI = 4
DEFAULT_ARROW_ANGLE_DEG = 5.0
DEFAULT_DOT_COLOR_ACI = 4
DEFAULT_DOT_DIAMETER = 1.0
DimProgressCallback = Callable[[int, int, str], None]
MEET_TOLERANCE_MM = 0.25
VALUE_ABS_TOLERANCE = 0.51
VALUE_REL_TOLERANCE = 0.02
ANGLE_ABS_TOLERANCE_DEG = 0.6
EXTENSION_BEYOND_MM = 2.5
EXTENSION_BEYOND_TOLERANCE_MM = 0.6
DEFAULT_DIM_TEXT_WIDTH = 0.7
DIM_DECIMAL_SEPARATOR = ord(".")

_PLAIN_NUMBER_RE = re.compile(r"^\s*([-+]?\d+(?:\.\d+)?)\s*(?:mm|MM)?\s*$")
_RADIUS_RE = re.compile(r"^\s*[RrＲｒ]\s*=?\s*([-+]?\d+(?:\.\d+)?)\s*$")
_DIAMETER_RE = re.compile(
    r"^\s*(?:[φΦ∅⌀￠]|%%[cC]|[DdＤ]\s*=)\s*([-+]?\d+(?:\.\d+)?)\s*$"
)
_DIAMETER_PLAIN_RE = re.compile(r"^\s*[DdＤ]\s*([-+]?\d+(?:\.\d+)?)\s*$")
_ANGLE_RE = re.compile(r"^\s*([-+]?\d+(?:\.\d+)?)\s*[°º度]?\s*$")


def _safe_line_endpoints(
    entity: dict[str, Any],
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    entity_type = str(entity.get("type", "")).upper()
    if entity_type == "LWPOLYLINE":
        try:
            return _line_endpoints(entity)
        except (KeyError, TypeError, ValueError):
            return None
    if entity_type != "LINE":
        return None
    try:
        x1 = entity.get("x1", entity.get("start_x"))
        y1 = entity.get("y1", entity.get("start_y"))
        x2 = entity.get("x2", entity.get("end_x"))
        y2 = entity.get("y2", entity.get("end_y"))
        if x1 is None or y1 is None or x2 is None or y2 is None:
            return None
        return (float(x1), float(y1)), (float(x2), float(y2))
    except (TypeError, ValueError):
        return None


def _safe_line_unit(entity: dict[str, Any]) -> tuple[float, float] | None:
    ends = _safe_line_endpoints(entity)
    if ends is None:
        return None
    start, end = ends
    return _unit_vector((end[0] - start[0], end[1] - start[1]))


def _readable_dim_angle_deg(dx: float, dy: float) -> float:
    """Keep dimension text readable: left-to-right, or bottom-to-top if vertical.

    Horizontal and lower-left to upper-right stay left-to-right.
    Upper-left to lower-right stays on that diagonal.
    Vertical is always written bottom-to-top.
    """
    angle = math.degrees(math.atan2(dy, dx))
    while angle <= -180.0:
        angle += 360.0
    while angle > 180.0:
        angle -= 360.0
    if angle > 90.0:
        angle -= 180.0
    elif angle <= -90.0:
        angle += 180.0
    return angle


def _text_rotation_deg(entity: dict[str, Any]) -> float:
    try:
        return float(entity.get("rotation") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _estimated_text_width(entity: dict[str, Any]) -> float:
    height = _text_height(entity)
    try:
        width_factor = float(entity.get("width") or entity.get("width_factor") or DEFAULT_DIM_TEXT_WIDTH)
    except (TypeError, ValueError):
        width_factor = DEFAULT_DIM_TEXT_WIDTH
    if width_factor <= 0:
        width_factor = DEFAULT_DIM_TEXT_WIDTH
    content = str(entity.get("content", "") or "").strip()
    count = max(len(content), 1)
    return count * height * width_factor


def _text_visual_center(entity: dict[str, Any]) -> tuple[float, float]:
    """Approximate glyph center: JWW insertion is the baseline start/mid.

    Horizontal text sits above the baseline; 90-degree text sits to the left
    of a bottom-to-top baseline. Using the baseline itself can flip vertical
    dimensions to the wrong side when the insertion is on or across the dim line.
    """
    height = _text_height(entity)
    rad = math.radians(_text_rotation_deg(entity))
    along_x, along_y = math.cos(rad), math.sin(rad)
    up_x, up_y = -math.sin(rad), math.cos(rad)
    x = float(entity.get("x", 0.0) or 0.0)
    y = float(entity.get("y", 0.0) or 0.0)
    end_x = entity.get("end_x")
    end_y = entity.get("end_y")
    try:
        if end_x is not None and end_y is not None:
            cx = (x + float(end_x)) * 0.5
            cy = (y + float(end_y)) * 0.5
            return (cx + up_x * height * 0.5, cy + up_y * height * 0.5)
    except (TypeError, ValueError):
        pass
    width = _estimated_text_width(entity)
    cx = x + along_x * width * 0.5
    cy = y + along_y * width * 0.5
    return (cx + up_x * height * 0.5, cy + up_y * height * 0.5)


def _text_tad_for_angle(
    text_entity: dict[str, Any],
    origin: tuple[float, float],
    angle_deg: float,
) -> int:
    anchor = _text_visual_center(text_entity)
    rad = math.radians(angle_deg)
    ux, uy = math.cos(rad), math.sin(rad)
    cross = ux * (anchor[1] - origin[1]) - uy * (anchor[0] - origin[0])
    return 1 if cross >= 0 else 4


@dataclass
class _ParsedText:
    kind: str
    value: float | None
    raw: str
    decimals: int
    dimpost: str


@dataclass
class _ExtensionHit:
    index: int
    origin: tuple[float, float]
    dimexe: float


@dataclass
class _RebuildPlan:
    payload: dict[str, Any]
    exclusive: set[int] = field(default_factory=set)
    shared: set[int] = field(default_factory=set)


class _ThrottledProgress:
    def __init__(self, callback: DimProgressCallback | None, interval: float = 0.05) -> None:
        self._callback = callback
        self._interval = interval
        self._last = 0.0

    def report(self, current: int, total: int, message: str, *, force: bool = False) -> None:
        if self._callback is None:
            return
        now = time.monotonic()
        finished = current >= total > 0
        if not force and not finished and (now - self._last) < self._interval:
            return
        self._last = now
        self._callback(max(0, int(current)), max(1, int(total)), message)


def rebuild_cad_dimensions(
    entities: list[dict[str, Any]],
    settings: DimensionSettings | None = None,
    *,
    tolerance: float = ENDPOINT_TOLERANCE_MM,
    progress: DimProgressCallback | None = None,
    text_settings: TextSettings | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    stats = {
        "cad_dimensions": 0,
        "cad_linear_dimensions": 0,
        "cad_linear_detected": 0,
        "cad_linear_failed": 0,
        "cad_angular_dimensions": 0,
        "cad_radius_dimensions": 0,
        "cad_diameter_dimensions": 0,
        "cad_skipped": 0,
    }
    cfg = settings if settings is not None else DimensionSettings()
    if not bool(cfg.rebuild_as_cad):
        return entities, stats

    reporter = _ThrottledProgress(progress)
    key_to_indices = _index_endpoint_points(entities, cfg, tolerance)
    style = _style_params(cfg, text_settings)
    linear_candidates: list[dict[str, Any]] = []
    angular_candidates: list[dict[str, Any]] = []
    total_entities = max(1, len(entities))
    reporter.report(0, total_entities, f"正在识别尺寸候选 0/{len(entities)}", force=True)
    for index, entity in enumerate(entities):
        try:
            if _is_cyan_dimension_segment(entity, cfg) and key_to_indices and _is_dimension_line(
                entity, key_to_indices, tolerance
            ):
                linear_candidates.append({"index": index, "entity": entity})
            elif _is_cyan_dimension_arc(entity, cfg) and key_to_indices and _is_dimension_arc(
                entity, key_to_indices, tolerance
            ):
                angular_candidates.append({"index": index, "entity": entity})
        except (KeyError, TypeError, ValueError):
            continue
        reporter.report(
            index + 1,
            total_entities,
            f"正在识别尺寸候选 {index + 1}/{len(entities)}",
        )
    reporter.report(len(entities), total_entities, f"正在识别尺寸候选 {len(entities)}/{len(entities)}", force=True)

    texts = [
        (index, entity)
        for index, entity in enumerate(entities)
        if str(entity.get("type", "")).upper() == "TEXT"
        and str(entity.get("content", "")).strip()
    ]
    plans: list[_RebuildPlan] = []
    used_text: set[int] = set()
    claimed_dims: set[int] = set()

    linear_text_hits = _assign_linear_dimension_texts(
        linear_candidates,
        texts,
        used_text,
        style,
    )
    linear_total = max(1, len(linear_candidates))
    reporter.report(0, linear_total, f"正在重绘直线尺寸 0/{len(linear_candidates)}", force=True)
    for index, candidate in enumerate(linear_candidates, start=1):
        try:
            plan = _plan_linear_dimension(
                candidate["index"],
                candidate["entity"],
                entities,
                key_to_indices,
                texts,
                used_text,
                style,
                tolerance,
                text_hit=linear_text_hits.get(int(candidate["index"])),
            )
        except (KeyError, TypeError, ValueError):
            plan = None
        if plan is not None:
            plans.append(plan)
            claimed_dims.add(candidate["index"])
            used_text.update(
                item for item in plan.exclusive if str(entities[item].get("type", "")).upper() == "TEXT"
            )
        reporter.report(index, linear_total, f"正在重绘直线尺寸 {index}/{len(linear_candidates)}")

    angular_total = max(1, len(angular_candidates))
    reporter.report(0, angular_total, f"正在重绘角度尺寸 0/{len(angular_candidates)}", force=True)
    for index, candidate in enumerate(angular_candidates, start=1):
        try:
            plan = _plan_angular_dimension(
                candidate["index"],
                candidate["entity"],
                entities,
                key_to_indices,
                texts,
                used_text,
                style,
                cfg,
                tolerance,
            )
        except (KeyError, TypeError, ValueError):
            plan = None
        if plan is None:
            stats["cad_skipped"] += 1
        else:
            plans.append(plan)
            claimed_dims.add(candidate["index"])
            used_text.update(
                item for item in plan.exclusive if str(entities[item].get("type", "")).upper() == "TEXT"
            )
        reporter.report(index, angular_total, f"正在重绘角度尺寸 {index}/{len(angular_candidates)}")

    reporter.report(0, total_entities, f"正在识别半径与直径尺寸 0/{len(entities)}", force=True)
    for index, entity in enumerate(entities):
        if index not in claimed_dims:
            try:
                is_segment = _is_cyan_dimension_segment(entity, cfg)
            except (KeyError, TypeError, ValueError):
                is_segment = False
            if is_segment:
                try:
                    plan = _plan_radial_or_diameter(
                        index,
                        entity,
                        entities,
                        key_to_indices,
                        texts,
                        used_text,
                        style,
                        cfg,
                        tolerance,
                    )
                except (KeyError, TypeError, ValueError):
                    plan = None
                if plan is not None:
                    plans.append(plan)
                    claimed_dims.add(index)
                    used_text.update(
                        item for item in plan.exclusive if str(entities[item].get("type", "")).upper() == "TEXT"
                    )
        reporter.report(
            index + 1,
            total_entities,
            f"正在识别半径与直径尺寸 {index + 1}/{len(entities)}",
        )

    linear_failed = _count_unconverted_linear_dimensions(
        linear_candidates,
        claimed_dims,
        entities,
        texts,
        used_text,
        style,
        tolerance,
    )
    stats["cad_linear_failed"] = linear_failed
    stats["cad_linear_detected"] = sum(
        1 for plan in plans if str(plan.payload.get("kind", "")) == "linear"
    ) + linear_failed
    stats["cad_skipped"] = linear_failed

    if not plans:
        reporter.report(1, 1, "尺寸重绘完成", force=True)
        return entities, stats

    leftover_shared: set[int] = set()
    reporter.report(0, 1, "正在核对共用尺寸元素...", force=True)
    for candidate in linear_candidates + angular_candidates:
        index = int(candidate["index"])
        if index in claimed_dims:
            continue
        start, end = _line_or_arc_ends(candidate["entity"])
        if start is None or end is None:
            continue
        for tip, other in ((start, end), (end, start)):
            hit = _find_extension(tip, other, candidate["entity"], entities, tolerance)
            if hit is not None:
                leftover_shared.add(hit.index)
        for point_index in _point_indices_at((start, end), key_to_indices, tolerance):
            leftover_shared.add(point_index)

    consume: set[int] = set()
    rebuilt: list[dict[str, Any]] = []
    plan_total = max(1, len(plans))
    reporter.report(0, plan_total, f"正在生成 CAD 尺寸对象 0/{len(plans)}", force=True)
    for index, plan in enumerate(plans, start=1):
        kind = str(plan.payload.get("kind", ""))
        consume.update(plan.exclusive)
        for shared_index in plan.shared:
            if shared_index not in leftover_shared:
                consume.add(shared_index)
        payload = dict(plan.payload)
        payload.pop("_dim_index", None)
        rebuilt.append(payload)
        stats["cad_dimensions"] += 1
        if kind == "linear":
            stats["cad_linear_dimensions"] += 1
        elif kind == "angular":
            stats["cad_angular_dimensions"] += 1
        elif kind == "radius":
            stats["cad_radius_dimensions"] += 1
        elif kind == "diameter":
            stats["cad_diameter_dimensions"] += 1
        reporter.report(index, plan_total, f"正在生成 CAD 尺寸对象 {index}/{len(plans)}")

    output = [entity for index, entity in enumerate(entities) if index not in consume]
    output.extend(rebuilt)
    stats["cad_linear_detected"] = int(stats["cad_linear_dimensions"]) + int(stats["cad_linear_failed"])
    reporter.report(1, 1, "尺寸重绘完成", force=True)
    return output, stats



def _dimtsz_for_tick_length(length: float) -> float:
    """Deprecated: DIMTSZ ticks are thin on CAD regen. Kept for callers."""
    if length <= 0:
        return 0.0
    return length / (2.0 * math.sqrt(2.0))


def _tick45_arrow_size(tick_length: float) -> float:
    if tick_length <= 0:
        return 0.0
    return tick_length / math.sqrt(2.0)


def _block_entity_color(color: int) -> int:
    if color < 0 or color > 256:
        return 0
    return color


def _replace_named_block(doc: Any, name: str) -> Any | None:
    """Reuse the same BLOCK record so DIMBLK handles stay valid."""
    try:
        blocks = doc.blocks
    except Exception:
        return None
    block = None
    if name in blocks:
        try:
            block = blocks.get(name)
        except Exception:
            block = None
    if block is not None:
        for item in list(block):
            try:
                block.delete_entity(item)
            except Exception:
                try:
                    item.destroy()
                except Exception:
                    pass
        return block
    try:
        return blocks.new(name)
    except Exception:
        try:
            return blocks.get(name)
        except Exception:
            return None


def _ensure_tick45_block(
    doc: Any,
    tick_length: float,
    tick_width: float,
    tick_color: int = DEFAULT_TICK_COLOR_ACI,
) -> None:
    if doc is None or tick_length <= 0:
        return
    scale = _tick45_arrow_size(tick_length)
    width = 0.0
    if tick_width > 0 and scale > 0:
        width = tick_width / scale
    block = _replace_named_block(doc, CAD_TICK45_BLOCK)
    if block is None:
        return
    color = _block_entity_color(int(tick_color))
    attribs: dict[str, Any] = {"color": color, "linetype": "BYBLOCK"}
    start = (-0.5, -0.5)
    end = (0.5, 0.5)
    if width > 0:
        attribs["const_width"] = width
        polyline = block.add_lwpolyline([start, end], dxfattribs=attribs)
        polyline.dxf.const_width = width
    else:
        block.add_line(start, end, dxfattribs=attribs)


def _ensure_dot_block(
    doc: Any,
    dot_diameter: float,
    dot_color: int = DEFAULT_DOT_COLOR_ACI,
) -> None:
    if doc is None or dot_diameter <= 0:
        return
    block = _replace_named_block(doc, CAD_DOT_BLOCK)
    if block is None:
        return
    color = _block_entity_color(int(dot_color))
    # Custom unit disk (diameter 1). DIMASZ is the drawing diameter.
    # A named block keeps color after CAD regen; built-in DOT does not.
    attribs: dict[str, Any] = {"color": color, "linetype": "BYBLOCK", "const_width": 0.5}
    polyline = block.add_lwpolyline(
        [((-0.25, 0.0), 1.0), ((0.25, 0.0), 1.0)],
        format="vb",
        close=True,
        dxfattribs=attribs,
    )
    polyline.dxf.const_width = 0.5
    block.add_line((-0.5, 0.0), (-1.0, 0.0), dxfattribs={"color": 0, "linetype": "BYBLOCK"})


def _ensure_arrow_block(
    doc: Any,
    arrow_angle: float,
    arrow_color: int = DEFAULT_ARROW_COLOR_ACI,
) -> None:
    if doc is None:
        return
    angle = float(arrow_angle)
    if angle <= 0 or angle >= 80:
        angle = DEFAULT_ARROW_ANGLE_DEG
    block = _replace_named_block(doc, CAD_ARROW_BLOCK)
    if block is None:
        return
    half = math.tan(math.radians(angle))
    color = _block_entity_color(int(arrow_color))
    block.add_solid(
        [(0.0, 0.0), (-1.0, half), (-1.0, -half)],
        dxfattribs={"color": color, "linetype": "BYBLOCK"},
    )


def _rewrite_dimension_ticks(dimension: Any, entity: dict[str, Any]) -> None:
    try:
        tick_length = float(entity.get("tick_length") or 0.0)
    except (TypeError, ValueError):
        return
    if tick_length <= 0:
        return
    try:
        tick_width = float(entity.get("tick_width") or 0.0)
    except (TypeError, ValueError):
        tick_width = 0.0
    doc = getattr(dimension, "doc", None)
    if doc is None:
        return
    try:
        block_name = str(dimension.dxf.geometry or "")
    except Exception:
        return
    if not block_name or block_name not in doc.blocks:
        return
    block = doc.blocks.get(block_name)
    inserts = [
        item
        for item in list(block)
        if item.dxftype() == "INSERT" and "OBLIQUE" in str(item.dxf.name).upper()
    ]
    if not inserts:
        return
    half = tick_length / 2.0
    lineweight = mm_width_to_dxf_lineweight(tick_width)
    for insert in inserts:
        try:
            rotation = float(insert.dxf.rotation)
            point = insert.dxf.insert
            cx, cy = float(point.x), float(point.y)
        except (TypeError, ValueError, AttributeError):
            continue
        angle = math.radians(rotation) + math.pi / 4.0
        dx = math.cos(angle) * half
        dy = math.sin(angle) * half
        attribs: dict[str, Any] = {"lineweight": lineweight}
        try:
            color = int(insert.dxf.color)
        except (TypeError, ValueError, AttributeError):
            color = 256
        if color not in (256,):
            attribs["color"] = color
        start = (cx - dx, cy - dy)
        end = (cx + dx, cy + dy)
        if tick_width > 0:
            polyline = block.add_lwpolyline([start, end], dxfattribs=attribs)
            polyline.dxf.const_width = tick_width
        else:
            block.add_line(start, end, dxfattribs=attribs)
        try:
            block.delete_entity(insert)
        except Exception:
            insert.destroy()



def _text_width_by_font(text_settings: TextSettings | None) -> dict[str, float]:
    result: dict[str, float] = {}
    if text_settings is None:
        return result
    for mapping in text_settings.text_mappings:
        font_id = str(mapping.font_id or "").strip()
        if not font_id:
            continue
        try:
            value = float(mapping.width_ratio)
        except (TypeError, ValueError):
            continue
        if value > 0:
            result[font_id] = value
    return result


def _dim_text_width_factor(text_entity: dict[str, Any], style: dict[str, Any]) -> float:
    by_font = style.get("text_width_by_font") or {}
    font_id = None
    text_cn = style.get("text_cn")
    if text_cn is not None:
        font_id = _font_id_from_text_type(text_cn)
    if not font_id:
        font_id = _font_id_from_text_type(text_entity.get("text_type"))
    if font_id and font_id in by_font:
        return float(by_font[font_id])
    return DEFAULT_DIM_TEXT_WIDTH


def _ensure_dim_text_style(doc: Any, base_name: str, width_factor: float) -> str:
    base_name = str(base_name or "Standard").strip() or "Standard"
    if abs(width_factor - 1.0) <= 1e-6:
        return base_name
    suffix = f"{width_factor:.4g}".replace(".", "p")
    style_name = f"DIM{suffix}"
    font = "romans.shx"
    bigfont = ""
    if base_name in doc.styles:
        base = doc.styles.get(base_name)
        try:
            font = str(base.dxf.font or font) or font
        except Exception:
            pass
        try:
            bigfont = str(base.dxf.bigfont or "")
        except Exception:
            pass
    if style_name in doc.styles:
        style = doc.styles.get(style_name)
    else:
        style = doc.styles.add(style_name, font=font)
    style.dxf.font = font
    try:
        style.dxf.bigfont = bigfont
    except Exception:
        pass
    style.dxf.width = float(width_factor)
    return style_name


def _apply_dimension_text_width(dimension: Any, width_factor: float, style_name: str) -> None:
    if width_factor <= 0:
        return
    doc = getattr(dimension, "doc", None)
    if doc is None:
        return
    try:
        block_name = str(dimension.dxf.geometry or "")
    except Exception:
        return
    if not block_name or block_name not in doc.blocks:
        return
    block = doc.blocks.get(block_name)
    prefix = f"\\W{width_factor:.4g};"
    for item in block:
        dxftype = item.dxftype()
        if dxftype == "MTEXT":
            try:
                item.dxf.style = style_name
            except Exception:
                pass
            content = str(item.text or "")
            if abs(width_factor - 1.0) > 1e-6 and "\\W" not in content.upper():
                item.text = prefix + content
        elif dxftype == "TEXT":
            try:
                item.dxf.style = style_name
                item.dxf.width = float(width_factor)
            except Exception:
                pass


def _clear_user_text_location(dimension: Any) -> None:
    try:
        flag = int(getattr(dimension, "USER_LOCATION_OVERRIDE", 128))
        dimension.set_flag_state(flag, False, name="dimtype")
    except Exception:
        try:
            dimension.dxf.dimtype = int(dimension.dxf.dimtype) & ~128
        except Exception:
            pass


def _linear_dimline_midpoint(dimension: Any) -> tuple[float, float] | None:
    try:
        p1 = dimension.dxf.defpoint2
        p2 = dimension.dxf.defpoint3
        line_pt = dimension.dxf.defpoint
        angle_deg = float(dimension.dxf.get("angle", 0.0) or 0.0)
    except Exception:
        return None
    ux = math.cos(math.radians(angle_deg))
    uy = math.sin(math.radians(angle_deg))
    lx = float(line_pt.x)
    ly = float(line_pt.y)

    def _project(point: Any) -> tuple[float, float]:
        t = (float(point.x) - lx) * ux + (float(point.y) - ly) * uy
        return (lx + ux * t, ly + uy * t)

    a = _project(p1)
    b = _project(p2)
    return ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)


def _linear_text_offset_from_style(dimension: Any) -> float:
    try:
        override = dimension.override()
        dimtad = int(override.get("dimtad", 1) or 1)
        height = float(override.get("dimtxt", 2.5) or 2.5)
        gap = float(override.get("dimgap", 0.625) or 0.625)
    except Exception:
        dimtad, height, gap = 1, 2.5, 0.625
    sign = -1.0 if dimtad == 4 else 1.0
    return (max(height, 0.1) * 0.5 + max(gap, 0.0)) * sign


def _keep_linear_text_centered(dimension: Any) -> None:
    """Center text along the dim line, offset to the JWW side (above / left)."""
    _clear_user_text_location(dimension)
    mid = _linear_dimline_midpoint(dimension)
    if mid is None:
        return
    try:
        angle_deg = float(dimension.dxf.get("angle", 0.0) or 0.0)
        rad = math.radians(angle_deg)
        # CCW normal: horizontal -> up, vertical bottom-to-top -> left.
        nx, ny = -math.sin(rad), math.cos(rad)
        dist = _linear_text_offset_from_style(dimension)
        z = 0.0
        try:
            z = float(dimension.dxf.text_midpoint.z)
        except Exception:
            z = 0.0
        dimension.dxf.text_midpoint = (mid[0] + nx * dist, mid[1] + ny * dist, z)
    except Exception:
        pass


def _apply_user_text_location(dimension: Any, location: tuple[float, float]) -> None:
    try:
        flag = int(getattr(dimension, "USER_LOCATION_OVERRIDE", 128))
        dimension.set_flag_state(flag, True, name="dimtype")
    except Exception:
        try:
            dimension.dxf.dimtype = int(dimension.dxf.dimtype) | 128
        except Exception:
            pass
    z = 0.0
    try:
        z = float(dimension.dxf.text_midpoint.z)
    except Exception:
        z = 0.0
    try:
        dimension.dxf.text_midpoint = (float(location[0]), float(location[1]), z)
    except Exception:
        pass


def add_cad_dimension_to_layout(msp: Any, entity: dict[str, Any], *, text_style: str) -> bool:
    kind = str(entity.get("kind", "")).strip()
    if kind not in {"linear", "angular", "radius", "diameter"}:
        return False
    try:
        width_factor = float(entity.get("text_width_factor") or DEFAULT_DIM_TEXT_WIDTH)
    except (TypeError, ValueError):
        width_factor = DEFAULT_DIM_TEXT_WIDTH
    if width_factor <= 0:
        width_factor = DEFAULT_DIM_TEXT_WIDTH
    doc = getattr(msp, "doc", None)
    dim_text_style = text_style
    if doc is not None:
        dim_text_style = _ensure_dim_text_style(doc, text_style, width_factor)
    override = _dim_override(entity, dim_text_style)
    attribs = {
        "layer": str(entity.get("layer", "0") or "0"),
    }
    color = _aci_color(entity.get("color"))
    if color is not None:
        attribs["color"] = color
    location = entity.get("user_location")
    text = str(entity.get("text", "<>") or "<>")
    dimstyle = "Standard"
    if doc is not None:
        mode = str(entity.get("mode") or "")
        if mode == MODE_TICK45:
            try:
                tick_length = float(entity.get("tick_length") or 0.0)
            except (TypeError, ValueError):
                tick_length = 0.0
            try:
                tick_width = float(entity.get("tick_width") or 0.0)
            except (TypeError, ValueError):
                tick_width = 0.0
            try:
                tick_color = int(entity.get("tick_color") or DEFAULT_TICK_COLOR_ACI)
            except (TypeError, ValueError):
                tick_color = DEFAULT_TICK_COLOR_ACI
            _ensure_tick45_block(doc, tick_length, tick_width, tick_color)
        elif mode == MODE_DOT:
            try:
                dot_diameter = float(entity.get("dot_diameter") or DEFAULT_DOT_DIAMETER)
            except (TypeError, ValueError):
                dot_diameter = DEFAULT_DOT_DIAMETER
            try:
                dot_color = int(entity.get("dot_color") or DEFAULT_DOT_COLOR_ACI)
            except (TypeError, ValueError):
                dot_color = DEFAULT_DOT_COLOR_ACI
            _ensure_dot_block(doc, dot_diameter, dot_color)
        elif mode == MODE_ARROW:
            try:
                arrow_angle = float(entity.get("arrow_angle") or DEFAULT_ARROW_ANGLE_DEG)
            except (TypeError, ValueError):
                arrow_angle = DEFAULT_ARROW_ANGLE_DEG
            try:
                arrow_color = int(entity.get("arrow_color") or DEFAULT_ARROW_COLOR_ACI)
            except (TypeError, ValueError):
                arrow_color = DEFAULT_ARROW_COLOR_ACI
            _ensure_arrow_block(doc, arrow_angle, arrow_color)
        dimstyle = _ensure_cad_dimstyle(doc, entity, dim_text_style)
    text_rotation = entity.get("text_rotation")
    rotation = None if text_rotation is None else float(text_rotation)
    if kind == "linear":
        style = msp.add_linear_dim(
            base=_as_point(entity["base"]),
            p1=_as_point(entity["p1"]),
            p2=_as_point(entity["p2"]),
            angle=float(entity.get("angle", 0.0) or 0.0),
            text=text,
            dimstyle=dimstyle,
            override=override,
            dxfattribs=attribs,
            location=_as_point(location) if location is not None else None,
            text_rotation=None,
        )
    elif kind == "angular":
        style = msp.add_angular_dim_3p(
            base=_as_point(entity["base"]),
            center=_as_point(entity["center"]),
            p1=_as_point(entity["p1"]),
            p2=_as_point(entity["p2"]),
            text=text,
            dimstyle=dimstyle,
            override=override,
            dxfattribs=attribs,
            location=_as_point(location) if location is not None else None,
            text_rotation=rotation,
        )
    elif kind == "radius":
        style = msp.add_radius_dim(
            center=_as_point(entity["center"]),
            mpoint=_as_point(entity["mpoint"]),
            text=text,
            dimstyle=dimstyle,
            override=override,
            dxfattribs=attribs,
            location=_as_point(location) if location is not None else None,
        )
    else:
        style = msp.add_diameter_dim(
            center=_as_point(entity["center"]),
            mpoint=_as_point(entity["mpoint"]),
            text=text,
            dimstyle=dimstyle,
            override=override,
            dxfattribs=attribs,
            location=_as_point(location) if location is not None else None,
        )
    style.render()
    if kind == "linear":
        if location is not None:
            _apply_user_text_location(style.dimension, _as_point(location))
        else:
            _keep_linear_text_centered(style.dimension)
    _apply_dimension_text_width(style.dimension, width_factor, dim_text_style)
    if text in {"<>", ""}:
        try:
            style.dimension.dxf.text = "<>"
        except Exception:
            pass
    return True


def _style_params(settings: DimensionSettings, text_settings: TextSettings | None = None) -> dict[str, Any]:
    tick_length = 0.0
    arrow_length = 2.5
    dimblk = ""
    dimtsz = 0.0
    tick_width = 0.0
    tick_color = DEFAULT_TICK_COLOR_ACI
    arrow_color = DEFAULT_ARROW_COLOR_ACI
    arrow_angle = DEFAULT_ARROW_ANGLE_DEG
    dot_diameter = 0.0
    dot_color = DEFAULT_DOT_COLOR_ACI
    try:
        tick_color = parse_tick_color(settings.tick_color)
    except ValueError:
        tick_color = DEFAULT_TICK_COLOR_ACI
    try:
        arrow_color = parse_arrow_color(settings.arrow_color)
    except ValueError:
        arrow_color = DEFAULT_ARROW_COLOR_ACI
    try:
        arrow_angle = parse_arrow_angle(settings.arrow_angle)
    except ValueError:
        arrow_angle = DEFAULT_ARROW_ANGLE_DEG
    if settings.mode == MODE_TICK45:
        tick_length = parse_tick_length(settings.tick_length)
        # Persistent CAD ticks: DIMTSZ=0 so CAD uses ARCHTICK on regen.
        # ARCHTICK is origin-centered; a custom name is treated as an arrow.
        dimtsz = 0.0
        dimblk = CAD_TICK45_ARROW
        arrow_length = _tick45_arrow_size(tick_length)
        try:
            tick_width = parse_tick_width(settings.tick_width)
        except ValueError:
            tick_width = 0.5
    elif settings.mode == MODE_DOT:
        dimtsz = 0.0
        dimblk = CAD_DOT_ARROW
        try:
            dot_diameter = parse_dot_diameter(settings.dot_diameter)
        except ValueError:
            dot_diameter = DEFAULT_DOT_DIAMETER
        try:
            dot_color = parse_dot_color(settings.dot_color)
        except ValueError:
            dot_color = DEFAULT_DOT_COLOR_ACI
        arrow_length = dot_diameter
    elif settings.mode == MODE_ARROW:
        dimblk = CAD_ARROW_ARROW
        dimtsz = 0.0
        arrow_length = parse_arrow_length(settings.arrow_length)
    else:
        dimblk = CAD_ARROW_ARROW
        dimtsz = 0.0
        arrow_length = parse_arrow_length(settings.arrow_length)
    return {
        "mode": settings.mode,
        "force_angular_arrows": bool(settings.force_angular_arrows),
        "dimtsz": dimtsz,
        "dimblk": dimblk,
        "dimasz": arrow_length,
        "tick_length": tick_length,
        "tick_width": tick_width,
        "tick_color": tick_color,
        "arrow_color": arrow_color,
        "arrow_angle": arrow_angle,
        "dot_diameter": dot_diameter,
        "dot_color": dot_color,
        "text_cn": parse_optional_jww_text_cn(settings.text_cn),
        "text_width_by_font": _text_width_by_font(text_settings),
    }


def _count_unconverted_linear_dimensions(
    linear_candidates: list[dict[str, Any]],
    claimed_dims: set[int],
    entities: list[dict[str, Any]],
    texts: list[tuple[int, dict[str, Any]]],
    used_text: set[int],
    style: dict[str, Any],
    tolerance: float,
) -> int:
    failed = 0
    peek_used = set(used_text)
    for candidate in linear_candidates:
        dim_index = int(candidate["index"])
        if dim_index in claimed_dims:
            continue
        dim_entity = candidate["entity"]
        ends = _safe_line_endpoints(dim_entity)
        if ends is None:
            continue
        start, end = ends
        measurement = _distance(start, end)
        hit = _choose_dimension_text(
            dim_entity,
            start,
            end,
            texts,
            peek_used,
            entities,
            expected_kind="linear",
            expected_value=measurement,
            text_cn=style.get("text_cn"),
        )
        if hit is None:
            continue
        text_index, _text_entity, parsed = hit
        if parsed.kind != "linear":
            continue
        peek_used.add(text_index)
        failed += 1
    return failed


def _plan_linear_dimension(
    dim_index: int,
    dim_entity: dict[str, Any],
    entities: list[dict[str, Any]],
    key_to_indices: dict[tuple[int, int], list[int]],
    texts: list[tuple[int, dict[str, Any]]],
    used_text: set[int],
    style: dict[str, Any],
    tolerance: float,
    text_hit: tuple[int, dict[str, Any], _ParsedText] | None = None,
) -> _RebuildPlan | None:
    ends = _safe_line_endpoints(dim_entity)
    if ends is None:
        return None
    start, end = ends
    dim_unit = _unit_vector((end[0] - start[0], end[1] - start[1]))
    if dim_unit is None:
        return None
    # Dim line + both endpoint points + nearby numeric text is sufficient.
    # Extension lines are optional and must not veto conversion.
    ext1 = _find_extension(start, end, dim_entity, entities, tolerance)
    ext2 = _find_extension(end, start, dim_entity, entities, tolerance)
    p1 = ext1.origin if ext1 is not None else start
    p2 = ext2.origin if ext2 is not None else end
    if ext1 is not None and ext2 is not None:
        side1 = _signed_side(p1, start, end)
        side2 = _signed_side(p2, start, end)
        if side1 * side2 <= 0:
            ext1 = None
            ext2 = None
            p1, p2 = start, end
    if _distance(p1, p2) <= tolerance:
        p1, p2 = start, end
        ext1 = None
        ext2 = None
    if _distance(p1, p2) <= tolerance:
        return None
    measurement = _projected_length(p1, p2, dim_unit)
    if text_hit is None:
        return None
    text_index, text_entity, parsed = text_hit
    if parsed.kind != "linear":
        return None
    payload = _linear_payload(
        dim_entity,
        start,
        end,
        p1,
        p2,
        dim_unit,
        text_entity,
        parsed,
        measurement,
        style,
    )
    payload["_dim_index"] = dim_index
    exclusive = {dim_index, text_index}
    shared = set(_point_indices_at((start, end), key_to_indices, tolerance))
    if ext1 is not None:
        shared.add(ext1.index)
    if ext2 is not None:
        shared.add(ext2.index)
    return _RebuildPlan(payload=payload, exclusive=exclusive, shared=shared)


def _plan_angular_dimension(
    dim_index: int,
    dim_entity: dict[str, Any],
    entities: list[dict[str, Any]],
    key_to_indices: dict[tuple[int, int], list[int]],
    texts: list[tuple[int, dict[str, Any]]],
    used_text: set[int],
    style: dict[str, Any],
    settings: DimensionSettings,
    tolerance: float,
) -> _RebuildPlan | None:
    info = _arc_geometry(dim_entity)
    if info is None:
        return None
    center, radius, start, end, sweep_deg, base = info
    text_hit = _choose_dimension_text(
        dim_entity,
        start,
        end,
        texts,
        used_text,
        entities,
        expected_kind="angular",
        expected_value=sweep_deg,
        along_is_arc=True,
        center=center,
        radius=radius,
        text_cn=style.get("text_cn"),
    )
    if text_hit is None:
        return None
    text_index, text_entity, parsed = text_hit
    if parsed.kind not in {"linear", "angular", "override"}:
        return None
    if parsed.value is not None and not _values_match(parsed.value, sweep_deg, abs_tol=ANGLE_ABS_TOLERANCE_DEG):
        text_value = parsed.raw
        dimpost = ""
        decimals = parsed.decimals
    elif parsed.value is not None:
        text_value = "<>"
        dimpost = ""
        decimals = parsed.decimals
    else:
        text_value = parsed.raw
        dimpost = ""
        decimals = parsed.decimals
    angular_style = dict(style)
    if settings.force_angular_arrows:
        angular_style["mode"] = MODE_ARROW
        angular_style["dimtsz"] = 0.0
        angular_style["dimblk"] = CAD_ARROW_ARROW
        angular_style["tick_length"] = 0.0
        try:
            angular_style["dimasz"] = parse_arrow_length(settings.arrow_length)
        except ValueError:
            angular_style["dimasz"] = 3.0
        try:
            angular_style["arrow_angle"] = parse_arrow_angle(settings.arrow_angle)
        except ValueError:
            angular_style["arrow_angle"] = DEFAULT_ARROW_ANGLE_DEG
        try:
            angular_style["arrow_color"] = parse_arrow_color(settings.arrow_color)
        except ValueError:
            angular_style["arrow_color"] = DEFAULT_ARROW_COLOR_ACI
    tangent_x = -(base[1] - center[1])
    tangent_y = base[0] - center[0]
    text_rotation = _readable_dim_angle_deg(tangent_x, tangent_y)
    payload = _base_payload(dim_entity, text_entity, angular_style)
    payload.update(
        {
            "kind": "angular",
            "p1": start,
            "p2": end,
            "center": center,
            "base": base,
            "mpoint": None,
            "angle": 0.0,
            "text": text_value,
            "dimpost": dimpost,
            "dimdec": decimals,
            "dimtad": _text_tad_for_angle(text_entity, base, text_rotation),
            "user_location": _user_location_if_shifted(text_entity, start, end),
            "text_gap": _text_gap(text_entity, start, end),
            "text_rotation": text_rotation,
            "_dim_index": dim_index,
        }
    )
    exclusive = {dim_index, text_index}
    shared = set(_point_indices_at((start, end), key_to_indices, tolerance))
    for tip in (start, end):
        radial = _find_radial_line(center, tip, dim_entity, entities, tolerance)
        if radial is not None:
            shared.add(radial)
    return _RebuildPlan(payload=payload, exclusive=exclusive, shared=shared)


def _plan_radial_or_diameter(
    dim_index: int,
    dim_entity: dict[str, Any],
    entities: list[dict[str, Any]],
    key_to_indices: dict[tuple[int, int], list[int]],
    texts: list[tuple[int, dict[str, Any]]],
    used_text: set[int],
    style: dict[str, Any],
    settings: DimensionSettings,
    tolerance: float,
) -> _RebuildPlan | None:
    ends = _safe_line_endpoints(dim_entity)
    if ends is None:
        return None
    start, end = ends
    circles = _circle_likes(entities)
    if not circles:
        return None
    best: _RebuildPlan | None = None
    best_score = float("inf")
    for circle_index, center, radius in circles:
        if circle_index == dim_index:
            continue
        d_start = _distance(start, center)
        d_end = _distance(end, center)
        mid = ((start[0] + end[0]) * 0.5, (start[1] + end[1]) * 0.5)
        meet = max(tolerance, min(1.0, radius * 0.02))
        is_diameter = (
            _distance(mid, center) <= meet
            and abs(d_start - radius) <= meet
            and abs(d_end - radius) <= meet
        )
        is_radius = False
        mpoint = end
        if abs(d_start) <= meet and abs(d_end - radius) <= meet:
            is_radius = True
            mpoint = end
        elif abs(d_end) <= meet and abs(d_start - radius) <= meet:
            is_radius = True
            mpoint = start
        if not is_diameter and not is_radius:
            continue
        expected_kind = "diameter" if is_diameter else "radius"
        expected_value = radius * 2.0 if is_diameter else radius
        text_hit = _choose_dimension_text(
            dim_entity,
            start,
            end,
            texts,
            used_text,
            entities,
            expected_kind=expected_kind,
            expected_value=expected_value,
            text_cn=style.get("text_cn"),
        )
        if text_hit is None:
            continue
        text_index, text_entity, parsed = text_hit
        if parsed.kind not in {expected_kind, "linear", "override"}:
            continue
        if parsed.kind == "linear" and expected_kind != "linear":
            if parsed.value is None or not _values_match(parsed.value, expected_value):
                continue
        if parsed.kind in {"radius", "diameter"} and parsed.kind != expected_kind:
            continue
        payload = _base_payload(dim_entity, text_entity, style)
        measured = expected_value
        if parsed.value is not None and _values_match(parsed.value, measured):
            text_value = "<>"
            dimpost = parsed.dimpost
            decimals = parsed.decimals
        else:
            text_value = parsed.raw
            dimpost = ""
            decimals = parsed.decimals
        payload.update(
            {
                "kind": expected_kind,
                "center": center,
                "mpoint": mpoint if expected_kind == "radius" else _farther_point(start, end, center),
                "p1": start,
                "p2": end,
                "base": mid,
                "angle": 0.0,
                "text": text_value,
                "dimpost": dimpost,
                "dimdec": decimals,
                "dimtad": 1,
                "user_location": None,
                "text_gap": _text_gap(text_entity, start, end),
                "_dim_index": dim_index,
            }
        )
        exclusive = {dim_index, text_index}
        shared = set(_point_indices_at((start, end), key_to_indices, tolerance))
        score = abs((parsed.value if parsed.value is not None else measured) - measured)
        plan = _RebuildPlan(payload=payload, exclusive=exclusive, shared=shared)
        if score < best_score:
            best = plan
            best_score = score
    return best



def _order_points_along_angle(
    p1: tuple[float, float],
    p2: tuple[float, float],
    angle_deg: float,
) -> tuple[tuple[float, float], tuple[float, float]]:
    ux = math.cos(math.radians(angle_deg))
    uy = math.sin(math.radians(angle_deg))
    if (p2[0] - p1[0]) * ux + (p2[1] - p1[1]) * uy < 0.0:
        return p2, p1
    return p1, p2


def _linear_payload(
    dim_entity: dict[str, Any],
    start: tuple[float, float],
    end: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    dim_unit: tuple[float, float],
    text_entity: dict[str, Any],
    parsed: _ParsedText,
    measurement: float,
    style: dict[str, Any],
) -> dict[str, Any]:
    if parsed.kind == "linear" and parsed.value is not None:
        text_value = "<>"
        dimpost = ""
        decimals = parsed.decimals
        dimlfac = _measurement_factor(parsed.value, measurement)
    else:
        text_value = parsed.raw
        dimpost = ""
        decimals = parsed.decimals
        dimlfac = 1.0
    angle = _readable_dim_angle_deg(dim_unit[0], dim_unit[1])
    # ezdxf treats DIMTAD=1 as the CCW side of p1->p2, not of the stored angle.
    # Keep defpoints flowing along the readable angle so "above" stays above
    # (horizontal) and "left" stays left (vertical).
    p1, p2 = _order_points_along_angle(p1, p2, angle)
    dim_mid = ((start[0] + end[0]) * 0.5, (start[1] + end[1]) * 0.5)
    payload = _base_payload(dim_entity, text_entity, style)
    payload.update(
        {
            "kind": "linear",
            "p1": p1,
            "p2": p2,
            "base": dim_mid,
            "center": None,
            "mpoint": None,
            "angle": angle,
            "text": text_value,
            "dimpost": dimpost,
            "dimdec": decimals,
            "dimlfac": dimlfac,
            "dimtad": _text_tad_for_angle(text_entity, dim_mid, angle),
            "user_location": _linear_text_user_location(text_entity, start, end, angle),
            "text_gap": _text_gap(text_entity, start, end),
            "dimexe": EXTENSION_BEYOND_MM,
            "text_rotation": angle,
        }
    )
    return payload


def _base_payload(
    dim_entity: dict[str, Any],
    text_entity: dict[str, Any],
    style: dict[str, Any],
) -> dict[str, Any]:
    color = dim_entity.get("color", 256)
    text_color = text_entity.get("color", color)
    payload = {
        "type": CAD_DIMENSION_TYPE,
        "layer": str(dim_entity.get("layer", "0") or "0"),
        "color": color,
        "text_color": text_color,
        "text_height": _text_height(text_entity),
        "dimexo": 0.0,
        "dimexe": EXTENSION_BEYOND_MM,
        "mode": str(style.get("mode", "") or ""),
        "dimtsz": float(style.get("dimtsz", 0.0) or 0.0),
        "dimasz": float(style.get("dimasz", 2.5) or 2.5),
        "dimblk": str(style.get("dimblk", "") or ""),
        "pen_color": dim_entity.get("pen_color"),
        "pen_style": dim_entity.get("pen_style"),
        "jww_layer": dim_entity.get("jww_layer"),
        "text_width_factor": _dim_text_width_factor(text_entity, style),
    }
    if style.get("tick_length"):
        payload["tick_length"] = float(style["tick_length"])
    if style.get("tick_width") is not None:
        payload["tick_width"] = float(style["tick_width"])
    if style.get("tick_color") is not None:
        payload["tick_color"] = int(style["tick_color"])
    if style.get("arrow_color") is not None:
        payload["arrow_color"] = int(style["arrow_color"])
    if style.get("arrow_angle") is not None:
        payload["arrow_angle"] = float(style["arrow_angle"])
    if style.get("dot_diameter"):
        payload["dot_diameter"] = float(style["dot_diameter"])
    if style.get("dot_color") is not None:
        payload["dot_color"] = int(style["dot_color"])
    return payload



def _text_cn_slot(entity: dict[str, Any]) -> int | None:
    try:
        slot = int(entity.get("text_type")) % 10000
    except (TypeError, ValueError):
        return None
    if 1 <= slot <= 15:
        return slot
    return None


def _text_matches_cn(entity: dict[str, Any], text_cn: int | None) -> bool:
    if text_cn is None:
        return True
    return _text_cn_slot(entity) == int(text_cn)


def _linear_text_pair_score(
    start: tuple[float, float],
    end: tuple[float, float],
    text_entity: dict[str, Any],
    parsed: _ParsedText,
    expected_value: float,
) -> float | None:
    """Lower is better. Linear text belongs to the dim-line midpoint, 1:1."""
    if parsed.kind != "linear" or parsed.value is None:
        return None
    visual = _text_visual_center(text_entity)
    height = _text_height(text_entity)
    length = _distance(start, end)
    if length <= 1e-12:
        return None
    perp, t, _closest = _point_segment_distance(visual, start, end)
    along_slack = min(max(0.12, height / length), 0.5)
    if t < -along_slack or t > 1.0 + along_slack:
        return None
    if perp > max(height * 4.0, 12.0):
        return None
    mid = ((start[0] + end[0]) * 0.5, (start[1] + end[1]) * 0.5)
    score = _distance(visual, mid)
    if _values_match(parsed.value, expected_value):
        score -= min(height * 0.15, 0.5)
    return score


def _assign_linear_dimension_texts(
    linear_candidates: list[dict[str, Any]],
    texts: list[tuple[int, dict[str, Any]]],
    used_text: set[int],
    style: dict[str, Any],
) -> dict[int, tuple[int, dict[str, Any], _ParsedText]]:
    text_cn = style.get("text_cn")
    pairs: list[tuple[float, int, int, dict[str, Any], _ParsedText]] = []
    parsed_cache: dict[int, _ParsedText] = {}
    for text_index, text_entity in texts:
        if text_index in used_text:
            continue
        if not _text_matches_cn(text_entity, text_cn):
            continue
        parsed_cache[text_index] = parse_dimension_text(str(text_entity.get("content", "")))
    for candidate in linear_candidates:
        dim_index = int(candidate["index"])
        dim_entity = candidate["entity"]
        ends = _safe_line_endpoints(dim_entity)
        if ends is None:
            continue
        start, end = ends
        expected_value = _distance(start, end)
        for text_index, text_entity in texts:
            parsed = parsed_cache.get(text_index)
            if parsed is None:
                continue
            score = _linear_text_pair_score(
                start,
                end,
                text_entity,
                parsed,
                expected_value,
            )
            if score is None:
                continue
            pairs.append((score, dim_index, text_index, text_entity, parsed))
    pairs.sort(key=lambda item: (item[0], item[1], item[2]))
    assigned: dict[int, tuple[int, dict[str, Any], _ParsedText]] = {}
    taken_text: set[int] = set()
    for _score, dim_index, text_index, text_entity, parsed in pairs:
        if dim_index in assigned or text_index in taken_text:
            continue
        assigned[dim_index] = (text_index, text_entity, parsed)
        taken_text.add(text_index)
    return assigned


def _choose_dimension_text(
    dim_entity: dict[str, Any],
    start: tuple[float, float],
    end: tuple[float, float],
    texts: list[tuple[int, dict[str, Any]]],
    used_text: set[int],
    entities: list[dict[str, Any]],
    *,
    expected_kind: str,
    expected_value: float,
    along_is_arc: bool = False,
    center: tuple[float, float] | None = None,
    radius: float | None = None,
    text_cn: int | None = None,
) -> tuple[int, dict[str, Any], _ParsedText] | None:
    best: tuple[float, int, dict[str, Any], _ParsedText] | None = None
    dim_length = _distance(start, end)
    for text_index, text_entity in texts:
        if text_index in used_text:
            continue
        if not _text_matches_cn(text_entity, text_cn):
            continue
        parsed = parse_dimension_text(str(text_entity.get("content", "")))
        if expected_kind == "linear":
            score = _linear_text_pair_score(
                start,
                end,
                text_entity,
                parsed,
                expected_value,
            )
            if score is None:
                continue
        else:
            anchor = _text_anchor(text_entity)
            height = _text_height(text_entity)
            if along_is_arc and center is not None and radius is not None:
                dist_to_arc = abs(_distance(anchor, center) - radius)
                along_ok = dist_to_arc <= max(height * 4.0, 8.0)
                perp = dist_to_arc
            else:
                perp, t, _closest = _point_segment_distance(anchor, start, end)
                along_ok = -0.65 <= t <= 1.65
            if not along_ok:
                continue
            if perp > max(height * 6.0, dim_length * 0.6, 8.0):
                continue
            score = perp
            if parsed.kind == expected_kind and parsed.value is not None and _values_match(
                parsed.value,
                expected_value,
                abs_tol=ANGLE_ABS_TOLERANCE_DEG if expected_kind == "angular" else VALUE_ABS_TOLERANCE,
            ):
                score -= 1000.0
            elif expected_kind in {"radius", "diameter"} and parsed.kind == "linear" and parsed.value is not None and _values_match(
                parsed.value, expected_value
            ):
                score -= 400.0
            elif parsed.kind == "override":
                score += 40.0
        if best is None or score < best[0]:
            best = (score, text_index, text_entity, parsed)
    if best is None:
        return None
    return best[1], best[2], best[3]


def parse_dimension_text(content: str) -> _ParsedText:
    raw = str(content or "").strip()
    match = _RADIUS_RE.match(raw)
    if match:
        prefix = raw[: match.start(1)]
        equals = "=" if "=" in prefix else ""
        letter = "R"
        return _ParsedText("radius", float(match.group(1)), raw, _decimal_places(match.group(1)), f"{letter}{equals}<>")
    match = _DIAMETER_RE.match(raw) or _DIAMETER_PLAIN_RE.match(raw)
    if match:
        return _ParsedText("diameter", float(match.group(1)), raw, _decimal_places(match.group(1)), "%%c<>")
    match = _PLAIN_NUMBER_RE.match(raw) or _ANGLE_RE.match(raw)
    if match:
        return _ParsedText("linear", float(match.group(1)), raw, _decimal_places(match.group(1)), "")
    return _ParsedText("override", None, raw, 0, "")


def _find_extension(
    tip: tuple[float, float],
    other: tuple[float, float],
    dim_entity: dict[str, Any],
    entities: list[dict[str, Any]],
    tolerance: float,
) -> _ExtensionHit | None:
    dim_unit = _safe_line_unit(dim_entity)
    if dim_unit is None:
        return None
    best: _ExtensionHit | None = None
    best_score = float("inf")
    for index, entity in enumerate(entities):
        if entity is dim_entity or str(entity.get("type", "")).upper() != "LINE":
            continue
        ends = _safe_line_endpoints(entity)
        if ends is None:
            continue
        start, end = ends
        line_unit = _unit_vector((end[0] - start[0], end[1] - start[1]))
        if line_unit is None:
            continue
        if abs(line_unit[0] * dim_unit[0] + line_unit[1] * dim_unit[1]) > PARALLEL_DOT_THRESHOLD:
            continue
        distance, _t, _closest = _point_segment_distance(tip, start, end)
        if distance > max(tolerance, MEET_TOLERANCE_MM):
            continue
        origin, dimexe, crosses = _extension_origin_and_exe(tip, start, end, dim_unit)
        if not crosses or not _is_typical_extension_overshoot(dimexe):
            continue
        if _distance(origin, tip) <= max(tolerance, MEET_TOLERANCE_MM):
            continue
        same_color = _entity_pen_color(entity) == _entity_pen_color(dim_entity)
        score = distance + abs(dimexe - EXTENSION_BEYOND_MM) + (0.0 if same_color else 1.0)
        if score < best_score:
            best_score = score
            best = _ExtensionHit(index=index, origin=origin, dimexe=dimexe)
    return best


def _is_typical_extension_overshoot(overshoot: float) -> bool:
    return abs(float(overshoot) - EXTENSION_BEYOND_MM) <= EXTENSION_BEYOND_TOLERANCE_MM


def _extension_origin_and_exe(
    tip: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
    dim_unit: tuple[float, float],
) -> tuple[tuple[float, float], float, bool]:
    perp = (-dim_unit[1], dim_unit[0])

    def offset(point: tuple[float, float]) -> float:
        return (point[0] - tip[0]) * perp[0] + (point[1] - tip[1]) * perp[1]

    start_off = offset(start)
    end_off = offset(end)
    crosses = start_off * end_off < 0.0
    if abs(start_off) >= abs(end_off):
        origin, overshoot = start, end_off
    else:
        origin, overshoot = end, start_off
    return origin, abs(overshoot), crosses


def _find_radial_line(
    center: tuple[float, float],
    tip: tuple[float, float],
    dim_entity: dict[str, Any],
    entities: list[dict[str, Any]],
    tolerance: float,
) -> int | None:
    meet = max(tolerance, MEET_TOLERANCE_MM)
    for index, entity in enumerate(entities):
        if entity is dim_entity or str(entity.get("type", "")).upper() != "LINE":
            continue
        ends = _safe_line_endpoints(entity)
        if ends is None:
            continue
        start, end = ends
        if _distance(start, center) <= meet and _distance(end, tip) <= meet:
            return index
        if _distance(end, center) <= meet and _distance(start, tip) <= meet:
            return index
        dist_c, t_c, _ = _point_segment_distance(center, start, end)
        dist_t, t_t, _ = _point_segment_distance(tip, start, end)
        if dist_c <= meet and dist_t <= meet and 0.0 <= t_c <= 1.0 and 0.0 <= t_t <= 1.0:
            return index
    return None


def _circle_likes(entities: list[dict[str, Any]]) -> list[tuple[int, tuple[float, float], float]]:
    result: list[tuple[int, tuple[float, float], float]] = []
    for index, entity in enumerate(entities):
        entity_type = str(entity.get("type", "")).upper()
        try:
            if entity_type == "CIRCLE" or (entity_type == "ARC" and bool(entity.get("is_full_circle"))):
                center = (float(entity["center_x"]), float(entity["center_y"]))
                radius = abs(float(entity["radius"]))
            elif entity_type == "ARC":
                center = (float(entity["center_x"]), float(entity["center_y"]))
                radius = abs(float(entity["radius"]))
            else:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        if radius <= 1e-9:
            continue
        result.append((index, center, radius))
    return result


def _arc_geometry(
    entity: dict[str, Any],
) -> tuple[tuple[float, float], float, tuple[float, float], tuple[float, float], float, tuple[float, float]] | None:
    info = _arc_length_and_tangents(entity)
    if info is None:
        return None
    try:
        cx = float(entity["center_x"])
        cy = float(entity["center_y"])
        radius = abs(float(entity["radius"]))
        start_angle = math.radians(float(entity["start_angle"]))
        end_angle = math.radians(float(entity["end_angle"]))
    except (KeyError, TypeError, ValueError):
        return None
    if radius <= 1e-12:
        return None
    sweep = end_angle - start_angle
    while sweep <= 0.0:
        sweep += math.tau
    arc_length, start, end, _st, _et = info
    mid_angle = start_angle + sweep * 0.5
    base = (cx + radius * math.cos(mid_angle), cy + radius * math.sin(mid_angle))
    return (cx, cy), radius, start, end, math.degrees(sweep), base


def _line_or_arc_ends(
    entity: dict[str, Any],
) -> tuple[tuple[float, float] | None, tuple[float, float] | None]:
    entity_type = str(entity.get("type", "")).upper()
    if entity_type in {"LINE", "LWPOLYLINE"}:
        ends = _safe_line_endpoints(entity)
        if ends is None:
            return None, None
        return ends
    info = _arc_length_and_tangents(entity)
    if info is None:
        return None, None
    return info[1], info[2]


def _point_indices_at(
    points: tuple[tuple[float, float], tuple[float, float]],
    key_to_indices: dict[tuple[int, int], list[int]],
    tolerance: float,
) -> list[int]:
    found: list[int] = []
    for point in points:
        found.extend(key_to_indices.get(_position_key(point[0], point[1], tolerance), []))
    return found


def _text_anchor(entity: dict[str, Any]) -> tuple[float, float]:
    x = float(entity.get("x", 0.0) or 0.0)
    y = float(entity.get("y", 0.0) or 0.0)
    end_x = entity.get("end_x")
    end_y = entity.get("end_y")
    try:
        if end_x is not None and end_y is not None:
            return ((x + float(end_x)) * 0.5, (y + float(end_y)) * 0.5)
    except (TypeError, ValueError):
        pass
    return (x, y)


def _text_height(entity: dict[str, Any]) -> float:
    for key in ("height", "size_y", "jww_height"):
        try:
            value = float(entity.get(key))
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return 2.5


def _signed_side(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> float:
    return (end[0] - start[0]) * (point[1] - start[1]) - (end[1] - start[1]) * (point[0] - start[0])


def _text_gap(
    text_entity: dict[str, Any],
    start: tuple[float, float],
    end: tuple[float, float],
) -> float:
    perp, _t, _closest = _point_segment_distance(_text_anchor(text_entity), start, end)
    height = _text_height(text_entity)
    gap = max(perp - height * 0.15, height * 0.15, 0.2)
    return gap


def _user_location_if_shifted(
    text_entity: dict[str, Any],
    start: tuple[float, float],
    end: tuple[float, float],
) -> tuple[float, float] | None:
    anchor = _text_anchor(text_entity)
    _perp, t, _closest = _point_segment_distance(anchor, start, end)
    if -0.08 <= t <= 1.08:
        return None
    return anchor


def _linear_text_user_location(
    text_entity: dict[str, Any],
    start: tuple[float, float],
    end: tuple[float, float],
    angle_deg: float,
) -> tuple[float, float] | None:
    """Return a CAD user-location only when JWW text was dragged off the default.

    Default JWW text sits near the dimension-line midpoint, just above a
    horizontal line or just left of a vertical line. That case must stay on
    CAD DIMTAD + centering so stretching still carries the text. A real drag
    along the line, outside the segment, or far away from the line is copied
    as a free user location.
    """
    visual = _text_visual_center(text_entity)
    length = _distance(start, end)
    if length <= 1e-12:
        return None
    ux = math.cos(math.radians(angle_deg))
    uy = math.sin(math.radians(angle_deg))
    nx, ny = -uy, ux
    mid = ((start[0] + end[0]) * 0.5, (start[1] + end[1]) * 0.5)
    dx = visual[0] - mid[0]
    dy = visual[1] - mid[1]
    along = dx * ux + dy * uy
    perp = dx * nx + dy * ny
    height = _text_height(text_entity)
    _seg_perp, t, _closest = _point_segment_distance(visual, start, end)
    along_tol = max(height, 4.0, min(length * 0.12, 12.0))
    perp_tol = max(height * 2.5, 8.0)
    outside = t < -0.08 or t > 1.08
    off_center = abs(along) > along_tol
    pulled_away = abs(perp) > perp_tol
    if outside or off_center or pulled_away:
        return visual
    return None


def _projected_length(
    p1: tuple[float, float],
    p2: tuple[float, float],
    dim_unit: tuple[float, float],
) -> float:
    return abs((p2[0] - p1[0]) * dim_unit[0] + (p2[1] - p1[1]) * dim_unit[1])


def _values_match(actual: float, expected: float, *, abs_tol: float = VALUE_ABS_TOLERANCE) -> bool:
    return abs(actual - expected) <= max(abs_tol, abs(expected) * VALUE_REL_TOLERANCE)


def _measurement_factor(displayed: float, measurement: float) -> float:
    if measurement <= 1e-9:
        return 1.0
    if _values_match(displayed, measurement):
        return 1.0
    return displayed / measurement


def _cad_dimstyle_name(mode: str) -> str:
    if mode == MODE_ARROW:
        return CAD_DIMSTYLE_ARROW
    if mode == MODE_DOT:
        return CAD_DIMSTYLE_DOT
    return CAD_DIMSTYLE_TICK


def _ensure_cad_dimstyle(doc: Any, entity: dict[str, Any], text_style: str) -> str:
    name = _cad_dimstyle_name(str(entity.get("mode") or ""))
    try:
        existing = {str(item.dxf.name) for item in doc.dimstyles}
    except Exception:
        existing = set()
    if name not in existing:
        duplicated = False
        for base in ("Standard", "STANDARD", "EZDXF"):
            if base in existing:
                try:
                    doc.dimstyles.duplicate_entry(base, name)
                    duplicated = True
                    break
                except Exception:
                    continue
        if not duplicated:
            try:
                doc.dimstyles.new(name)
            except Exception:
                return "Standard"
    try:
        style = doc.dimstyles.get(name)
    except Exception:
        return "Standard"
    baked = {
        "dimtad": 1,
        "dimtih": 0,
        "dimtoh": 0,
        "dimjust": 0,
        "dimtix": 1,
        "dimtofl": 1,
        "dimtmove": 0,
        "dimtxsty": text_style,
        "dimexe": float(entity.get("dimexe", EXTENSION_BEYOND_MM) or EXTENSION_BEYOND_MM),
        "dimexo": float(entity.get("dimexo", 0.0) or 0.0),
        "dimasz": float(entity.get("dimasz", 2.5) or 2.5),
        "dimtsz": float(entity.get("dimtsz", 0.0) or 0.0),
        "dimblk": str(entity.get("dimblk", "") or ""),
        "dimblk1": str(entity.get("dimblk", "") or ""),
        "dimblk2": str(entity.get("dimblk", "") or ""),
        "dimscale": 1.0,
        "dimdsep": DIM_DECIMAL_SEPARATOR,
    }
    if str(entity.get("mode") or "") == MODE_ARROW:
        baked["dimtsz"] = 0.0
        baked["dimblk"] = CAD_ARROW_ARROW
        baked["dimblk1"] = CAD_ARROW_ARROW
        baked["dimblk2"] = CAD_ARROW_ARROW
    elif str(entity.get("mode") or "") == MODE_TICK45:
        baked["dimtsz"] = 0.0
        baked["dimblk"] = CAD_TICK45_ARROW
        baked["dimblk1"] = CAD_TICK45_ARROW
        baked["dimblk2"] = CAD_TICK45_ARROW
    elif str(entity.get("mode") or "") == MODE_DOT:
        baked["dimtsz"] = 0.0
        baked["dimblk"] = CAD_DOT_ARROW
        baked["dimblk1"] = CAD_DOT_ARROW
        baked["dimblk2"] = CAD_DOT_ARROW
    for key, value in baked.items():
        try:
            style.dxf.set(key, value)
        except Exception:
            try:
                setattr(style.dxf, key, value)
            except Exception:
                pass
    return name


def _decimal_places(number_text: str) -> int:
    if "." in number_text:
        return len(number_text.split(".", 1)[1])
    return 0


def _farther_point(
    start: tuple[float, float],
    end: tuple[float, float],
    center: tuple[float, float],
) -> tuple[float, float]:
    if _distance(start, center) >= _distance(end, center):
        return start
    return end


def _segment_meet_point(
    a1: tuple[float, float],
    a2: tuple[float, float],
    b1: tuple[float, float],
    b2: tuple[float, float],
) -> tuple[float, float] | None:
    for point in (a1, a2):
        dist, t, closest = _point_segment_distance(point, b1, b2)
        if dist <= MEET_TOLERANCE_MM * 2.0 and -0.02 <= t <= 1.02:
            return closest
    for point in (b1, b2):
        dist, t, closest = _point_segment_distance(point, a1, a2)
        if dist <= MEET_TOLERANCE_MM * 2.0 and -0.02 <= t <= 1.02:
            return closest
    return None


def _as_point(value: Any) -> tuple[float, float]:
    return (float(value[0]), float(value[1]))


def _aci_color(value: Any) -> int | None:
    try:
        color = int(value)
    except (TypeError, ValueError):
        return None
    if color < 0 or color > 256 or color == 256:
        return None
    return color


def _dim_override(entity: dict[str, Any], text_style: str) -> dict[str, Any]:
    color = _aci_color(entity.get("color")) or 256
    text_color = _aci_color(entity.get("text_color")) or color
    mode = str(entity.get("mode") or "")
    if mode == MODE_ARROW:
        dimtsz = 0.0
        dimblk = CAD_ARROW_ARROW
    elif mode == MODE_TICK45:
        dimtsz = 0.0
        dimblk = CAD_TICK45_ARROW
    elif mode == MODE_DOT:
        dimtsz = 0.0
        dimblk = CAD_DOT_ARROW
    else:
        dimtsz = float(entity.get("dimtsz", 0.0) or 0.0)
        dimblk = str(entity.get("dimblk", "") or "")
    override: dict[str, Any] = {
        "dimtxt": float(entity.get("text_height", 2.5) or 2.5),
        "dimgap": float(entity.get("text_gap", 1.0) or 1.0),
        "dimexe": float(entity.get("dimexe", EXTENSION_BEYOND_MM) or EXTENSION_BEYOND_MM),
        "dimexo": float(entity.get("dimexo", 0.0) or 0.0),
        "dimtad": int(entity.get("dimtad", 1) or 1),
        "dimdec": int(entity.get("dimdec", 0) or 0),
        "dimlfac": float(entity.get("dimlfac", 1.0) or 1.0),
        "dimdsep": DIM_DECIMAL_SEPARATOR,
        "dimscale": 1.0,
        "dimtih": 0,
        "dimtoh": 0,
        "dimjust": 0,
        "dimtix": 1,
        "dimtofl": 1,
        "dimtmove": 2 if entity.get("user_location") is not None else 0,
        "dimtxsty": text_style,
        "dimasz": float(entity.get("dimasz", 2.5) or 2.5),
        "dimtsz": dimtsz,
        "dimblk": dimblk,
        "dimblk1": dimblk,
        "dimblk2": dimblk,
        "dimclrd": color,
        "dimclre": color,
        "dimclrt": text_color,
    }
    dimpost = str(entity.get("dimpost", "") or "")
    if dimpost:
        override["dimpost"] = dimpost
    return override
