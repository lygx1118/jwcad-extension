from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import ezdxf
from ezdxf import bbox
from ezdxf.addons import Importer
from ezdxf.math import Matrix44

from jww_to_dwg.dwg_split_settings import (
    DwgSplitSettings,
    build_split_filename,
    dwg_output_dir_for,
    dxf_output_dir_for,
)
from jww_to_dwg.file_io import copy2_with_retry
from jww_to_dwg.oda_converter import convert_cad_folder, convert_dxf_folder_to_dwg
from jww_to_dwg.dxf_writer import copy_linetype_header_settings, finalize_split_drawing_for_save
from jww_to_dwg.text_settings import TextSettings
from jww_to_dwg.titleblock import (
    COORD_TOLERANCE,
    UNROTATE_GAP_MM,
    CadFrameTemplate,
    TempFrameRect,
    _nudge_rect_clear,
    _rotate_rect_ccw90,
    ccw90_around_point_matrix,
    collect_closed_paper_rects,
    collect_layout_point_xy,
    load_cad_frame_templates,
    match_cad_frame,
    resolve_stamp_placement,
    transform_dxf_entities,
)
from jww_to_dwg.titleblock_settings import (
    TitleblockSettings,
    dwg_mode_is_read_only,
    parse_match_tolerance,
    parse_titleblock_range,
)
from jww_to_dwg.job_control import JobCancelled, checkpoint
from jww_to_dwg.output_naming import numbered_copy_name
from jww_to_dwg.stage_progress import StageProgressTracker

LogCallback = Callable[[str], None]
StageProgressCallback = Callable[[int, int, str], None]


def _attrib_tag(entity: Any) -> str:
    try:
        return str(entity.dxf.tag or "").strip()
    except Exception:
        return ""


@dataclass(frozen=True)
class FrameUnit:
    rect: TempFrameRect
    template: CadFrameTemplate
    anchor_handle: str = ""


ISO_SHEET_SIZES_MM: tuple[tuple[float, float], ...] = (
    (1189.0, 841.0),
    (841.0, 594.0),
    (594.0, 420.0),
    (420.0, 297.0),
    (297.0, 210.0),
)
SHEET_SIZE_TOLERANCE_MM = 8.0


def existing_frame_template(rect: TempFrameRect) -> CadFrameTemplate:
    return CadFrameTemplate(
        source_path=Path("图框"),
        dxf_path=Path("图框"),
        min_x=rect.min_x,
        min_y=rect.min_y,
        width=rect.width,
        height=rect.height,
    )


def standard_sheet_sizes_mm(
    titleblock_settings: TitleblockSettings | None = None,
    templates: list[CadFrameTemplate] | None = None,
) -> tuple[tuple[float, float], ...]:
    """Outer-edge sizes to accept: ISO paper plus measured CAD frame DWG sizes."""
    found: list[tuple[float, float]] = []
    seen: set[tuple[float, float]] = set()

    def add(width: float, height: float) -> None:
        width = abs(float(width))
        height = abs(float(height))
        if width < 50.0 or height < 50.0:
            return
        key = (round(width, 1), round(height, 1))
        if key in seen:
            return
        seen.add(key)
        found.append((width, height))

    for paper_w, paper_h in ISO_SHEET_SIZES_MM:
        add(paper_w, paper_h)
    for template in templates or []:
        add(template.width, template.height)
    stored = dict(getattr(titleblock_settings, "frame_file_sizes", {}) or {}) if titleblock_settings else {}
    for info in stored.values():
        try:
            add(float(str(info.get("width", "") or "").strip()), float(str(info.get("height", "") or "").strip()))
        except ValueError:
            continue
    return tuple(found)


def looks_like_sheet_rect(
    rect: TempFrameRect,
    *,
    sizes: tuple[tuple[float, float], ...] | None = None,
    tolerance: float = SHEET_SIZE_TOLERANCE_MM,
) -> bool:
    width = float(rect.width)
    height = float(rect.height)
    for paper_w, paper_h in sizes or ISO_SHEET_SIZES_MM:
        if max(abs(width - paper_w), abs(height - paper_h)) <= tolerance:
            return True
        if max(abs(width - paper_h), abs(height - paper_w)) <= tolerance:
            return True
    return False


