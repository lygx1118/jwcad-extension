from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ezjww import is_jww_file, read_document, readfile

from jww_to_dwg.text_encoding import collect_jww_byte_repairs, repair_jww_object_strings


LogCallback = Callable[[str], None]
StageProgressCallback = Callable[[int, int, str], None]

# Only explode block INSERTs when the JWW file actually references blocks.
# Unconditional explode tessellates every ARC into short LINE segments, which
# breaks pen_color matching and arc width thickening.
MAX_BLOCK_NESTING = 32


@dataclass
class JwwDocument:
    source_path: Path
    layers: list[dict[str, Any]]
    entities: list[dict[str, Any]]
    unsupported_entities: list[Any] = field(default_factory=list)
    raw_entities: list[dict[str, Any]] = field(default_factory=list)
    byte_repairs: dict[str, str] = field(default_factory=dict)
    file_bytes: bytes = b""

    def stats(self) -> dict[str, Any]:
        by_type: dict[str, int] = {}
        for entity in self.entities:
            entity_type = str(entity.get("type", "UNKNOWN")).upper()
            by_type[entity_type] = by_type.get(entity_type, 0) + 1
        return {
            "entity_count": len(self.entities),
            "by_type": by_type,
            "layer_count": len(self.layers),
            "unsupported_count": len(self.unsupported_entities),
        }


def _coord_key(*values: Any, precision: int = 4) -> tuple[float, ...]:
    return tuple(round(float(value), precision) for value in values)


def _line_coord_key(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    precision: int = 4,
) -> tuple[float, float, float, float]:
    point_a = (round(float(x1), precision), round(float(y1), precision))
    point_b = (round(float(x2), precision), round(float(y2), precision))
    if point_a > point_b:
        point_a, point_b = point_b, point_a
    return point_a[0], point_a[1], point_b[0], point_b[1]


def _jww_has_block_references(jww_document: dict[str, Any]) -> bool:
    block_defs = jww_document.get("block_defs")
    if isinstance(block_defs, list):
        for block in block_defs:
            if isinstance(block, dict) and block.get("entities"):
                return True
    for entity in jww_document.get("entities", []):
        if isinstance(entity, dict) and str(entity.get("type", "")).upper() == "BLOCK":
            return True
    return False


def _pen_from_base(entity: dict[str, Any]) -> tuple[int, int | None, int | None] | None:
    base = entity.get("base")
    if not isinstance(base, dict):
        return None
    try:
        pen_color = int(base.get("pen_color", 0))
    except (TypeError, ValueError):
        return None
    if pen_color < 1 or pen_color > 9:
        return None
    try:
        pen_style = int(base.get("pen_style"))
    except (TypeError, ValueError):
        pen_style = None
    try:
        jww_layer = int(base.get("layer"))
    except (TypeError, ValueError):
        jww_layer = None
    return pen_color, pen_style, jww_layer


def _jww_span_radians(start_rad: float, arc_rad: float) -> tuple[float, float, float]:
    sweep = float(arc_rad)
    if sweep < 0.0:
        span_start = start_rad + sweep
        span_end = start_rad
    else:
        span_start = start_rad
        span_end = start_rad + sweep
    return span_start, span_end, sweep


def _arc_dxf_span_degrees_from_raw(start_rad: float, arc_rad: float) -> tuple[float, float]:
    """Untilted JWW span degrees, matching ezjww's circular-arc DXF export."""
    span_start, span_end, _ = _jww_span_radians(start_rad, arc_rad)
    return math.degrees(span_start) % 360.0, math.degrees(span_end) % 360.0


def jww_raw_arc_to_dxf_span_degrees(
    start_rad: float,
    arc_rad: float,
    *,
    tilt_rad: float = 0.0,
    center_x: float = 0.0,
    center_y: float = 0.0,
) -> tuple[float, float]:
    """Convert JWW binary arc angles (radians) to DXF CCW span in degrees.

    JWW stores start/sweep in the local axis given by ``tilt_angle``. ezjww
    exports circular arcs (flatness=1) without applying that tilt, so DXF
    start/end must be rotated by the same angle. ``center_x`` / ``center_y``
    are accepted for call-site compatibility and are not used.
    """
    del center_x, center_y
    span_start, span_end, _ = _jww_span_radians(start_rad, arc_rad)
    tilt = float(tilt_rad)
    return (
        math.degrees(span_start + tilt) % 360.0,
        math.degrees(span_end + tilt) % 360.0,
    )


def arc_dxf_ccw_sweep_radians(start_deg: float, end_deg: float) -> float:
    """CCW sweep in radians, matching DXF ARC / ezjww bbox semantics."""
    start = float(start_deg) % 360.0
    end = float(end_deg) % 360.0
    if end < start:
        end += 360.0
    return math.radians(end - start)


