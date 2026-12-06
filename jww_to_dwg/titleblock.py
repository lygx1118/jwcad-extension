from __future__ import annotations

import math
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Callable

import ezdxf
from ezdxf import bbox
from ezdxf.addons import Importer
from ezdxf.enums import TextEntityAlignment
from ezdxf.math import Matrix44, Vec3
from jww_to_dwg.oda_converter import convert_cad_folder
from jww_to_dwg.dxf_writer import JWW_TEXT_APPID, finalize_and_save_dxf
from jww_to_dwg.text_encoding import repair_jww_simplified_chinese
from jww_to_dwg.text_settings import TextSettings
from jww_to_dwg.titleblock_settings import (
    FRAME_PLACE_MODE_PLAIN,
    FRAME_PLACE_MODE_WIRE,
    TitleblockSettings,
    dwg_mode_is_read_only,
    parse_attrib_fill_mode,
    parse_frame_place_mode,
    place_mode_keeps_stamp_text,
    parse_jww_index_set,
    parse_jww_pen_set,
    parse_match_tolerance,
    parse_optional_jww_pn,
    parse_titleblock_range,
    resolved_attrib_tag_styles,
    resolved_tag_anchors,
    resolved_wire_links,
    resolved_wire_targets,
    assign_stamp_indexes_for_wire_targets,
    build_file_stamp_hints,
    detect_stamp_text_layout,
    describe_stamp_text_layout,
    sample_items_from_wire_targets,
    WireTarget,
    diff_attribute_tag_lists,
    stamp_text_count_mismatch_logs,
    temp_frame_layer_names,
)


LogCallback = Callable[[str], None]
ProgressCallback = Callable[[int, int, str], None]
StageProgressCallback = Callable[[int, int, str], None]

COORD_TOLERANCE = 0.05
FRAME_ASSEMBLE_TOLERANCE = 1.0
MIN_FRAME_SIZE = 10.0
CORNER_POINT_TOLERANCE = 2.0
STAMP_ORIENT_UNROTATED = "unrotated"
STAMP_ORIENT_ROTATED_CW90 = "rotated_cw90"
STAMP_SOURCE_CORNER_POINTS = "corner_points"
STAMP_SOURCE_STAMP_TEXTS = "stamp_texts"
STAMP_SOURCE_DEFAULT = "default"
DEFAULT_ATTRIB_TEXT_TOLERANCE = 8.0
ATTRIB_CELL_PADDING_MM = 1.0
MIN_ATTRIB_WIDTH_FACTOR = 0.15
MAX_TEXT_WIDTH_FACTOR = 10.0
ATTRIB_FIT_WIDTH_SAFETY = 0.99
ATTRIB_CELL_TARGET_FILL = 0.88
ATTRIB_TAG_CELL_TARGET_FILL: dict[str, float] = {
    "图号": 0.78,
    "客户图号": 0.78,
    "项目名称": 0.97,
    "子项名称": 0.97,
    "客户名称": 0.97,
    "图名": 0.97,
    "比例": 0.85,
    "日期": 0.85,
    "版本": 0.85,
}
ATTRIB_TAG_MAX_WIDTH_FACTOR: dict[str, float] = {
    "图号": 0.45,
    "客户图号": 0.45,
}
ATTRIB_TAG_MIN_WIDTH_FACTOR: dict[str, float] = {
    "项目名称": 0.6,
    "子项名称": 0.6,
    "客户名称": 0.6,
    "图名": 0.6,
}
ATTRIB_TAG_WIDTH_FACTOR_SCALE: dict[str, float] = {
    "图号": 0.98,
    "客户图号": 0.98,
    "比例": 0.92,
    "日期": 0.92,
    "版本": 0.92,
}
# Fine-tune MC baseline advance per tag when AutoCAD font metrics still drift slightly.
# Per-tag advance scale for 中中 baseline insert (group 10). Smaller → text shifts right.
ATTRIB_TAG_POSITION_ADVANCE_SCALE: dict[str, float] = {
    "项目名称": 0.98,
    "图号": 0.94,
}
ATTRIB_HANZI_WIDTH_CELL = 1.397
# AutoCAD bigfont (e.g. hztxt) renders narrower than ezdxf SHX mono-string measurement.
ATTRIB_HANZI_BIGFONT_WIDTH_CELL = 1.058
ATTRIB_LATIN_WIDTH_CELL = 0.884
ATTRIB_OTHER_WIDTH_CELL = 0.777
# SHX measurement of ASCII letters is often narrower than AutoCAD display; bump fit width.
ATTRIB_LATIN_ADVANCE_SAFETY = 1.08


@dataclass(frozen=True)
class AttribFillResult:
    filled: int = 0
    expected: int = 0
    missing_tags: tuple[str, ...] = ()
    leftover_texts: tuple[str, ...] = ()
    used_handles: frozenset[str] = frozenset()


@dataclass(frozen=True)
class AttribTextComposition:
    hanzi: int = 0
    latin: int = 0
    other: int = 0

    @property
    def total_chars(self) -> int:
        return self.hanzi + self.latin + self.other


@dataclass(frozen=True)
class TempFrameRect:
    min_x: float
    min_y: float
    max_x: float
    max_y: float
    stamp_rotated: bool = False
    stamp_orient_source: str = ""

    @property
    def width(self) -> float:
        return self.max_x - self.min_x

    @property
    def height(self) -> float:
        return self.max_y - self.min_y


def titleblock_search_rect(
    frame: TempFrameRect,
    range_x: float,
    range_y: float,
    *,
    rotated: bool = False,
) -> TempFrameRect:
    """Title-block box in millimetres.

    Unrotated sheets (landscape or true portrait): bottom-right, size range_x × range_y.
    Sheets rotated -90° (clockwise) as a whole: bottom-left, size range_y × range_x.
    """
    if rotated:
        width = min(max(float(range_y), 0.0), frame.width)
        height = min(max(float(range_x), 0.0), frame.height)
        return TempFrameRect(
            min_x=frame.min_x,
            min_y=frame.min_y,
            max_x=frame.min_x + width,
            max_y=frame.min_y + height,
        )
    width = min(max(float(range_x), 0.0), frame.width)
    height = min(max(float(range_y), 0.0), frame.height)
    return TempFrameRect(
        min_x=frame.max_x - width,
        min_y=frame.min_y,
        max_x=frame.max_x,
        max_y=frame.min_y + height,
    )


@dataclass(frozen=True)
class StampPlacement:
    orientation: str
    search: TempFrameRect
    source: str
    range_x: float
    range_y: float

    @property
    def rotated(self) -> bool:
        return self.orientation == STAMP_ORIENT_ROTATED_CW90


def _jww_solid_point_color(entity: dict[str, Any]) -> int | None:
    """JWW script `pn1`～`pn9` is the solid-point color; `pt x y` is the coordinate."""
    for raw in (entity.get("pen_color"), (entity.get("base") or {}).get("pen_color") if isinstance(entity.get("base"), dict) else None):
        if raw is None:
            continue
        try:
            value = int(raw)
        except (TypeError, ValueError):
            continue
        if 1 <= value <= 9:
            return value
    return None


def _jww_solid_point_xy(entity: dict[str, Any]) -> tuple[float, float] | None:
    kind = str(entity.get("type", "") or "").upper()
    payload = entity.get("point") if isinstance(entity.get("point"), dict) else None
    if kind not in {"POINT", "SOLID_DISK"} and payload is None:
        return None
    source = payload or entity
    try:
        x = float(source.get("x", source.get("start_x", entity.get("x", entity.get("start_x")))))
        y = float(source.get("y", source.get("start_y", entity.get("y", entity.get("start_y")))))
    except (TypeError, ValueError):
        return None
    return x, y


def collect_jww_point_xy(
    entities: list[dict[str, Any]] | None,
    *,
    pn: int | frozenset[int] | set[int] | None = None,
) -> list[tuple[float, float]]:
    """Ordinary JWW solid points: script `pt x y` with color `pn1`～`pn9`."""
    allowed: frozenset[int] | None
    if pn is None:
        allowed = None
    elif isinstance(pn, int):
        allowed = frozenset({pn})
    else:
        allowed = frozenset(int(item) for item in pn)
    points: list[tuple[float, float]] = []
    for entity in entities or []:
        kind = str(entity.get("type", "") or "").upper()
        if kind not in {"POINT", "SOLID_DISK"}:
            continue
        color = _jww_solid_point_color(entity)
        if color is None:
            continue
        if allowed is not None and color not in allowed:
            continue
        xy = _jww_solid_point_xy(entity)
        if xy is None:
            continue
        points.append(xy)
    return points


def collect_layout_point_xy(layout: Any) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    try:
        entities = layout.query("POINT")
    except Exception:
        return points
    for entity in entities:
        try:
            loc = entity.dxf.location
            points.append((float(loc.x), float(loc.y)))
        except Exception:
            continue
    return points


def _text_sample_xy_rot(entity: Any) -> tuple[float, float, float] | None:
    if isinstance(entity, dict):
        if str(entity.get("type", "") or "").upper() != "TEXT":
            return None
        try:
            x = float(entity.get("x"))
            y = float(entity.get("y"))
        except (TypeError, ValueError):
            return None
        try:
            end_x = float(entity["end_x"])
            end_y = float(entity.get("end_y", y))
            x = (x + end_x) * 0.5
            y = (y + end_y) * 0.5
        except (KeyError, TypeError, ValueError):
            pass
        try:
            rotation = float(entity.get("rotation", 0.0) or 0.0)
        except (TypeError, ValueError):
            rotation = 0.0
        return x, y, rotation
    try:
        insert = (
            float(entity.dxf.insert.x),
            float(entity.dxf.insert.y),
        )
    except Exception:
        return None
    try:
        rotation = float(getattr(entity.dxf, "rotation", 0.0) or 0.0)
    except Exception:
        rotation = 0.0
    return insert[0], insert[1], rotation


def collect_text_samples(entities: list[Any] | None) -> list[tuple[float, float, float]]:
    samples: list[tuple[float, float, float]] = []
    for entity in entities or []:
        sample = _text_sample_xy_rot(entity)
        if sample is not None:
            samples.append(sample)
    return samples


def _is_vertical_text_angle(degrees: float, *, tolerance: float = 30.0) -> bool:
    angle = abs(float(degrees)) % 180.0
    if angle > 90.0:
        angle = 180.0 - angle
    return abs(angle - 90.0) <= tolerance


def _corner_hit_counts(
    frame: TempFrameRect,
    points: list[tuple[float, float]],
    *,
    tolerance: float = CORNER_POINT_TOLERANCE,
) -> dict[str, int]:
    corners = {
        "bl": (frame.min_x, frame.min_y),
        "br": (frame.max_x, frame.min_y),
        "tl": (frame.min_x, frame.max_y),
        "tr": (frame.max_x, frame.max_y),
    }
    hits = {name: 0 for name in corners}
    for px, py in points:
        best_name = ""
        best_dist = None
        for name, (cx, cy) in corners.items():
            dist = math.hypot(px - cx, py - cy)
            if dist > tolerance:
                continue
            if best_dist is None or dist < best_dist:
                best_name = name
                best_dist = dist
        if best_name:
            hits[best_name] += 1
    return hits


def _orientation_from_corner_points(
    frame: TempFrameRect,
    points: list[tuple[float, float]],
) -> str | None:
    if not points:
        return None
    hits = _corner_hit_counts(frame, points)
    unrotated = int(hits["bl"] > 0) + int(hits["tr"] > 0)
    rotated = int(hits["tl"] > 0) + int(hits["br"] > 0)
    if unrotated == 2 and rotated < 2:
        return STAMP_ORIENT_UNROTATED
    if rotated == 2 and unrotated < 2:
        return STAMP_ORIENT_ROTATED_CW90
    return None


def _region_text_score(
    samples: list[tuple[float, float, float]],
    search: TempFrameRect,
) -> tuple[int, int]:
    count = 0
    vertical = 0
    for x, y, rotation in samples:
        if not (
            search.min_x - 2.0 <= x <= search.max_x + 2.0
            and search.min_y - 2.0 <= y <= search.max_y + 2.0
        ):
            continue
        count += 1
        if _is_vertical_text_angle(rotation):
            vertical += 1
    return count, vertical


def _orientation_from_stamp_texts(
    frame: TempFrameRect,
    range_x: float,
    range_y: float,
    samples: list[tuple[float, float, float]],
) -> str | None:
    if not samples:
        return None
    unrotated_search = titleblock_search_rect(frame, range_x, range_y, rotated=False)
    rotated_search = titleblock_search_rect(frame, range_x, range_y, rotated=True)
    unrot_count, unrot_vertical = _region_text_score(samples, unrotated_search)
    rot_count, rot_vertical = _region_text_score(samples, rotated_search)
    landscape = frame.width + 1e-9 >= frame.height
    if rot_count <= 0 and unrot_count <= 0:
        return None
    if rot_count <= 0:
        return STAMP_ORIENT_UNROTATED
    if unrot_count <= 0:
        if landscape and rot_count < 2:
            return STAMP_ORIENT_UNROTATED
        return STAMP_ORIENT_ROTATED_CW90
    if rot_count > unrot_count and (not landscape or rot_count >= unrot_count + 2):
        return STAMP_ORIENT_ROTATED_CW90
    if unrot_count > rot_count:
        return STAMP_ORIENT_UNROTATED
    if rot_vertical > unrot_vertical and not landscape:
        return STAMP_ORIENT_ROTATED_CW90
    return STAMP_ORIENT_UNROTATED


def stamp_placement_from_frame(
    frame: TempFrameRect,
    range_x: float,
    range_y: float,
    *,
    points: list[tuple[float, float]] | None = None,
    texts: list[Any] | None = None,
) -> StampPlacement:
    source = str(getattr(frame, "stamp_orient_source", "") or "")
    if source in {STAMP_SOURCE_CORNER_POINTS, STAMP_SOURCE_STAMP_TEXTS}:
        rotated = bool(getattr(frame, "stamp_rotated", False))
        orientation = STAMP_ORIENT_ROTATED_CW90 if rotated else STAMP_ORIENT_UNROTATED
        return StampPlacement(
            orientation=orientation,
            search=titleblock_search_rect(frame, range_x, range_y, rotated=rotated),
            source=source,
            range_x=float(range_x),
            range_y=float(range_y),
        )
    return resolve_stamp_placement(
        frame, range_x, range_y, points=points, texts=texts
    )


def resolve_stamp_placement(
    frame: TempFrameRect,
    range_x: float,
    range_y: float,
    *,
    points: list[tuple[float, float]] | None = None,
    texts: list[Any] | None = None,
) -> StampPlacement:
    """Pick the stamp search box: corner points first, then text clustering."""
    orientation = _orientation_from_corner_points(frame, points or [])
    source = STAMP_SOURCE_CORNER_POINTS
    if orientation is None:
        samples = collect_text_samples(texts)
        orientation = _orientation_from_stamp_texts(frame, range_x, range_y, samples)
        source = STAMP_SOURCE_STAMP_TEXTS if orientation is not None else STAMP_SOURCE_DEFAULT
    if orientation is None:
        orientation = STAMP_ORIENT_UNROTATED
        source = STAMP_SOURCE_DEFAULT
    rotated = orientation == STAMP_ORIENT_ROTATED_CW90
    return StampPlacement(
        orientation=orientation,
        search=titleblock_search_rect(frame, range_x, range_y, rotated=rotated),
        source=source,
        range_x=float(range_x),
        range_y=float(range_y),
    )


def stamp_pair_local_xy(
    world_x: float,
    world_y: float,
    placement: StampPlacement,
) -> tuple[float, float]:
    """Stamp-local millimetres as if the sheet had not been rotated -90°."""
    local_x = float(world_x) - placement.search.min_x
    local_y = float(world_y) - placement.search.min_y
    if not placement.rotated:
        return local_x, local_y
    return (placement.range_x - local_y, local_x)


def describe_stamp_placement(placement: StampPlacement) -> str:
    if placement.rotated:
        where = "左下角（约图签 Y×X）"
        kind = "横版整图顺时针转 90°"
    elif placement.search.width + 1e-9 < placement.search.height:
        where = "右下角"
        kind = "立式图框"
    else:
        where = "右下角"
        kind = "横版图框"
    if placement.source == STAMP_SOURCE_CORNER_POINTS:
        basis = "图框对角点"
    elif placement.source == STAMP_SOURCE_STAMP_TEXTS:
        basis = "图签文字位置/角度"
    else:
        basis = "默认未旋转"
    return f"{kind}，搜{where}，依据{basis}"


def remap_stamp_local_point(
    local_x: float,
    local_y: float,
    *,
    from_min_x: float,
    from_min_y: float,
    to_min_x: float,
    to_min_y: float,
) -> tuple[float, float]:
    """Rebase a stamp-local millimetre point onto a different stamp origin."""
    return (
        float(local_x) + float(from_min_x) - float(to_min_x),
        float(local_y) + float(from_min_y) - float(to_min_y),
    )


def stamp_anchor_world_point(
    frame: TempFrameRect,
    stamp_width: float,
    stamp_height: float,
    local_x: float,
    local_y: float,
) -> tuple[float, float]:
    stamp = titleblock_search_rect(frame, stamp_width, stamp_height)
    return (stamp.min_x + float(local_x), stamp.min_y + float(local_y))


def stamp_anchor_frame_local_point(
    frame: TempFrameRect,
    stamp_width: float,
    stamp_height: float,
    local_x: float,
    local_y: float,
) -> tuple[float, float]:
    world = stamp_anchor_world_point(frame, stamp_width, stamp_height, local_x, local_y)
    return (world[0] - frame.min_x, world[1] - frame.min_y)


def titleblock_anchor_frame_local_points(
    settings: TitleblockSettings,
    frame: TempFrameRect,
) -> dict[str, tuple[float, float]]:
    stamp_width = parse_titleblock_range(settings.stamp_width, label="图签宽度")
    stamp_height = parse_titleblock_range(settings.stamp_height, label="图签高度")
    points: dict[str, tuple[float, float]] = {}
    for tag, (local_x, local_y) in resolved_tag_anchors(settings).items():
        points[tag] = stamp_anchor_frame_local_point(
            frame, stamp_width, stamp_height, local_x, local_y
        )
    return points


@dataclass
class CadFrameTemplate:
    source_path: Path
    dxf_path: Path
    min_x: float
    min_y: float
    width: float
    height: float


def _log(logger: LogCallback | None, message: str) -> None:
    if logger:
        logger(message)


def _nearly_equal(a: float, b: float, tol: float = COORD_TOLERANCE) -> bool:
    return abs(a - b) <= tol


def _quantize(value: float, step: float) -> int:
    return int(round(value / step))


def _line_segment(entity: dict[str, Any]) -> tuple[float, float, float, float] | None:
    entity_type = str(entity.get("type", "")).upper()
    if entity_type == "LINE":
        return (
            float(entity["x1"]),
            float(entity["y1"]),
            float(entity["x2"]),
            float(entity["y2"]),
        )
    if entity_type == "LWPOLYLINE":
        points = [
            (float(point["x"]), float(point["y"]))
            for point in entity.get("points", [])
            if isinstance(point, dict) and "x" in point and "y" in point
        ]
        if len(points) == 2:
            return points[0][0], points[0][1], points[1][0], points[1][1]
    return None


def _polyline_rect(entity: dict[str, Any]) -> TempFrameRect | None:
    if str(entity.get("type", "")).upper() != "LWPOLYLINE":
        return None
    raw_points = [
        (float(point["x"]), float(point["y"]))
        for point in entity.get("points", [])
        if isinstance(point, dict) and "x" in point and "y" in point
    ]
    if len(raw_points) < 4:
        return None
    if _nearly_equal(raw_points[0][0], raw_points[-1][0]) and _nearly_equal(
        raw_points[0][1], raw_points[-1][1]
    ):
        raw_points = raw_points[:-1]
    unique: list[tuple[float, float]] = []
    for point in raw_points:
        if unique and _nearly_equal(unique[-1][0], point[0]) and _nearly_equal(unique[-1][1], point[1]):
            continue
        unique.append(point)
    if len(unique) != 4:
        return None
    xs = [point[0] for point in unique]
    ys = [point[1] for point in unique]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    if max_x - min_x <= COORD_TOLERANCE or max_y - min_y <= COORD_TOLERANCE:
        return None
    for x, y in unique:
        on_x = _nearly_equal(x, min_x) or _nearly_equal(x, max_x)
        on_y = _nearly_equal(y, min_y) or _nearly_equal(y, max_y)
        if not (on_x and on_y):
            return None
    return TempFrameRect(min_x, min_y, max_x, max_y)


def _matches_temp_frame_line(
    entity: dict[str, Any],
    *,
    layers: set[str] | frozenset[str],
    lcs: set[int] | frozenset[int],
    lts: set[int] | frozenset[int],
) -> bool:
    if str(entity.get("layer", "") or "") not in layers:
        return False
    try:
        pen_color = int(entity.get("pen_color"))
        pen_style = int(entity.get("pen_style"))
    except (TypeError, ValueError):
        return False
    return pen_color in lcs and pen_style in lts