def _rect_contains(outer: TempFrameRect, inner: TempFrameRect, *, margin: float = 2.0) -> bool:
    if _same_rect(outer, inner):
        return False
    return (
        outer.min_x <= inner.min_x + margin
        and outer.min_y <= inner.min_y + margin
        and outer.max_x + margin >= inner.max_x
        and outer.max_y + margin >= inner.max_y
        and (outer.width * outer.height) > (inner.width * inner.height) + 1.0
    )


def _outermost_rects(rects: list[TempFrameRect]) -> list[TempFrameRect]:
    kept: list[TempFrameRect] = []
    for rect in rects:
        if any(_rect_contains(other, rect) for other in rects):
            continue
        kept.append(rect)
    return kept


def collect_existing_sheet_rects(
    doc: ezdxf.document.Drawing,
    *,
    sizes: tuple[tuple[float, float], ...] | None = None,
    tolerance: float = SHEET_SIZE_TOLERANCE_MM,
) -> list[TempFrameRect]:
    """Outermost closed frames whose width/height match standard CAD sheet sizes."""
    paper = sizes or ISO_SHEET_SIZES_MM
    candidates: list[TempFrameRect] = []
    seen: list[TempFrameRect] = []

    def consider(rect: TempFrameRect | None) -> None:
        if rect is None or not looks_like_sheet_rect(rect, sizes=paper, tolerance=tolerance):
            return
        if any(_same_rect(rect, item) for item in seen):
            return
        seen.append(rect)
        candidates.append(rect)

    for rect in collect_closed_paper_rects(doc):
        consider(rect)
    for insert in doc.modelspace().query("INSERT"):
        consider(_insert_bbox_rect(insert))
    return _outermost_rects(candidates)


def detect_existing_frame_units(
    doc: ezdxf.document.Drawing,
    titleblock_settings: TitleblockSettings | None = None,
    *,
    templates: list[CadFrameTemplate] | None = None,
    match_tolerance: float | None = None,
) -> list[FrameUnit]:
    if match_tolerance is None:
        match_tolerance = parse_match_tolerance(getattr(titleblock_settings, "match_tolerance", "2")) if titleblock_settings else SHEET_SIZE_TOLERANCE_MM
    sizes = standard_sheet_sizes_mm(titleblock_settings, templates)
    units: list[FrameUnit] = []
    for rect in collect_existing_sheet_rects(doc, sizes=sizes, tolerance=match_tolerance):
        handle = ""
        for insert in doc.modelspace().query("INSERT"):
            box = _insert_bbox_rect(insert)
            if box is None:
                continue
            cx = (box.min_x + box.max_x) * 0.5
            cy = (box.min_y + box.max_y) * 0.5
            if _point_in_rect((cx, cy), rect):
                handle = str(getattr(insert.dxf, "handle", "") or "")
                if handle:
                    break
        template = match_cad_frame(rect, list(templates or []), match_tolerance) if templates else None
        units.append(
            FrameUnit(
                rect=rect,
                template=template or existing_frame_template(rect),
                anchor_handle=handle,
            )
        )
    units.sort(key=lambda item: (-item.rect.max_y, item.rect.min_x))
    return annotate_frame_units_orientation(doc, units, titleblock_settings)


@dataclass
class DwgSplitFileResult:
    source: Path
    success: bool = False
    frame_count: int = 0
    output_files: list[Path] = field(default_factory=list)
    catalog_rows: list = field(default_factory=list)
    message: str = ""


@dataclass
class DwgSplitBatchResult:
    success_count: int = 0
    failure_count: int = 0
    split_file_count: int = 0
    file_results: list[DwgSplitFileResult] = field(default_factory=list)


def _log(logger: LogCallback | None, message: str) -> None:
    if logger:
        logger(message)


def _nearly_equal(a: float, b: float, tol: float = COORD_TOLERANCE) -> bool:
    return abs(a - b) <= tol


def _same_rect(left: TempFrameRect, right: TempFrameRect) -> bool:
    return (
        _nearly_equal(left.min_x, right.min_x)
        and _nearly_equal(left.min_y, right.min_y)
        and _nearly_equal(left.max_x, right.max_x)
        and _nearly_equal(left.max_y, right.max_y)
    )