def _raw_entity_pen_key(entity: dict[str, Any]) -> tuple[Any, ...] | None:
    entity_type = str(entity.get("type", "")).upper()
    if entity_type == "LINE":
        return (
            "LINE",
            *_line_coord_key(
                entity.get("start_x", entity.get("x1", 0.0)),
                entity.get("start_y", entity.get("y1", 0.0)),
                entity.get("end_x", entity.get("x2", 0.0)),
                entity.get("end_y", entity.get("y2", 0.0)),
            ),
        )
    if entity_type == "CIRCLE" or (entity_type == "ARC" and bool(entity.get("is_full_circle"))):
        return (
            "CIRCLE",
            *_coord_key(
                entity.get("center_x", 0.0),
                entity.get("center_y", 0.0),
                entity.get("radius", 0.0),
            ),
        )
    if entity_type == "ARC":
        start_rad = float(entity.get("start_angle", 0.0))
        arc_rad = float(entity.get("arc_angle", 0.0))
        span_start_deg, span_end_deg = _arc_dxf_span_degrees_from_raw(start_rad, arc_rad)
        return (
            "ARC",
            *_coord_key(
                entity.get("center_x", 0.0),
                entity.get("center_y", 0.0),
                entity.get("radius", 0.0),
                span_start_deg,
                span_end_deg,
                precision=3,
            ),
        )
    if entity_type == "POINT":
        return (
            "POINT",
            *_coord_key(
                entity.get("x", entity.get("start_x", 0.0)),
                entity.get("y", entity.get("start_y", 0.0)),
            ),
        )
    if entity_type == "TEXT":
        return (
            "TEXT",
            *_coord_key(
                entity.get("x", entity.get("start_x", 0.0)),
                entity.get("y", entity.get("start_y", 0.0)),
            ),
            str(entity.get("content", "")),
            round(float(entity.get("size_y", entity.get("height", 0.0)) or 0.0), 4),
        )
    return None


def _dxf_entity_pen_key(entity: dict[str, Any]) -> tuple[Any, ...] | None:
    entity_type = str(entity.get("type", "")).upper()
    if entity_type == "LINE":
        return (
            "LINE",
            *_line_coord_key(
                entity.get("x1", 0.0),
                entity.get("y1", 0.0),
                entity.get("x2", 0.0),
                entity.get("y2", 0.0),
            ),
        )
    if entity_type == "CIRCLE":
        return (
            "CIRCLE",
            *_coord_key(
                entity.get("center_x", 0.0),
                entity.get("center_y", 0.0),
                entity.get("radius", 0.0),
            ),
        )
    if entity_type == "ARC":
        return (
            "ARC",
            *_coord_key(
                entity.get("center_x", 0.0),
                entity.get("center_y", 0.0),
                entity.get("radius", 0.0),
                entity.get("start_angle", 0.0),
                entity.get("end_angle", 0.0),
                precision=3,
            ),
        )
    if entity_type == "POINT":
        return (
            "POINT",
            *_coord_key(
                entity.get("x", 0.0),
                entity.get("y", 0.0),
            ),
        )
    if entity_type == "TEXT":
        return (
            "TEXT",
            *_coord_key(
                entity.get("x", 0.0),
                entity.get("y", 0.0),
            ),
            str(entity.get("content", "")),
            round(float(entity.get("height", 0.0) or 0.0), 4),
        )
    return None


def _raw_arc_attrs(entity: dict[str, Any]) -> tuple[float, float, float] | None:
    if str(entity.get("type", "")).upper() != "ARC":
        return None
    try:
        return (
            float(entity["start_angle"]),
            float(entity["arc_angle"]),
            float(entity.get("tilt_angle", 0.0) or 0.0),
        )
    except (KeyError, TypeError, ValueError):
        return None


def _collect_raw_arc_attrs(
    jww_document: dict[str, Any],
) -> dict[tuple[Any, ...], list[tuple[float, float, float]]]:
    index: dict[tuple[Any, ...], list[tuple[float, float, float]]] = {}

    def add_entity(entity: dict[str, Any]) -> None:
        attrs = _raw_arc_attrs(entity)
        key = _raw_entity_pen_key(entity)
        if attrs is None or key is None:
            return
        index.setdefault(key, []).append(attrs)

    for entity in jww_document.get("entities", []):
        add_entity(entity)
    for block in jww_document.get("block_defs", []):
        if not isinstance(block, dict):
            continue
        for entity in block.get("entities", []):
            add_entity(entity)
    return index


