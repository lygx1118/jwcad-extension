from __future__ import annotations

import copy
import math
from typing import Any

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
    parse_tick_color,
    parse_tick_length,
    parse_tick_width,
)

# 箭头参数（图纸单位，通常为毫米）
ARROW_LENGTH_MM = 3.0
ARROW_EDGE_ANGLE_DEG = 5.0
ENDPOINT_TOLERANCE_MM = 0.05
EXTENSION_SEARCH_RADIUS_MM = 50.0
PARALLEL_DOT_THRESHOLD = 0.34
DEFAULT_TICK_LINE_COLOR = 4
DEFAULT_ARROW_LINE_COLOR = 4


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _quantize(value: float, step: float) -> int:
    return int(round(value / step))


def _position_key(x: float, y: float, tolerance: float) -> tuple[int, int]:
    return (_quantize(x, tolerance), _quantize(y, tolerance))


def _unit_vector(direction: tuple[float, float]) -> tuple[float, float] | None:
    norm = math.hypot(direction[0], direction[1])
    if norm <= 1e-12:
        return None
    return (direction[0] / norm, direction[1] / norm)


def _point_segment_distance(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> tuple[float, float, tuple[float, float]]:
    px, py = point
    ax, ay = start
    bx, by = end
    vx, vy = bx - ax, by - ay
    length_sq = vx * vx + vy * vy
    if length_sq <= 1e-12:
        return _distance(point, start), 0.0, start
    t = ((px - ax) * vx + (py - ay) * vy) / length_sq
    t = max(0.0, min(1.0, t))
    closest = (ax + t * vx, ay + t * vy)
    return _distance(point, closest), t, closest


def _marker_positions(entity: dict[str, Any]) -> list[tuple[float, float]]:
    entity_type = str(entity.get("type", "")).upper()
    if entity_type == "POINT":
        return [(float(entity["x"]), float(entity["y"]))]
    return []


def _entity_pen_color(entity: dict[str, Any]) -> int | None:
    pen_color = entity.get("pen_color")
    if pen_color is None:
        return None
    try:
        value = int(pen_color)
    except (TypeError, ValueError):
        return None
    if 1 <= value <= 9:
        return value
    return None


def _entity_pen_style(entity: dict[str, Any]) -> int | None:
    pen_style = entity.get("pen_style")
    if pen_style is None:
        return None
    try:
        return int(pen_style)
    except (TypeError, ValueError):
        return None


def _entity_jww_layer(entity: dict[str, Any]) -> int | None:
    jww_layer = entity.get("jww_layer")
    if jww_layer is None:
        return None
    try:
        return int(jww_layer)
    except (TypeError, ValueError):
        return None


def _matches_optional_int_filter(value: int | None, filter_text: str) -> bool:
    text = str(filter_text or "").strip()
    if not text:
        return True
    if value is None:
        return False
    return value == int(text)


def _matches_dimension_line_attrs(entity: dict[str, Any], settings: DimensionSettings) -> bool:
    return (
        _matches_optional_int_filter(_entity_jww_layer(entity), settings.line_ly)
        and _matches_optional_int_filter(_entity_pen_color(entity), settings.line_lc)
        and _matches_optional_int_filter(_entity_pen_style(entity), settings.line_lt)
    )


def _is_dimension_endpoint_point(entity: dict[str, Any], settings: DimensionSettings) -> bool:
    if str(entity.get("type", "")).upper() != "POINT":
        return False
    if not _marker_positions(entity):
        return False
    return _matches_optional_int_filter(_entity_pen_color(entity), settings.point_pt)


def _line_endpoints(line: dict[str, Any]) -> tuple[tuple[float, float], tuple[float, float]]:
    entity_type = str(line.get("type", "")).upper()
    if entity_type == "LWPOLYLINE":
        points = [
            (float(point["x"]), float(point["y"]))
            for point in line.get("points", [])
            if isinstance(point, dict) and "x" in point and "y" in point
        ]
        if len(points) < 2:
            raise ValueError("polyline has fewer than 2 points")
        return points[0], points[-1]
    return (
        (float(line["x1"]), float(line["y1"])),
        (float(line["x2"]), float(line["y2"])),
    )


def _is_dimension_segment_geometry(entity: dict[str, Any]) -> bool:
    entity_type = str(entity.get("type", "")).upper()
    if entity_type == "LINE":
        return True
    if entity_type != "LWPOLYLINE" or bool(entity.get("closed")):
        return False
    vertices = _polyline_vertices(entity)
    if len(vertices) != 2:
        return False
    try:
        bulge = float(vertices[0].get("bulge", 0.0) or 0.0)
    except (TypeError, ValueError):
        bulge = 0.0
    return abs(bulge) <= 1e-9


def _is_dimension_arc_geometry(entity: dict[str, Any]) -> bool:
    entity_type = str(entity.get("type", "")).upper()
    if entity_type == "ARC":
        return True
    if entity_type != "LWPOLYLINE" or bool(entity.get("closed")):
        return False
    vertices = _polyline_vertices(entity)
    if len(vertices) < 2:
        return False
    return any(abs(float(point.get("bulge", 0.0) or 0.0)) > 1e-9 for point in vertices[:-1])


def _rotate_vec(vec: tuple[float, float], angle: float) -> tuple[float, float]:
    cosine = math.cos(angle)
    sine = math.sin(angle)
    return (vec[0] * cosine - vec[1] * sine, vec[0] * sine + vec[1] * cosine)


def _polyline_vertices(entity: dict[str, Any]) -> list[dict[str, Any]]:
    points = entity.get("points", [])
    if not isinstance(points, list):
        return []
    return [
        point
        for point in points
        if isinstance(point, dict) and "x" in point and "y" in point
    ]


def _is_cyan_dimension_arc(entity: dict[str, Any], settings: DimensionSettings) -> bool:
    if not _is_dimension_arc_geometry(entity):
        return False
    return _matches_dimension_line_attrs(entity, settings)


def _is_cyan_dimension_segment(entity: dict[str, Any], settings: DimensionSettings) -> bool:
    if not _is_dimension_segment_geometry(entity):
        return False
    return _matches_dimension_line_attrs(entity, settings)


def _arc_endpoints_from_arc(entity: dict[str, Any]) -> tuple[tuple[float, float], tuple[float, float]] | None:
    try:
        cx = float(entity["center_x"])
        cy = float(entity["center_y"])
        radius = abs(float(entity["radius"]))
        start = math.radians(float(entity["start_angle"]))
        end = math.radians(float(entity["end_angle"]))
    except (KeyError, TypeError, ValueError):
        return None
    if radius <= 1e-12:
        return None
    return (
        (cx + radius * math.cos(start), cy + radius * math.sin(start)),
        (cx + radius * math.cos(end), cy + radius * math.sin(end)),
    )


def _arc_length_and_tangents(
    entity: dict[str, Any],
) -> tuple[float, tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]] | None:
    entity_type = str(entity.get("type", "")).upper()
    if entity_type == "ARC":
        try:
            cx = float(entity["center_x"])
            cy = float(entity["center_y"])
            radius = abs(float(entity["radius"]))
            start = math.radians(float(entity["start_angle"]))
            end = math.radians(float(entity["end_angle"]))
        except (KeyError, TypeError, ValueError):
            return None
        if radius <= 1e-12:
            return None
        sweep = end - start
        while sweep <= 0:
            sweep += math.tau
        start_pt = (cx + radius * math.cos(start), cy + radius * math.sin(start))
        end_pt = (cx + radius * math.cos(end), cy + radius * math.sin(end))
        start_tangent = (-math.sin(start), math.cos(start))
        end_tangent = (-math.sin(end), math.cos(end))
        return radius * sweep, start_pt, end_pt, start_tangent, end_tangent

    vertices = _polyline_vertices(entity)
    if len(vertices) < 2:
        return None
    start_pt = (float(vertices[0]["x"]), float(vertices[0]["y"]))
    end_pt = (float(vertices[-1]["x"]), float(vertices[-1]["y"]))
    total = 0.0
    start_tangent: tuple[float, float] | None = None
    end_tangent: tuple[float, float] | None = None
    for index in range(len(vertices) - 1):
        p1 = (float(vertices[index]["x"]), float(vertices[index]["y"]))
        p2 = (float(vertices[index + 1]["x"]), float(vertices[index + 1]["y"]))
        try:
            bulge = float(vertices[index].get("bulge", 0.0) or 0.0)
        except (TypeError, ValueError):
            bulge = 0.0
        chord = (p2[0] - p1[0], p2[1] - p1[1])
        chord_len = math.hypot(chord[0], chord[1])
        if chord_len <= 1e-12:
            continue
        if abs(bulge) <= 1e-12:
            total += chord_len
            tangent = (chord[0] / chord_len, chord[1] / chord_len)
        else:
            theta = 4.0 * math.atan(abs(bulge))
            radius = chord_len / (2.0 * math.sin(theta / 2.0))
            total += abs(theta * radius)
            rotate = 2.0 * math.atan(bulge)
            tangent_start = _unit_vector(_rotate_vec(chord, -rotate))
            tangent_end = _unit_vector(_rotate_vec(chord, rotate))
            tangent = tangent_start or (chord[0] / chord_len, chord[1] / chord_len)
            if start_tangent is None and tangent_start is not None:
                start_tangent = tangent_start
            if tangent_end is not None:
                end_tangent = tangent_end
            continue
        if start_tangent is None:
            start_tangent = tangent
        end_tangent = tangent
    if start_tangent is None or end_tangent is None or total <= 1e-12:
        return None
    return total, start_pt, end_pt, start_tangent, end_tangent