def _rect_from_extents(ext: Any) -> TempFrameRect | None:
    if ext is None or not getattr(ext, "has_data", False):
        return None
    min_x = float(ext.extmin.x)
    min_y = float(ext.extmin.y)
    max_x = float(ext.extmax.x)
    max_y = float(ext.extmax.y)
    if max_x - min_x <= COORD_TOLERANCE or max_y - min_y <= COORD_TOLERANCE:
        return None
    return TempFrameRect(min_x, min_y, max_x, max_y)


def _insert_bbox_rect(insert: Any) -> TempFrameRect | None:
    try:
        ext = bbox.extents(insert.virtual_entities(), fast=True)
    except Exception:
        ext = None
    rect = _rect_from_extents(ext)
    if rect is not None:
        return rect
    try:
        ext = bbox.extents([insert], fast=True)
    except Exception:
        return None
    return _rect_from_extents(ext)


def detect_frame_units(
    doc: ezdxf.document.Drawing,
    templates: list[CadFrameTemplate],
    tolerance: float,
    *,
    titleblock_settings: TitleblockSettings | None = None,
) -> list[FrameUnit]:
    return detect_existing_frame_units(
        doc,
        titleblock_settings,
        templates=templates,
        match_tolerance=tolerance,
    )


def _stamp_range_xy(settings: TitleblockSettings | None) -> tuple[float, float]:
    if settings is None:
        return 180.0, 70.0
    try:
        return (
            parse_titleblock_range(settings.range_x, label="图签范围 X"),
            parse_titleblock_range(settings.range_y, label="图签范围 Y"),
        )
    except Exception:
        return 180.0, 70.0


def annotate_frame_units_orientation(
    doc: ezdxf.document.Drawing,
    units: list[FrameUnit],
    settings: TitleblockSettings | None,
) -> list[FrameUnit]:
    if not units:
        return units
    range_x, range_y = _stamp_range_xy(settings)
    msp = doc.modelspace()
    points = collect_layout_point_xy(msp)
    try:
        texts = list(msp.query("TEXT"))
    except Exception:
        texts = []
    annotated: list[FrameUnit] = []
    for unit in units:
        placement = resolve_stamp_placement(
            unit.rect, range_x, range_y, points=points, texts=texts
        )
        rect = TempFrameRect(
            min_x=unit.rect.min_x,
            min_y=unit.rect.min_y,
            max_x=unit.rect.max_x,
            max_y=unit.rect.max_y,
            stamp_rotated=placement.rotated,
            stamp_orient_source=placement.source,
        )
        annotated.append(
            FrameUnit(
                rect=rect,
                template=unit.template,
                anchor_handle=unit.anchor_handle,
            )
        )
    return annotated


def unrotate_dxf_frame_units(
    doc: ezdxf.document.Drawing,
    units: list[FrameUnit],
    *,
    gap: float = UNROTATE_GAP_MM,
) -> list[FrameUnit]:
    """Rotate case-3 DXF sheets +90° (CCW) back to landscape, then nudge."""
    if not units:
        return units
    rotated_indexes = [
        index
        for index, unit in enumerate(units)
        if bool(getattr(unit.rect, "stamp_rotated", False))
    ]
    if not rotated_indexes:
        return units
    groups: list[list[Any]] = [[] for _ in units]
    for entity in list(doc.modelspace()):
        for index, unit in enumerate(units):
            if _entity_belongs_to_frame(entity, unit):
                groups[index].append(entity)
                break
    current_rects = [unit.rect for unit in units]
    rotated_indexes.sort(key=lambda index: (-current_rects[index].min_x, -current_rects[index].min_y))
    for index in rotated_indexes:
        rect = current_rects[index]
        pivot_x = (rect.min_x + rect.max_x) * 0.5
        pivot_y = (rect.min_y + rect.max_y) * 0.5
        transform_dxf_entities(groups[index], ccw90_around_point_matrix(pivot_x, pivot_y))
        turned = _rotate_rect_ccw90(rect, pivot_x, pivot_y)
        occupied = [item for other, item in enumerate(current_rects) if other != index]
        placed = _nudge_rect_clear(turned, occupied, gap)
        dx = placed.min_x - turned.min_x
        dy = placed.min_y - turned.min_y
        if abs(dx) > 1e-9 or abs(dy) > 1e-9:
            transform_dxf_entities(groups[index], Matrix44.translate(dx, dy, 0.0))
        current_rects[index] = placed
    return [
        FrameUnit(
            rect=current_rects[index],
            template=unit.template,
            anchor_handle=unit.anchor_handle,
        )
        for index, unit in enumerate(units)
    ]