def _attach_arc_attrs(
    entities: list[dict[str, Any]],
    arc_index: dict[tuple[Any, ...], list[tuple[float, float, float]]],
) -> int:
    attached = 0
    for entity in entities:
        if str(entity.get("type", "")).upper() != "ARC":
            continue
        key = _dxf_entity_pen_key(entity)
        if key is None:
            continue
        attrs = arc_index.get(key)
        if not attrs:
            continue
        start_angle, arc_angle, tilt_angle = attrs.pop(0)
        entity["jww_start_angle"] = start_angle
        entity["jww_arc_angle"] = arc_angle
        entity["jww_tilt_angle"] = tilt_angle
        span_start_deg, span_end_deg = jww_raw_arc_to_dxf_span_degrees(
            start_angle,
            arc_angle,
            tilt_rad=tilt_angle,
        )
        entity["start_angle"] = span_start_deg
        entity["end_angle"] = span_end_deg
        attached += 1
    return attached


def _is_flattened_solid(raw_entity: dict[str, Any]) -> bool:
    try:
        return abs(abs(float(raw_entity.get("flatness", 1.0) or 1.0)) - 1.0) > 1e-9
    except (TypeError, ValueError):
        return False


def _circle_solid_sample_span(start: float, sweep: float, flatness: float) -> tuple[float, float]:
    """Parameter span for `_circle_solid_points`.

    Horizontal ellipses (flatness <= 1) keep JWW start/sweep.  When
    flatness > 1, `_circle_solid_points` swaps axes (tilt += pi/2), which
    equals sampling at ``θ - pi/2`` in JWW's ``(r cos θ, r f sin θ)``
    space, so the stored sweep is shifted by ``-pi/2``.
    """
    if abs(flatness) > 1.0:
        return start - math.pi / 2.0, start + sweep - math.pi / 2.0
    span_start, span_end, _ = _jww_span_radians(start, sweep)
    return span_start, span_end


def _circle_solid_points(
    raw_entity: dict[str, Any],
    start: float,
    end: float,
    count: int,
) -> list[tuple[float, float]] | None:
    try:
        center_x = float(raw_entity["center_x"])
        center_y = float(raw_entity["center_y"])
        radius = abs(float(raw_entity["radius"]))
        flatness = abs(float(raw_entity.get("flatness", 1.0) or 1.0)) or 1.0
        tilt = float(raw_entity.get("tilt_angle", 0.0) or 0.0)
    except (KeyError, TypeError, ValueError):
        return None
    if flatness > 1.0:
        radius *= flatness
        flatness = 1.0 / flatness
        tilt += math.pi / 2.0
    cos_tilt = math.cos(tilt)
    sin_tilt = math.sin(tilt)
    points: list[tuple[float, float]] = []
    for index in range(count + 1):
        angle = start + (end - start) * index / count
        local_x = radius * math.cos(angle)
        local_y = radius * flatness * math.sin(angle)
        points.append(
            (
                center_x + local_x * cos_tilt - local_y * sin_tilt,
                center_y + local_x * sin_tilt + local_y * cos_tilt,
            )
        )
    return points


def _arc_from_three_points(
    start: tuple[float, float],
    middle: tuple[float, float],
    end: tuple[float, float],
    template: dict[str, Any],
) -> dict[str, Any] | None:
    ax, ay = start
    bx, by = middle
    cx, cy = end
    determinant = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(determinant) <= 1e-10:
        return None
    a2 = ax * ax + ay * ay
    b2 = bx * bx + by * by
    c2 = cx * cx + cy * cy
    center_x = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / determinant
    center_y = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / determinant
    radius = math.hypot(ax - center_x, ay - center_y)
    if radius <= 1e-10 or not math.isfinite(radius):
        return None
    start_angle = math.degrees(math.atan2(ay - center_y, ax - center_x)) % 360.0
    middle_angle = math.degrees(math.atan2(by - center_y, bx - center_x)) % 360.0
    end_angle = math.degrees(math.atan2(cy - center_y, cx - center_x)) % 360.0

    def ccw_delta(first: float, last: float) -> float:
        return (last - first) % 360.0

    # Select the short circular span that passes through the middle point.
    if ccw_delta(start_angle, middle_angle) <= ccw_delta(start_angle, end_angle) + 1e-7:
        arc_start, arc_end = start_angle, end_angle
    else:
        arc_start, arc_end = end_angle, start_angle
    return {
        "type": "ARC",
        "layer": template.get("layer", "0"),
        "color": template.get("color", 256),
        "line_type": template.get("line_type", "CONTINUOUS"),
        "center_x": center_x,
        "center_y": center_y,
        "radius": radius,
        "start_angle": arc_start,
        "end_angle": arc_end,
    }