def _matches_raw_frame_line(
    entity: dict[str, Any],
    *,
    lgs: set[int] | frozenset[int],
    lys: set[int] | frozenset[int],
    lcs: set[int] | frozenset[int],
    lts: set[int] | frozenset[int],
) -> bool:
    base = entity.get("base")
    if not isinstance(base, dict):
        return False
    try:
        return (
            int(base.get("layer_group")) in lgs
            and int(base.get("layer")) in lys
            and int(base.get("pen_color")) in lcs
            and int(base.get("pen_style")) in lts
        )
    except (TypeError, ValueError):
        return False


def _raw_line_segment(entity: dict[str, Any]) -> tuple[float, float, float, float] | None:
    payload = entity.get("line")
    if isinstance(payload, dict):
        try:
            return (
                float(payload["start_x"]),
                float(payload["start_y"]),
                float(payload["end_x"]),
                float(payload["end_y"]),
            )
        except (KeyError, TypeError, ValueError):
            return None
    if str(entity.get("type", "")).upper() != "LINE":
        return None
    try:
        if "start_x" in entity and "end_x" in entity:
            return (
                float(entity["start_x"]),
                float(entity["start_y"]),
                float(entity["end_x"]),
                float(entity["end_y"]),
            )
    except (TypeError, ValueError):
        return None
    return _line_segment(entity)


def _axis_aligned_sides(
    x1: float, y1: float, x2: float, y2: float
) -> tuple[str, float, float, float] | None:
    if _nearly_equal(y1, y2, FRAME_ASSEMBLE_TOLERANCE) and not _nearly_equal(
        x1, x2, FRAME_ASSEMBLE_TOLERANCE
    ):
        return "H", (y1 + y2) / 2.0, min(x1, x2), max(x1, x2)
    if _nearly_equal(x1, x2, FRAME_ASSEMBLE_TOLERANCE) and not _nearly_equal(
        y1, y2, FRAME_ASSEMBLE_TOLERANCE
    ):
        return "V", (x1 + x2) / 2.0, min(y1, y2), max(y1, y2)
    return None


def _cluster_locs(values: list[float], *, tol: float) -> list[float]:
    if not values:
        return []
    ordered = sorted(values)
    clusters: list[list[float]] = [[ordered[0]]]
    for value in ordered[1:]:
        if value - clusters[-1][-1] <= tol:
            clusters[-1].append(value)
        else:
            clusters.append([value])
    return [sum(cluster) / len(cluster) for cluster in clusters]


def _intervals_cover(low: float, high: float, pieces: list[tuple[float, float]], *, tol: float) -> bool:
    if high - low < MIN_FRAME_SIZE or not pieces:
        return False
    items = sorted((min(start, end), max(start, end)) for start, end in pieces)
    cur_a, cur_b = items[0]
    merged: list[tuple[float, float]] = []
    for start, end in items[1:]:
        if start <= cur_b + tol:
            cur_b = max(cur_b, end)
        else:
            merged.append((cur_a, cur_b))
            cur_a, cur_b = start, end
    merged.append((cur_a, cur_b))
    return any(start <= low + tol and end >= high - tol for start, end in merged)


def _edge_pieces_at(
    sides: list[tuple[float, float, float]],
    loc: float,
    *,
    tol: float,
) -> list[tuple[float, float]]:
    pieces: list[tuple[float, float]] = []
    for side_loc, start, end in sides:
        if abs(side_loc - loc) <= tol:
            pieces.append((start, end))
    return pieces


def _rect_contains(outer: TempFrameRect, inner: TempFrameRect, *, tol: float) -> bool:
    if outer.width * outer.height <= inner.width * inner.height + 1.0:
        return False
    return (
        outer.min_x <= inner.min_x + tol
        and outer.max_x >= inner.max_x - tol
        and outer.min_y <= inner.min_y + tol
        and outer.max_y >= inner.max_y - tol
    )


def _assemble_rects_from_sides(
    horizontals: list[tuple[float, float, float]],
    verticals: list[tuple[float, float, float]],
) -> list[TempFrameRect]:
    """Build paper rectangles. Colinear split edges (e.g. two 210 mm A4 tops) still count."""
    rects: list[TempFrameRect] = []
    tol = FRAME_ASSEMBLE_TOLERANCE
    ys = _cluster_locs([item[0] for item in horizontals], tol=tol)
    xs = _cluster_locs([item[0] for item in verticals], tol=tol)
    for i, bottom in enumerate(ys):
        for top in ys[i + 1 :]:
            height = top - bottom
            if height < MIN_FRAME_SIZE:
                continue
            bottom_pieces = _edge_pieces_at(horizontals, bottom, tol=tol)
            top_pieces = _edge_pieces_at(horizontals, top, tol=tol)
            if not bottom_pieces or not top_pieces:
                continue
            for j, left in enumerate(xs):
                for right in xs[j + 1 :]:
                    width = right - left
                    if width < MIN_FRAME_SIZE:
                        continue
                    if not _intervals_cover(left, right, bottom_pieces, tol=tol):
                        continue
                    if not _intervals_cover(left, right, top_pieces, tol=tol):
                        continue
                    left_pieces = _edge_pieces_at(verticals, left, tol=tol)
                    right_pieces = _edge_pieces_at(verticals, right, tol=tol)
                    if not _intervals_cover(bottom, top, left_pieces, tol=tol):
                        continue
                    if not _intervals_cover(bottom, top, right_pieces, tol=tol):
                        continue
                    rects.append(TempFrameRect(left, bottom, right, top))
    kept: list[TempFrameRect] = []
    for rect in rects:
        if any(_rect_contains(rect, other, tol=tol) for other in rects if other is not rect):
            continue
        kept.append(rect)
    return kept


def _collect_frame_sides(
    entities: list[dict[str, Any]],
    *,
    lgs: set[int] | frozenset[int],
    lys: set[int] | frozenset[int],
    lcs: set[int] | frozenset[int],
    lts: set[int] | frozenset[int],
    layers: set[str] | frozenset[str],
    from_raw: bool,
) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[TempFrameRect]]:
    horizontals: list[tuple[float, float, float]] = []
    verticals: list[tuple[float, float, float]] = []
    rects: list[TempFrameRect] = []
    for entity in entities:
        if from_raw:
            if not _matches_raw_frame_line(entity, lgs=lgs, lys=lys, lcs=lcs, lts=lts):
                continue
            segment = _raw_line_segment(entity)
        else:
            if not _matches_temp_frame_line(entity, layers=layers, lcs=lcs, lts=lts):
                continue
            segment = _line_segment(entity)
        poly_rect = _polyline_rect(entity)
        if poly_rect is not None:
            rects.append(poly_rect)
            continue
        if segment is None:
            continue
        side = _axis_aligned_sides(*segment)
        if side is None:
            continue
        kind, loc, start, end = side
        if kind == "H":
            horizontals.append((loc, start, end))
        else:
            verticals.append((loc, start, end))
    return horizontals, verticals, rects