def maybe_unrotate_dxf_drawing(
    doc: ezdxf.document.Drawing,
    units: list[FrameUnit],
    settings: TitleblockSettings | None,
) -> tuple[list[FrameUnit], bool]:
    if settings is None or not bool(getattr(settings, "unrotate_cw90_frames", False)):
        return units, False
    if dwg_mode_is_read_only(settings):
        return units, False
    if not any(bool(getattr(unit.rect, "stamp_rotated", False)) for unit in units):
        return units, False
    return unrotate_dxf_frame_units(doc, units), True


def _entity_representative_point(entity: Any) -> tuple[float, float] | None:
    dxftype = str(getattr(entity, "dxftype", lambda: "")() or "").upper()
    try:
        if dxftype == "LINE":
            start = entity.dxf.start
            end = entity.dxf.end
            return (float(start.x + end.x) * 0.5, float(start.y + end.y) * 0.5)
        if dxftype in {"TEXT", "MTEXT", "POINT"}:
            insert = entity.dxf.insert
            return float(insert.x), float(insert.y)
        if dxftype == "INSERT":
            insert = entity.dxf.insert
            return float(insert.x), float(insert.y)
        if dxftype == "CIRCLE":
            center = entity.dxf.center
            return float(center.x), float(center.y)
        if dxftype == "ARC":
            center = entity.dxf.center
            return float(center.x), float(center.y)
        if dxftype == "LWPOLYLINE":
            points = list(entity.get_points("xy"))
            if not points:
                return None
            xs = [float(x) for x, _y in points]
            ys = [float(y) for _x, y in points]
            return sum(xs) / len(xs), sum(ys) / len(ys)
        if dxftype == "DIMENSION":
            point = entity.dxf.defpoint
            return float(point.x), float(point.y)
        if dxftype == "HATCH":
            ext = bbox.extents([entity], fast=True)
            rect = _rect_from_extents(ext)
            if rect is None:
                return None
            return (rect.min_x + rect.max_x) * 0.5, (rect.min_y + rect.max_y) * 0.5
        ext = bbox.extents([entity], fast=True)
        rect = _rect_from_extents(ext)
        if rect is None:
            return None
        return (rect.min_x + rect.max_x) * 0.5, (rect.min_y + rect.max_y) * 0.5
    except Exception:
        return None


def _point_in_rect(point: tuple[float, float], rect: TempFrameRect, *, margin: float = 1.0) -> bool:
    x, y = point
    return (
        rect.min_x - margin <= x <= rect.max_x + margin
        and rect.min_y - margin <= y <= rect.max_y + margin
    )


def _entity_belongs_to_frame(entity: Any, frame: FrameUnit) -> bool:
    handle = str(getattr(entity.dxf, "handle", "") or "")
    if frame.anchor_handle and handle == frame.anchor_handle:
        return True
    point = _entity_representative_point(entity)
    if point is None:
        return False
    return _point_in_rect(point, frame.rect)


def _find_frame_insert(doc: ezdxf.document.Drawing, frame: FrameUnit) -> Any | None:
    if frame.anchor_handle:
        for insert in doc.modelspace().query("INSERT"):
            handle = str(getattr(insert.dxf, "handle", "") or "")
            if handle == frame.anchor_handle:
                return insert
    for insert in doc.modelspace().query("INSERT"):
        rect = _insert_bbox_rect(insert)
        if rect is not None and _same_rect(rect, frame.rect):
            return insert
    return None