def _arc_endpoint(entity: dict[str, Any], angle_key: str) -> tuple[float, float]:
    angle = math.radians(float(entity.get(angle_key, 0.0) or 0.0))
    radius = abs(float(entity.get("radius", 0.0) or 0.0))
    return (
        float(entity.get("center_x", 0.0) or 0.0) + radius * math.cos(angle),
        float(entity.get("center_y", 0.0) or 0.0) + radius * math.sin(angle),
    )


def _cloud_join_arc(
    previous: dict[str, Any],
    current: dict[str, Any],
    raw_previous: dict[str, Any],
    raw_current: dict[str, Any],
) -> dict[str, Any] | None:
    """Close a small numerical break between two consecutive cloud lobes."""
    end = _arc_endpoint(previous, "end_angle")
    start = _arc_endpoint(current, "start_angle")
    gap = math.dist(end, start)
    try:
        radius = max(abs(float(raw_previous["radius"])), abs(float(raw_current["radius"])))
    except (KeyError, TypeError, ValueError):
        return None
    # Only fill the remaining valley between consecutive flattened cloud lobes.
    if not (_is_flattened_solid(raw_previous) and _is_flattened_solid(raw_current)):
        return None
    if gap <= max(1e-4, radius * 0.002) or gap > radius * 0.6:
        return None
    middle = ((end[0] + start[0]) * 0.5, (end[1] + start[1]) * 0.5)
    cloud_center = (
        (float(raw_previous.get("center_x", 0.0)) + float(raw_current.get("center_x", 0.0))) * 0.5,
        (float(raw_previous.get("center_y", 0.0)) + float(raw_current.get("center_y", 0.0))) * 0.5,
    )
    outward = (middle[0] - cloud_center[0], middle[1] - cloud_center[1])
    outward_length = math.hypot(*outward)
    if outward_length > 1e-9:
        # Keep the valley shallower than a semicircle so the join cannot
        # fold into a teardrop on the inside of the cloud.
        offset = -min(gap * 0.18, radius * 0.03)
        middle = (
            middle[0] + outward[0] / outward_length * offset,
            middle[1] + outward[1] / outward_length * offset,
        )
    join = _arc_from_three_points(end, middle, start, previous)
    if join is None:
        return None
    sweep_deg = (float(join["end_angle"]) - float(join["start_angle"])) % 360.0
    if sweep_deg > 180.0:
        return None
    return join


def _segment_intersection(
    p1: tuple[float, float],
    p2: tuple[float, float],
    q1: tuple[float, float],
    q2: tuple[float, float],
) -> tuple[float, float] | None:
    denom = (p1[0] - p2[0]) * (q1[1] - q2[1]) - (p1[1] - p2[1]) * (q1[0] - q2[0])
    if abs(denom) <= 1e-18:
        return None
    t = ((p1[0] - q1[0]) * (q1[1] - q2[1]) - (p1[1] - q1[1]) * (q1[0] - q2[0])) / denom
    u = ((p1[0] - q1[0]) * (p1[1] - p2[1]) - (p1[1] - q1[1]) * (p1[0] - p2[0])) / denom
    if t < -1e-9 or t > 1.0 + 1e-9 or u < -1e-9 or u > 1.0 + 1e-9:
        return None
    t = min(1.0, max(0.0, t))
    return (p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1]))


def _farther_polyline_parameter(
    points: list[tuple[float, float]],
    other: list[tuple[float, float]],
    centroid: tuple[float, float],
) -> float | None:
    if len(points) < 2 or len(other) < 2:
        return None
    best_t: float | None = None
    best_d = -1.0
    span = len(points) - 1
    for index in range(span):
        start = points[index]
        end = points[index + 1]
        for other_index in range(len(other) - 1):
            hit = _segment_intersection(start, end, other[other_index], other[other_index + 1])
            if hit is None:
                continue
            distance = math.hypot(hit[0] - centroid[0], hit[1] - centroid[1])
            if distance < best_d:
                continue
            edge_x = end[0] - start[0]
            edge_y = end[1] - start[1]
            length2 = edge_x * edge_x + edge_y * edge_y
            local = 0.0
            if length2 > 1e-24:
                local = ((hit[0] - start[0]) * edge_x + (hit[1] - start[1]) * edge_y) / length2
            best_t = (index + min(1.0, max(0.0, local))) / span
            best_d = distance
    return best_t