def detect_temp_frame_rects(
    entities: list[dict[str, Any]],
    settings: TitleblockSettings,
    *,
    raw_entities: list[dict[str, Any]] | None = None,
) -> tuple[list[TempFrameRect], int]:
    lgs = parse_jww_index_set(settings.lg, label="lg（图层组）", maximum=15)
    lys = parse_jww_index_set(settings.ly, label="ly（图层）", maximum=15)
    lcs = parse_jww_pen_set(settings.lc, label="lc（线色）")
    lts = parse_jww_pen_set(settings.lt, label="lt（线型）")
    layers = temp_frame_layer_names(settings)

    horizontals: list[tuple[float, float, float]] = []
    verticals: list[tuple[float, float, float]] = []
    rects: list[TempFrameRect] = []
    if raw_entities:
        source_entities, from_raw = raw_entities, True
    else:
        source_entities, from_raw = entities or [], False
    h_list, v_list, poly_rects = _collect_frame_sides(
        source_entities,
        lgs=lgs,
        lys=lys,
        lcs=lcs,
        lts=lts,
        layers=layers,
        from_raw=from_raw,
    )
    line_count = len(h_list) + len(v_list) + len(poly_rects)
    horizontals.extend(h_list)
    verticals.extend(v_list)
    rects.extend(poly_rects)

    rects.extend(_assemble_rects_from_sides(horizontals, verticals))

    unique: list[TempFrameRect] = []
    seen: set[tuple[int, int, int, int]] = set()
    for rect in rects:
        key = (
            _quantize(rect.min_x, COORD_TOLERANCE),
            _quantize(rect.min_y, COORD_TOLERANCE),
            _quantize(rect.max_x, COORD_TOLERANCE),
            _quantize(rect.max_y, COORD_TOLERANCE),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(rect)
    try:
        range_x = parse_titleblock_range(settings.range_x, label="图签范围 X")
        range_y = parse_titleblock_range(settings.range_y, label="图签范围 Y")
    except ValueError:
        range_x, range_y = 180.0, 70.0
    try:
        pn = parse_optional_jww_pn(getattr(settings, "pn", "") or "", label="pn（点色）")
    except ValueError:
        pn = None
    points = collect_jww_point_xy(entities, pn=pn)
    if raw_entities:
        points.extend(collect_jww_point_xy(raw_entities, pn=pn))
    texts = [
        entity
        for entity in (entities or [])
        if str(entity.get("type", "")).upper() == "TEXT"
    ]
    if not texts and raw_entities:
        texts = list(raw_entities)
    annotated: list[TempFrameRect] = []
    for rect in unique:
        placement = resolve_stamp_placement(
            rect, range_x, range_y, points=points, texts=texts
        )
        annotated.append(
            TempFrameRect(
                min_x=rect.min_x,
                min_y=rect.min_y,
                max_x=rect.max_x,
                max_y=rect.max_y,
                stamp_rotated=placement.rotated,
                stamp_orient_source=placement.source,
            )
        )
    return annotated, line_count


UNROTATE_GAP_MM = 10.0


def _ccw90_xy(x: float, y: float, px: float, py: float) -> tuple[float, float]:
    return (px - (y - py), py + (x - px))


def ccw90_around_point_matrix(px: float, py: float) -> Matrix44:
    """Rotate layout +90° (CCW) about (px, py). Inverse of CAD CW-90 frame insert."""
    to_origin = Matrix44.translate(-float(px), -float(py), 0.0)
    rotate = Matrix44.z_rotate(math.pi / 2.0)
    back = Matrix44.translate(float(px), float(py), 0.0)
    chain = getattr(Matrix44, "chain", None)
    if callable(chain):
        return chain(to_origin, rotate, back)
    return back @ rotate @ to_origin


def transform_dxf_entities(entities: list[Any], matrix: Matrix44) -> None:
    for entity in entities:
        transform = getattr(entity, "transform", None)
        if not callable(transform):
            continue
        try:
            transform(matrix)
        except Exception:
            continue


def _map_entity_xy(entity: dict[str, Any], mapper: Callable[[float, float], tuple[float, float]]) -> None:
    def pair(x_key: str, y_key: str) -> None:
        if x_key not in entity or y_key not in entity:
            return
        try:
            nx, ny = mapper(float(entity[x_key]), float(entity[y_key]))
        except (TypeError, ValueError):
            return
        entity[x_key] = nx
        entity[y_key] = ny

    pair("x", "y")
    pair("x1", "y1")
    pair("x2", "y2")
    pair("x3", "y3")
    pair("x4", "y4")
    pair("center_x", "center_y")
    pair("end_x", "end_y")
    pair("start_x", "start_y")
    points = entity.get("points")
    if isinstance(points, list):
        for item in points:
            if not isinstance(item, dict) or "x" not in item or "y" not in item:
                continue
            try:
                nx, ny = mapper(float(item["x"]), float(item["y"]))
            except (TypeError, ValueError):
                continue
            item["x"] = nx
            item["y"] = ny


def _rotate_entity_ccw90(entity: dict[str, Any], px: float, py: float) -> None:
    _map_entity_xy(entity, lambda x, y: _ccw90_xy(x, y, px, py))
    if "major_axis_x" in entity and "major_axis_y" in entity:
        try:
            mx = float(entity["major_axis_x"])
            my = float(entity["major_axis_y"])
        except (TypeError, ValueError):
            mx = my = None
        if mx is not None and my is not None:
            entity["major_axis_x"] = -my
            entity["major_axis_y"] = mx
    for key in ("rotation", "start_angle", "end_angle"):
        if key not in entity:
            continue
        try:
            entity[key] = float(entity[key]) + 90.0
        except (TypeError, ValueError):
            continue


def _translate_entity(entity: dict[str, Any], dx: float, dy: float) -> None:
    if abs(dx) < 1e-12 and abs(dy) < 1e-12:
        return
    _map_entity_xy(entity, lambda x, y: (x + dx, y + dy))


def _rotate_rect_ccw90(rect: TempFrameRect, px: float, py: float) -> TempFrameRect:
    corners = (
        (rect.min_x, rect.min_y),
        (rect.max_x, rect.min_y),
        (rect.min_x, rect.max_y),
        (rect.max_x, rect.max_y),
    )
    mapped = [_ccw90_xy(x, y, px, py) for x, y in corners]
    xs = [item[0] for item in mapped]
    ys = [item[1] for item in mapped]
    return TempFrameRect(
        min_x=min(xs),
        min_y=min(ys),
        max_x=max(xs),
        max_y=max(ys),
        stamp_rotated=False,
        stamp_orient_source=rect.stamp_orient_source or STAMP_SOURCE_CORNER_POINTS,
    )


def _translate_rect(rect: TempFrameRect, dx: float, dy: float) -> TempFrameRect:
    return TempFrameRect(
        min_x=rect.min_x + dx,
        min_y=rect.min_y + dy,
        max_x=rect.max_x + dx,
        max_y=rect.max_y + dy,
        stamp_rotated=rect.stamp_rotated,
        stamp_orient_source=rect.stamp_orient_source,
    )


def _rects_overlap(left: TempFrameRect, right: TempFrameRect, gap: float) -> bool:
    return not (
        left.max_x + gap <= right.min_x
        or right.max_x + gap <= left.min_x
        or left.max_y + gap <= right.min_y
        or right.max_y + gap <= left.min_y
    )


def _nudge_rect_clear(
    rect: TempFrameRect,
    occupied: list[TempFrameRect],
    gap: float,
) -> TempFrameRect:
    if not occupied or not any(_rects_overlap(rect, item, gap) for item in occupied):
        return rect
    step = max(float(gap), 10.0)
    min_x = min(item.min_x for item in occupied)
    max_x = max(item.max_x for item in occupied)
    min_y = min(item.min_y for item in occupied)
    max_y = max(item.max_y for item in occupied)
    span_x = max(max_x - min_x, rect.width) + rect.width + 2 * step
    span_y = max(max_y - min_y, rect.height) + rect.height + 2 * step
    max_i = max(int(span_x / step) + 2, 2)
    max_j = max(int(span_y / step) + 2, 2)
    for i in range(0, max_i + 1):
        candidate = _translate_rect(rect, i * step, 0.0)
        if not any(_rects_overlap(candidate, item, gap) for item in occupied):
            return candidate
    for i in range(0, max_i + 1):
        dx = i * step
        for j in range(1, max_j + 1):
            for sign in (1, -1):
                candidate = _translate_rect(rect, dx, sign * j * step)
                if not any(_rects_overlap(candidate, item, gap) for item in occupied):
                    return candidate
    fallback = _translate_rect(rect, max_x + gap - rect.min_x, 0.0)
    if not any(_rects_overlap(fallback, item, gap) for item in occupied):
        return fallback
    return _translate_rect(fallback, 0.0, max_y + gap - fallback.min_y)


def unrotate_stamp_rotated_frames(
    entities: list[dict[str, Any]],
    rects: list[TempFrameRect],
    *,
    gap: float = UNROTATE_GAP_MM,
) -> tuple[list[dict[str, Any]], list[TempFrameRect], int]:
    """Rotate case-3 sheets +90° (CCW) back to landscape, then nudge to avoid overlap."""
    if not rects:
        return entities, list(rects), 0
    from jww_to_dwg.sheet_select import entity_representative_point, smallest_containing_rect

    current = list(rects)
    owners: list[int | None] = []
    for entity in entities:
        point = entity_representative_point(entity)
        if point is None:
            owners.append(None)
            continue
        owner = smallest_containing_rect(point, current)
        if owner is None:
            owners.append(None)
            continue
        try:
            owners.append(current.index(owner))
        except ValueError:
            owners.append(None)

    rotated_indexes = [
        index for index, rect in enumerate(current) if bool(getattr(rect, "stamp_rotated", False))
    ]
    rotated_indexes.sort(key=lambda index: (-current[index].min_x, -current[index].min_y))
    moved = 0
    for index in rotated_indexes:
        rect = current[index]
        pivot_x = (rect.min_x + rect.max_x) * 0.5
        pivot_y = (rect.min_y + rect.max_y) * 0.5
        turned = _rotate_rect_ccw90(rect, pivot_x, pivot_y)
        occupied = [item for other, item in enumerate(current) if other != index]
        placed = _nudge_rect_clear(turned, occupied, gap)
        dx = placed.min_x - turned.min_x
        dy = placed.min_y - turned.min_y
        for entity, owner in zip(entities, owners):
            if owner != index:
                continue
            _rotate_entity_ccw90(entity, pivot_x, pivot_y)
            _translate_entity(entity, dx, dy)
        current[index] = placed
        moved += 1
    return entities, current, moved


def is_temp_frame_entity(
    entity: dict[str, Any],
    rects: list[TempFrameRect],
    settings: TitleblockSettings,
) -> bool:
    if not rects:
        return False
    lcs = parse_jww_pen_set(settings.lc, label="lc（线色）")
    lts = parse_jww_pen_set(settings.lt, label="lt（线型）")
    layers = temp_frame_layer_names(settings)
    if not _matches_temp_frame_line(entity, layers=layers, lcs=lcs, lts=lts):
        return False
    poly = _polyline_rect(entity)
    if poly is not None:
        return any(_same_rect(poly, rect) for rect in rects)
    segment = _line_segment(entity)
    if segment is None:
        return False
    return any(_segment_on_rect(segment, rect) for rect in rects)


def _same_rect(left: TempFrameRect, right: TempFrameRect) -> bool:
    return (
        _nearly_equal(left.min_x, right.min_x)
        and _nearly_equal(left.min_y, right.min_y)
        and _nearly_equal(left.max_x, right.max_x)
        and _nearly_equal(left.max_y, right.max_y)
    )


def _point_on_rect_edge(x: float, y: float, rect: TempFrameRect) -> bool:
    on_vertical = (
        (_nearly_equal(x, rect.min_x) or _nearly_equal(x, rect.max_x))
        and rect.min_y - COORD_TOLERANCE <= y <= rect.max_y + COORD_TOLERANCE
    )
    on_horizontal = (
        (_nearly_equal(y, rect.min_y) or _nearly_equal(y, rect.max_y))
        and rect.min_x - COORD_TOLERANCE <= x <= rect.max_x + COORD_TOLERANCE
    )
    return on_vertical or on_horizontal


def _segment_on_rect(segment: tuple[float, float, float, float], rect: TempFrameRect) -> bool:
    x1, y1, x2, y2 = segment
    side = _axis_aligned_sides(x1, y1, x2, y2)
    if side is None:
        return False
    return _point_on_rect_edge(x1, y1, rect) and _point_on_rect_edge(x2, y2, rect)


def strip_temp_frame_entities(
    entities: list[dict[str, Any]],
    rects: list[TempFrameRect],
    settings: TitleblockSettings,
) -> tuple[list[dict[str, Any]], int]:
    kept: list[dict[str, Any]] = []
    removed = 0
    for entity in entities:
        if is_temp_frame_entity(entity, rects, settings):
            removed += 1
            continue
        kept.append(entity)
    return kept, removed


def _explode_inserts_one_level(layout: Any) -> tuple[int, int]:
    exploded = 0
    failed = 0
    for insert in list(layout.query("INSERT")):
        try:
            insert.explode()
        except Exception:
            failed += 1
            continue
        exploded += 1
    return exploded, failed


def explode_frame_dxf(dxf_path: Path, logger: LogCallback | None = None) -> int:
    """Explode one nested INSERT level inside block definitions, keep the outer reference."""
    doc = ezdxf.readfile(str(dxf_path))
    exploded = 0
    failed = 0
    for block in doc.blocks:
        name = str(getattr(block, "name", "") or "")
        if name.startswith("*"):
            continue
        block_exploded, block_failed = _explode_inserts_one_level(block)
        exploded += block_exploded
        failed += block_failed
    if failed:
        _log(logger, f"  !! 图框 {dxf_path.name} 有 {failed} 个嵌套图块未能炸开。")
    if exploded:
        encoding = "utf-8" if doc.dxfversion >= "AC1021" else "gbk"
        doc.encoding = encoding if encoding == "utf-8" else "gbk"
        if encoding != "utf-8":
            doc.header["$DWGCODEPAGE"] = "ANSI_936"
        doc.saveas(str(dxf_path), encoding=encoding)
        _log(logger, f"图框块内已炸开一层嵌套图块 {exploded} 个：{dxf_path.name}")
    return exploded


def _attrib_tag(entity: Any) -> str:
    try:
        return str(entity.dxf.tag or "").strip()
    except Exception:
        return ""


def cad_text_tk_anchor(halign: int | None, valign: int | None) -> str:
    """Map CAD TEXT/ATTRIB alignment to a Tk Canvas text anchor."""
    try:
        horiz_code = int(halign or 0)
    except (TypeError, ValueError):
        horiz_code = 0
    try:
        vert_code = int(valign or 0)
    except (TypeError, ValueError):
        vert_code = 0
    horiz = "w" if horiz_code in {0, 3} else ("e" if horiz_code == 2 else "")
    vert = "s" if vert_code in {0, 1} else ("n" if vert_code == 3 else "")
    if not horiz and not vert:
        return "center"
    if not vert:
        return horiz
    if not horiz:
        return vert
    return f"{vert}{horiz}"


def stamp_preview_width_factor(raw: Any) -> float:
    """Keep preview glyphs as wide as CAD width factor, never fatter than 0.7."""
    try:
        factor = float(raw)
    except (TypeError, ValueError):
        factor = 0.7
    if factor <= 0:
        factor = 0.7
    return min(max(factor, 0.35), 0.7)


def _entity_halign_valign(entity: Any) -> tuple[int, int]:
    try:
        if _text_align_enum(entity) is TextEntityAlignment.MIDDLE_CENTER:
            return 1, 2
    except Exception:
        pass
    try:
        halign = int(entity.dxf.halign or 0)
    except Exception:
        halign = 0
    try:
        valign = int(entity.dxf.valign or 0)
    except Exception:
        valign = 0
    return halign, valign


def _aligned_attachment_point(entity: Any) -> tuple[float, float] | None:
    """Group 11 alignment point (logical 中中 center)."""
    try:
        halign = int(entity.dxf.halign or 0)
        valign = int(entity.dxf.valign or 0)
    except Exception:
        return None
    if halign == 0 and valign == 0:
        return None
    try:
        point = entity.dxf.align_point
        return float(point.x), float(point.y)
    except Exception:
        return None


def _insert_point(entity: Any) -> tuple[float, float] | None:
    aligned = _aligned_attachment_point(entity)
    if aligned is not None:
        return aligned
    try:
        placement = entity.get_placement()
        if isinstance(placement, tuple) and len(placement) >= 2:
            point = placement[1]
            return float(point.x), float(point.y)
    except Exception:
        pass
    try:
        insert = entity.dxf.insert
        return float(insert.x), float(insert.y)
    except Exception:
        return None


DEBUG_ATTRIB_LAYER = "JWW图签调试"
DEBUG_ATTRIB_COLOR = 1
DEBUG_TEXT_DOT_COLOR = 2
DEBUG_FRAME_RECT_COLOR = 4


def _ensure_debug_layer(doc: ezdxf.document.Drawing) -> None:
    if DEBUG_ATTRIB_LAYER in doc.layers:
        return
    doc.layers.add(DEBUG_ATTRIB_LAYER, dxfattribs={"color": DEBUG_ATTRIB_COLOR})


def _attrib_text_height(attrib: Any, fallback: float = 3.0) -> float:
    try:
        height = float(attrib.dxf.height)
    except (TypeError, ValueError, AttributeError):
        height = 0.0
    if height > 0:
        return height
    return fallback


DEBUG_TEXT_DOT_RADIUS_MM = 0.6
DEBUG_ATTRIB_CENTER_RADIUS_MM = 0.35


def _debug_circle_attribs() -> dict[str, Any]:
    return {
        "layer": DEBUG_ATTRIB_LAYER,
        "color": DEBUG_ATTRIB_COLOR,
        "linetype": "CONTINUOUS",
    }


def _debug_frame_rect_attribs() -> dict[str, Any]:
    return {
        "layer": DEBUG_ATTRIB_LAYER,
        "color": DEBUG_FRAME_RECT_COLOR,
        "linetype": "CONTINUOUS",
    }


def _draw_debug_detected_rect(msp: Any, rect: TempFrameRect) -> int:
    """Draw the JWW temp-frame rectangle used as the title-block search range."""
    _ensure_debug_layer(msp.doc)
    msp.add_lwpolyline(
        [
            (rect.min_x, rect.min_y),
            (rect.max_x, rect.min_y),
            (rect.max_x, rect.max_y),
            (rect.min_x, rect.max_y),
        ],
        close=True,
        dxfattribs=_debug_frame_rect_attribs(),
    )
    return 1


def _draw_attrib_position_debug(
    msp: Any,
    insert: Any,
    selected_tags: set[str],
    *,
    attrib_text_tolerance: float,
    texts: list[Any],
    rect: TempFrameRect,
    logger: LogCallback | None,
) -> int:
    drawn = 0
    doc = msp.doc
    _ensure_debug_layer(doc)
    attrib_points: list[tuple[float, float]] = []
    radius = max(float(attrib_text_tolerance), 0.0)
    mark = _debug_circle_attribs()
    for attrib in insert.attribs:
        tag = _attrib_tag(attrib)
        if tag not in selected_tags:
            continue
        point = _insert_point(attrib)
        if point is None:
            _log(logger, f"  !! 调试图签「{tag}」无法读取插入点。")
            continue
        attrib_points.append(point)
        if radius > 1e-9:
            msp.add_circle(point, radius=radius, dxfattribs=mark)
        msp.add_circle(point, radius=DEBUG_ATTRIB_CENTER_RADIUS_MM, dxfattribs=mark)
        height = _attrib_text_height(attrib)
        label_height = max(height * 0.65, 2.0)
        style = str(getattr(attrib.dxf, "style", "") or "Standard") or "Standard"
        label = msp.add_text(
            tag,
            dxfattribs={
                "layer": DEBUG_ATTRIB_LAYER,
                "color": DEBUG_ATTRIB_COLOR,
                "height": label_height,
                "style": style,
            },
        )
        gap = label_height * 0.2
        offset = (radius + gap) if radius > 1e-9 else gap
        label.set_placement(
            (point[0] - offset, point[1]),
            align=TextEntityAlignment.MIDDLE_RIGHT,
        )
        drawn += 1
    for text in texts:
        point = _text_match_point(text)
        if point is None or not _point_in_rect(point, rect):
            continue
        msp.add_circle(
            point,
            radius=DEBUG_TEXT_DOT_RADIUS_MM,
            dxfattribs={
                "layer": DEBUG_ATTRIB_LAYER,
                "color": DEBUG_TEXT_DOT_COLOR,
                "linetype": "CONTINUOUS",
            },
        )
        drawn += 1
    return drawn


def collect_frame_attribute_tags(dxf_path: Path) -> list[str]:
    return list(collect_frame_attribute_tag_styles(dxf_path).keys())


def collect_frame_attribute_points(dxf_path: Path) -> dict[str, tuple[float, float]]:
    """Return tag -> world middle-center point from a CAD frame DXF."""
    doc = ezdxf.readfile(str(dxf_path))
    points: dict[str, tuple[float, float]] = {}

    def add_point(tag: str, point: tuple[float, float] | None) -> None:
        name = str(tag or "").strip()
        if not name or point is None or name in points:
            return
        points[name] = point

    msp = doc.modelspace()
    for insert in msp.query("INSERT"):
        for attrib in insert.attribs:
            add_point(_attrib_tag(attrib), _insert_point(attrib))
        block_name = str(insert.dxf.name or "")
        if not block_name or block_name not in doc.blocks:
            continue
        if any(_attrib_tag(attrib) for attrib in insert.attribs):
            continue
        for attdef in doc.blocks[block_name].query("ATTDEF"):
            add_point(_attrib_tag(attdef), _insert_point(attdef))
    if not points:
        for attrib in msp.query("ATTRIB"):
            add_point(_attrib_tag(attrib), _insert_point(attrib))
        for attdef in msp.query("ATTDEF"):
            add_point(_attrib_tag(attdef), _insert_point(attdef))
    return points


def template_attribute_local_points(template: CadFrameTemplate) -> dict[str, tuple[float, float]]:
    world = collect_frame_attribute_points(template.dxf_path)
    return {
        tag: (point[0] - template.min_x, point[1] - template.min_y)
        for tag, point in world.items()
    }


def _attdef_style_values(attdef: Any) -> tuple[float, float]:
    height = _attrib_text_height(attdef)
    width_factor = _entity_width_factor(attdef)
    return height, width_factor


def collect_frame_attribute_tag_styles(dxf_path: Path) -> dict[str, tuple[float, float]]:
    """Read tag -> (height mm, width factor) from the frame block ATTDEF definitions."""
    doc = ezdxf.readfile(str(dxf_path))
    styles: dict[str, tuple[float, float]] = {}

    def add_style(tag: str, height: float, width_factor: float) -> None:
        if not tag or tag in styles:
            return
        styles[tag] = (height, width_factor)

    msp = doc.modelspace()
    for insert in msp.query("INSERT"):
        block_name = str(insert.dxf.name or "")
        if block_name and block_name in doc.blocks:
            for attdef in doc.blocks[block_name].query("ATTDEF"):
                tag = _attrib_tag(attdef)
                if tag:
                    add_style(tag, *_attdef_style_values(attdef))
            continue
        for attrib in insert.attribs:
            tag = _attrib_tag(attrib)
            if tag:
                add_style(tag, _attrib_text_height(attrib), _entity_width_factor(attrib))
    if not styles:
        for attdef in msp.query("ATTDEF"):
            tag = _attrib_tag(attdef)
            if tag:
                add_style(tag, *_attdef_style_values(attdef))
    return styles


def load_all_frame_attribute_tags(
    settings: TitleblockSettings,
    *,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool = False,
    logger: LogCallback | None = None,
    on_step: Callable[[str], None] | None = None,
) -> list[tuple[str, list[str]]]:
    """Read unique ATTDEF/ATTRIB tag names from every CAD frame file."""
    files = [str(path).strip() for path in settings.frame_files if str(path).strip()]
    if not files:
        return []
    staging = Path(tempfile.mkdtemp(prefix="jww_frame_tag_scan_"))
    try:
        prepared = _prepare_frame_dxf_paths(
            files,
            oda_exe=oda_exe,
            oda_version=oda_version,
            staging_dir=staging,
            logger=logger,
            hide_oda_ui=hide_oda_ui,
        )
        prepared_map = {source.resolve(): (source, dxf_path) for source, dxf_path in prepared}
        named: list[tuple[str, list[str]]] = []
        for raw in files:
            pair = prepared_map.get(Path(raw).resolve())
            if pair is None:
                continue
            source, dxf_path = pair
            if on_step:
                on_step(f"正在检查图框属性标签：{source.name}")
            tags = collect_frame_attribute_tags(dxf_path)
            named.append((source.name, tags))
            _log(logger, f"图框 {source.name} 图签属性标签 {len(tags)} 个。")
        return named
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def load_frame_attribute_info(
    settings: TitleblockSettings,
    *,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool = False,
    logger: LogCallback | None = None,
    frame_file: str | None = None,
) -> tuple[list[str], dict[str, tuple[float, float]], str]:
    """Read attribute names and styles from one CAD frame (cached DXF if possible)."""
    chosen = str(frame_file or "").strip()
    files = [chosen] if chosen else [str(path).strip() for path in settings.frame_files if str(path).strip()]
    files = files[:1]
    if not files:
        return [], {}, ""
    staging = Path(tempfile.mkdtemp(prefix="jww_frame_tags_"))
    try:
        prepared = _prepare_frame_dxf_paths(
            files,
            oda_exe=oda_exe,
            oda_version=oda_version,
            staging_dir=staging,
            logger=logger,
            hide_oda_ui=hide_oda_ui,
        )
        if not prepared:
            return [], {}, ""
        source, dxf_path = prepared[0]
        styles = collect_frame_attribute_tag_styles(dxf_path)
        return list(styles.keys()), styles, source.name
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def load_frame_attribute_tag_styles(
    settings: TitleblockSettings,
    *,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool = False,
) -> dict[str, tuple[float, float]]:
    _tags, styles, _name = load_frame_attribute_info(
        settings,
        oda_exe=oda_exe,
        oda_version=oda_version,
        hide_oda_ui=hide_oda_ui,
    )
    return styles


def load_frame_attribute_tags(
    settings: TitleblockSettings,
    *,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool = False,
    logger: LogCallback | None = None,
) -> list[str]:
    tags, _styles, _name = load_frame_attribute_info(
        settings,
        oda_exe=oda_exe,
        oda_version=oda_version,
        hide_oda_ui=hide_oda_ui,
        logger=logger,
    )
    return tags


def log_attribute_tag_differences(
    named_tags: list[tuple[str, list[str]]],
    logger: LogCallback | None,
) -> list[str]:
    lines = diff_attribute_tag_lists(named_tags)
    for line in lines:
        _log(logger, line)
    return lines


def log_template_attribute_tag_differences(
    templates: list[CadFrameTemplate],
    logger: LogCallback | None,
) -> list[str]:
    named = [
        (item.source_path.name, collect_frame_attribute_tags(item.dxf_path))
        for item in templates
    ]
    return log_attribute_tag_differences(named, logger)


def _iter_frame_extent_entities(layout: Any):
    stack = list(layout)
    while stack:
        entity = stack.pop()
        dxftype = str(entity.dxftype() or "").upper()
        if dxftype == "INSERT":
            try:
                stack.extend(list(entity.virtual_entities()))
            except Exception:
                continue
            continue
        if dxftype in {
            "TEXT",
            "MTEXT",
            "ATTRIB",
            "ATTDEF",
            "DIMENSION",
            "LEADER",
            "MLEADER",
            "MULTILEADER",
            "HATCH",
            "SOLID",
            "TRACE",
            "POINT",
            "IMAGE",
            "WIPEOUT",
            "VIEWPORT",
            "MLINE",
        }:
            continue
        yield entity


def _closed_rectangle_from_points(
    points: list[tuple[float, float]],
    *,
    closed: bool,
) -> tuple[float, float, float, float] | None:
    pts = list(points)
    if len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= COORD_TOLERANCE:
        pts = pts[:-1]
        closed = True
    if not closed or len(pts) < 4:
        return None
    xs = [item[0] for item in pts]
    ys = [item[1] for item in pts]
    min_x = min(xs)
    max_x = max(xs)
    min_y = min(ys)
    max_y = max(ys)
    if max_x - min_x <= COORD_TOLERANCE or max_y - min_y <= COORD_TOLERANCE:
        return None
    found: set[tuple[float, float]] = set()
    for x, y in pts:
        on_left = abs(x - min_x) <= COORD_TOLERANCE
        on_right = abs(x - max_x) <= COORD_TOLERANCE
        on_bottom = abs(y - min_y) <= COORD_TOLERANCE
        on_top = abs(y - max_y) <= COORD_TOLERANCE
        if not ((on_left or on_right) and (on_bottom or on_top)):
            return None
        found.add(
            (
                round(min_x if on_left else max_x, 6),
                round(min_y if on_bottom else max_y, 6),
            )
        )
    if len(found) < 4:
        return None
    return (min_x, min_y, max_x, max_y)


def _entity_vertex_points(entity: Any) -> list[tuple[float, float]]:
    dxftype = str(entity.dxftype() or "").upper()
    try:
        if dxftype == "LINE":
            start = entity.dxf.start
            end = entity.dxf.end
            return [(float(start.x), float(start.y)), (float(end.x), float(end.y))]
        if dxftype == "LWPOLYLINE":
            return [(float(pt[0]), float(pt[1])) for pt in entity.get_points("xy")]
        if dxftype == "POLYLINE":
            return [(float(vertex.dxf.location.x), float(vertex.dxf.location.y)) for vertex in entity.vertices]
        if dxftype in {"CIRCLE", "ARC"}:
            center = entity.dxf.center
            radius = float(entity.dxf.radius)
            cx = float(center.x)
            cy = float(center.y)
            return [(cx - radius, cy - radius), (cx + radius, cy + radius)]
        if dxftype == "ELLIPSE":
            extents = bbox.extents([entity], fast=True)
            if extents is not None and extents.has_data:
                return [
                    (float(extents.extmin.x), float(extents.extmin.y)),
                    (float(extents.extmax.x), float(extents.extmax.y)),
                ]
    except Exception:
        return []
    return []


_FRAME_EDGE_TYPES = frozenset({"LINE", "LWPOLYLINE", "POLYLINE"})


def measure_dxf_extents(dxf_path: Path) -> tuple[float, float, float, float]:
    """Measure the largest axis-aligned outer rectangle of frame-edge graphics.

    Uses LINE / LWPOLYLINE / POLYLINE vertices in model space (including geometry
    inside INSERT). Inner closed boxes, text, hatch and lineweight are ignored.
    """
    doc = ezdxf.readfile(str(dxf_path))
    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")
    fallback_min_x = fallback_min_y = float("inf")
    fallback_max_x = fallback_max_y = float("-inf")
    for entity in _iter_frame_extent_entities(doc.modelspace()):
        dxftype = str(entity.dxftype() or "").upper()
        points = _entity_vertex_points(entity)
        if not points:
            continue
        for x, y in points:
            if dxftype in _FRAME_EDGE_TYPES:
                min_x = min(min_x, x)
                min_y = min(min_y, y)
                max_x = max(max_x, x)
                max_y = max(max_y, y)
            fallback_min_x = min(fallback_min_x, x)
            fallback_min_y = min(fallback_min_y, y)
            fallback_max_x = max(fallback_max_x, x)
            fallback_max_y = max(fallback_max_y, y)
    if not math.isfinite(min_x):
        min_x, min_y, max_x, max_y = (
            fallback_min_x,
            fallback_min_y,
            fallback_max_x,
            fallback_max_y,
        )
    if not math.isfinite(min_x):
        extents = bbox.extents(doc.modelspace(), fast=True)
        if extents is None or not extents.has_data:
            raise ValueError(f"CAD 图框没有可测量范围：{dxf_path.name}")
        min_x = float(extents.extmin.x)
        min_y = float(extents.extmin.y)
        max_x = float(extents.extmax.x)
        max_y = float(extents.extmax.y)
    width = float(max_x) - float(min_x)
    height = float(max_y) - float(min_y)
    if width <= COORD_TOLERANCE or height <= COORD_TOLERANCE:
        raise ValueError(f"CAD 图框尺寸无效：{dxf_path.name}")
    return float(min_x), float(min_y), width, height


FRAME_DXF_CACHE_DIRNAME = "dxf"


def _frame_dxf_cache_path(source: Path) -> Path:
    return source.parent / FRAME_DXF_CACHE_DIRNAME / f"{source.stem}.dxf"


def _dwg_cache_is_fresh(source: Path, cached: Path) -> bool:
    if not cached.is_file():
        return False
    try:
        return cached.stat().st_mtime >= source.stat().st_mtime
    except OSError:
        return False


def _prepare_frame_dxf_paths(
    frame_files: list[str],
    *,
    oda_exe: Path | None,
    oda_version: str,
    staging_dir: Path,
    logger: LogCallback | None = None,
    hide_oda_ui: bool = False,
    progress: ProgressCallback | None = None,
    stage_progress: StageProgressCallback | None = None,
    total: int | None = None,
) -> list[tuple[Path, Path]]:
    """Resolve frame files to DXF paths, caching DWG conversions under <dir>/dxf/."""
    prepared: list[tuple[Path, Path]] = []
    dwg_sources: list[Path] = []

    for raw in frame_files:
        source = Path(str(raw).strip())
        if not source.is_file():
            raise FileNotFoundError(f"找不到 CAD 图框文件：{source}")
        suffix = source.suffix.lower()
        if suffix == ".dxf":
            prepared.append((source, source.resolve()))
        elif suffix == ".dwg":
            cached = _frame_dxf_cache_path(source)
            if _dwg_cache_is_fresh(source, cached):
                _log(logger, f"使用图框 DXF 缓存：{source.name}")
                prepared.append((source, cached.resolve()))
            else:
                dwg_sources.append(source)
        else:
            raise ValueError(f"图框文件仅支持 DWG 或 DXF：{source.name}")

    if dwg_sources:
        if oda_exe is None:
            raise FileNotFoundError("读取 DWG 图框需要 ODA File Converter。")
        step_total = max(int(total or len(frame_files)), 1)
        if progress:
            progress(0, step_total, f"正在用 ODA 转换 {len(dwg_sources)} 个图框 DWG...")
        if stage_progress:
            stage_progress(0, 0, "正在用 ODA 转换图框 DWG...")
        dwg_staging = staging_dir / "dwg"
        converted_dir = staging_dir / "converted"
        dwg_staging.mkdir(parents=True, exist_ok=True)
        converted_dir.mkdir(parents=True, exist_ok=True)
        for source in dwg_sources:
            shutil.copy2(source, dwg_staging / source.name)
        completed = convert_cad_folder(
            dwg_staging,
            converted_dir,
            oda_exe=oda_exe,
            output_version=oda_version,
            output_type="DXF",
            audit=True,
            hide_ui=hide_oda_ui,
        )
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip()
            raise RuntimeError(f"ODA 转换图框 DWG 失败：{detail or completed.returncode}")
        for source in dwg_sources:
            temp_dxf = converted_dir / f"{source.stem}.dxf"
            if not temp_dxf.is_file():
                raise FileNotFoundError(f"ODA 未生成图框 DXF：{source.name}")
            cache_dir = source.parent / FRAME_DXF_CACHE_DIRNAME
            cache_dir.mkdir(parents=True, exist_ok=True)
            cached = cache_dir / f"{source.stem}.dxf"
            had_cache = cached.is_file()
            shutil.copy2(temp_dxf, cached)
            if had_cache:
                _log(logger, f"图框 DXF 已更新（源 DWG 有变化）：{source.name}")
            else:
                _log(logger, f"图框已转为 DXF 并缓存至 {FRAME_DXF_CACHE_DIRNAME} 子目录：{source.name}")
            prepared.append((source, cached.resolve()))
    return prepared


def load_cad_frame_templates(
    settings: TitleblockSettings,
    *,
    oda_exe: Path | None,
    oda_version: str,
    logger: LogCallback | None = None,
    hide_oda_ui: bool = False,
    progress: ProgressCallback | None = None,
    stage_progress: StageProgressCallback | None = None,
) -> tuple[list[CadFrameTemplate], Path]:
    files = [str(path).strip() for path in settings.frame_files if str(path).strip()]
    total = max(len(files), 1)
    if progress:
        progress(0, total, "正在准备 CAD 图框...")
    if stage_progress:
        stage_progress(0, 0, "正在准备 CAD 图框文件...")
    staging = Path(tempfile.mkdtemp(prefix="jww_frames_"))
    prepared = _prepare_frame_dxf_paths(
        files,
        oda_exe=oda_exe,
        oda_version=oda_version,
        staging_dir=staging,
        logger=logger,
        hide_oda_ui=hide_oda_ui,
        progress=progress,
        stage_progress=stage_progress,
        total=total,
    )
    templates: list[CadFrameTemplate] = []
    for index, (source, dxf_path) in enumerate(prepared, start=1):
        if progress:
            progress(
                index - 1,
                total,
                f"正在读取图框尺寸（{index}/{len(prepared)}）：{source.name}",
            )
        if stage_progress:
            stage_progress(0, 0, f"正在测量 {source.name} ...")
        explode_frame_dxf(dxf_path, logger=logger)
        min_x, min_y, width, height = measure_dxf_extents(dxf_path)
        templates.append(
            CadFrameTemplate(
                source_path=source,
                dxf_path=dxf_path,
                min_x=min_x,
                min_y=min_y,
                width=width,
                height=height,
            )
        )
        _log(
            logger,
            f"图框尺寸 {source.name}：{width:.3f} x {height:.3f} mm",
        )
        if progress:
            progress(index, total, f"已完成 {index}/{len(prepared)}：{source.name}")
    if stage_progress:
        stage_progress(0, 0, "")
    return templates, staging


def match_cad_frame(
    rect: TempFrameRect,
    templates: list[CadFrameTemplate],
    tolerance: float,
    *,
    rotated: bool | None = None,
) -> CadFrameTemplate | None:
    """Match a JWW temp frame to a CAD template.

    CAD DWG frames are stored in their correct (unrotated) orientation.
    Unrotated JWW sheets prefer a same-orientation size match (594×841 → a1L).
    Sheets rotated -90° prefer the swapped size (594×841 → landscape a1), so the
    template can be turned clockwise 90° onto the current rectangle.
    """
    if rotated is None:
        rotated = bool(getattr(rect, "stamp_rotated", False))
    best: CadFrameTemplate | None = None
    best_key: tuple[int, float] | None = None
    for item in templates:
        direct = max(abs(rect.width - item.width), abs(rect.height - item.height))
        swapped = max(abs(rect.width - item.height), abs(rect.height - item.width))
        if rotated:
            if swapped <= tolerance:
                key = (0, swapped)
            elif direct <= tolerance:
                key = (1, direct)
            else:
                continue
        elif direct <= tolerance:
            key = (0, direct)
        elif swapped <= tolerance:
            key = (1, swapped)
        else:
            continue
        if best_key is None or key < best_key:
            best = item
            best_key = key
    return best


def cad_frame_place_rotated_cw90(
    rect: TempFrameRect,
    template: CadFrameTemplate,
    tolerance: float,
    *,
    rotated: bool | None = None,
) -> bool:
    """True when a correctly oriented CAD frame must be turned CW 90° to fit."""
    if rotated is None:
        rotated = bool(getattr(rect, "stamp_rotated", False))
    if not rotated:
        return False
    swapped = max(abs(rect.width - template.height), abs(rect.height - template.width))
    if swapped > tolerance:
        return False
    direct = max(abs(rect.width - template.width), abs(rect.height - template.height))
    return direct > tolerance or swapped <= direct + 1e-9


def cad_frame_place_matrix(
    rect: TempFrameRect,
    template: CadFrameTemplate,
    *,
    rotated_cw90: bool,
) -> Matrix44:
    """Move a correctly oriented CAD frame onto the JWW temp rectangle."""
    tx = float(template.min_x)
    ty = float(template.min_y)
    if not rotated_cw90:
        return Matrix44.translate(rect.min_x - tx, rect.min_y - ty, 0.0)
    to_origin = Matrix44.translate(-tx, -ty, 0.0)
    rotate = Matrix44.z_rotate(-math.pi / 2.0)
    to_pivot = Matrix44.translate(tx, ty, 0.0)
    shift = Matrix44.translate(
        rect.min_x - tx,
        rect.min_y - ty + float(template.width),
        0.0,
    )
    chain = getattr(Matrix44, "chain", None)
    if callable(chain):
        return chain(to_origin, rotate, to_pivot, shift)
    return shift @ to_pivot @ rotate @ to_origin


def partition_temp_frame_rects(
    rects: list[TempFrameRect],
    templates: list[CadFrameTemplate],
    tolerance: float,
) -> tuple[list[TempFrameRect], list[TempFrameRect]]:
    matched: list[TempFrameRect] = []
    unmatched: list[TempFrameRect] = []
    for rect in rects:
        if match_cad_frame(rect, templates, tolerance) is not None:
            matched.append(rect)
        else:
            unmatched.append(rect)
    return matched, unmatched


def describe_cad_frame_sizes(templates: list[CadFrameTemplate]) -> str:
    parts: list[str] = []
    seen: set[tuple[float, float]] = set()
    for item in templates:
        sizes = (
            (round(item.width, 3), round(item.height, 3)),
            (round(item.height, 3), round(item.width, 3)),
        )
        if sizes[0] in seen:
            continue
        seen.add(sizes[0])
        seen.add(sizes[1])
        parts.append(f"{item.width:.3f} x {item.height:.3f} mm（{item.source_path.name}）")
    return "；".join(parts)


def _entity_handles(layout: Any) -> set[str]:
    handles: set[str] = set()
    for entity in layout:
        handle = str(getattr(entity.dxf, "handle", "") or "")
        if handle:
            handles.add(handle)
    return handles


def collect_closed_paper_rects(doc: ezdxf.document.Drawing) -> list[TempFrameRect]:
    """Closed polyline rectangles in modelspace, for frames with no INSERT."""
    rects: list[TempFrameRect] = []
    for entity in doc.modelspace():
        dxftype = str(entity.dxftype() or "").upper()
        if dxftype not in {"LWPOLYLINE", "POLYLINE"}:
            continue
        points = _entity_vertex_points(entity)
        closed = bool(getattr(entity, "closed", False) or getattr(entity.dxf, "closed", False))
        raw = _closed_rectangle_from_points(points, closed=closed)
        if raw is None:
            continue
        rects.append(TempFrameRect(raw[0], raw[1], raw[2], raw[3]))
    return rects


def collect_modelspace_stamp_texts(
    doc: ezdxf.document.Drawing,
    rect: TempFrameRect,
    *,
    range_x: float | None = None,
    range_y: float | None = None,
    layout: Any | None = None,
    crop_br: bool = True,
    use_corner_points: bool = True,
) -> list[dict[str, Any]]:
    source = layout if layout is not None else doc.modelspace()
    if range_x is None or range_y is None or not crop_br:
        texts = _collect_single_line_texts(source, search=rect)
        return collect_stamp_dxf_texts(texts, rect)
    points = collect_layout_point_xy(source) if use_corner_points else []
    placement = stamp_placement_from_frame(
        rect,
        range_x,
        range_y,
        points=points,
        texts=None,
    )
    texts = _collect_single_line_texts(source, search=placement.search)
    return collect_stamp_dxf_texts(texts, placement.search, placement=placement)


def collect_modelspace_stamp_primitives(
    doc: ezdxf.document.Drawing,
    rect: TempFrameRect,
    *,
    range_x: float,
    range_y: float,
    layout: Any | None = None,
    crop_br: bool = True,
    use_corner_points: bool = True,
) -> list[dict[str, Any]]:
    """True crop of the DWG stamp: exploded frame geometry plus text strokes."""
    source = layout if layout is not None else doc.modelspace()
    points = collect_layout_point_xy(source) if use_corner_points else []
    if crop_br:
        placement = stamp_placement_from_frame(
            rect,
            range_x,
            range_y,
            points=points,
            texts=None,
        )
    else:
        placement = StampPlacement(
            orientation=STAMP_ORIENT_UNROTATED,
            search=rect,
            source=STAMP_SOURCE_DEFAULT,
            range_x=float(rect.width),
            range_y=float(rect.height),
        )
    stamp = placement.search

    def to_local(x: float, y: float) -> tuple[float, float]:
        return stamp_pair_local_xy(float(x), float(y), placement)

    return collect_dxf_stamp_crop_primitives(doc, stamp, to_local=to_local, layout=source)


def _suppress_insert_attribs(insert: Any) -> int:
    """Hide leftover ATTRIB so empty block tags do not cover JWW stamp TEXT."""
    changed = 0
    attribs = []
    try:
        attribs = list(insert.attribs)
    except Exception:
        attribs = []
    for attrib in attribs:
        try:
            attrib.dxf.text = ""
        except Exception:
            pass
        try:
            flags = int(getattr(attrib.dxf, "flags", 0) or 0)
            attrib.dxf.flags = flags | 2
        except Exception:
            try:
                attrib.dxf.invisible = 1
            except Exception:
                pass
        changed += 1
    return changed


def _import_exploded_frame(
    target_doc: ezdxf.document.Drawing,
    source_doc: ezdxf.document.Drawing,
    *,
    matrix: Matrix44,
) -> int:
    msp = target_doc.modelspace()
    before = _entity_handles(msp)
    importer = Importer(source_doc, target_doc)
    importer.import_entities(list(source_doc.modelspace()), target_layout=msp)
    importer.finalize()
    copied = 0
    for entity in list(msp):
        handle = str(getattr(entity.dxf, "handle", "") or "")
        if handle and handle in before:
            continue
        try:
            entity.transform(matrix)
        except Exception:
            pass
        copied += 1
    return copied


def _force_middle_center(
    entity: Any,
    point: tuple[float, float],
    *,
    source: Any | None = None,
) -> None:
    """Set TEXT 中中 for Jw_cad: group 11 at box center, group 10 at left baseline.

    ezdxf set_placement(MIDDLE_CENTER) writes both insert and align_point to the
    center. Jw_cad still draws TEXT from group 10 as the left baseline, so the
    glyph box would sit up-right of the cell. Mirror the ATTRIB path instead.
    """
    center = (float(point[0]), float(point[1]))
    metrics_source = source if source is not None else entity
    height = _entity_height(entity)
    source_height = _entity_height(metrics_source)
    advance = _text_advance_for_match(metrics_source)
    if source is not None and source_height > 0 and abs(height - source_height) > 1e-6:
        advance = advance * height / source_height
    if source is not None:
        source_width = _entity_width_factor(source)
        entity_width = _entity_width_factor(entity)
        if source_width > 0 and abs(entity_width - source_width) > 1e-6:
            advance = advance * entity_width / source_width
    rotation = _entity_rotation_rad(entity)
    left_x, left_y = _left_baseline_from_middle_center(
        center,
        advance=advance,
        height=height,
        rotation=rotation,
    )
    try:
        z = float(entity.dxf.insert.z)
    except Exception:
        z = 0.0
    try:
        entity.set_align_enum(TextEntityAlignment.MIDDLE_CENTER)
    except Exception:
        try:
            entity.dxf.halign = 1
            entity.dxf.valign = 2
        except Exception:
            pass
    try:
        entity.dxf.insert = (left_x, left_y, z)
        entity.dxf.align_point = (center[0], center[1], z)
    except Exception:
        try:
            entity.set_placement((center[0], center[1], z), align=TextEntityAlignment.MIDDLE_CENTER)
        except Exception:
            pass
    if advance > 0 and height > 0:
        _ensure_jww_text_box_metrics_xdata(
            entity,
            center=center,
            advance=advance,
            height=height,
        )


def _entity_height(entity: Any, fallback: float = 2.5) -> float:
    try:
        height = float(entity.dxf.height or 0.0)
    except (TypeError, ValueError, AttributeError):
        height = 0.0
    return height if height > 0 else fallback


def _entity_rotation_rad(entity: Any) -> float:
    try:
        return math.radians(float(entity.dxf.rotation or 0.0))
    except (TypeError, ValueError, AttributeError):
        return 0.0


def _attdef_for_tag(insert: Any, tag: str) -> Any | None:
    if not tag:
        return None
    try:
        block = insert.block()
    except Exception:
        return None
    if block is None:
        return None
    for attdef in block.query("ATTDEF"):
        if _attrib_tag(attdef) == tag:
            return attdef
    return None


_ATTRIB_SYNC_FIELDS = (
    "halign",
    "valign",
    "height",
    "rotation",
    "oblique",
    "style",
    "text_generation_flag",
    "thickness",
    "extrusion",
    "flags",
)


def _sync_attrib_flags_from_attdef(
    insert: Any,
    attrib: Any,
    *,
    width_factor: float | None = None,
) -> bool:
    """Copy ATTDEF style/alignment flags; keep world position from the INSERT."""
    tag = _attrib_tag(attrib)
    attdef = _attdef_for_tag(insert, tag)
    if attdef is None:
        return False
    for key in _ATTRIB_SYNC_FIELDS:
        if attdef.dxf.hasattr(key):
            try:
                setattr(attrib.dxf, key, getattr(attdef.dxf, key))
            except Exception:
                pass
    if width_factor is not None and width_factor > 0:
        attrib.dxf.width = _normalize_attrib_width_factor(float(width_factor))
    elif attdef.dxf.hasattr("width"):
        try:
            attrib.dxf.width = float(attdef.dxf.width)
        except Exception:
            pass
    if attdef.dxf.hasattr("field_length"):
        try:
            halign = int(attrib.dxf.halign or 0)
            valign = int(attrib.dxf.valign or 0)
        except Exception:
            halign = 0
            valign = 0
        try:
            if halign == 1 and valign == 2:
                attrib.dxf.field_length = 0
            else:
                attrib.dxf.field_length = int(attdef.dxf.field_length)
        except Exception:
            pass
    return True


def _rebuild_insert_attribs_from_attdef(insert: Any, values: dict[str, str]) -> bool:
    """Recreate ATTRIB entities from ATTDEF in world coordinates."""
    existing_texts: dict[str, str] = {}
    for attrib in insert.attribs:
        tag = _attrib_tag(attrib)
        if not tag:
            continue
        existing_texts[tag] = str(getattr(attrib.dxf, "text", "") or "")
    try:
        block = insert.block()
    except Exception:
        return False
    if block is None:
        return False
    try:
        attdefs = list(block.query("ATTDEF"))
    except Exception:
        attdefs = []
    if not attdefs:
        return False
    try:
        insert.delete_all_attribs()
    except Exception:
        pass
    created = 0
    try:
        for attdef in attdefs:
            tag = _attrib_tag(attdef)
            if not tag:
                continue
            if tag in values:
                text = str(values[tag])
            else:
                text = existing_texts.get(tag) or str(getattr(attdef.dxf, "text", "") or "")
            dxfattribs = attdef.dxfattribs(drop={"prompt", "handle"})
            dxfattribs["text"] = text
            w_ins, w_aln = _world_points_from_attdef(insert, attdef)
            dxfattribs["insert"] = w_ins
            try:
                halign = int(attdef.dxf.halign or 0)
                valign = int(attdef.dxf.valign or 0)
            except Exception:
                halign = 0
                valign = 0
            if halign != 0 or valign != 0:
                dxfattribs["align_point"] = w_aln
            location = dxfattribs.pop("insert")
            attrib_entity = insert.add_attrib(tag, text, location, dxfattribs)
            if halign == 1 and valign == 2:
                _apply_attrib_middle_center_insert(attrib_entity, (w_aln[0], w_aln[1]))
            created += 1
        if created and insert.seqend is None:
            insert.new_seqend()
    except Exception:
        return False
    return created > 0


def _world_points_from_attdef(
    insert: Any,
    attdef: Any,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    m = insert.matrix44()
    w_ins = m.transform(Vec3(attdef.dxf.insert))
    def_align = attdef.dxf.align_point if attdef.dxf.hasattr("align_point") else attdef.dxf.insert
    w_aln = m.transform(Vec3(def_align))
    return (
        (float(w_ins.x), float(w_ins.y), float(w_ins.z)),
        (float(w_aln.x), float(w_aln.y), float(w_aln.z)),
    )


def _attrib_middle_center_world_point(insert: Any, attrib: Any) -> tuple[float, float] | None:
    """World-space 中中 point for an ATTRIB, preferring ATTDEF align_point."""
    tag = _attrib_tag(attrib)
    attdef = _attdef_for_tag(insert, tag)
    if attdef is not None:
        try:
            halign = int(attrib.dxf.halign or attdef.dxf.halign or 0)
            valign = int(attrib.dxf.valign or attdef.dxf.valign or 0)
        except Exception:
            halign = 1
            valign = 2
        if halign == 1 and valign == 2:
            _w_ins, w_aln = _world_points_from_attdef(insert, attdef)
            return w_aln[0], w_aln[1]
    point = _aligned_attachment_point(attrib)
    if point is not None:
        return point
    return _insert_point(attrib)


def _attrib_position_advance_scale(tag: str) -> float:
    return ATTRIB_TAG_POSITION_ADVANCE_SCALE.get(tag, 1.0)


def _left_baseline_from_middle_center(
    center: tuple[float, float],
    *,
    advance: float,
    height: float,
    rotation: float,
) -> tuple[float, float]:
    along_x = math.cos(rotation)
    along_y = math.sin(rotation)
    up_x = -math.sin(rotation)
    up_y = math.cos(rotation)
    return (
        center[0] - along_x * advance * 0.5 - up_x * height * 0.5,
        center[1] - along_y * advance * 0.5 - up_y * height * 0.5,
    )


def _middle_center_baseline_insert(
    attrib: Any,
    center: tuple[float, float],
    *,
    jww_text: Any | None = None,
) -> tuple[float, float]:
    """Compute group-10 left baseline from group-11 center using CAD font metrics.

    AutoCAD / 浩辰 only rewrite group 10 from the SHX glyph box when the attribute
    editor is confirmed. Matching that measurement here keeps 中中 without a
    no-op edit. JWW box span is a fallback when SHX cannot be measured.
    """
    height = _entity_height(attrib)
    rotation = _entity_rotation_rad(attrib)
    measured = _measure_attrib_text_advance(attrib)
    advance: float | None = measured if measured is not None and measured > 0 else None
    if (advance is None or advance <= 0) and jww_text is not None:
        advance = _advance_for_attrib_from_jww_text(jww_text, attrib)
    if advance is None or advance <= 0:
        advance = _attrib_fit_text_advance(attrib)
    advance *= _attrib_position_advance_scale(_attrib_tag(attrib))
    return _left_baseline_from_middle_center(
        center,
        advance=advance,
        height=height,
        rotation=rotation,
    )


def _apply_attrib_middle_center_insert(
    attrib: Any,
    center: tuple[float, float],
    *,
    jww_text: Any | None = None,
) -> None:
    """Write 中中: align_point at center, insert at measured left baseline (group 10/11)."""
    try:
        z = float(attrib.dxf.insert.z)
    except Exception:
        z = 0.0
    center_loc = (float(center[0]), float(center[1]), z)
    left_x, left_y = _middle_center_baseline_insert(
        attrib,
        (center[0], center[1]),
        jww_text=jww_text,
    )
    try:
        attrib.set_align_enum(TextEntityAlignment.MIDDLE_CENTER)
    except Exception:
        attrib.dxf.halign = 1
        attrib.dxf.valign = 2
    attrib.dxf.insert = (left_x, left_y, z)
    attrib.dxf.align_point = center_loc
    try:
        attrib.dxf.field_length = 0
    except Exception:
        pass
    try:
        attrib.dxf.lock_position = 1
    except Exception:
        pass


def _sync_attrib_placement_from_attdef(
    insert: Any,
    attrib: Any,
) -> bool:
    """Sync world insert/align from ATTDEF so display matches the logical point."""
    tag = _attrib_tag(attrib)
    attdef = _attdef_for_tag(insert, tag)
    if attdef is None:
        return False
    try:
        halign = int(attrib.dxf.halign or 0)
        valign = int(attrib.dxf.valign or 0)
    except Exception:
        halign = 1
        valign = 2
    w_ins, w_aln = _world_points_from_attdef(insert, attdef)
    attrib.dxf.halign = halign
    attrib.dxf.valign = valign
    if halign == 1 and valign == 2:
        _apply_attrib_middle_center_insert(
            attrib,
            (w_aln[0], w_aln[1]),
        )
        return True
    attrib.dxf.insert = w_ins
    attrib.dxf.align_point = w_aln
    return True


def _ensure_attrib_display_alignment(
    attrib: Any,
    fallback_center: tuple[float, float],
) -> None:
    """Fallback alignment when no ATTDEF is available in the block."""
    try:
        halign = int(attrib.dxf.halign or 0)
        valign = int(attrib.dxf.valign or 0)
    except Exception:
        halign = 1
        valign = 2
    point = _aligned_attachment_point(attrib)
    if point is None:
        point = fallback_center
    if halign == 1 and valign == 2:
        _apply_attrib_middle_center_insert(attrib, point)
        return
    try:
        z = float(attrib.dxf.insert.z)
    except Exception:
        z = 0.0
    loc = (float(point[0]), float(point[1]), z)
    attrib.dxf.halign = halign
    attrib.dxf.valign = valign
    attrib.dxf.insert = loc
    attrib.dxf.align_point = loc


def _finalize_attrib_alignment(
    insert: Any,
    attrib: Any,
    *,
    center: tuple[float, float],
    jww_text: Any | None = None,
) -> None:
    width_factor = _entity_width_factor(attrib)
    _sync_attrib_flags_from_attdef(insert, attrib, width_factor=width_factor)
    try:
        halign = int(attrib.dxf.halign or 0)
        valign = int(attrib.dxf.valign or 0)
    except Exception:
        halign = 1
        valign = 2
    align_center = _attrib_middle_center_world_point(insert, attrib) or center
    if halign == 1 and valign == 2:
        _apply_attrib_middle_center_insert(attrib, align_center, jww_text=jww_text)
        return
    if _sync_attrib_placement_from_attdef(insert, attrib):
        return
    _ensure_attrib_display_alignment(attrib, align_center)


def _refresh_insert_attrib_placements(
    insert: Any,
    selected_tags: set[str],
) -> int:
    """Re-apply 中中 placement after text/style changes, like AutoCAD attribute OK."""
    refreshed = 0
    for attrib in insert.attribs:
        tag = _attrib_tag(attrib)
        if tag not in selected_tags:
            continue
        if not str(getattr(attrib.dxf, "text", "") or "").strip():
            continue
        try:
            halign = int(attrib.dxf.halign or 0)
            valign = int(attrib.dxf.valign or 0)
        except Exception:
            continue
        if halign != 1 or valign != 2:
            continue
        center = _attrib_middle_center_world_point(insert, attrib)
        if center is None:
            continue
        _apply_attrib_middle_center_insert(attrib, center)
        refreshed += 1
    return refreshed


def _refresh_titleblock_attrib_placements(
    doc: ezdxf.document.Drawing,
    selected_tags: set[str],
    *,
    logger: LogCallback | None = None,
) -> int:
    refreshed = 0
    for insert in doc.modelspace().query("INSERT"):
        count = _refresh_insert_attrib_placements(insert, selected_tags)
        if count:
            refreshed += count
    if refreshed and logger:
        _log(logger, f"  -> 已刷新 {refreshed} 个图签属性的正中定位（等同属性编辑器确定）。")
    return refreshed


def _segment_from_dxf_entity(entity: Any) -> tuple[float, float, float, float] | None:
    dxftype = str(getattr(entity, "dxftype", lambda: "")() or "").upper()
    if dxftype == "LINE":
        try:
            start = entity.dxf.start
            end = entity.dxf.end
            return float(start.x), float(start.y), float(end.x), float(end.y)
        except Exception:
            return None
    if dxftype == "LWPOLYLINE":
        try:
            points = list(entity.get_points("xy"))
        except Exception:
            return None
        if len(points) != 2:
            return None
        return float(points[0][0]), float(points[0][1]), float(points[1][0]), float(points[1][1])
    return None


def _iter_entity_segments(entity: Any):
    """Yield axis-candidate segments from LINE / LWPOLYLINE / POLYLINE."""
    dxftype = str(getattr(entity, "dxftype", lambda: "")() or "").upper()
    if dxftype == "LINE":
        segment = _segment_from_dxf_entity(entity)
        if segment is not None:
            yield segment
        return
    points: list[tuple[float, float]] = []
    closed = False
    try:
        if dxftype == "LWPOLYLINE":
            points = [(float(pt[0]), float(pt[1])) for pt in entity.get_points("xy")]
            closed = bool(getattr(entity, "closed", False))
        elif dxftype == "POLYLINE":
            points = [
                (float(vertex.dxf.location.x), float(vertex.dxf.location.y))
                for vertex in entity.vertices
            ]
            closed = bool(
                getattr(entity, "is_closed", False) or getattr(entity.dxf, "closed", False)
            )
        else:
            return
    except Exception:
        return
    if len(points) < 2:
        return
    for index in range(len(points) - 1):
        x1, y1 = points[index]
        x2, y2 = points[index + 1]
        yield x1, y1, x2, y2
    if closed:
        x1, y1 = points[-1]
        x2, y2 = points[0]
        yield x1, y1, x2, y2


def _merge_vertical_lines(
    verticals: list[tuple[float, float, float]],
    *,
    tol: float = FRAME_ASSEMBLE_TOLERANCE,
) -> list[tuple[float, float, float]]:
    if not verticals:
        return []
    merged: list[list[float]] = []
    for vx, y0, y1 in sorted(verticals, key=lambda item: item[0]):
        y_min, y_max = (y0, y1) if y0 <= y1 else (y1, y0)
        if merged and abs(merged[-1][0] - vx) <= tol:
            merged[-1][0] = (merged[-1][0] + vx) * 0.5
            merged[-1][1] = min(merged[-1][1], y_min)
            merged[-1][2] = max(merged[-1][2], y_max)
        else:
            merged.append([vx, y_min, y_max])
    return [(item[0], item[1], item[2]) for item in merged]


def _vertical_intersects_rect(
    vx: float,
    y_min: float,
    y_max: float,
    rect: TempFrameRect,
    *,
    tol: float = FRAME_ASSEMBLE_TOLERANCE,
) -> bool:
    if vx < rect.min_x - tol or vx > rect.max_x + tol:
        return False
    return not (y_max < rect.min_y - tol or y_min > rect.max_y + tol)


def _collect_insert_vertical_lines(insert: Any, search_rect: TempFrameRect) -> list[tuple[float, float, float]]:
    """Collect axis-aligned vertical frame lines from a title-block INSERT in world coordinates."""
    verticals: list[tuple[float, float, float]] = []
    try:
        entities = list(insert.virtual_entities())
    except Exception:
        entities = []
    for entity in entities:
        for segment in _iter_entity_segments(entity):
            side = _axis_aligned_sides(*segment)
            if side is None or side[0] != "V":
                continue
            vx, y_min, y_max = side[1], side[2], side[3]
            if not _vertical_intersects_rect(vx, y_min, y_max, search_rect):
                continue
            verticals.append((vx, y_min, y_max))
    return _merge_vertical_lines(verticals)


def _collect_layout_vertical_lines(
    layout: Any,
    search_rect: TempFrameRect,
    *,
    handles: set[str] | None = None,
) -> list[tuple[float, float, float]]:
    """Collect vertical grid lines from modelspace, optionally limited to imported handles."""
    verticals: list[tuple[float, float, float]] = []
    try:
        entities = list(layout)
    except Exception:
        return []
    for entity in entities:
        handle = str(getattr(entity.dxf, "handle", "") or "")
        dxftype = str(getattr(entity, "dxftype", lambda: "")() or "").upper()
        if handles is not None and handle and handle not in handles:
            continue
        items: list[Any]
        if dxftype == "INSERT":
            try:
                items = list(entity.virtual_entities())
            except Exception:
                items = []
        else:
            items = [entity]
        for item in items:
            for segment in _iter_entity_segments(item):
                side = _axis_aligned_sides(*segment)
                if side is None or side[0] != "V":
                    continue
                vx, y_min, y_max = side[1], side[2], side[3]
                if not _vertical_intersects_rect(vx, y_min, y_max, search_rect):
                    continue
                verticals.append((vx, y_min, y_max))
    return _merge_vertical_lines(verticals)


def _attrib_cell_x_bounds(
    center: tuple[float, float],
    verticals: list[tuple[float, float, float]],
    *,
    tol: float = FRAME_ASSEMBLE_TOLERANCE,
) -> tuple[float, float] | None:
    cx, cy = center
    left: float | None = None
    right: float | None = None
    for vx, y_min, y_max in verticals:
        if cy < y_min - tol or cy > y_max + tol:
            continue
        if vx < cx - tol:
            if left is None or vx > left:
                left = vx
        elif vx > cx + tol:
            if right is None or vx < right:
                right = vx
    if left is None or right is None:
        return None
    if right - left <= tol:
        return None
    return left, right


def _is_near_horizontal_text(entity: Any) -> bool:
    rotation = math.degrees(_entity_rotation_rad(entity)) % 360.0
    return rotation <= 1.0 or rotation >= 359.0 or abs(rotation - 180.0) <= 1.0


def _analyze_attrib_text_composition(content: str) -> AttribTextComposition:
    """Count hanzi, Latin letters, and other symbols separately for width fitting."""
    hanzi = 0
    latin = 0
    other = 0
    for char in content:
        if not char:
            continue
        code = ord(char)
        if 0xFF61 <= code <= 0xFF9F:
            other += 1
            continue
        if 0xFF00 <= code <= 0xFFEF:
            hanzi += 1
            continue
        if char.isascii():
            if char.isalpha():
                latin += 1
            else:
                other += 1
            continue
        hanzi += 1
    return AttribTextComposition(hanzi=hanzi, latin=latin, other=other)


def _composition_cell_count(
    composition: AttribTextComposition,
    *,
    hanzi_cell: float | None = None,
) -> float:
    hanzi_width = hanzi_cell if hanzi_cell is not None else ATTRIB_HANZI_WIDTH_CELL
    return (
        composition.hanzi * hanzi_width
        + composition.latin * ATTRIB_LATIN_WIDTH_CELL
        + composition.other * ATTRIB_OTHER_WIDTH_CELL
    )


def _estimated_advance_from_composition(
    composition: AttribTextComposition,
    *,
    height: float,
    width_factor: float,
    hanzi_cell: float | None = None,
) -> float:
    return (
        _composition_cell_count(composition, hanzi_cell=hanzi_cell)
        * height
        * width_factor
    )


def _format_attrib_composition(composition: AttribTextComposition) -> str:
    return (
        f"汉字 {composition.hanzi} 个、英文字母 {composition.latin} 个、"
        f"其他 {composition.other} 个"
    )


def _resolve_attrib_bigfont_name(attrib: Any) -> str | None:
    doc = getattr(attrib, "doc", None)
    if doc is None:
        return None
    style_name = str(getattr(attrib.dxf, "style", "") or "Standard").strip() or "Standard"
    try:
        style = doc.styles.get(style_name)
    except Exception:
        style = None
    if style is None:
        return None
    font_name = str(getattr(style.dxf, "bigfont", "") or "").strip()
    if not font_name:
        return None
    lower = font_name.lower()
    if lower.endswith((".shx", ".shp", ".ttf", ".otf", ".ttc", ".lff")):
        return font_name
    return f"{font_name}.shx"


def _hanzi_width_cell_for_attrib(
    attrib: Any,
    composition: AttribTextComposition,
) -> float:
    if composition.hanzi <= 0:
        return ATTRIB_HANZI_WIDTH_CELL
    if _resolve_attrib_bigfont_name(attrib):
        return ATTRIB_HANZI_BIGFONT_WIDTH_CELL
    return ATTRIB_HANZI_WIDTH_CELL


def _estimated_text_advance_for_attrib_fit(
    entity: Any,
    *,
    width_factor: float | None = None,
) -> float:
    content = str(getattr(entity.dxf, "text", "") or "")
    if not content:
        return 0.0
    height = _entity_height(entity)
    factor = width_factor if width_factor is not None else _entity_width_factor(entity)
    composition = _analyze_attrib_text_composition(content)
    hanzi_cell = _hanzi_width_cell_for_attrib(entity, composition)
    return _estimated_advance_from_composition(
        composition,
        height=height,
        width_factor=factor,
        hanzi_cell=hanzi_cell,
    )


def _resolve_attrib_font_name(attrib: Any) -> str | None:
    doc = getattr(attrib, "doc", None)
    if doc is None:
        return None
    style_name = str(getattr(attrib.dxf, "style", "") or "Standard").strip() or "Standard"
    try:
        style = doc.styles.get(style_name)
    except Exception:
        style = None
    if style is None:
        return None
    font_name = str(getattr(style.dxf, "font", "") or "").strip()
    if not font_name:
        return None
    lower = font_name.lower()
    if lower.endswith((".shx", ".shp", ".ttf", ".otf", ".ttc", ".lff")):
        return font_name
    return f"{font_name}.shx"


def _resolve_attrib_font_paths(attrib: Any) -> tuple[Path | None, Path | None]:
    """Resolve SHX + bigfont paths from the ATTRIB text style."""
    from jww_to_dwg.pdf_fonts import find_shx_font
    from jww_to_dwg.text_settings import DEFAULT_BIG_FONT, DEFAULT_SHX_FONT

    shx_name = _resolve_attrib_font_name(attrib)
    big_name = _resolve_attrib_bigfont_name(attrib)
    shx_path = find_shx_font(shx_name or DEFAULT_SHX_FONT)
    big_path = find_shx_font(big_name) if big_name else None
    if shx_path is None:
        shx_path = find_shx_font(DEFAULT_SHX_FONT)
    if big_path is None and big_name:
        big_path = find_shx_font(DEFAULT_BIG_FONT)
    return shx_path, big_path


def _measure_attrib_text_advance(
    attrib: Any,
    *,
    width_factor: float | None = None,
) -> float | None:
    """Measure ATTRIB width with the dual-SHX engine used by PDF rendering."""
    from jww_to_dwg.pdf_fonts import contains_cjk, get_dual_shx_font
    from jww_to_dwg.shx_bigfont import measure_cad_text_advance
    from jww_to_dwg.text_settings import DEFAULT_BIG_FONT

    content = str(getattr(attrib.dxf, "text", "") or "")
    if not content:
        return 0.0
    height = _entity_height(attrib)
    factor = width_factor if width_factor is not None else _entity_width_factor(attrib)
    shx_path, big_path = _resolve_attrib_font_paths(attrib)
    if shx_path is None:
        return None
    if big_path is None and contains_cjk(content):
        from jww_to_dwg.pdf_fonts import find_shx_font

        big_path = find_shx_font(DEFAULT_BIG_FONT)
    dual_font = None
    if big_path is not None and big_path.is_file():
        try:
            dual_font = get_dual_shx_font(shx_path, big_path)
        except Exception:
            dual_font = None
    return measure_cad_text_advance(
        content,
        cap_height=height,
        width_factor=factor,
        shx_path=shx_path,
        bigfont_path=big_path,
        dual_font=dual_font,
    )


def _attrib_fit_text_advance(
    attrib: Any,
    *,
    width_factor: float | None = None,
) -> float:
    """Measure rendered ATTRIB width; fall back to composition estimate if needed."""
    content = str(getattr(attrib.dxf, "text", "") or "")
    if not content:
        return 0.0
    estimated = _estimated_text_advance_for_attrib_fit(
        attrib,
        width_factor=width_factor,
    )
    measured = _measure_attrib_text_advance(attrib, width_factor=width_factor)
    composition = _analyze_attrib_text_composition(content)
    if measured is not None and measured > 0:
        if composition.latin >= 2:
            return max(measured * ATTRIB_LATIN_ADVANCE_SAFETY, estimated)
        return measured
    if composition.latin >= 2:
        return estimated * ATTRIB_LATIN_ADVANCE_SAFETY
    return estimated


def _attrib_cell_target_fill(tag: str) -> float:
    return ATTRIB_TAG_CELL_TARGET_FILL.get(tag, ATTRIB_CELL_TARGET_FILL)


def _normalize_attrib_width_factor(factor: float) -> float:
    return round(max(MIN_ATTRIB_WIDTH_FACTOR, factor), 2)


def _apply_width_factor_limits(
    tag: str,
    factor: float,
    *,
    skip_tag_min: bool = False,
) -> float:
    cap = ATTRIB_TAG_MAX_WIDTH_FACTOR.get(tag)
    if cap is not None:
        factor = min(factor, cap)
    if not skip_tag_min:
        floor = ATTRIB_TAG_MIN_WIDTH_FACTOR.get(tag)
        if floor is not None:
            factor = max(factor, floor)
    return _normalize_attrib_width_factor(factor)


def _advance_at_unit_width_factor(attrib: Any) -> float:
    return _attrib_fit_text_advance(attrib, width_factor=1.0)


def _attrib_cell_target_width(
    center: tuple[float, float],
    verticals: list[tuple[float, float, float]],
    tag: str,
) -> float | None:
    bounds = _attrib_cell_x_bounds(center, verticals)
    if bounds is None:
        return None
    left, right = bounds
    available = ((right - left) - 2.0 * ATTRIB_CELL_PADDING_MM) * ATTRIB_FIT_WIDTH_SAFETY
    if available <= 0:
        return None
    return available * _attrib_cell_target_fill(tag)


def _text_cell_inner_width(
    center: tuple[float, float],
    verticals: list[tuple[float, float, float]],
) -> float | None:
    """Inner width of the table cell around a TEXT center, leaving line padding."""
    bounds = _attrib_cell_x_bounds(center, verticals)
    if bounds is None:
        return None
    left, right = bounds
    available = ((right - left) - 2.0 * ATTRIB_CELL_PADDING_MM) * ATTRIB_FIT_WIDTH_SAFETY
    if available <= 0:
        return None
    return available


def _cell_fit_attrib_width_factor(
    attrib: Any,
    tag: str,
    center: tuple[float, float],
    verticals: list[tuple[float, float, float]] | None,
) -> float:
    """Keep height; shrink width factor only when the string would overflow the cell."""
    current = _entity_width_factor(attrib)
    if not verticals:
        return current
    target = _attrib_cell_target_width(center, verticals, tag)
    if target is None or target <= 0:
        return current
    advance = _attrib_fit_text_advance(attrib, width_factor=current)
    if advance <= 0 or advance <= target + COORD_TOLERANCE:
        return current
    factor = max(MIN_ATTRIB_WIDTH_FACTOR, current * (target / advance))
    return _apply_width_factor_limits(tag, factor, skip_tag_min=True)


def _fit_text_width_factor_to_cell(
    entity: Any,
    center: tuple[float, float],
    verticals: list[tuple[float, float, float]] | None,
) -> float | None:
    """Keep original width factor unless TEXT overflows the cell; then shrink only."""
    if not verticals or not _is_near_horizontal_text(entity):
        return None
    target = _text_cell_inner_width(center, verticals)
    if target is None or target <= 0:
        return None
    current = _entity_width_factor(entity)
    advance = _attrib_fit_text_advance(entity, width_factor=current)
    if advance <= 0:
        return None
    if advance <= target + COORD_TOLERANCE:
        return None
    factor = current * (target / advance)
    factor = max(MIN_ATTRIB_WIDTH_FACTOR, min(current, factor))
    factor = _normalize_attrib_width_factor(factor)
    try:
        entity.dxf.width = factor
    except Exception:
        return None
    return factor


def _derive_attrib_width_factor(
    attrib: Any,
    tag: str,
    jww_text: Any | None,
    center: tuple[float, float],
    verticals: list[tuple[float, float, float]] | None,
) -> float:
    """Derive width factor from JWW total span, then fit inside the table cell."""
    if jww_text is not None:
        jww_span = _jww_scaled_span_at_attrib_height(jww_text, attrib)
        unit_advance = _advance_at_unit_width_factor(attrib)
        if jww_span and jww_span > 0 and unit_advance > 0:
            factor = jww_span / unit_advance
        else:
            factor = _entity_width_factor(jww_text)
        factor *= ATTRIB_TAG_WIDTH_FACTOR_SCALE.get(tag, 1.0)
    else:
        factor = _entity_width_factor(attrib)

    cell_constrained = False
    if verticals:
        target = _attrib_cell_target_width(center, verticals, tag)
        if target and target > 0:
            advance = _attrib_fit_text_advance(attrib, width_factor=factor)
            if advance > target + COORD_TOLERANCE:
                factor = max(MIN_ATTRIB_WIDTH_FACTOR, factor * (target / advance))
                cell_constrained = True

    return _apply_width_factor_limits(tag, factor, skip_tag_min=cell_constrained)


@dataclass(frozen=True)
class MatchedInsertAttribs:
    filled_values: dict[str, str]
    tag_jww_texts: dict[str, Any]
    expected_tags: tuple[str, ...]
    expected: int
    filled: int
    missing_tags: tuple[str, ...]
    leftover_texts: tuple[str, ...]
    used_handles: frozenset[str]


@dataclass
class InsertAttribJob:
    insert: Any
    matched: MatchedInsertAttribs
    stamp_texts: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class RectAttribBatch:
    search_rect: TempFrameRect
    existing_texts: list[Any]
    jobs: list[InsertAttribJob]


def _merge_shared_attrib_width_factors(
    shared: dict[str, float],
    new_factors: dict[str, float],
) -> None:
    """Keep the smallest width factor per tag so every sheet stays inside its cell."""
    for tag, factor in new_factors.items():
        normalized = _normalize_attrib_width_factor(factor)
        current = shared.get(tag)
        if current is None:
            shared[tag] = normalized
        else:
            shared[tag] = min(current, normalized)


def _derive_attrib_width_factor_for_content(
    attrib: Any,
    tag: str,
    content: str,
    jww_text: Any | None,
    center: tuple[float, float],
    verticals: list[tuple[float, float, float]] | None,
) -> float:
    old_text = str(getattr(attrib.dxf, "text", "") or "")
    try:
        attrib.dxf.text = content
        return _derive_attrib_width_factor(attrib, tag, jww_text, center, verticals)
    finally:
        attrib.dxf.text = old_text


def _collect_insert_attrib_width_factors(
    insert: Any,
    matched: MatchedInsertAttribs,
    search_rect: TempFrameRect,
    selected_tags: set[str],
) -> dict[str, float]:
    verticals = _collect_insert_vertical_lines(insert, search_rect)
    factors: dict[str, float] = {}
    for attrib in insert.attribs:
        tag = _attrib_tag(attrib)
        if tag not in selected_tags or tag not in matched.filled_values:
            continue
        center = _insert_point(attrib)
        if center is None:
            continue
        factors[tag] = _derive_attrib_width_factor_for_content(
            attrib,
            tag,
            matched.filled_values[tag],
            matched.tag_jww_texts.get(tag),
            center,
            verticals or None,
        )
    return factors


def _write_insert_attrib_values(
    insert: Any,
    values: dict[str, str],
    selected_tags: set[str],
    *,
    tag_jww_texts: dict[str, Any] | None = None,
    cell_verticals: list[tuple[float, float, float]] | None = None,
    shared_width_factors: dict[str, float] | None = None,
    manual_tag_styles: dict[str, tuple[float, float]] | None = None,
    auto_fill_styles: bool = True,
    cell_fit_only: bool = False,
    logger: LogCallback | None = None,
) -> None:
    """Write tag values; rebuild from ATTDEF, then apply width factor and alignment."""
    jww_texts = tag_jww_texts or {}
    verticals = cell_verticals or []
    shared = shared_width_factors or {}
    manual_styles = manual_tag_styles or {}
    selected_values = {
        tag: values[tag]
        for tag in values
        if tag in selected_tags
    }
    rebuilt = _rebuild_insert_attribs_from_attdef(insert, selected_values)
    if rebuilt:
        _log(logger, f"  -> 已从 ATTDEF 重建 {len(selected_values)} 个图签属性。")
    for attrib in insert.attribs:
        tag = _attrib_tag(attrib)
        center = _insert_point(attrib)
        if tag in values and not rebuilt:
            attrib.dxf.text = values[tag]
        if center is None:
            continue
        jww_text = jww_texts.get(tag) if tag in selected_tags else None
        manual_height: float | None = None
        manual_width: float | None = None
        if tag in selected_tags:
            base_width = _entity_width_factor(attrib)
            if not auto_fill_styles and tag in manual_styles:
                manual_height, manual_width = manual_styles[tag]
            elif cell_fit_only:
                derived_width = _cell_fit_attrib_width_factor(
                    attrib, tag, center, verticals or None
                )
                if abs(derived_width - base_width) > 1e-6:
                    attrib.dxf.width = derived_width
                    _log(
                        logger,
                        f"  -> 图签「{tag}」字高保持 {_entity_height(attrib):g} mm，"
                        f"宽度因子 {base_width:.2f} 按单元格调整为 {derived_width:.2f}。",
                    )
            elif tag in shared:
                derived_width = shared[tag]
                source = "统一"
                if abs(derived_width - base_width) > 1e-6:
                    attrib.dxf.width = derived_width
                    _log(
                        logger,
                        f"  -> 图签「{tag}」宽度因子 {base_width:.2f} 按{source}调整为 {derived_width:.2f}。",
                    )
            else:
                derived_width = _derive_attrib_width_factor(
                    attrib,
                    tag,
                    jww_text,
                    center,
                    verticals or None,
                )
                source = "JWW字宽" if jww_text is not None else "单元格"
                if abs(derived_width - base_width) > 1e-6:
                    attrib.dxf.width = derived_width
                    _log(
                        logger,
                        f"  -> 图签「{tag}」宽度因子 {base_width:.2f} 按{source}调整为 {derived_width:.2f}。",
                    )
        _finalize_attrib_alignment(
            insert,
            attrib,
            center=center,
            jww_text=jww_text,
        )
        if manual_height is not None and manual_width is not None:
            old_height = _entity_height(attrib)
            base_width = _entity_width_factor(attrib)
            normalized_width = _normalize_attrib_width_factor(float(manual_width))
            attrib.dxf.height = float(manual_height)
            if abs(normalized_width - base_width) > 1e-6:
                attrib.dxf.width = normalized_width
            align_center = _attrib_middle_center_world_point(insert, attrib) or center
            _apply_attrib_middle_center_insert(attrib, align_center, jww_text=jww_text)
            if (
                abs(float(manual_height) - old_height) > 1e-6
                or abs(normalized_width - base_width) > 1e-6
            ):
                _log(
                    logger,
                    f"  -> 图签「{tag}」按手动设置字高 {manual_height:g} mm、"
                    f"宽度因子 {normalized_width:.2f}。",
                )


@dataclass(frozen=True)
class JwwTextBoxMetrics:
    center: tuple[float, float] | None = None
    advance: float | None = None
    height: float | None = None


def _jww_text_box_metrics_from_xdata(entity: Any) -> JwwTextBoxMetrics:
    try:
        tags = entity.get_xdata(JWW_TEXT_APPID)
    except Exception:
        return JwwTextBoxMetrics()
    if not tags:
        return JwwTextBoxMetrics()
    center: tuple[float, float] | None = None
    advance: float | None = None
    height: float | None = None
    pending: str | None = None
    for item in tags:
        try:
            code, value = int(item[0]), item[1]
        except (TypeError, ValueError, IndexError):
            continue
        if code == 1000:
            pending = str(value or "").strip()
            continue
        if pending == "BOX_CENTER" and code == 1010:
            try:
                center = float(value[0]), float(value[1])
            except (TypeError, ValueError, IndexError):
                center = None
            pending = None
            continue
        if pending == "BOX_ADVANCE" and code == 1040:
            try:
                advance = float(value)
            except (TypeError, ValueError):
                advance = None
            pending = None
            continue
        if pending == "BOX_HEIGHT" and code == 1040:
            try:
                height = float(value)
            except (TypeError, ValueError):
                height = None
            pending = None
            continue
        pending = None
    return JwwTextBoxMetrics(center=center, advance=advance, height=height)


def _ensure_jww_text_box_metrics_xdata(
    entity: Any,
    *,
    center: tuple[float, float],
    advance: float,
    height: float,
) -> None:
    doc = getattr(entity, "doc", None)
    if doc is None:
        return
    if JWW_TEXT_APPID not in doc.appids:
        try:
            doc.appids.new(JWW_TEXT_APPID)
        except Exception:
            pass
    try:
        entity.set_xdata(
            JWW_TEXT_APPID,
            [
                (1000, "BOX_CENTER"),
                (1010, (float(center[0]), float(center[1]), 0.0)),
                (1000, "BOX_ADVANCE"),
                (1040, float(advance)),
                (1000, "BOX_HEIGHT"),
                (1040, float(height)),
            ],
        )
    except Exception:
        pass


def _jww_box_center_from_xdata(entity: Any) -> tuple[float, float] | None:
    return _jww_text_box_metrics_from_xdata(entity).center


def _text_advance_for_match(entity: Any) -> float:
    """Horizontal span for TEXT center fallback: JWW box first, then font metrics."""
    metrics = _jww_text_box_metrics_from_xdata(entity)
    if metrics.advance is not None and metrics.advance > 0:
        return metrics.advance
    measured = _measure_attrib_text_advance(entity)
    if measured is not None and measured > 0:
        return measured
    fitted = _attrib_fit_text_advance(entity)
    if fitted > 0:
        return fitted
    return _estimated_text_advance(entity)


def _text_match_point(entity: Any) -> tuple[float, float] | None:
    """JWW text-box center for 图签 matching and debug dots."""
    stored = _jww_box_center_from_xdata(entity)
    if stored is not None:
        return stored
    if _text_align_enum(entity) is TextEntityAlignment.MIDDLE_CENTER:
        point = _aligned_attachment_point(entity)
        if point is not None:
            return point
    center = _estimated_glyph_middle_center(entity)
    if center is not None:
        return center
    return _text_point(entity)


def _text_point(entity: Any) -> tuple[float, float] | None:
    point = _insert_point(entity)
    if point is not None:
        return point
    try:
        location = entity.dxf.align_point
        return float(location.x), float(location.y)
    except Exception:
        return None


def _entity_width_factor(entity: Any, *, fallback: float = 1.0) -> float:
    try:
        factor = float(entity.dxf.width or fallback)
    except (TypeError, ValueError, AttributeError):
        factor = fallback
    if factor <= 0:
        return fallback
    return factor


def _advance_from_left_baseline_and_center(
    entity: Any,
    center: tuple[float, float],
) -> float | None:
    """Recover baseline span from left-bottom insert and box center before rebase."""
    if _text_align_enum(entity) is TextEntityAlignment.MIDDLE_CENTER:
        return None
    point = _text_point(entity)
    if point is None:
        return None
    rotation = _entity_rotation_rad(entity)
    along_x = math.cos(rotation)
    along_y = math.sin(rotation)
    projected = (center[0] - point[0]) * along_x + (center[1] - point[1]) * along_y
    if projected <= 1e-9:
        return None
    return projected * 2.0


def _jww_scaled_span_at_attrib_height(jww_text: Any, attrib: Any) -> float | None:
    """JWW baseline span scaled to the ATTRIB text height (mm)."""
    metrics = _jww_text_box_metrics_from_xdata(jww_text)
    jww_advance = metrics.advance
    center = metrics.center or _jww_box_center_from_xdata(jww_text)
    if (jww_advance is None or jww_advance <= 0) and center is not None:
        jww_advance = _advance_from_left_baseline_and_center(jww_text, center)
    if jww_advance is None or jww_advance <= 0:
        return None
    jww_height = metrics.height if metrics.height and metrics.height > 0 else _entity_height(jww_text)
    attrib_height = _entity_height(attrib)
    if jww_height <= 0 or attrib_height <= 0:
        return jww_advance
    return jww_advance * attrib_height / jww_height


def _advance_for_attrib_from_jww_text(jww_text: Any, attrib: Any) -> float | None:
    """Scale matched JWW baseline span to the block ATTRIB height and width factor."""
    jww_span = _jww_scaled_span_at_attrib_height(jww_text, attrib)
    if jww_span is None or jww_span <= 0:
        return None
    jww_width = _entity_width_factor(jww_text)
    attrib_width = _entity_width_factor(attrib)
    if jww_width <= 0:
        return jww_span
    return jww_span * attrib_width / jww_width


def _char_cell_width(char: str) -> float:
    code = ord(char)
    if code < 0x80 or 0xFF61 <= code <= 0xFF9F:
        return 0.5
    return 1.0


def _estimated_text_advance(entity: Any) -> float:
    content = str(getattr(entity.dxf, "text", "") or "")
    if not content:
        return 0.0
    try:
        height = float(entity.dxf.height or 0.0)
    except (TypeError, ValueError, AttributeError):
        height = 0.0
    if height <= 0:
        height = 2.5
    factor = _entity_width_factor(entity)
    cells = sum(_char_cell_width(char) for char in content)
    return cells * height * factor


def _text_align_enum(entity: Any) -> TextEntityAlignment:
    try:
        return entity.get_align_enum()
    except Exception:
        return TextEntityAlignment.LEFT


def _estimated_glyph_middle_center(entity: Any) -> tuple[float, float] | None:
    """World-space glyph center from insert/align point and measured text width."""
    point = _text_point(entity)
    if point is None:
        return None
    advance = _text_advance_for_match(entity)
    try:
        height = float(entity.dxf.height or 0.0)
    except (TypeError, ValueError, AttributeError):
        height = 0.0
    if height <= 0:
        height = 2.5
    try:
        rotation = math.radians(float(entity.dxf.rotation or 0.0))
    except (TypeError, ValueError, AttributeError):
        rotation = 0.0
    along_x = math.cos(rotation)
    along_y = math.sin(rotation)
    up_x = -math.sin(rotation)
    up_y = math.cos(rotation)
    align = _text_align_enum(entity)
    shift_along = 0.0
    shift_up = 0.0
    if align in (
        TextEntityAlignment.LEFT,
        TextEntityAlignment.BOTTOM_LEFT,
        TextEntityAlignment.MIDDLE_LEFT,
        TextEntityAlignment.TOP_LEFT,
    ):
        shift_along = advance * 0.5
    elif align in (
        TextEntityAlignment.RIGHT,
        TextEntityAlignment.BOTTOM_RIGHT,
        TextEntityAlignment.MIDDLE_RIGHT,
        TextEntityAlignment.TOP_RIGHT,
    ):
        shift_along = -advance * 0.5
    if align in (
        TextEntityAlignment.LEFT,
        TextEntityAlignment.CENTER,
        TextEntityAlignment.RIGHT,
        TextEntityAlignment.ALIGNED,
        TextEntityAlignment.FIT,
        TextEntityAlignment.BOTTOM_LEFT,
        TextEntityAlignment.BOTTOM_CENTER,
        TextEntityAlignment.BOTTOM_RIGHT,
    ):
        shift_up = height * 0.5
    elif align in (
        TextEntityAlignment.TOP_LEFT,
        TextEntityAlignment.TOP_CENTER,
        TextEntityAlignment.TOP_RIGHT,
    ):
        shift_up = -height * 0.5
    return (
        point[0] + along_x * shift_along + up_x * shift_up,
        point[1] + along_y * shift_along + up_y * shift_up,
    )


def _text_in_titleblock_range(entity: Any, rect: TempFrameRect) -> bool:
    points: list[tuple[float, float]] = []
    insert = _text_point(entity)
    if insert is not None:
        points.append(insert)
    match = _text_match_point(entity)
    if match is not None:
        points.append(match)
    return any(_point_in_rect(point, rect) for point in points)


def _rebase_titleblock_range_texts_to_middle_center(
    texts: list[Any],
    *,
    rect: TempFrameRect,
) -> int:
    """Only 图签范围内的 JWW 单行文字改为中中；范围外维持原插入点。"""
    if not texts:
        return 0
    changed = 0
    for text in texts:
        if not _text_in_titleblock_range(text, rect):
            continue
        if _text_align_enum(text) is TextEntityAlignment.MIDDLE_CENTER:
            continue
        center = _jww_box_center_from_xdata(text) or _estimated_glyph_middle_center(text)
        if center is None:
            continue
        metrics = _jww_text_box_metrics_from_xdata(text)
        if metrics.advance is None or metrics.advance <= 0:
            advance = _text_advance_for_match(text)
            if advance > 0:
                _ensure_jww_text_box_metrics_xdata(
                    text,
                    center=center,
                    advance=advance,
                    height=metrics.height if metrics.height and metrics.height > 0 else _entity_height(text),
                )
        try:
            _force_middle_center(text, center)
        except Exception:
            continue
        changed += 1
    return changed


def _rects_overlap(left: TempFrameRect, right: TempFrameRect, margin: float = 8.0) -> bool:
    return not (
        left.max_x < right.min_x - margin
        or left.min_x > right.max_x + margin
        or left.max_y < right.min_y - margin
        or left.min_y > right.max_y + margin
    )


def _block_native_extents(insert: Any, cache: dict[str, Any]) -> Any:
    try:
        name = str(insert.dxf.name or "")
    except Exception:
        name = ""
    if name and name in cache:
        return cache[name]
    ext = None
    try:
        block = insert.block()
        ext = bbox.extents(block, fast=True)
    except Exception:
        ext = None
    if name:
        cache[name] = ext
    return ext


def _cheap_insert_wcs_bbox(insert: Any, cache: dict[str, Any] | None = None) -> TempFrameRect | None:
    """Block-definition extents transformed by INSERT, without exploding nested geometry."""
    store = cache if cache is not None else {}
    ext = _block_native_extents(insert, store)
    matrix = None
    try:
        matrix = insert.matrix44()
    except Exception:
        matrix = None
    if ext is not None and getattr(ext, "has_data", False):
        corners = (
            (float(ext.extmin.x), float(ext.extmin.y), 0.0),
            (float(ext.extmax.x), float(ext.extmin.y), 0.0),
            (float(ext.extmax.x), float(ext.extmax.y), 0.0),
            (float(ext.extmin.x), float(ext.extmax.y), 0.0),
        )
        xs: list[float] = []
        ys: list[float] = []
        for corner in corners:
            if matrix is not None:
                point = matrix.transform(corner)
                xs.append(float(point.x))
                ys.append(float(point.y))
            else:
                xs.append(float(corner[0]))
                ys.append(float(corner[1]))
        return TempFrameRect(min(xs), min(ys), max(xs), max(ys))
    try:
        insert_pt = insert.dxf.insert
        x = float(insert_pt.x)
        y = float(insert_pt.y)
        return TempFrameRect(x - 2.0, y - 2.0, x + 2.0, y + 2.0)
    except Exception:
        return None


def _insert_intersects_stamp(
    insert: Any,
    stamp: TempFrameRect | None,
    cache: dict[str, Any] | None = None,
    margin: float = 12.0,
) -> bool:
    if stamp is None:
        return True
    box = _cheap_insert_wcs_bbox(insert, cache)
    if box is None:
        return True
    return _rects_overlap(box, stamp, margin=margin)


def _collect_single_line_texts(layout: Any, search: TempFrameRect | None = None) -> list[Any]:
    texts: list[Any] = []
    cache: dict[str, Any] = {}

    def add_text_entity(entity: Any) -> None:
        try:
            content = str(getattr(entity.dxf, "text", "") or "").strip()
        except Exception:
            return
        if content:
            texts.append(entity)

    def walk_insert(insert: Any) -> None:
        attribs = []
        try:
            attribs = list(insert.attribs)
        except Exception:
            attribs = []
        for attrib in attribs:
            add_text_entity(attrib)
        if not _insert_intersects_stamp(insert, search, cache):
            return
        try:
            children = list(insert.virtual_entities())
        except Exception:
            children = []
        for child in children:
            kind = str(child.dxftype() or "").upper()
            if kind == "INSERT":
                walk_insert(child)
            elif kind in {"TEXT", "ATTRIB", "ATTDEF", "MTEXT"}:
                add_text_entity(child)

    try:
        layout_texts = list(layout.query("TEXT"))
    except Exception:
        layout_texts = []
    for entity in layout_texts:
        add_text_entity(entity)
    try:
        inserts = list(layout.query("INSERT"))
    except Exception:
        inserts = []
    for insert in inserts:
        walk_insert(insert)
    return texts


def _point_in_rect(point: tuple[float, float], rect: TempFrameRect, margin: float = 2.0) -> bool:
    x, y = point
    return (
        rect.min_x - margin <= x <= rect.max_x + margin
        and rect.min_y - margin <= y <= rect.max_y + margin
    )


def _insert_selected_attribs(insert: Any, selected_tags: set[str]) -> list[Any]:
    attribs = list(insert.attribs)
    if not attribs:
        try:
            insert.add_auto_attribs({})
            attribs = list(insert.attribs)
        except Exception:
            attribs = list(insert.attribs)
    return [item for item in attribs if _attrib_tag(item) in selected_tags]


def _stamp_text_sort_key(point: tuple[float, float]) -> tuple[float, float]:
    return (-round(point[1], 2), round(point[0], 2))


def collect_stamp_dxf_texts(
    texts: list[Any],
    rect: TempFrameRect,
    *,
    placement: StampPlacement | None = None,
) -> list[dict[str, Any]]:
    """Single-line texts inside the stamp rect, top-to-bottom then left-to-right."""
    ranked: list[tuple[tuple[float, float], dict[str, Any]]] = []
    for text in texts:
        point = _text_match_point(text) or _text_point(text)
        if point is None or not _point_in_rect(point, rect):
            continue
        content = repair_jww_simplified_chinese(str(getattr(text.dxf, "text", "") or "")).strip()
        if not content:
            continue
        if placement is None:
            local_x = point[0] - rect.min_x
            local_y = point[1] - rect.min_y
        else:
            local_x, local_y = stamp_pair_local_xy(point[0], point[1], placement)
        insert = _text_point(text)
        if insert is None:
            left_x, bottom_y = local_x, local_y
        elif placement is None:
            left_x = insert[0] - rect.min_x
            bottom_y = insert[1] - rect.min_y
        else:
            left_x, bottom_y = stamp_pair_local_xy(insert[0], insert[1], placement)
        halign, valign = _entity_halign_valign(text)
        ranked.append(
            (
                (-round(local_y, 2), round(local_x, 2)),
                {
                    "entity": text,
                    "content": content,
                    "local_x": local_x,
                    "local_y": local_y,
                    "local_left": left_x,
                    "local_bottom": bottom_y,
                    "height": _entity_height(text),
                    "width_factor": _entity_width_factor(text),
                    "rotation": math.degrees(_entity_rotation_rad(text)),
                    "halign": halign,
                    "valign": valign,
                    "anchor": cad_text_tk_anchor(halign, valign),
                },
            )
        )
    ranked.sort(key=lambda item: item[0])
    return [item[1] for item in ranked]


def _match_insert_attribs_by_wire(
    insert: Any,
    stamp_texts: list[dict[str, Any]],
    selected_tags: set[str],
    wire_targets: dict[str, Any],
    *,
    sample_items: list[dict[str, Any]] | None = None,
    file_hints: Any | None = None,
) -> MatchedInsertAttribs:
    attribs = _insert_selected_attribs(insert, selected_tags)
    expected_tags = tuple(_attrib_tag(item) for item in attribs)
    expected = len(expected_tags)
    if not attribs:
        return MatchedInsertAttribs({}, {}, expected_tags, 0, 0, expected_tags, (), frozenset())
    filled_values: dict[str, str] = {}
    filled_jww_texts: dict[str, Any] = {}
    used_handles: set[str] = set()
    assigned = assign_stamp_indexes_for_wire_targets(
        stamp_texts,
        {
            tag: target
            for tag, target in wire_targets.items()
            if tag in selected_tags
        },
        sample_items=sample_items,
        file_hints=file_hints,
    )
    for tag in expected_tags:
        index = assigned.get(tag)
        if index is None:
            continue
        item = stamp_texts[index]
        text = item.get("entity")
        content = str(item.get("content", "") or "").strip()
        if text is None or not content:
            continue
        filled_values[tag] = content
        filled_jww_texts[tag] = text
        handle = str(getattr(text.dxf, "handle", "") or "")
        if handle:
            used_handles.add(handle)
    missing_tags = tuple(tag for tag in expected_tags if tag not in filled_values)
    return MatchedInsertAttribs(
        filled_values=filled_values,
        tag_jww_texts=filled_jww_texts,
        expected_tags=expected_tags,
        expected=expected,
        filled=len(filled_values),
        missing_tags=missing_tags,
        leftover_texts=(),
        used_handles=frozenset(used_handles),
    )


def _apply_matched_insert_attribs(
    insert: Any,
    matched: MatchedInsertAttribs,
    selected_tags: set[str],
    *,
    search_rect: TempFrameRect,
    shared_width_factors: dict[str, float] | None,
    manual_tag_styles: dict[str, tuple[float, float]] | None = None,
    auto_fill_styles: bool = True,
    cell_fit_only: bool = False,
    logger: LogCallback | None,
) -> None:
    for tag, content in matched.filled_values.items():
        _log(logger, f"  -> 图签「{tag}」写入「{content}」")
    _write_insert_attrib_values(
        insert,
        matched.filled_values,
        selected_tags,
        tag_jww_texts=matched.tag_jww_texts,
        cell_verticals=_collect_insert_vertical_lines(insert, search_rect),
        shared_width_factors=shared_width_factors,
        manual_tag_styles=manual_tag_styles,
        auto_fill_styles=auto_fill_styles,
        cell_fit_only=cell_fit_only,
        logger=logger,
    )
    for tag in matched.missing_tags:
        _log(logger, f"  !! 图签「{tag}」未找到连线对应的 JWW 单行文字。")
    if matched.leftover_texts:
        preview = "、".join(matched.leftover_texts[:8])
        if len(matched.leftover_texts) > 8:
            preview += "…"
        _log(logger, f"  !! 图签位置还有未对应的单行文字（{len(matched.leftover_texts)} 条）：{preview}")
    if matched.expected:
        _log(
            logger,
            f"  图签回写：应写 {matched.expected} 项，已写 {matched.filled} 项（按代表图相对位置与字段格式配对）。",
        )
        if matched.filled < matched.expected or matched.leftover_texts:
            _log(logger, "  !! 本图框图签回写不完整，请检查代表图连线的相对位置或字段格式。")



def stamp_preview_covers_size(
    data: dict[str, Any] | None,
    stamp_width: float,
    stamp_height: float,
    *,
    tolerance: float = 1e-4,
) -> bool:
    """True when cached stamp preview geometry already matches the requested crop."""
    if not data:
        return False
    try:
        current_w = float(data.get("stamp_width"))
        current_h = float(data.get("stamp_height"))
    except (TypeError, ValueError):
        return False
    return (
        abs(current_w - float(stamp_width)) <= tolerance
        and abs(current_h - float(stamp_height)) <= tolerance
    )


def stamp_canvas_transform(
    stamp_width: float,
    stamp_height: float,
    canvas_width: float,
    canvas_height: float,
    *,
    zoom: float = 1.0,
    pan_x: float = 0.0,
    pan_y: float = 0.0,
    margin: float = 18.0,
) -> tuple[float, float, float, float, float]:
    """Map stamp millimetres to canvas pixels. Y is flipped (CAD up, canvas down)."""
    width = max(float(canvas_width), 1.0)
    height = max(float(canvas_height), 1.0)
    safe_margin = max(float(margin), 0.0)
    usable_w = max(width - 2.0 * safe_margin, 1.0)
    usable_h = max(height - 2.0 * safe_margin, 1.0)
    fit = min(usable_w / max(float(stamp_width), 1e-9), usable_h / max(float(stamp_height), 1e-9))
    scale = fit * max(float(zoom), 1e-6)
    offset_x = (width - float(stamp_width) * scale) / 2.0 + float(pan_x)
    offset_y = (height - float(stamp_height) * scale) / 2.0 + float(pan_y)
    return float(stamp_width), float(stamp_height), scale, offset_x, offset_y


def stamp_local_to_canvas(
    local_x: float,
    local_y: float,
    *,
    stamp_width: float,
    stamp_height: float,
    scale: float,
    offset_x: float,
    offset_y: float,
) -> tuple[float, float]:
    return (offset_x + float(local_x) * scale, offset_y + (float(stamp_height) - float(local_y)) * scale)


def stamp_canvas_to_local(
    canvas_x: float,
    canvas_y: float,
    *,
    stamp_width: float,
    stamp_height: float,
    scale: float,
    offset_x: float,
    offset_y: float,
    clamp: bool = True,
) -> tuple[float, float] | None:
    if scale <= 0:
        return None
    local_x = (float(canvas_x) - float(offset_x)) / scale
    local_y = float(stamp_height) - (float(canvas_y) - float(offset_y)) / scale
    if clamp and (
        local_x < -2
        or local_y < -2
        or local_x > float(stamp_width) + 2
        or local_y > float(stamp_height) + 2
    ):
        return None
    if clamp:
        local_x = max(0.0, min(float(stamp_width), local_x))
        local_y = max(0.0, min(float(stamp_height), local_y))
    return (local_x, local_y)


def _tk_event_number(value: object, default: float = 0.0) -> float:
    """Parse a Tk event field, treating missing placeholders such as '??' as default."""
    if value in (None, "", "??"):
        return default
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def stamp_wheel_zoom_factor(
    delta: object,
    num: object,
    *,
    step: float = 1.12,
) -> float | None:
    """Return a zoom factor for MouseWheel / Button-4/5, or None if the event is not a wheel tick."""
    delta_val = _tk_event_number(delta, 0.0)
    num_val = int(_tk_event_number(num, 0.0))
    if delta_val > 0 or num_val == 4:
        return float(step)
    if delta_val < 0 or num_val == 5:
        return 1.0 / float(step)
    return None


def stamp_zoom_toward(
    *,
    stamp_width: float,
    stamp_height: float,
    canvas_width: float,
    canvas_height: float,
    zoom: float,
    pan_x: float,
    pan_y: float,
    canvas_x: float,
    canvas_y: float,
    factor: float,
    min_zoom: float = 0.2,
    max_zoom: float = 20.0,
) -> tuple[float, float, float]:
    _sw, _sh, scale, offset_x, offset_y = stamp_canvas_transform(
        stamp_width,
        stamp_height,
        canvas_width,
        canvas_height,
        zoom=zoom,
        pan_x=pan_x,
        pan_y=pan_y,
    )
    local = stamp_canvas_to_local(
        canvas_x,
        canvas_y,
        stamp_width=stamp_width,
        stamp_height=stamp_height,
        scale=scale,
        offset_x=offset_x,
        offset_y=offset_y,
        clamp=False,
    )
    if local is None:
        return (zoom, pan_x, pan_y)
    new_zoom = min(max_zoom, max(min_zoom, float(zoom) * float(factor)))
    _sw, _sh, new_scale, base_x, base_y = stamp_canvas_transform(
        stamp_width,
        stamp_height,
        canvas_width,
        canvas_height,
        zoom=new_zoom,
        pan_x=0.0,
        pan_y=0.0,
    )
    new_pan_x = float(canvas_x) - base_x - local[0] * new_scale
    new_pan_y = float(canvas_y) - base_y - (float(stamp_height) - local[1]) * new_scale
    return (new_zoom, new_pan_x, new_pan_y)


def stamp_zoom_to_window(
    *,
    stamp_width: float,
    stamp_height: float,
    canvas_width: float,
    canvas_height: float,
    zoom: float,
    pan_x: float,
    pan_y: float,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    min_size: float = 8.0,
    min_zoom: float = 0.2,
    max_zoom: float = 80.0,
    margin: float = 18.0,
) -> tuple[float, float, float] | None:
    """Fit the canvas rectangle to the view, like CAD zoom-window."""
    box_w = abs(float(x1) - float(x0))
    box_h = abs(float(y1) - float(y0))
    if box_w < float(min_size) or box_h < float(min_size):
        return None
    _sw, _sh, scale, offset_x, offset_y = stamp_canvas_transform(
        stamp_width,
        stamp_height,
        canvas_width,
        canvas_height,
        zoom=zoom,
        pan_x=pan_x,
        pan_y=pan_y,
        margin=margin,
    )
    p0 = stamp_canvas_to_local(
        x0,
        y0,
        stamp_width=stamp_width,
        stamp_height=stamp_height,
        scale=scale,
        offset_x=offset_x,
        offset_y=offset_y,
        clamp=False,
    )
    p1 = stamp_canvas_to_local(
        x1,
        y1,
        stamp_width=stamp_width,
        stamp_height=stamp_height,
        scale=scale,
        offset_x=offset_x,
        offset_y=offset_y,
        clamp=False,
    )
    if p0 is None or p1 is None:
        return None
    local_w = abs(p1[0] - p0[0])
    local_h = abs(p1[1] - p0[1])
    if local_w <= 1e-9 or local_h <= 1e-9:
        return None
    width = max(float(canvas_width), 1.0)
    height = max(float(canvas_height), 1.0)
    safe_margin = max(float(margin), 0.0)
    usable_w = max(width - 2.0 * safe_margin, 1.0)
    usable_h = max(height - 2.0 * safe_margin, 1.0)
    fit = min(usable_w / max(float(stamp_width), 1e-9), usable_h / max(float(stamp_height), 1e-9))
    if fit <= 0:
        return None
    new_zoom = min(max_zoom, max(min_zoom, min(usable_w / local_w, usable_h / local_h) / fit))
    _sw, _sh, new_scale, base_x, base_y = stamp_canvas_transform(
        stamp_width,
        stamp_height,
        canvas_width,
        canvas_height,
        zoom=new_zoom,
        pan_x=0.0,
        pan_y=0.0,
        margin=margin,
    )
    center_x = (p0[0] + p1[0]) / 2.0
    center_y = (p0[1] + p1[1]) / 2.0
    new_pan_x = width / 2.0 - base_x - center_x * new_scale
    new_pan_y = height / 2.0 - base_y - (float(stamp_height) - center_y) * new_scale
    return (new_zoom, new_pan_x, new_pan_y)


def _text_has_cjk(text: str) -> bool:
    for char in text:
        code = ord(char)
        if (
            0x3400 <= code <= 0x9FFF
            or 0xF900 <= code <= 0xFAFF
            or 0x3000 <= code <= 0x303F
            or 0xFF00 <= code <= 0xFFEF
        ):
            return True
    return False


def _font_name_is_cjk_ttf(font_name: str) -> bool:
    lower = str(font_name or "").lower()
    return any(
        token in lower
        for token in (
            "simsun",
            "nsimsun",
            "simhei",
            "simkai",
            "simfang",
            "msyh",
            "yahei",
            "kaiti",
            "fangsong",
            "sourcehan",
            "noto sans cjk",
            "noto sans sc",
        )
    )


_CJK_PREVIEW_FONT_FILES = ("simsun.ttc", "simsun.ttf", "simhei.ttf", "msyh.ttc", "simkai.ttf")
_CJK_PREVIEW_FONT_CACHE: dict[str, Any] = {}


def _cjk_preview_font_face() -> Any:
    if "face" in _CJK_PREVIEW_FONT_CACHE:
        return _CJK_PREVIEW_FONT_CACHE["face"]
    face = None
    try:
        from ezdxf.fonts import fonts
    except Exception:
        _CJK_PREVIEW_FONT_CACHE["face"] = None
        return None
    for name in _CJK_PREVIEW_FONT_FILES:
        try:
            candidate = fonts.find_font_face(name)
        except Exception:
            continue
        filename = str(getattr(candidate, "filename", "") or "").lower()
        stem = name.split(".")[0]
        if "arial" in filename and stem not in filename:
            continue
        face = candidate
        break
    if face is None:
        try:
            face = fonts.find_best_match(family="SimSun")
        except Exception:
            face = None
    _CJK_PREVIEW_FONT_CACHE["face"] = face
    return face


def _text_entity_plain(entity: Any) -> str:
    try:
        return str(entity.plain_text() or "")
    except Exception:
        return str(getattr(getattr(entity, "dxf", None), "text", "") or "")


def _flatten_path_list(paths: list[Any]) -> list[list[tuple[float, float]]]:
    polylines: list[list[tuple[float, float]]] = []
    for path in paths:
        try:
            subpaths = list(path.sub_paths()) if getattr(path, "has_sub_paths", False) else [path]
        except Exception:
            subpaths = [path]
        for sub in subpaths:
            try:
                points = [(float(vertex.x), float(vertex.y)) for vertex in sub.flattening(0.18)]
            except Exception:
                continue
            if len(points) >= 2:
                polylines.append(points)
    return polylines


def _flatten_text_entity_paths(entity: Any) -> list[list[tuple[float, float]]]:
    """Stroke CAD text. SHX files have no Hanzi, so CJK uses a system Song/Hei TTF."""
    try:
        from ezdxf.addons import text2path
    except Exception:
        return []
    text = _text_entity_plain(entity)
    try:
        font_name = str(entity.font_name() or "")
    except Exception:
        font_name = ""
    paths: list[Any] = []
    if text and _text_has_cjk(text) and not _font_name_is_cjk_ttf(font_name):
        face = _cjk_preview_font_face()
        if face is not None:
            try:
                height = float(getattr(entity.dxf, "height", 2.5) or 2.5)
                align = entity.get_align_enum() if hasattr(entity, "get_align_enum") else None
                length = 0.0
                if hasattr(entity, "fit_length"):
                    try:
                        length = float(entity.fit_length() or 0.0)
                    except Exception:
                        length = 0.0
                kwargs: dict[str, Any] = {"size": height, "length": length}
                if align is not None:
                    kwargs["align"] = align
                path = text2path.make_path_from_str(text, face, **kwargs)
                if hasattr(entity, "wcs_transformation_matrix"):
                    path = path.transform(entity.wcs_transformation_matrix())
                paths = list(path.sub_paths()) if getattr(path, "has_sub_paths", False) else [path]
            except Exception:
                paths = []
    if not paths:
        try:
            paths = list(text2path.make_paths_from_entity(entity) or [])
        except Exception:
            return []
    return _flatten_path_list(paths)


def _text_preview_fallback_record(entity: Any, to_local: Any, visible: Any) -> dict[str, Any] | None:
    point = _insert_point(entity) or _text_point(entity)
    if point is None or not visible(point[0], point[1]):
        return None
    local = to_local(point[0], point[1])
    dxftype = str(entity.dxftype() or "").upper()
    content = str(getattr(entity.dxf, "text", "") or getattr(entity, "text", "") or "").strip()
    if dxftype == "MTEXT":
        try:
            content = str(entity.plain_text() or "").strip()
        except Exception:
            pass
    if not content:
        return None
    halign, valign = _entity_halign_valign(entity)
    try:
        rotation = float(getattr(entity.dxf, "rotation", 0.0) or 0.0)
    except Exception:
        rotation = 0.0
    return {
        "type": "text",
        "x": local[0],
        "y": local[1],
        "content": content,
        "text": content,
        "height": _entity_height(entity),
        "width_factor": _entity_width_factor(entity),
        "halign": halign,
        "valign": valign,
        "anchor": cad_text_tk_anchor(halign, valign),
        "rotation": rotation,
        "color": "#222222",
    }


def _iter_exploded_dxf_entities(layout: Any, stamp: TempFrameRect | None = None):
    cache: dict[str, Any] = {}
    try:
        stack = list(layout)
    except Exception:
        stack = []
    while stack:
        entity = stack.pop()
        dxftype = str(entity.dxftype() or "").upper()
        if dxftype == "INSERT":
            try:
                attribs = list(entity.attribs or [])
            except Exception:
                attribs = []
            stack.extend(attribs)
            if _insert_intersects_stamp(entity, stamp, cache):
                try:
                    stack.extend(list(entity.virtual_entities()))
                except Exception:
                    pass
            continue
        yield entity


def _dxf_entity_preview_hex(entity: Any) -> str:
    try:
        rgb = getattr(entity, "rgb", None)
        if rgb:
            return f"#{int(rgb[0]):02x}{int(rgb[1]):02x}{int(rgb[2]):02x}"
    except Exception:
        pass
    aci = 7
    try:
        aci = int(entity.dxf.color)
    except Exception:
        aci = 7
    if aci in (0, 256):
        try:
            layer = entity.doc.layers.get(str(entity.dxf.layer))
            aci = int(layer.color)
        except Exception:
            aci = 7
    if aci <= 0 or aci >= 256:
        return "#222222"
    try:
        from ezdxf.colors import aci2rgb

        red, green, blue = aci2rgb(aci)
        return f"#{int(red):02x}{int(green):02x}{int(blue):02x}"
    except Exception:
        return "#444444"


def collect_dxf_stamp_crop_primitives(
    doc: ezdxf.document.Drawing,
    stamp: TempFrameRect,
    *,
    to_local: Callable[[float, float], tuple[float, float]],
    layout: Any | None = None,
) -> list[dict[str, Any]]:
    """Explode blocks and crop stamp-range geometry, including SHX/TTF text strokes."""
    primitives: list[dict[str, Any]] = []
    source = layout if layout is not None else doc.modelspace()

    def visible(x: float, y: float, margin: float = 4.0) -> bool:
        return (
            stamp.min_x - margin <= float(x) <= stamp.max_x + margin
            and stamp.min_y - margin <= float(y) <= stamp.max_y + margin
        )

    def add_line(x1: float, y1: float, x2: float, y2: float, *, color: str = "#444444") -> None:
        if not (visible(x1, y1, margin=8.0) and visible(x2, y2, margin=8.0)):
            return
        p1 = to_local(x1, y1)
        p2 = to_local(x2, y2)
        primitives.append(
            {
                "type": "line",
                "x1": p1[0],
                "y1": p1[1],
                "x2": p2[0],
                "y2": p2[1],
                "color": color,
            }
        )

    for entity in _iter_exploded_dxf_entities(source, stamp):
        dxftype = str(entity.dxftype() or "").upper()
        try:
            color = _dxf_entity_preview_hex(entity)
            if dxftype == "LINE":
                start = entity.dxf.start
                end = entity.dxf.end
                add_line(float(start.x), float(start.y), float(end.x), float(end.y), color=color)
            elif dxftype in {"LWPOLYLINE", "POLYLINE"}:
                points = []
                if dxftype == "LWPOLYLINE":
                    points = [(float(pt[0]), float(pt[1])) for pt in entity.get_points("xy")]
                else:
                    points = [
                        (float(v.dxf.location.x), float(v.dxf.location.y)) for v in entity.vertices
                    ]
                for index in range(len(points) - 1):
                    add_line(
                        points[index][0],
                        points[index][1],
                        points[index + 1][0],
                        points[index + 1][1],
                        color=color,
                    )
                closed = bool(getattr(entity, "closed", False) or getattr(entity.dxf, "closed", False))
                if closed and len(points) >= 2:
                    add_line(points[-1][0], points[-1][1], points[0][0], points[0][1], color=color)
            elif dxftype == "SOLID":
                pts = []
                for name in ("vtx0", "vtx1", "vtx2", "vtx3"):
                    try:
                        vertex = getattr(entity.dxf, name)
                        pts.append((float(vertex.x), float(vertex.y)))
                    except Exception:
                        continue
                if len(pts) >= 3 and any(visible(x, y) for x, y in pts):
                    primitives.append(
                        {
                            "type": "fill",
                            "points": [to_local(x, y) for x, y in pts],
                            "color": color,
                        }
                    )
            elif dxftype == "CIRCLE":
                center = entity.dxf.center
                if visible(float(center.x), float(center.y), margin=float(entity.dxf.radius) + 4.0):
                    local = to_local(float(center.x), float(center.y))
                    primitives.append(
                        {
                            "type": "circle",
                            "x": local[0],
                            "y": local[1],
                            "r": float(entity.dxf.radius),
                            "color": color,
                        }
                    )
            elif dxftype == "ARC":
                center = entity.dxf.center
                if visible(float(center.x), float(center.y), margin=float(entity.dxf.radius) + 4.0):
                    local = to_local(float(center.x), float(center.y))
                    primitives.append(
                        {
                            "type": "arc",
                            "x": local[0],
                            "y": local[1],
                            "r": float(entity.dxf.radius),
                            "start": float(entity.dxf.start_angle),
                            "end": float(entity.dxf.end_angle),
                            "color": color,
                        }
                    )
            elif dxftype in {"TEXT", "ATTRIB", "ATTDEF", "MTEXT"}:
                # Tk text at the CAD attachment point matches 中中 cells; TTF/SHX
                # strokes sit on a different origin and look left-shifted vs CAD.
                fallback = _text_preview_fallback_record(entity, to_local, visible)
                if fallback is not None:
                    fallback["color"] = color
                    primitives.append(fallback)
        except Exception:
            continue
        if len(primitives) >= 2500:
            break
    return primitives


def collect_stamp_preview_primitives(
    dxf_path: Path,
    stamp_width: float,
    stamp_height: float,
) -> dict[str, Any]:
    """Collect line/arc/glyph primitives in the bottom-right stamp crop, in local mm."""
    min_x, min_y, width, height = measure_dxf_extents(dxf_path)
    frame = TempFrameRect(min_x, min_y, min_x + width, min_y + height)
    stamp = titleblock_search_rect(frame, stamp_width, stamp_height)
    doc = ezdxf.readfile(str(dxf_path))

    def to_local(x: float, y: float) -> tuple[float, float]:
        return (float(x) - stamp.min_x, float(y) - stamp.min_y)

    primitives = collect_dxf_stamp_crop_primitives(doc, stamp, to_local=to_local)
    return {
        "stamp_width": float(stamp.width),
        "stamp_height": float(stamp.height),
        "stamp_min_x": float(stamp.min_x),
        "stamp_min_y": float(stamp.min_y),
        "frame_min_x": float(frame.min_x),
        "frame_min_y": float(frame.min_y),
        "frame_width": float(frame.width),
        "frame_height": float(frame.height),
        "source_name": dxf_path.name,
        "primitives": primitives,
    }


def load_stamp_preview_primitives(
    frame_files: list[str],
    *,
    preview_file: str,
    stamp_width: float,
    stamp_height: float,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool = False,
    logger: LogCallback | None = None,
) -> dict[str, Any]:
    wanted = str(preview_file or "").strip()
    files = [str(path).strip() for path in frame_files if str(path).strip()]
    if wanted:
        files = [wanted] + [path for path in files if path != wanted]
    if not files:
        raise ValueError("请先添加 CAD 图框文件。")
    staging = Path(tempfile.mkdtemp(prefix="jww_stamp_preview_"))
    try:
        prepared = _prepare_frame_dxf_paths(
            files[:1],
            oda_exe=oda_exe,
            oda_version=oda_version,
            staging_dir=staging,
            logger=logger,
            hide_oda_ui=hide_oda_ui,
        )
        source, dxf_path = prepared[0]
        data = collect_stamp_preview_primitives(dxf_path, stamp_width, stamp_height)
        data["source_path"] = str(source)
        data["source_name"] = source.name
        return data
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _match_texts_to_anchor_points(
    texts: list[Any],
    anchors: dict[str, tuple[float, float]],
    *,
    rect: TempFrameRect,
    tolerance: float,
) -> tuple[dict[str, tuple[Any, str]], list[str], set[str]]:
    candidates: list[tuple[Any, tuple[float, float], str]] = []
    for entity in texts:
        point = _text_match_point(entity) or _text_point(entity)
        if point is None:
            continue
        if not _point_in_rect(point, rect, margin=max(tolerance, 2.0)):
            continue
        content = repair_jww_simplified_chinese(str(getattr(entity.dxf, "text", "") or "")).strip()
        if content:
            candidates.append((entity, point, content))
    pairs: list[tuple[float, str, int, Any, str]] = []
    for tag, world in anchors.items():
        for index, (entity, point, content) in enumerate(candidates):
            dist = math.hypot(world[0] - point[0], world[1] - point[1])
            if dist <= tolerance:
                pairs.append((dist, tag, index, entity, content))
    pairs.sort(key=lambda item: item[0])
    filled: dict[str, tuple[Any, str]] = {}
    used_indexes: set[int] = set()
    used_handles: set[str] = set()
    for _dist, tag, index, entity, content in pairs:
        if tag in filled or index in used_indexes:
            continue
        filled[tag] = (entity, content)
        used_indexes.add(index)
        handle = str(getattr(entity.dxf, "handle", "") or "")
        if handle:
            used_handles.add(handle)
    missing = [tag for tag in anchors if tag not in filled]
    return filled, missing, used_handles


def _copy_matched_text_at_anchor(
    msp: Any,
    source: Any,
    point: tuple[float, float],
    *,
    verticals: list[tuple[float, float, float]] | None = None,
) -> Any:
    content = repair_jww_simplified_chinese(str(getattr(source.dxf, "text", "") or ""))
    height = _entity_height(source)
    style = str(getattr(source.dxf, "style", "") or "Standard") or "Standard"
    attribs = {
        "height": height,
        "style": style,
        "layer": str(getattr(source.dxf, "layer", "") or "0") or "0",
        "color": int(getattr(source.dxf, "color", 256) or 256),
        "width": _entity_width_factor(source),
    }
    try:
        attribs["rotation"] = float(getattr(source.dxf, "rotation", 0.0) or 0.0)
    except Exception:
        pass
    entity = msp.add_text(content, dxfattribs=attribs)
    _fit_text_width_factor_to_cell(entity, point, verticals)
    _force_middle_center(entity, point)
    return entity


def insert_cad_frames_into_dxf(
    dxf_path: Path,
    rects: list[TempFrameRect],
    templates: list[CadFrameTemplate],
    *,
    tolerance: float,
    attrib_text_tolerance: float = DEFAULT_ATTRIB_TEXT_TOLERANCE,
    range_x: float = 180.0,
    range_y: float = 70.0,
    selected_attrib_tags: list[str] | None = None,
    attrib_fill_mode: str = "auto",
    manual_tag_styles: dict[str, tuple[float, float]] | None = None,
    frame_place_mode: str = FRAME_PLACE_MODE_WIRE,
    stamp_width: float | None = None,
    stamp_height: float | None = None,
    tag_anchors: dict[str, tuple[float, float]] | None = None,
    wire_links: dict[str, int] | None = None,
    wire_targets: dict[str, Any] | None = None,
    wire_text_count: int | None = None,
    wire_stamp_items: list[dict[str, Any]] | None = None,
    debug_attrib_positions: bool = False,
    logger: LogCallback | None = None,
    text_settings: TextSettings | None = None,
    stage_progress: StageProgressCallback | None = None,
    on_step: Callable[[str], None] | None = None,
) -> dict[str, int]:
    _ = attrib_text_tolerance, stamp_width, stamp_height, tag_anchors, debug_attrib_positions
    mode = parse_frame_place_mode(frame_place_mode)
    keep_stamp_text = place_mode_keeps_stamp_text(mode)

    def _step(message: str) -> None:
        if on_step:
            on_step(message)
        elif stage_progress:
            stage_progress(1, 1, message)

    stats = {
        "frames_found": len(rects),
        "frames_inserted": 0,
        "frames_unmatched": 0,
        "attribs_filled": 0,
        "attribs_expected": 0,
        "attribs_missing": 0,
        "attrib_leftover_texts": 0,
        "attrib_issue_frames": 0,
        "selected_attrib_count": 0,
        "texts_removed": 0,
        "texts_written": 0,
        "debug_attrib_boxes": 0,
        "place_mode": "",
    }
    if not rects:
        return stats
    selected_tags = {str(tag).strip() for tag in (selected_attrib_tags or []) if str(tag).strip()}
    stats["place_mode"] = mode
    wires = {
        str(tag).strip(): int(index)
        for tag, index in (wire_links or {}).items()
        if str(tag).strip()
    }
    targets = {
        str(tag).strip(): target
        for tag, target in (wire_targets or {}).items()
        if str(tag).strip()
    }
    if not targets and wires:
        targets = {
            tag: WireTarget(index=index, text="", x=None, y=None)
            for tag, index in wires.items()
        }
    selected_tags = {tag for tag in selected_tags if tag in targets} if selected_tags else set(targets)
    stats["selected_attrib_count"] = len(selected_tags)
    auto_fill_styles = parse_attrib_fill_mode(attrib_fill_mode) != "manual"
    manual_styles = {} if auto_fill_styles else dict(manual_tag_styles or {})
    if keep_stamp_text:
        _log(
            logger,
            "套框方式：按图框宽高（横版/竖版）机械套入 CAD 图框，忽略块属性回写。"
            "图签范围内的单行文字按原位置保留为普通 TEXT。"
            f"已连线 {len(targets)} 项；拆分 DWG / 合成 PDF 命名时按这些连线从图签文字读取图号、版本等。"
            f"图签范围 X={range_x:g} mm、Y={range_y:g} mm。"
            "优先用图框左下/右上对角点判定是否整图转过 -90°；无角点时再按图签文字位置判断。",
        )
    else:
        _log(
            logger,
            "套框方式：按代表图连线配对回填标签属性。"
            f"已连线 {len(targets)} 项，仅回写已连线的 {len(selected_tags)} 项，"
            "按代表图图签相对位置配对，并用字段格式约束（图号为 - 连接的编号、版本号为一个字母或数字、比例为 1:1 / 1:100、日期为年.月如 2026.05）。"
            "同一文件内客户名称、项目名称、子项名称和图号前几段按多数对齐。"
            + (
                "字高保持图框原值，宽度因子按单元格自动调整，不溢出两侧界限。"
                if auto_fill_styles
                else "字高与宽度因子按左侧表格手动设置。"
            )
            + f"图签范围 X={range_x:g} mm、Y={range_y:g} mm。"
            "优先用图框对角点判定朝向，无角点时再按图签文字判断。",
        )
    _step("正在打开 DXF 准备套图框...")
    doc = ezdxf.readfile(str(dxf_path))
    loaded_docs: dict[Path, ezdxf.document.Drawing] = {}
    msp = doc.modelspace()
    handles_to_delete: set[str] = set()
    shared_width_factors: dict[str, float] = {}
    rect_batches: list[RectAttribBatch] = []
    stamp_count_ref: int | None = int(wire_text_count) if wire_text_count is not None and int(wire_text_count) > 0 else None
    stamp_count_rows: list[tuple[str, int]] = []
    layout_sample = list(wire_stamp_items or []) or sample_items_from_wire_targets(targets)
    layout = detect_stamp_text_layout(layout_sample)
    _log(logger, describe_stamp_text_layout(layout, len(layout_sample)))
    layout_points = collect_layout_point_xy(msp)
    layout_texts = _collect_single_line_texts(msp)
    for index, rect in enumerate(rects, start=1):
        _step(
            f"正在套入图框 {index}/{len(rects)}（{rect.width:.0f}×{rect.height:.0f} mm）...",
        )
        placement = stamp_placement_from_frame(
            rect,
            range_x,
            range_y,
            points=layout_points,
            texts=layout_texts,
        )
        search_rect = placement.search
        _log(logger, f"  图签朝向：{describe_stamp_placement(placement)}")
        template = match_cad_frame(
            rect, templates, tolerance, rotated=placement.rotated
        )
        if template is None:
            stats["frames_unmatched"] += 1
            _log(
                logger,
                f"  !! 临时图框 {rect.width:.3f} x {rect.height:.3f} mm "
                "与外部 CAD 图框尺寸不符，框套失败。",
            )
            continue
        source_doc = loaded_docs.get(template.dxf_path)
        if source_doc is None:
            source_doc = ezdxf.readfile(str(template.dxf_path))
            loaded_docs[template.dxf_path] = source_doc
        rotate_cw90 = cad_frame_place_rotated_cw90(
            rect, template, tolerance, rotated=placement.rotated
        )
        matrix = cad_frame_place_matrix(rect, template, rotated_cw90=rotate_cw90)
        before = _entity_handles(msp)
        copied = _import_exploded_frame(doc, source_doc, matrix=matrix)
        stats["frames_inserted"] += 1
        rotate_note = "，外部图框正放置并顺时针转 90° 套入" if rotate_cw90 else ""
        _log(
            logger,
            f"  -> 套图框 {template.source_path.name}（外层参照保留，{copied} 个图元"
            f"{rotate_note}）于 "
            f"({rect.min_x:.3f},{rect.min_y:.3f}) "
            f"{rect.width:.3f}x{rect.height:.3f}",
        )
        texts = _collect_single_line_texts(msp)
        existing_texts = [
            entity
            for entity in texts
            if str(getattr(entity.dxf, "handle", "") or "") in before
        ]
        new_inserts = [
            entity
            for entity in msp.query("INSERT")
            if str(getattr(entity.dxf, "handle", "") or "") not in before
        ]
        if keep_stamp_text:
            suppressed = 0
            for insert in new_inserts:
                suppressed += _suppress_insert_attribs(insert)
            if suppressed:
                _log(logger, f"  已隐藏图框块中 {suppressed} 个 ATTRIB，避免盖住原图签文字。")
            stamp_texts = collect_stamp_dxf_texts(
                existing_texts, search_rect, placement=placement
            )
            stamp_count_rows.append(
                (f"第{index}张图（{rect.width:.0f}×{rect.height:.0f}）", len(stamp_texts))
            )
            if stamp_count_ref is None and stamp_count_rows:
                stamp_count_ref = stamp_count_rows[0][1]
            continue
        rebased = _rebase_titleblock_range_texts_to_middle_center(
            existing_texts,
            rect=search_rect,
        )
        if rebased:
            _log(logger, f"  已将图签范围内 {rebased} 条单行文字改为中中对齐（范围外文字保持原插入点）。")
        _step(f"正在收集图签文字 {index}/{len(rects)} ...")
        batch_jobs: list[InsertAttribJob] = []
        if selected_tags:
            stamp_texts = collect_stamp_dxf_texts(
                existing_texts, search_rect, placement=placement
            )
            stamp_count_rows.append(
                (f"第{index}张图（{rect.width:.0f}×{rect.height:.0f}）", len(stamp_texts))
            )
            if stamp_count_ref is None and stamp_count_rows:
                stamp_count_ref = stamp_count_rows[0][1]
            for insert in new_inserts:
                matched = _match_insert_attribs_by_wire(
                    insert,
                    stamp_texts,
                    selected_tags,
                    {
                        tag: target
                        for tag, target in targets.items()
                        if tag in selected_tags
                    },
                    sample_items=layout_sample,
                )
                batch_jobs.append(
                    InsertAttribJob(insert=insert, matched=matched, stamp_texts=stamp_texts)
                )
        if batch_jobs:
            rect_batches.append(
                RectAttribBatch(
                    search_rect=search_rect,
                    existing_texts=existing_texts,
                    jobs=batch_jobs,
                )
            )
    value_maps = [job.matched.filled_values for batch in rect_batches for job in batch.jobs]
    file_hints = build_file_stamp_hints(value_maps)
    if file_hints is not None:
        selected_targets = {
            tag: target for tag, target in targets.items() if tag in selected_tags
        }
        for batch in rect_batches:
            for job in batch.jobs:
                before = dict(job.matched.filled_values)
                job.matched = _match_insert_attribs_by_wire(
                    job.insert,
                    job.stamp_texts,
                    selected_tags,
                    selected_targets,
                    sample_items=layout_sample,
                    file_hints=file_hints,
                )
                after = job.matched.filled_values
                changes = [
                    f"{tag}「{before.get(tag, '')}」→「{after.get(tag, '')}」"
                    for tag in sorted(set(before) | set(after))
                    if before.get(tag, "") != after.get(tag, "")
                ]
                if changes:
                    _log(logger, "按本文件多数图签校正：" + "；".join(changes))
    if stamp_count_rows:
        for line in stamp_text_count_mismatch_logs(stamp_count_rows, reference=stamp_count_ref):
            _log(logger, line)
    for batch_index, batch in enumerate(rect_batches, start=1):
        _step(f"正在回写图签 {batch_index}/{len(rect_batches)} ...")
        existing_texts = batch.existing_texts
        for job in batch.jobs:
            matched = job.matched
            _apply_matched_insert_attribs(
                job.insert,
                matched,
                selected_tags,
                search_rect=batch.search_rect,
                shared_width_factors=shared_width_factors or None,
                manual_tag_styles=manual_styles or None,
                auto_fill_styles=auto_fill_styles,
                cell_fit_only=auto_fill_styles,
                logger=logger,
            )
            stats["attribs_filled"] += matched.filled
            stats["attribs_expected"] += matched.expected
            stats["attribs_missing"] += len(matched.missing_tags)
            stats["attrib_leftover_texts"] += len(matched.leftover_texts)
            if (
                matched.expected
                and (
                    matched.filled < matched.expected
                    or matched.missing_tags
                    or matched.leftover_texts
                )
            ):
                stats["attrib_issue_frames"] += 1
            used = set(matched.used_handles)
            handles_to_delete.update(used)
            existing_texts[:] = [
                entity
                for entity in existing_texts
                if str(getattr(entity.dxf, "handle", "") or "") not in used
            ]
            _refresh_insert_attrib_placements(job.insert, selected_tags)
    if handles_to_delete:
        _step("正在删除已回写的 JWW 图签文字 ...")
    delete_failed = 0
    for entity in list(msp.query("TEXT")):
        handle = str(getattr(entity.dxf, "handle", "") or "")
        if handle in handles_to_delete:
            try:
                entity.destroy()
                stats["texts_removed"] += 1
            except Exception as exc:
                delete_failed += 1
                _log(
                    logger,
                    f"  !! 未能删除已回写的图签文字（{handle or '无句柄'}）：{exc}",
                )
    if delete_failed:
        stats["texts_delete_failed"] = delete_failed
    if keep_stamp_text and stats["frames_inserted"] > 0:
        _log(
            logger,
            "图签原文保留：未回写 ATTRIB，单行文字仍在原位置。"
            f"连线 {len(targets)} 项可供拆分 DWG / PDF 命名使用。",
        )
    elif selected_tags and stats["frames_inserted"] > 0:
        _log(
            logger,
            "图签回写汇总："
            f"连线 {stats['selected_attrib_count']} 种标签，"
            f"应回写 {stats['attribs_expected']} 项，"
            f"成功 {stats['attribs_filled']} 项，"
            f"缺少 {stats['attribs_missing']} 项，"
            f"未对应单行文字 {stats['attrib_leftover_texts']} 条，"
            f"已删除对应文字 {stats['texts_removed']} 个。",
        )
        if (
            stats["attribs_missing"]
            or stats["attrib_leftover_texts"]
            or stats["attribs_filled"] < stats["attribs_expected"]
        ):
            _log(
                logger,
                f"  !! 图签回写异常：{stats['attrib_issue_frames']} 张图框存在未写满或多余文字，"
                "请检查代表图连线；图纸目录等不同图签布局可能对不上。",
            )
    _step("正在保存套图框后的 DXF ...")
    finalize_and_save_dxf(doc, dxf_path, text_settings)
    return stats


def apply_titleblocks_to_dxf(
    dxf_path: Path,
    rects: list[TempFrameRect],
    settings: TitleblockSettings,
    *,
    oda_exe: Path | None,
    oda_version: str,
    templates: list[CadFrameTemplate] | None = None,
    logger: LogCallback | None = None,
    text_settings: TextSettings | None = None,
    hide_oda_ui: bool = False,
    stage_progress: StageProgressCallback | None = None,
    on_step: Callable[[str], None] | None = None,
) -> dict[str, int]:
    if not settings.enabled or not rects:
        return {"frames_found": len(rects), "frames_inserted": 0, "frames_unmatched": 0}
    own_staging: Path | None = None
    if templates is None:
        templates, own_staging = load_cad_frame_templates(
            settings,
            oda_exe=oda_exe,
            oda_version=oda_version,
            logger=logger,
            hide_oda_ui=hide_oda_ui,
            stage_progress=stage_progress,
        )
    try:
        tolerance = parse_match_tolerance(settings.match_tolerance)
        range_x = parse_titleblock_range(settings.range_x, label="图签范围 X")
        range_y = parse_titleblock_range(settings.range_y, label="图签范围 Y")
        fill_mode = parse_attrib_fill_mode(settings.attrib_fill_mode)
        place_mode = parse_frame_place_mode(settings.frame_place_mode)
        if dwg_mode_is_read_only(settings):
            place_mode = FRAME_PLACE_MODE_PLAIN
            fill_mode = "auto"
        wire_count = None
        count_text = str(getattr(settings, "wire_text_count", "") or "").strip()
        if count_text:
            try:
                wire_count = int(count_text)
            except ValueError:
                wire_count = None
        manual_styles = (
            resolved_attrib_tag_styles(settings) if fill_mode == "manual" else None
        )
        return insert_cad_frames_into_dxf(
            dxf_path,
            rects,
            templates,
            tolerance=tolerance,
            range_x=range_x,
            range_y=range_y,
            selected_attrib_tags=settings.selected_attrib_tags,
            attrib_fill_mode=fill_mode,
            manual_tag_styles=manual_styles,
            wire_links=resolved_wire_links(settings),
            wire_targets=resolved_wire_targets(settings),
            wire_text_count=wire_count,
            wire_stamp_items=list(getattr(settings, "wire_stamp_items", []) or []),
            frame_place_mode=place_mode,
            logger=logger,
            text_settings=text_settings,
            stage_progress=stage_progress,
            on_step=on_step,
        )
    finally:
        if own_staging is not None:
            shutil.rmtree(own_staging, ignore_errors=True)