def _arrow_placements_for_arc(
    start: tuple[float, float],
    end: tuple[float, float],
    start_tangent: tuple[float, float],
    end_tangent: tuple[float, float],
    *,
    arc_length: float,
    arrow_length: float,
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    start_dir = _unit_vector(start_tangent)
    end_dir = _unit_vector(end_tangent)
    if start_dir is None or end_dir is None:
        return []
    # Same rule as linear dims: inside along the arc when two arrows fit,
    # otherwise flip to the extension-line outside.
    if arc_length < 2.0 * arrow_length:
        return [
            (start, start_dir),
            (end, (-end_dir[0], -end_dir[1])),
        ]
    return [
        (start, (-start_dir[0], -start_dir[1])),
        (end, end_dir),
    ]



def _line_unit_vector(line: dict[str, Any]) -> tuple[float, float] | None:
    start, end = _line_endpoints(line)
    return _unit_vector((end[0] - start[0], end[1] - start[1]))


def _folded_line_angle(start: tuple[float, float], end: tuple[float, float]) -> float:
    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    if angle > math.pi / 2:
        angle -= math.pi
    elif angle <= -math.pi / 2:
        angle += math.pi
    return angle


def tick_angle_rad(start: tuple[float, float], end: tuple[float, float]) -> float:
    """Return the tick direction: always 45 degrees from the dimension line.

    Uses dimension-line angle plus 45 deg, so a horizontal line gets a
    lower-left to upper-right tick, and a vertical line gets upper-left to
    lower-right. Tilted dimension lines keep the same 45 deg included angle.
    """
    return _folded_line_angle(start, end) + math.radians(45.0)


def tick_angle_from_tangent(tangent: tuple[float, float]) -> float:
    """45 degrees from the arc tangent at an angular-dimension endpoint."""
    unit = _unit_vector(tangent)
    if unit is None:
        return math.radians(45.0)
    return _folded_line_angle((0.0, 0.0), unit) + math.radians(45.0)


def _build_tick_entity_with_angle(
    center: tuple[float, float],
    angle: float,
    *,
    layer: str,
    color: int,
    length: float,
    width: float,
) -> dict[str, Any]:
    half = length / 2.0
    dx = math.cos(angle) * half
    dy = math.sin(angle) * half
    x1, y1 = center[0] - dx, center[1] - dy
    x2, y2 = center[0] + dx, center[1] + dy
    if width > 0:
        return {
            "type": "LWPOLYLINE",
            "layer": layer,
            "color": color,
            "line_type": "CONTINUOUS",
            "points": [{"x": x1, "y": y1}, {"x": x2, "y": y2}],
            "constant_width": width,
        }
    return {
        "type": "LINE",
        "layer": layer,
        "color": color,
        "line_type": "CONTINUOUS",
        "x1": x1,
        "y1": y1,
        "x2": x2,
        "y2": y2,
    }


def _build_dot_entity(
    center: tuple[float, float],
    *,
    layer: str,
    color: int,
    diameter: float,
) -> dict[str, Any]:
    return {
        "type": "SOLID_DISK",
        "layer": layer,
        "color": color,
        "line_type": "CONTINUOUS",
        "x": center[0],
        "y": center[1],
        "diameter": diameter,
    }


def _build_tick_entity(
    center: tuple[float, float],
    dim_start: tuple[float, float],
    dim_end: tuple[float, float],
    *,
    layer: str,
    color: int,
    length: float,
    width: float,
) -> dict[str, Any]:
    return _build_tick_entity_with_angle(
        center,
        tick_angle_rad(dim_start, dim_end),
        layer=layer,
        color=color,
        length=length,
        width=width,
    )


def _build_arrow_solid(
    tip: tuple[float, float],
    direction: tuple[float, float],
    *,
    layer: str,
    color: int,
    length: float,
    edge_angle_deg: float,
) -> dict[str, Any]:
    unit = _unit_vector(direction)
    if unit is None:
        raise ValueError("arrow direction is zero")
    ux, uy = unit
    half_width = length * math.tan(math.radians(edge_angle_deg))
    base = (tip[0] - ux * length, tip[1] - uy * length)
    px, py = -uy, ux
    corner_a = (base[0] + px * half_width, base[1] + py * half_width)
    corner_b = (base[0] - px * half_width, base[1] - py * half_width)
    return {
        "type": "SOLID",
        "layer": layer,
        "color": color,
        "line_type": "CONTINUOUS",
        "x1": tip[0],
        "y1": tip[1],
        "x2": corner_a[0],
        "y2": corner_a[1],
        "x3": corner_b[0],
        "y3": corner_b[1],
        "x4": corner_b[0],
        "y4": corner_b[1],
    }


def _arrow_placements_for_segment(
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    arrow_length: float,
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    unit = _unit_vector((end[0] - start[0], end[1] - start[1]))
    if unit is None:
        return []
    ux, uy = unit
    # Two arrows need 2 * arrow_length along the dimension line.
    # If they would overlap, flip both arrows outside the extension lines.
    if _distance(start, end) < 2.0 * arrow_length:
        return [
            (start, (ux, uy)),
            (end, (-ux, -uy)),
        ]
    return [
        (start, (-ux, -uy)),
        (end, (ux, uy)),
    ]


def _index_endpoint_points(
    entities: list[dict[str, Any]],
    settings: DimensionSettings,
    tolerance: float,
) -> dict[tuple[int, int], list[int]]:
    key_to_indices: dict[tuple[int, int], list[int]] = {}
    for index, entity in enumerate(entities):
        if not _is_dimension_endpoint_point(entity, settings):
            continue
        for x, y in _marker_positions(entity):
            key = _position_key(x, y, tolerance)
            key_to_indices.setdefault(key, []).append(index)
    return key_to_indices


def _has_endpoint_point_at(
    point: tuple[float, float],
    key_to_indices: dict[tuple[int, int], list[int]],
    tolerance: float,
) -> bool:
    return _position_key(point[0], point[1], tolerance) in key_to_indices


def _is_dimension_line(
    line: dict[str, Any],
    key_to_indices: dict[tuple[int, int], list[int]],
    tolerance: float,
) -> bool:
    start, end = _line_endpoints(line)
    if _distance(start, end) <= tolerance:
        return False
    return (
        _has_endpoint_point_at(start, key_to_indices, tolerance)
        and _has_endpoint_point_at(end, key_to_indices, tolerance)
    )


def _is_dimension_arc(
    entity: dict[str, Any],
    key_to_indices: dict[tuple[int, int], list[int]],
    tolerance: float,
) -> bool:
    info = _arc_length_and_tangents(entity)
    if info is None:
        return False
    arc_length, start, end, _start_tangent, _end_tangent = info
    if arc_length <= tolerance:
        return False
    return (
        _has_endpoint_point_at(start, key_to_indices, tolerance)
        and _has_endpoint_point_at(end, key_to_indices, tolerance)
    )


def _consume_endpoint_markers(
    points: tuple[tuple[float, float], tuple[float, float]],
    key_to_indices: dict[tuple[int, int], list[int]],
    consumed: set[int],
    tolerance: float,
) -> None:
    for point in points:
        for marker_index in key_to_indices.get(
            _position_key(point[0], point[1], tolerance),
            [],
        ):
            consumed.add(marker_index)


def _direction_along_extension(
    tip: tuple[float, float],
    extension_start: tuple[float, float],
    extension_end: tuple[float, float],
    other_dim_endpoint: tuple[float, float],
) -> tuple[float, float] | None:
    distance, _t, closest = _point_segment_distance(
        tip,
        extension_start,
        extension_end,
    )
    if distance > 1e-6:
        return _unit_vector((closest[0] - tip[0], closest[1] - tip[1]))

    start_dist = _distance(extension_start, other_dim_endpoint)
    end_dist = _distance(extension_end, other_dim_endpoint)
    far_end = extension_end if end_dist >= start_dist else extension_start
    return _unit_vector((far_end[0] - tip[0], far_end[1] - tip[1]))


def _extension_candidate_score(
    distance: float,
    *,
    same_layer: bool,
    same_color: bool,
    line_length: float,
) -> float:
    score = distance
    if not same_layer:
        score += 5.0
    if not same_color:
        score += 2.0
    if line_length < 2.0:
        score += 5.0
    return score


def _find_extension_arrow_direction(
    tip: tuple[float, float],
    other_dim_endpoint: tuple[float, float],
    dim_unit: tuple[float, float],
    entities: list[dict[str, Any]],
    *,
    dim_entity: dict[str, Any],
    layer: str,
    search_radius: float,
) -> tuple[float, float] | None:
    best_direction: tuple[float, float] | None = None
    best_score = float("inf")

    for entity in entities:
        if entity is dim_entity:
            continue
        if str(entity.get("type", "")).upper() != "LINE":
            continue

        line_unit = _line_unit_vector(entity)
        if line_unit is None:
            continue
        if abs(line_unit[0] * dim_unit[0] + line_unit[1] * dim_unit[1]) > PARALLEL_DOT_THRESHOLD:
            continue

        extension_start, extension_end = _line_endpoints(entity)
        distance, _t, _closest = _point_segment_distance(
            tip,
            extension_start,
            extension_end,
        )
        if distance > search_radius:
            continue

        direction = _direction_along_extension(
            tip,
            extension_start,
            extension_end,
            other_dim_endpoint,
        )
        if direction is None:
            continue

        line_length = _distance(extension_start, extension_end)
        score = _extension_candidate_score(
            distance,
            same_layer=str(entity.get("layer", "")) == layer,
            same_color=_entity_pen_color(entity) == _entity_pen_color(dim_entity),
            line_length=line_length,
        )
        if score < best_score:
            best_score = score
            best_direction = direction

    return best_direction


def _fallback_extension_direction(
    tip: tuple[float, float],
    dim_unit: tuple[float, float],
    entities: list[dict[str, Any]],
    *,
    dim_entity: dict[str, Any],
    search_radius: float,
) -> tuple[float, float]:
    perp_a = (-dim_unit[1], dim_unit[0])
    perp_b = (dim_unit[1], -dim_unit[0])
    best_direction = perp_a
    best_score = -1.0
    for perp in (perp_a, perp_b):
        support = 0.0
        for entity in entities:
            if entity is dim_entity or str(entity.get("type", "")).upper() != "LINE":
                continue
            line_unit = _line_unit_vector(entity)
            if line_unit is None:
                continue
            if abs(line_unit[0] * dim_unit[0] + line_unit[1] * dim_unit[1]) > PARALLEL_DOT_THRESHOLD:
                continue
            extension_start, extension_end = _line_endpoints(entity)
            distance, _t, closest = _point_segment_distance(
                tip,
                extension_start,
                extension_end,
            )
            if distance > search_radius:
                continue
            toward = _unit_vector((closest[0] - tip[0], closest[1] - tip[1]))
            if toward is None:
                continue
            if toward[0] * perp[0] + toward[1] * perp[1] > 0.0:
                support += _distance(extension_start, extension_end)
        if support > best_score:
            best_score = support
            best_direction = perp
    return best_direction


def _arrow_direction_for_endpoint(
    tip: tuple[float, float],
    other_dim_endpoint: tuple[float, float],
    dim_entity: dict[str, Any],
    entities: list[dict[str, Any]],
    *,
    search_radius: float,
) -> tuple[float, float]:
    dim_unit = _line_unit_vector(dim_entity)
    if dim_unit is None:
        raise ValueError("dimension line has zero length")
    layer = str(dim_entity.get("layer", "0") or "0")

    direction = _find_extension_arrow_direction(
        tip,
        other_dim_endpoint,
        dim_unit,
        entities,
        dim_entity=dim_entity,
        layer=layer,
        search_radius=search_radius,
    )
    if direction is not None:
        return direction
    return _fallback_extension_direction(
        tip,
        dim_unit,
        entities,
        dim_entity=dim_entity,
        search_radius=search_radius,
    )


def apply_dimension_marks(
    entities: list[dict[str, Any]],
    settings: DimensionSettings | None = None,
    *,
    arrow_length: float = ARROW_LENGTH_MM,
    edge_angle_deg: float = ARROW_EDGE_ANGLE_DEG,
    tolerance: float = ENDPOINT_TOLERANCE_MM,
    extension_search_radius: float = EXTENSION_SEARCH_RADIUS_MM,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    cfg = settings if settings is not None else DimensionSettings(mode=MODE_ARROW)
    stats = {
        "dimension_lines": 0,
        "angular_dimension_arcs": 0,
        "arrows_added": 0,
        "ticks_added": 0,
        "dots_added": 0,
        "pink_markers_removed": 0,
    }
    key_to_indices = _index_endpoint_points(entities, cfg, tolerance)
    if not key_to_indices:
        return entities, stats

    use_arrows_for_linear = cfg.mode == MODE_ARROW
    use_dots = cfg.mode == MODE_DOT
    force_angular_arrows = bool(cfg.force_angular_arrows)
    use_arrows_for_angular = use_arrows_for_linear or force_angular_arrows
    tick_length = 0.0
    tick_width = 0.0
    tick_color = DEFAULT_TICK_LINE_COLOR
    arrow_color = DEFAULT_ARROW_LINE_COLOR
    arrow_len = arrow_length
    arrow_deg = edge_angle_deg
    dot_diameter = 1.0
    dot_color = DEFAULT_TICK_LINE_COLOR
    if use_arrows_for_linear or force_angular_arrows:
        arrow_color = parse_arrow_color(cfg.arrow_color)
        arrow_len = parse_arrow_length(cfg.arrow_length)
        arrow_deg = parse_arrow_angle(cfg.arrow_angle)
    if cfg.mode == MODE_TICK45:
        tick_length = parse_tick_length(cfg.tick_length)
        tick_width = parse_tick_width(cfg.tick_width)
        tick_color = parse_tick_color(cfg.tick_color)
    if use_dots:
        dot_diameter = parse_dot_diameter(cfg.dot_diameter)
        dot_color = parse_dot_color(cfg.dot_color)

    dim_segments: list[tuple[dict[str, Any], tuple[float, float], tuple[float, float]]] = []
    dim_arcs: list[dict[str, Any]] = []
    process_linear = True
    process_angular = True
    if process_linear or process_angular:
        for entity in entities:
            if process_linear and _is_cyan_dimension_segment(entity, cfg) and _is_dimension_line(
                entity, key_to_indices, tolerance
            ):
                start, end = _line_endpoints(entity)
                dim_segments.append((entity, start, end))
            elif process_angular and _is_cyan_dimension_arc(entity, cfg) and _is_dimension_arc(
                entity, key_to_indices, tolerance
            ):
                dim_arcs.append(entity)

    consumed_marker_indices: set[int] = set()
    added: list[dict[str, Any]] = []

    for entity, start, end in dim_segments:
        layer = str(entity.get("layer", "0") or "0")
        if use_arrows_for_linear:
            for tip, direction in _arrow_placements_for_segment(
                start,
                end,
                arrow_length=arrow_len,
            ):
                added.append(
                    _build_arrow_solid(
                        tip,
                        direction,
                        layer=layer,
                        color=arrow_color,
                        length=arrow_len,
                        edge_angle_deg=arrow_deg,
                    )
                )
                stats["arrows_added"] += 1
        elif use_dots:
            for point in (start, end):
                added.append(
                    _build_dot_entity(
                        point,
                        layer=layer,
                        color=dot_color,
                        diameter=dot_diameter,
                    )
                )
                stats["dots_added"] += 1
        else:
            added.append(
                _build_tick_entity(
                    start,
                    start,
                    end,
                    layer=layer,
                    color=tick_color,
                    length=tick_length,
                    width=tick_width,
                )
            )
            added.append(
                _build_tick_entity(
                    end,
                    start,
                    end,
                    layer=layer,
                    color=tick_color,
                    length=tick_length,
                    width=tick_width,
                )
            )
            stats["ticks_added"] += 2

        stats["dimension_lines"] += 1
        _consume_endpoint_markers(
            (start, end),
            key_to_indices,
            consumed_marker_indices,
            tolerance,
        )

    for entity in dim_arcs:
        info = _arc_length_and_tangents(entity)
        if info is None:
            continue
        arc_length, start, end, start_tangent, end_tangent = info
        layer = str(entity.get("layer", "0") or "0")
        if use_arrows_for_angular:
            for tip, direction in _arrow_placements_for_arc(
                start,
                end,
                start_tangent,
                end_tangent,
                arc_length=arc_length,
                arrow_length=arrow_len,
            ):
                added.append(
                    _build_arrow_solid(
                        tip,
                        direction,
                        layer=layer,
                        color=arrow_color,
                        length=arrow_len,
                        edge_angle_deg=arrow_deg,
                    )
                )
                stats["arrows_added"] += 1
        elif use_dots:
            for point in (start, end):
                added.append(
                    _build_dot_entity(
                        point,
                        layer=layer,
                        color=dot_color,
                        diameter=dot_diameter,
                    )
                )
                stats["dots_added"] += 1
        else:
            for point, tangent in ((start, start_tangent), (end, end_tangent)):
                added.append(
                    _build_tick_entity_with_angle(
                        point,
                        tick_angle_from_tangent(tangent),
                        layer=layer,
                        color=tick_color,
                        length=tick_length,
                        width=tick_width,
                    )
                )
                stats["ticks_added"] += 1
        stats["angular_dimension_arcs"] += 1
        _consume_endpoint_markers(
            (start, end),
            key_to_indices,
            consumed_marker_indices,
            tolerance,
        )

    if not added:
        return entities, stats

    output_entities: list[dict[str, Any]] = []
    for index, entity in enumerate(entities):
        if index in consumed_marker_indices:
            stats["pink_markers_removed"] += 1
            continue
        output_entities.append(copy.deepcopy(entity))

    output_entities.extend(added)
    return output_entities, stats


def apply_dimension_arrows(
    entities: list[dict[str, Any]],
    **kwargs: Any,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    return apply_dimension_marks(
        entities,
        DimensionSettings(mode=MODE_ARROW),
        **kwargs,
    )