def _same_cloud_run(current: dict[str, Any], previous: dict[str, Any]) -> bool:
    if not (_is_flattened_solid(current) and _is_flattened_solid(previous)):
        return False
    try:
        return math.isclose(
            abs(float(current.get("radius", 0.0))),
            abs(float(previous.get("radius", 0.0))),
            rel_tol=1e-9,
            abs_tol=1e-9,
        ) and math.isclose(
            abs(float(current.get("flatness", 1.0) or 1.0)),
            abs(float(previous.get("flatness", 1.0) or 1.0)),
            rel_tol=1e-9,
            abs_tol=1e-9,
        )
    except (TypeError, ValueError):
        return False


def _circle_solid_to_curves(
    raw_entity: dict[str, Any],
    template: dict[str, Any],
    *,
    span: tuple[float, float] | None = None,
) -> list[dict[str, Any]]:
    """Restore a JWW CDataSolid as its original open curve.

    ezjww's generic DXF adapter tessellates CDataSolid into filled polygons.
    Jw_cad review clouds use these records as connected circular/elliptical
    arc strokes, so retaining the source parameters is required to avoid
    turning each lobe into a full circle or a closed sector.
    """
    try:
        center_x = float(raw_entity["center_x"])
        center_y = float(raw_entity["center_y"])
        radius = abs(float(raw_entity["radius"]))
        flatness = float(raw_entity.get("flatness", 1.0) or 1.0)
        tilt = float(raw_entity.get("tilt_angle", 0.0) or 0.0)
        start = float(raw_entity.get("start_angle", 0.0) or 0.0)
        sweep = float(raw_entity.get("arc_angle", 0.0) or 0.0)
    except (KeyError, TypeError, ValueError):
        return []
    if radius <= 0.0 or not math.isfinite(sweep) or abs(sweep) <= 1e-12:
        return []
    if span is None:
        span_start, span_end = _circle_solid_sample_span(start, sweep, flatness)
    else:
        span_start, span_end = span
    if abs(abs(flatness) - 1.0) <= 1e-9:
        return [
            {
                "type": "ARC",
                "layer": template.get("layer", "0"),
                "color": template.get("color", 256),
                "line_type": template.get("line_type", "CONTINUOUS"),
                "center_x": center_x,
                "center_y": center_y,
                "radius": radius,
                "start_angle": math.degrees(span_start + tilt) % 360.0,
                "end_angle": math.degrees(span_end + tilt) % 360.0,
            }
        ]
    # Use short circular spans so the ARC-only DXF remains visually faithful
    # to Jw_cad's flattened/elliptical cloud stroke.
    sample_sweep = abs(span_end - span_start)
    segment_count = max(4, min(48, int(math.ceil(sample_sweep / (math.pi / 36.0)))))
    points = _circle_solid_points(raw_entity, span_start, span_end, segment_count * 2)
    if not points:
        return []
    curves: list[dict[str, Any]] = []
    for index in range(segment_count):
        curve = _arc_from_three_points(
            points[index * 2],
            points[index * 2 + 1],
            points[index * 2 + 2],
            template,
        )
        if curve is not None:
            curves.append(curve)
    return curves