def _read_insert_attrib_values(insert: Any, tags: list[str]) -> dict[str, str]:
    wanted = {str(tag).strip() for tag in tags if str(tag).strip()}
    values: dict[str, str] = {}
    if not wanted:
        return values
    for attrib in insert.attribs:
        tag = _attrib_tag(attrib)
        if tag not in wanted:
            continue
        values[tag] = str(getattr(attrib.dxf, "text", "") or "").strip()
    return values


def read_frame_unit_attrib_values(
    doc: ezdxf.document.Drawing,
    frame: FrameUnit,
    tags: list[str],
) -> dict[str, str]:
    insert = _find_frame_insert(doc, frame)
    if insert is None:
        return {}
    return _read_insert_attrib_values(insert, tags)


def read_frame_unit_naming_values(
    doc: ezdxf.document.Drawing,
    frame: FrameUnit,
    tags: list[str],
    titleblock_settings: TitleblockSettings | None = None,
) -> dict[str, str]:
    """Prefer filled ATTRIB (including alias names); otherwise grouped stamp TEXT."""
    from jww_to_dwg.dwg_stamp import read_frame_stamp_values

    return read_frame_stamp_values(doc, frame, tags, titleblock_settings)


def _collect_frame_entities(doc: ezdxf.document.Drawing, frame: FrameUnit) -> list[Any]:
    return [entity for entity in doc.modelspace() if _entity_belongs_to_frame(entity, frame)]


def _clone_entities_to_new_doc(
    source: ezdxf.document.Drawing,
    entities: list[Any],
) -> ezdxf.document.Drawing:
    target = ezdxf.new(dxfversion=source.dxfversion)
    if source.dxfversion >= "AC1021":
        target.encoding = "utf-8"
    else:
        target.encoding = "gbk"
        target.header["$DWGCODEPAGE"] = "ANSI_936"
    copy_linetype_header_settings(source, target)
    importer = Importer(source, target)
    importer.import_entities(entities, target_layout=target.modelspace())
    importer.finalize()
    return target


def _convert_single_dwg_to_dxf(
    source: Path,
    *,
    oda_exe: Path,
    oda_version: str,
    staging: Path,
    hide_oda_ui: bool,
) -> Path:
    input_dir = staging / "in"
    output_dir = staging / "out"
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    copy2_with_retry(source, input_dir / source.name)
    completed = convert_cad_folder(
        input_dir,
        output_dir,
        oda_exe=oda_exe,
        output_version=oda_version,
        output_type="DXF",
        audit=True,
        hide_ui=hide_oda_ui,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(f"ODA 读取 DWG 失败：{detail or completed.returncode}")
    dxf_path = output_dir / f"{source.stem}.dxf"
    if not dxf_path.is_file():
        raise FileNotFoundError(f"ODA 未生成中间 DXF：{source.name}")
    return dxf_path


def _convert_single_dxf_to_dwg(
    source_dxf: Path,
    *,
    oda_exe: Path,
    oda_version: str,
    staging: Path,
    hide_oda_ui: bool,
) -> Path:
    input_dir = staging / "dxf_in"
    output_dir = staging / "dwg_out"
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    copy2_with_retry(source_dxf, input_dir / source_dxf.name)
    completed = convert_dxf_folder_to_dwg(
        input_dir,
        output_dir,
        oda_exe=oda_exe,
        output_version=oda_version,
        audit=True,
        hide_ui=hide_oda_ui,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(f"ODA 写出 DWG 失败：{detail or completed.returncode}")
    dwg_path = output_dir / f"{source_dxf.stem}.dwg"
    if not dwg_path.is_file():
        raise FileNotFoundError(f"ODA 未生成拆分 DWG：{source_dxf.name}")
    return dwg_path


def _output_path_taken(path: Path, *, reserved: set[str]) -> bool:
    key = str(path.resolve()).casefold()
    if key in reserved:
        return True
    return path.is_file()


def _allocate_output_path(
    output_dir: Path,
    desired_name: str,
    *,
    overwrite: bool,
    reserved: set[str],
) -> Path:
    candidate = output_dir / desired_name
    key = str(candidate.resolve()).casefold()
    taken = _output_path_taken(candidate, reserved=reserved)
    if not taken or (overwrite and key not in reserved):
        reserved.add(key)
        return candidate
    suffix = Path(desired_name).suffix or ".dwg"
    index = 1
    while True:
        name = numbered_copy_name(desired_name, index, default_suffix=suffix)
        candidate = output_dir / name
        if not _output_path_taken(candidate, reserved=reserved):
            reserved.add(str(candidate.resolve()).casefold())
            return candidate
        index += 1


def split_dwg_file(
    source_dwg: Path,
    *,
    source_dxf: Path | None = None,
    templates: list[CadFrameTemplate],
    settings: DwgSplitSettings,
    titleblock_settings: TitleblockSettings | None = None,
    match_tolerance: float,
    oda_exe: Path,
    oda_version: str,
    hide_oda_ui: bool = False,
    logger: LogCallback | None = None,
    stage_progress: StageProgressCallback | None = None,
    text_settings: TextSettings | None = None,
) -> DwgSplitFileResult:
    checkpoint()
    tracker = StageProgressTracker(stage_progress)

    result = DwgSplitFileResult(source=source_dwg)
    if not source_dwg.is_file():
        result.message = f"找不到 DWG 文件：{source_dwg}"
        return result
    if source_dwg.suffix.lower() != ".dwg":
        result.message = f"不是 DWG 文件：{source_dwg.name}"
        return result

    staging = Path(tempfile.mkdtemp(prefix="jww_dwg_split_"))
    try:
        _log(logger, f"正在读取 {source_dwg.name} ...")
        cached_dxf = Path(source_dxf) if source_dxf is not None else None
        if cached_dxf is not None and cached_dxf.is_file():
            tracker.set_total(2)
            _log(logger, f"使用已有中间 DXF：{cached_dxf.name}")
            tracker.step(f"正在打开 {cached_dxf.name} ...")
            doc = ezdxf.readfile(str(cached_dxf))
        else:
            tracker.set_total(3)
            tracker.indeterminate(f"正在 ODA 读取 {source_dwg.name} ...")
            dxf_path = _convert_single_dwg_to_dxf(
                source_dwg,
                oda_exe=oda_exe,
                oda_version=oda_version,
                staging=staging / "read",
                hide_oda_ui=hide_oda_ui,
            )
            tracker.step(f"正在打开 {source_dwg.name} 的 DXF ...")
            doc = ezdxf.readfile(str(dxf_path))
        tracker.step(f"正在识别 {source_dwg.name} 中的图框 ...")
        frames = detect_frame_units(
            doc,
            templates,
            match_tolerance,
            titleblock_settings=titleblock_settings,
        )
        if not frames:
            result.message = (
                f"{source_dwg.name} 中未识别到标准图幅外框"
                "（如 1189×841、841×594、594×420、420×297 mm）。"
                "请确认每张图已有图框，且最外边缘为上述尺寸。"
            )
            _log(logger, f"!! {result.message}")
            return result

        output_dir = dwg_output_dir_for(source_dwg.parent)
        output_dir.mkdir(parents=True, exist_ok=True)
        _log(
            logger,
            f"{source_dwg.name}：识别到 {len(frames)} 个图框单元，输出目录 {output_dir}",
        )
        reserved: set[str] = set()
        split_staging = staging / "write"
        kept_frames: list[FrameUnit] = []
        values_list: list[dict[str, str]] = []
        output_names: list[str] = []
        frame_total = len(frames)
        tracker.add_steps(frame_total * 5)
        for index, frame in enumerate(frames, start=1):
            tracker.step(
                f"正在收集图框 {index}/{frame_total} 内图元（"
                f"{frame.rect.width:.0f}×{frame.rect.height:.0f} mm）...",
            )
            entities = _collect_frame_entities(doc, frame)
            if not entities:
                _log(
                    logger,
                    f"  !! 图框 {index}（{frame.rect.width:.3f} x {frame.rect.height:.3f} mm）"
                    " 内没有图元，已跳过。",
                )
                continue
            tracker.step(f"正在克隆图框 {index}/{frame_total} 到新文档 ...")
            split_doc = _clone_entities_to_new_doc(doc, entities)
            if (
                bool(getattr(titleblock_settings, "unrotate_cw90_frames", False))
                and not dwg_mode_is_read_only(titleblock_settings)
                and bool(getattr(frame.rect, "stamp_rotated", False))
            ):
                unrotate_dxf_frame_units(
                    split_doc,
                    [
                        FrameUnit(
                            rect=frame.rect,
                            template=frame.template,
                            anchor_handle=frame.anchor_handle,
                        )
                    ],
                )
            try:
                tracker.step(f"正在读取图框 {index}/{frame_total} 图签命名 ...")
                from jww_to_dwg.catalog_writer import catalog_read_tags

                attrib_values = read_frame_unit_naming_values(
                    doc,
                    frame,
                    catalog_read_tags(settings.selected_naming_tags),
                    titleblock_settings,
                )
                desired_name = build_split_filename(
                    settings.selected_naming_tags,
                    attrib_values,
                    settings.naming_separator,
                    extension=".dwg",
                )
            except ValueError as exc:
                _log(
                    logger,
                    f"  !! 图框 {index}（{frame.rect.width:.3f} x {frame.rect.height:.3f} mm）"
                    f" 命名失败：{exc}",
                )
                continue
            target_path = _allocate_output_path(
                output_dir,
                desired_name,
                overwrite=settings.overwrite,
                reserved=reserved,
            )
            temp_dxf = split_staging / f"{target_path.stem}.dxf"
            temp_dxf.parent.mkdir(parents=True, exist_ok=True)
            tracker.step(f"正在缩放全图并保存图框 {index}/{frame_total} 临时 DXF ...")
            finalize_split_drawing_for_save(split_doc, temp_dxf, text_settings)
            tracker.indeterminate(f"正在 ODA 写出图框 {index}/{frame_total} ...")
            temp_dwg = _convert_single_dxf_to_dwg(
                temp_dxf,
                oda_exe=oda_exe,
                oda_version=oda_version,
                staging=split_staging / f"oda_{index}",
                hide_oda_ui=hide_oda_ui,
            )
            tracker.step(f"正在复制图框 {index}/{frame_total} 到输出目录 ...")
            copy2_with_retry(temp_dwg, target_path)
            dxf_output_dir = dxf_output_dir_for(source_dwg.parent)
            dxf_output_dir.mkdir(parents=True, exist_ok=True)
            dxf_target = dxf_output_dir / f"{target_path.stem}.dxf"
            copy2_with_retry(temp_dxf, dxf_target)
            result.output_files.append(target_path)
            kept_frames.append(frame)
            values_list.append(attrib_values)
            output_names.append(target_path.name)
            _log(
                logger,
                f"  -> 图框 {index}：{frame.template.source_path.name} "
                f"（{frame.rect.width:.3f} x {frame.rect.height:.3f} mm）"
                f" -> {target_path.name}（{len(entities)} 个图元）",
            )

        if not result.output_files:
            result.message = f"{source_dwg.name} 识别到图框，但未能生成任何拆分文件。"
            _log(logger, f"!! {result.message}")
            return result

        result.success = True
        result.frame_count = len(frames)
        result.message = f"已拆分 {len(result.output_files)} 个文件到 {output_dir.name} 子目录。"
        from jww_to_dwg.cad_dwg_ops import catalog_rows_from_frames

        result.catalog_rows = catalog_rows_from_frames(
            source_dwg,
            kept_frames,
            values_list,
            output_names,
        )
        return result
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def collect_split_output_paths(batch: DwgSplitBatchResult) -> list[Path]:
    paths: list[Path] = []
    seen: set[str] = set()
    for item in batch.file_results:
        for path in item.output_files:
            key = str(path.resolve()).casefold()
            if key in seen:
                continue
            seen.add(key)
            paths.append(path)
    return paths


def run_batch_dwg_split(
    input_files: list[Path],
    *,
    titleblock_settings: TitleblockSettings,
    split_settings: DwgSplitSettings,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool = False,
    source_dxf_by_dwg: dict[str, Path] | None = None,
    logger: LogCallback | None = None,
    progress: Callable[[int, int, str], None] | None = None,
    stage_progress: StageProgressCallback | None = None,
    text_settings: TextSettings | None = None,
) -> DwgSplitBatchResult:
    if split_settings.uses_cad_engine():
        from jww_to_dwg.cad_dwg_ops import run_batch_dwg_split_via_cad

        _log(logger, "拆分方式：CAD 后台（不经过 ODA，适合加密电脑）。")
        return run_batch_dwg_split_via_cad(
            input_files,
            titleblock_settings=titleblock_settings,
            split_settings=split_settings,
            oda_exe=oda_exe,
            hide_oda_ui=hide_oda_ui,
            logger=logger,
            progress=progress,
            stage_progress=stage_progress,
        )

    batch = DwgSplitBatchResult()
    if not input_files:
        _log(logger, "错误：未选择任何 DWG 文件。")
        return batch
    if oda_exe is None:
        raise ValueError("程序方式拆分需要指定 ODA File Converter 路径。")

    tolerance = parse_match_tolerance(titleblock_settings.match_tolerance)
    template_staging: Path | None = None
    templates: list = []
    try:
        frame_files = [str(path).strip() for path in titleblock_settings.frame_files if str(path).strip()]
        if frame_files:
            if stage_progress:
                stage_progress(0, 0, "正在加载 CAD 图框模板...")
            templates, template_staging = load_cad_frame_templates(
                titleblock_settings,
                oda_exe=oda_exe,
                oda_version=oda_version,
                logger=logger,
                hide_oda_ui=hide_oda_ui,
                progress=progress,
                stage_progress=stage_progress,
            )
        else:
            _log(logger, "按 DWG 内已有图框识别（不套 CAD 图框模板）。")

        total = len(input_files)
        catalog_rows: list = []
        for current, source in enumerate(input_files, start=1):
            checkpoint()
            if progress:
                progress(current - 1, total, f"正在拆分 {source.name} ({current}/{total})")
            if stage_progress:
                stage_progress(0, 0, f"准备拆分 {source.name} ({current}/{total}) ...")
            _log(logger, f"[{current}/{total}] {source.name}")
            cached_dxf = None
            if source_dxf_by_dwg:
                cached_dxf = source_dxf_by_dwg.get(str(source.resolve()).casefold())
            try:
                item = split_dwg_file(
                    source,
                    source_dxf=cached_dxf,
                    templates=templates,
                    settings=split_settings,
                    titleblock_settings=titleblock_settings,
                    match_tolerance=tolerance,
                    oda_exe=oda_exe,
                    oda_version=oda_version,
                    hide_oda_ui=hide_oda_ui,
                    logger=logger,
                    stage_progress=stage_progress,
                    text_settings=text_settings,
                )
            except JobCancelled:
                _log(logger, "用户已取消，停止后续拆分。")
                raise
            except Exception as exc:
                item = DwgSplitFileResult(source=source, message=str(exc))
                detail = str(exc)
                if getattr(exc, "winerror", None) == 32 or (
                    isinstance(exc, OSError) and exc.errno in {13, 16, 32}
                ):
                    detail += "。请关闭 AutoCAD 或其它正在打开相关 DWG 的程序后重试。"
                _log(logger, f"!! {source.name} 拆分失败：{detail}")
            batch.file_results.append(item)
            if item.success:
                batch.success_count += 1
                batch.split_file_count += len(item.output_files)
                catalog_rows.extend(getattr(item, "catalog_rows", []) or [])
            else:
                batch.failure_count += 1
            if progress:
                progress(current, total, f"已完成 {current}/{total}：{source.name}")
        if split_settings.write_catalog and catalog_rows:
            from jww_to_dwg.cad_dwg_ops import write_catalog_outputs_via_oda

            output_dir = dwg_output_dir_for(input_files[0].parent)
            if stage_progress:
                stage_progress(0, 0, "正在生成图纸目录 ...")
            write_catalog_outputs_via_oda(
                catalog_rows,
                output_dir,
                split_settings.selected_naming_tags,
                overwrite=split_settings.overwrite,
                oda_exe=oda_exe,
                oda_version=oda_version,
                hide_oda_ui=hide_oda_ui,
                logger=logger,
                titleblock_settings=titleblock_settings,
            )
        if stage_progress:
            stage_progress(0, 0, "")
        return batch
    finally:
        if template_staging is not None:
            shutil.rmtree(template_staging, ignore_errors=True)