def _ellipse_span_midpoint_distance(
    raw: dict[str, Any],
    span_start: float,
    span_end: float,
    centroid: tuple[float, float],
) -> float:
    points = _circle_solid_points(raw, span_start, span_end, 12)
    if not points:
        return -1.0
    middle = points[len(points) // 2]
    return math.hypot(middle[0] - centroid[0], middle[1] - centroid[1])


def _outward_parameter_span(
    raw: dict[str, Any],
    span: tuple[float, float],
    t_from: float,
    t_to: float,
    centroid: tuple[float, float],
) -> tuple[float, float]:
    """Keep neighbor intersections, choose the elliptical side farther from the cloud center."""
    span0, span1 = span
    period = span1 - span0
    delta = (t_to - t_from) % 1.0
    options = (
        (span0 + t_from * period, span0 + (t_from + delta) * period),
        (span0 + t_from * period, span0 + (t_from + delta - 1.0) * period),
    )
    return max(options, key=lambda item: _ellipse_span_midpoint_distance(raw, item[0], item[1], centroid))


def _vertical_lobe_span(
    raw: dict[str, Any],
    centroid: tuple[float, float],
) -> tuple[float, float]:
    """Pick the stored sweep or its complement, whichever bulges away from the cloud center."""
    start = float(raw.get("start_angle", 0.0) or 0.0)
    sweep = float(raw.get("arc_angle", 0.0) or 0.0)
    short = (start - math.pi / 2.0, start + sweep - math.pi / 2.0)
    complement = (start + sweep - math.pi / 2.0, start - math.pi / 2.0 + math.tau)
    return max(
        (short, complement),
        key=lambda item: _ellipse_span_midpoint_distance(raw, item[0], item[1], centroid),
    )


def _cloud_run_to_curves(
    raw_solids: list[dict[str, Any]],
    templates: list[dict[str, Any]],
) -> list[list[dict[str, Any]]]:
    """Convert one closed cloud, trimming vertical lobes to the outer envelope."""

    def template_at(index: int) -> dict[str, Any]:
        if index < len(templates):
            return templates[index]
        return templates[-1] if templates else {"layer": "0", "color": 256}

    if len(raw_solids) < 3:
        return [
            _circle_solid_to_curves(raw, template_at(index))
            for index, raw in enumerate(raw_solids)
        ]
    centroid = (
        sum(float(raw.get("center_x", 0.0) or 0.0) for raw in raw_solids) / len(raw_solids),
        sum(float(raw.get("center_y", 0.0) or 0.0) for raw in raw_solids) / len(raw_solids),
    )
    spans: list[tuple[float, float]] = []
    samples: list[list[tuple[float, float]]] = []
    for raw in raw_solids:
        start = float(raw.get("start_angle", 0.0) or 0.0)
        sweep = float(raw.get("arc_angle", 0.0) or 0.0)
        flatness = float(raw.get("flatness", 1.0) or 1.0)
        if abs(flatness) > 1.0:
            span = _vertical_lobe_span(raw, centroid)
        else:
            span = _circle_solid_sample_span(start, sweep, flatness)
        spans.append(span)
        points = _circle_solid_points(raw, span[0], span[1], 64)
        samples.append(points or [])
    if any(len(points) < 4 for points in samples):
        return [
            _circle_solid_to_curves(raw, template_at(index))
            for index, raw in enumerate(raw_solids)
        ]
    converted: list[list[dict[str, Any]]] = []
    count = len(raw_solids)
    for index, raw in enumerate(raw_solids):
        span_start, span_end = spans[index]
        t_prev = _farther_polyline_parameter(samples[index], samples[index - 1], centroid)
        t_next = _farther_polyline_parameter(
            samples[index],
            samples[(index + 1) % count],
            centroid,
        )
        if t_prev is not None and t_next is not None and abs(t_next - t_prev) > 0.02:
            span_start, span_end = _outward_parameter_span(
                raw,
                spans[index],
                t_prev,
                t_next,
                centroid,
            )
        converted.append(
            _circle_solid_to_curves(raw, template_at(index), span=(span_start, span_end))
        )
    return converted


def _restore_circle_solid_curves(
    entities: list[dict[str, Any]],
    raw_entities: list[dict[str, Any]],
) -> int:
    raw_solids = [
        entity
        for entity in raw_entities
        if str(entity.get("type", "")).upper() == "CIRCLE_SOLID"
    ]
    polygon_indices = [
        index
        for index, entity in enumerate(entities)
        if str(entity.get("type", "")).upper() == "FILLED_POLYGON"
    ]
    if not raw_solids or len(raw_solids) != len(polygon_indices):
        return 0
    restored = 0
    rebuilt: list[dict[str, Any]] = []
    solid_index = 0
    run_raw: list[dict[str, Any]] = []
    run_templates: list[dict[str, Any]] = []

    def flush_run() -> None:
        nonlocal restored
        if not run_raw:
            return
        lobe_curves = _cloud_run_to_curves(run_raw, run_templates)
        for index, curves in enumerate(lobe_curves):
            if not curves:
                continue
            rebuilt.extend(curves)
            restored += len(curves)
        run_raw.clear()
        run_templates.clear()

    for entity in entities:
        if (
            str(entity.get("type", "")).upper() == "FILLED_POLYGON"
            and solid_index < len(raw_solids)
        ):
            raw_entity = raw_solids[solid_index]
            solid_index += 1
            if run_raw and not _same_cloud_run(raw_entity, run_raw[-1]):
                flush_run()
            run_raw.append(raw_entity)
            run_templates.append(entity)
            continue
        flush_run()
        rebuilt.append(entity)
    flush_run()
    entities[:] = rebuilt
    return restored


def _collect_raw_pen_attrs(
    jww_document: dict[str, Any],
) -> dict[tuple[Any, ...], list[tuple[int, int | None, int | None]]]:
    index: dict[tuple[Any, ...], list[tuple[int, int | None, int | None]]] = {}

    def add_entity(entity: dict[str, Any]) -> None:
        pen = _pen_from_base(entity)
        key = _raw_entity_pen_key(entity)
        if pen is None or key is None:
            return
        index.setdefault(key, []).append(pen)

    for entity in jww_document.get("entities", []):
        add_entity(entity)
    for block in jww_document.get("block_defs", []):
        if not isinstance(block, dict):
            continue
        for entity in block.get("entities", []):
            add_entity(entity)
    return index


def _attach_pen_attrs(
    entities: list[dict[str, Any]],
    pen_index: dict[tuple[Any, ...], list[tuple[int, int | None, int | None]]],
) -> int:
    attached = 0
    for entity in entities:
        key = _dxf_entity_pen_key(entity)
        if key is None:
            continue
        pens = pen_index.get(key)
        if not pens:
            continue
        pen_color, pen_style, jww_layer = pens.pop(0)
        entity["pen_color"] = pen_color
        if pen_style is not None:
            entity["pen_style"] = pen_style
        if jww_layer is not None:
            entity["jww_layer"] = jww_layer
        attached += 1
    return attached


def _text_lookup_keys(entity: dict[str, Any], *, raw: bool) -> list[tuple[Any, ...]]:
    if str(entity.get("type", "")).upper() != "TEXT":
        return []
    if raw:
        x = entity.get("x", entity.get("start_x", 0.0))
        y = entity.get("y", entity.get("start_y", 0.0))
        height = entity.get("size_y", entity.get("height", 0.0))
    else:
        x = entity.get("x", 0.0)
        y = entity.get("y", 0.0)
        height = entity.get("height", 0.0)
    try:
        height_value = round(float(height or 0.0), 4)
    except (TypeError, ValueError):
        height_value = 0.0
    coord = _coord_key(x, y)
    content = str(entity.get("content", ""))
    return [
        ("TEXT", *coord, content, height_value),
        ("TEXT", *coord, content),
    ]


def _raw_text_attrs(entity: dict[str, Any]) -> tuple[int | None, float | None, float | None] | None:
    if str(entity.get("type", "")).upper() != "TEXT":
        return None
    text_type: int | None
    try:
        text_type = int(entity.get("text_type"))
    except (TypeError, ValueError):
        text_type = None
    try:
        jww_height = float(entity.get("size_y", 0.0) or 0.0)
    except (TypeError, ValueError):
        jww_height = None
    try:
        jww_width = float(entity.get("size_x", 0.0) or 0.0)
    except (TypeError, ValueError):
        jww_width = None
    return text_type, jww_height, jww_width


def _collect_raw_text_attrs(
    jww_document: dict[str, Any],
) -> dict[tuple[Any, ...], list[tuple[int | None, float | None, float | None]]]:
    index: dict[tuple[Any, ...], list[tuple[int | None, float | None, float | None]]] = {}

    def add_entity(entity: dict[str, Any]) -> None:
        attrs = _raw_text_attrs(entity)
        if attrs is None:
            return
        for key in _text_lookup_keys(entity, raw=True):
            index.setdefault(key, []).append(attrs)

    for entity in jww_document.get("entities", []):
        add_entity(entity)
    for block in jww_document.get("block_defs", []):
        if not isinstance(block, dict):
            continue
        for entity in block.get("entities", []):
            add_entity(entity)
    return index


def _attach_text_attrs(
    entities: list[dict[str, Any]],
    text_index: dict[tuple[Any, ...], list[tuple[int | None, float | None, float | None]]],
) -> int:
    attached = 0
    for entity in entities:
        if str(entity.get("type", "")).upper() != "TEXT":
            continue
        attrs = None
        for key in _text_lookup_keys(entity, raw=False):
            items = text_index.get(key)
            if items:
                attrs = items.pop(0)
                break
        if attrs is None:
            continue
        text_type, jww_height, jww_width = attrs
        if text_type is not None:
            entity["text_type"] = text_type
        if jww_height is not None:
            entity["jww_height"] = jww_height
        if jww_width is not None:
            entity["jww_width"] = jww_width
        attached += 1
    return attached


def _repair_text_contents(
    entities: list[dict[str, Any]],
    *,
    byte_repairs: dict[str, str] | None = None,
    file_bytes: bytes | None = None,
) -> int:
    return repair_jww_object_strings(
        entities,
        byte_repairs=byte_repairs,
        file_bytes=file_bytes,
    )


def load_jww_document(
    path: str | Path,
    *,
    logger: LogCallback | None = None,
    stage_progress: StageProgressCallback | None = None,
    on_step: Callable[[str], None] | None = None,
) -> JwwDocument:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"找不到 JWW 文件：{source}")
    if not is_jww_file(str(source)):
        raise ValueError(f"不是有效的 JWW 文件：{source}")

    def _step(message: str) -> None:
        if on_step:
            on_step(message)
        elif stage_progress:
            stage_progress(1, 1, message)

    _step("正在读取 JWW 文件...")
    drawing = readfile(source)
    jww_document = drawing.jww_document or read_document(str(source))
    _step("正在展开图块并转换图元...")
    explode_inserts = _jww_has_block_references(jww_document)
    dxf_doc = drawing.to_dxf(
        explode_inserts=explode_inserts,
        max_block_nesting=MAX_BLOCK_NESTING,
    )
    entities = [copy.deepcopy(entity) for entity in dxf_doc.get("entities", [])]
    raw_entities = [copy.deepcopy(entity) for entity in jww_document.get("entities", [])]
    restored_circle_solids = _restore_circle_solid_curves(entities, raw_entities)
    diagnostics: list[dict[str, Any]] = []
    if isinstance(jww_document, dict):
        raw_diag = jww_document.get("diagnostics", [])
        if isinstance(raw_diag, list):
            diagnostics.extend(item for item in raw_diag if isinstance(item, dict))
    try:
        audit = drawing.audit()
        extra = audit.get("diagnostics", []) if isinstance(audit, dict) else []
        if isinstance(extra, list):
            diagnostics.extend(item for item in extra if isinstance(item, dict))
    except Exception:
        pass
    try:
        file_bytes = source.read_bytes()
    except OSError:
        file_bytes = b""
    _step("正在整理图面文字...")
    byte_repairs = collect_jww_byte_repairs(
        source,
        diagnostics if isinstance(diagnostics, list) else [],
        data=file_bytes,
    )
    repair_jww_object_strings(
        jww_document,
        byte_repairs=byte_repairs,
        file_bytes=file_bytes,
    )
    _step("正在附加线色、弧角与字号属性...")
    pen_index = _collect_raw_pen_attrs(jww_document)
    attached_count = _attach_pen_attrs(entities, pen_index)
    arc_index = _collect_raw_arc_attrs(jww_document)
    attached_arc_count = _attach_arc_attrs(entities, arc_index)
    text_index = _collect_raw_text_attrs(jww_document)
    attached_text_count = _attach_text_attrs(entities, text_index)
    repaired_text_count = _repair_text_contents(
        entities,
        byte_repairs=byte_repairs,
        file_bytes=file_bytes,
    )
    repaired_text_count += repair_jww_object_strings(
        raw_entities,
        byte_repairs=byte_repairs,
        file_bytes=file_bytes,
    )
    layers = [copy.deepcopy(layer) for layer in dxf_doc.get("layers", [])]
    repaired_text_count += repair_jww_object_strings(
        layers,
        byte_repairs=byte_repairs,
        file_bytes=file_bytes,
    )
    unsupported = list(dxf_doc.get("unsupported_entities", []))

    # 图块展开后，若仍有 INSERT，记录并剔除，避免后续写出异常。
    insert_count = sum(1 for entity in entities if str(entity.get("type", "")).upper() == "INSERT")
    if insert_count:
        if logger:
            logger(f"警告：仍有 {insert_count} 个 INSERT 图元未展开，已跳过。")
        entities = [entity for entity in entities if str(entity.get("type", "")).upper() != "INSERT"]

    if logger:
        stats = {
            "entity_count": len(entities),
            "by_type": {},
        }
        for entity in entities:
            entity_type = str(entity.get("type", "UNKNOWN")).upper()
            stats["by_type"][entity_type] = stats["by_type"].get(entity_type, 0) + 1
        type_text = ", ".join(f"{k}:{v}" for k, v in sorted(stats["by_type"].items()))
        block_note = "已展开全部图块" if explode_inserts else "无图块引用，保留弧/椭圆"
        logger(
            f"已读取：{source.name}，图元 {stats['entity_count']} 个"
            f"（{block_note}）"
            f" [{type_text}]"
        )
        if unsupported:
            logger(f"提示：存在 {len(unsupported)} 类暂不支持的图元类型：{unsupported}")
        if attached_count:
            logger(f"提示：已为 {attached_count} 个图元附加 JWW 线色编号（pen_color）。")
        if restored_circle_solids:
            logger(f"提示：已恢复 {restored_circle_solids} 个 JWW 云线弧段，保留原始圆心、半径和起止角。")
        if attached_arc_count:
            logger(f"提示：已为 {attached_arc_count} 条弧线附加 JWW 原始角度。")
        if attached_text_count:
            logger(f"提示：已为 {attached_text_count} 个文字附加 JWW 字号信息。")
        if repaired_text_count:
            logger(f"提示：已按简体中文恢复 {repaired_text_count} 处文字。")

    return JwwDocument(
        source_path=source,
        layers=layers,
        entities=entities,
        unsupported_entities=unsupported,
        raw_entities=raw_entities,
        byte_repairs=byte_repairs,
        file_bytes=file_bytes,
    )
