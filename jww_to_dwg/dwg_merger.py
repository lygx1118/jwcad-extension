from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import ezdxf
from ezdxf.addons import Importer
from ezdxf.math import Matrix44

from jww_to_dwg.dwg_merge_settings import (
    MERGE_LAYOUT_COLUMN,
    MERGE_LAYOUT_ROW,
    DwgMergeSettings,
    normalize_merge_layout,
    parse_frames_per_line,
    parse_merge_gap,
    resolve_merge_output_dir,
    resolve_merge_output_filename,
    validate_dwg_merge_settings,
)
from jww_to_dwg.dwg_split_settings import (
    DwgSplitSettings,
    companion_dxf_path_for_dwg,
    dxf_output_dir_for,
)
from jww_to_dwg.dwg_splitter import (
    FrameUnit,
    _allocate_output_path,
    _collect_frame_entities,
    _convert_single_dwg_to_dxf,
    _convert_single_dxf_to_dwg,
    detect_frame_units,
    maybe_unrotate_dxf_drawing,
    read_frame_unit_naming_values,
)
from jww_to_dwg.dxf_writer import copy_linetype_header_settings, finalize_split_drawing_for_save
from jww_to_dwg.file_io import copy2_with_retry
from jww_to_dwg.job_control import JobCancelled, checkpoint
from jww_to_dwg.sheet_select import natural_sort_key
from jww_to_dwg.stage_progress import StageProgressTracker
from jww_to_dwg.text_settings import TextSettings
from jww_to_dwg.titleblock import CadFrameTemplate, load_cad_frame_templates, transform_dxf_entities
from jww_to_dwg.titleblock_settings import (
    STAMP_SOURCE_DWG,
    TitleblockSettings,
    parse_match_tolerance,
    resolved_wire_targets,
    stamp_tag_kind,
)

LogCallback = Callable[[str], None]
StageProgressCallback = Callable[[int, int, str], None]
ProgressCallback = Callable[[int, int, str], None]


@dataclass
class CollectedMergeFrame:
    source: Path
    source_index: int
    frame: FrameUnit
    drawing_number: str
    entities: list[Any]
    doc: ezdxf.document.Drawing
    naming_values: dict[str, str] = field(default_factory=dict)


@dataclass
class DwgMergeResult:
    success: bool = False
    source_count: int = 0
    frame_count: int = 0
    output_dwg: Path | None = None
    output_dxf: Path | None = None
    message: str = ""
    missing_number_count: int = 0


def _log(logger: LogCallback | None, message: str) -> None:
    if logger:
        logger(message)


def merge_number_tags(titleblock_settings: TitleblockSettings | None) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()

    def add(tag: str) -> None:
        name = str(tag or "").strip()
        if not name or name in seen:
            return
        seen.add(name)
        tags.append(name)

    if titleblock_settings is not None:
        for tag in list(getattr(titleblock_settings, "all_attrib_tags", []) or []):
            add(tag)
        for tag in list(getattr(titleblock_settings, "selected_attrib_tags", []) or []):
            add(tag)
        for tag in resolved_wire_targets(titleblock_settings):
            add(tag)
        for tag in resolved_wire_targets(titleblock_settings, job=STAMP_SOURCE_DWG):
            add(tag)
    for tag in ("图号", "图纸编号", "编号"):
        add(tag)
    return tags


def merge_read_tags(
    titleblock_settings: TitleblockSettings | None,
    split_settings: DwgSplitSettings | None = None,
) -> list[str]:
    from jww_to_dwg.catalog_writer import catalog_read_tags

    tags = merge_number_tags(titleblock_settings)
    extra_source = list(split_settings.selected_naming_tags or []) if split_settings is not None else []
    seen = set(tags)
    extra: list[str] = []
    for tag in catalog_read_tags(extra_source):
        name = str(tag or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        extra.append(name)
    return tags + extra


def extract_drawing_number(values: dict[str, str]) -> str:
    for tag, value in values.items():
        text = str(value or "").strip()
        if text and stamp_tag_kind(tag) == "number":
            return text
    for tag in ("图号", "图纸编号", "编号"):
        text = str(values.get(tag, "") or "").strip()
        if text:
            return text
    return ""


def sort_collected_frames(frames: list[CollectedMergeFrame]) -> list[CollectedMergeFrame]:
    def item_key(item: CollectedMergeFrame) -> tuple[Any, ...]:
        number = str(item.drawing_number or "").strip()
        empty = 0 if number else 1
        return (
            empty,
            natural_sort_key(number),
            str(item.source).casefold(),
            item.source_index,
        )

    return sorted(frames, key=item_key)


def layout_frame_origins(
    sizes: list[tuple[float, float]],
    *,
    mode: str,
    count: int,
    gap: float,
) -> list[tuple[float, float]]:
    """Bottom-left origin of each frame after packing.

    Row mode: left to right, next row below; frames in a row share the same top.
    Column mode: top to bottom, next column to the right; frames in a column share min_x.
    First (tallest in first row / first item) sits with min_y = 0 when possible.
    """
    if count < 1:
        raise ValueError("每行或每列图框数量至少为 1。")
    if gap < 0:
        raise ValueError("图框间距不能为负数。")
    total = len(sizes)
    if total == 0:
        return []
    groups: list[list[int]] = []
    for index in range(total):
        group_index = index // count
        while len(groups) <= group_index:
            groups.append([])
        groups[group_index].append(index)
    origins: list[tuple[float, float]] = [(0.0, 0.0)] * total
    layout = normalize_merge_layout(mode)
    if layout == MERGE_LAYOUT_COLUMN:
        cursor_x = 0.0
        for column in groups:
            col_width = max(float(sizes[index][0]) for index in column)
            for offset, index in enumerate(column):
                height = float(sizes[index][1])
                if offset == 0:
                    origins[index] = (cursor_x, 0.0)
                else:
                    prev_min_y = origins[column[offset - 1]][1]
                    origins[index] = (cursor_x, prev_min_y - gap - height)
            cursor_x += col_width + gap
        return origins

    cursor_top: float | None = None
    for row in groups:
        row_height = max(float(sizes[index][1]) for index in row)
        if cursor_top is None:
            cursor_top = row_height
        cursor_x = 0.0
        for index in row:
            width, height = float(sizes[index][0]), float(sizes[index][1])
            origins[index] = (cursor_x, float(cursor_top) - height)
            cursor_x += width + gap
        cursor_top = float(cursor_top) - row_height - gap
    return origins


def import_entities_translated(
    source: ezdxf.document.Drawing,
    entities: list[Any],
    target: ezdxf.document.Drawing,
    dx: float,
    dy: float,
) -> int:
    if not entities:
        return 0
    before = {id(entity) for entity in target.modelspace()}
    importer = Importer(source, target)
    importer.import_entities(entities, target_layout=target.modelspace())
    importer.finalize()
    imported = [entity for entity in target.modelspace() if id(entity) not in before]
    if abs(dx) > 1e-9 or abs(dy) > 1e-9:
        transform_dxf_entities(imported, Matrix44.translate(dx, dy, 0.0))
    return len(imported)


def _new_target_like(source: ezdxf.document.Drawing) -> ezdxf.document.Drawing:
    target = ezdxf.new(dxfversion=source.dxfversion)
    if source.dxfversion >= "AC1021":
        target.encoding = "utf-8"
    else:
        target.encoding = "gbk"
        target.header["$DWGCODEPAGE"] = "ANSI_936"
    copy_linetype_header_settings(source, target)
    return target


def _collect_frames_from_doc(
    doc: ezdxf.document.Drawing,
    source: Path,
    *,
    templates: list[CadFrameTemplate],
    match_tolerance: float,
    titleblock_settings: TitleblockSettings,
    number_tags: list[str],
) -> tuple[list[CollectedMergeFrame], int]:
    units = detect_frame_units(
        doc,
        templates,
        match_tolerance,
        titleblock_settings=titleblock_settings,
    )
    units, _rotated = maybe_unrotate_dxf_drawing(doc, units, titleblock_settings)
    collected: list[CollectedMergeFrame] = []
    missing = 0
    for index, frame in enumerate(units):
        entities = _collect_frame_entities(doc, frame)
        if not entities:
            continue
        values = read_frame_unit_naming_values(doc, frame, number_tags, titleblock_settings)
        number = extract_drawing_number(values)
        if not number:
            missing += 1
        collected.append(
            CollectedMergeFrame(
                source=source,
                source_index=index,
                frame=frame,
                drawing_number=number,
                entities=entities,
                doc=doc,
                naming_values=values,
            )
        )
    return collected, missing


def run_dwg_merge(
    input_files: list[Path],
    *,
    titleblock_settings: TitleblockSettings,
    merge_settings: DwgMergeSettings,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool = False,
    source_dxf_by_dwg: dict[str, Path] | None = None,
    logger: LogCallback | None = None,
    progress: ProgressCallback | None = None,
    stage_progress: StageProgressCallback | None = None,
    text_settings: TextSettings | None = None,
    split_settings: DwgSplitSettings | None = None,
) -> DwgMergeResult:
    if merge_settings.uses_cad_engine():
        from jww_to_dwg.cad_dwg_ops import run_dwg_merge_via_cad

        _log(logger, "合成方式：CAD 后台（不经过 ODA，适合加密电脑）。")
        return run_dwg_merge_via_cad(
            input_files,
            titleblock_settings=titleblock_settings,
            merge_settings=merge_settings,
            split_settings=split_settings,
            oda_exe=oda_exe,
            hide_oda_ui=hide_oda_ui,
            logger=logger,
            progress=progress,
            stage_progress=stage_progress,
        )

    result = DwgMergeResult(source_count=len(input_files))
    if not input_files:
        result.message = "未选择任何 DWG 文件。"
        _log(logger, f"错误：{result.message}")
        return result

    if oda_exe is None:
        raise ValueError("程序方式合成需要指定 ODA File Converter 路径。")
    validate_dwg_merge_settings(merge_settings)
    layout_mode = merge_settings.normalized_layout()
    per_line = parse_frames_per_line(merge_settings.frames_per_line)
    gap = parse_merge_gap(merge_settings.gap_mm)
    output_dir = resolve_merge_output_dir(input_files, merge_settings)
    output_dir.mkdir(parents=True, exist_ok=True)

    tolerance = parse_match_tolerance(titleblock_settings.match_tolerance)
    number_tags = merge_read_tags(titleblock_settings, split_settings)
    tracker = StageProgressTracker(stage_progress)
    template_staging: Path | None = None
    staging = Path(tempfile.mkdtemp(prefix="jww_dwg_merge_"))
    source_docs: list[ezdxf.document.Drawing] = []
    try:
        frame_files = [str(path).strip() for path in titleblock_settings.frame_files if str(path).strip()]
        templates: list[CadFrameTemplate] = []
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
        collected: list[CollectedMergeFrame] = []
        missing_total = 0
        layout_label = "按行" if layout_mode == MERGE_LAYOUT_ROW else "按列"
        unit_label = "每行" if layout_mode == MERGE_LAYOUT_ROW else "每列"
        _log(
            logger,
            f"开始合成 DWG：{total} 个文件，{layout_label}排列，{unit_label} {per_line} 个图框，"
            f"间距 {gap:g} mm。",
        )

        for current, source in enumerate(input_files, start=1):
            checkpoint()
            if progress:
                progress(current - 1, total, f"正在读取 {source.name} ({current}/{total})")
            if not source.is_file():
                raise FileNotFoundError(f"找不到 DWG 文件：{source}")
            if source.suffix.lower() != ".dwg":
                raise ValueError(f"不是 DWG 文件：{source.name}")
            _log(logger, f"[{current}/{total}] {source.name}")
            tracker.indeterminate(f"正在读取 {source.name} ...")
            cached = None
            if source_dxf_by_dwg:
                cached = source_dxf_by_dwg.get(str(source.resolve()).casefold())
            if cached is None or not cached.is_file():
                cached = companion_dxf_path_for_dwg(source)
            if cached is not None and cached.is_file():
                _log(logger, f"  使用已有中间 DXF：{cached.name}")
                doc = ezdxf.readfile(str(cached))
            else:
                dxf_path = _convert_single_dwg_to_dxf(
                    source,
                    oda_exe=oda_exe,
                    oda_version=oda_version,
                    staging=staging / f"read_{current}",
                    hide_oda_ui=hide_oda_ui,
                )
                doc = ezdxf.readfile(str(dxf_path))
            source_docs.append(doc)
            tracker.step(f"正在识别 {source.name} 中的图框 ...")
            frames, missing = _collect_frames_from_doc(
                doc,
                source,
                templates=templates,
                match_tolerance=tolerance,
                titleblock_settings=titleblock_settings,
                number_tags=number_tags,
            )
            if not frames:
                raise ValueError(
                    f"{source.name} 中未找到与当前图框文件尺寸相符的图框单元。"
                    "请确认该 DWG 已套入图框，且图框尺寸在容差范围内。"
                )
            missing_total += missing
            _log(
                logger,
                f"  识别到 {len(frames)} 个图框"
                + (f"，其中 {missing} 个未读到图号" if missing else ""),
            )
            collected.extend(frames)
            if progress:
                progress(current, total, f"已读取 {current}/{total}：{source.name}")

        if not collected:
            result.message = "未从所选 DWG 中收集到任何图框。"
            _log(logger, f"!! {result.message}")
            return result

        desired_name = resolve_merge_output_filename(
            merge_settings,
            split_settings=split_settings,
            frame_values=[item.naming_values for item in collected],
        )
        reserved: set[str] = set()
        output_dwg = _allocate_output_path(
            output_dir,
            desired_name,
            overwrite=merge_settings.overwrite,
            reserved=reserved,
        )
        if merge_settings.uses_tag_naming():
            _log(logger, f"合成文件按拆分命名规则：{output_dwg.name}")

        ordered = sort_collected_frames(collected)
        sizes = [(item.frame.rect.width, item.frame.rect.height) for item in ordered]
        origins = layout_frame_origins(sizes, mode=layout_mode, count=per_line, gap=gap)
        target = _new_target_like(ordered[0].doc)
        frame_total = len(ordered)
        tracker.set_total(max(frame_total, 1) + 3)
        for index, item in enumerate(ordered):
            checkpoint()
            dest_x, dest_y = origins[index]
            dx = dest_x - item.frame.rect.min_x
            dy = dest_y - item.frame.rect.min_y
            number_text = item.drawing_number or "（无图号）"
            tracker.step(f"正在放入图框 {index + 1}/{frame_total}：{number_text} ...")
            imported = import_entities_translated(item.doc, item.entities, target, dx, dy)
            _log(
                logger,
                f"  {index + 1}. {number_text}  <- {item.source.name} "
                f"({item.frame.rect.width:.0f}×{item.frame.rect.height:.0f} mm) "
                f"-> ({dest_x:.1f}, {dest_y:.1f})，{imported} 个图元",
            )

        temp_dxf = staging / "write" / f"{output_dwg.stem}.dxf"
        temp_dxf.parent.mkdir(parents=True, exist_ok=True)
        tracker.step("正在缩放全图并保存合成 DXF ...")
        finalize_split_drawing_for_save(target, temp_dxf, text_settings)
        tracker.indeterminate("正在 ODA 写出合成 DWG ...")
        temp_dwg = _convert_single_dxf_to_dwg(
            temp_dxf,
            oda_exe=oda_exe,
            oda_version=oda_version,
            staging=staging / "oda_out",
            hide_oda_ui=hide_oda_ui,
        )
        tracker.step("正在复制合成文件到输出目录 ...")
        copy2_with_retry(temp_dwg, output_dwg)
        dxf_dir = dxf_output_dir_for(output_dwg.parent)
        dxf_dir.mkdir(parents=True, exist_ok=True)
        output_dxf = dxf_dir / f"{output_dwg.stem}.dxf"
        copy2_with_retry(temp_dxf, output_dxf)

        result.success = True
        result.frame_count = frame_total
        result.output_dwg = output_dwg
        result.output_dxf = output_dxf
        result.missing_number_count = missing_total
        result.message = f"已合成 {frame_total} 个图框到 {output_dwg}"
        _log(logger, result.message)
        if missing_total:
            _log(logger, f"警告：有 {missing_total} 个图框未读到图号，已排在有图号的图纸之后。")
        if merge_settings.write_catalog:
            from jww_to_dwg.cad_dwg_ops import (
                catalog_rows_from_frames,
                write_catalog_outputs_via_oda,
            )

            catalog_rows = []
            for item in ordered:
                catalog_rows.extend(
                    catalog_rows_from_frames(
                        item.source,
                        [item.frame],
                        [item.naming_values],
                        [item.source.name],
                    )
                )
            if catalog_rows:
                tags = (
                    list(split_settings.selected_naming_tags)
                    if split_settings is not None
                    else number_tags
                )
                if stage_progress:
                    stage_progress(0, 0, "正在生成图纸目录 ...")
                write_catalog_outputs_via_oda(
                    catalog_rows,
                    output_dwg.parent,
                    tags,
                    overwrite=merge_settings.overwrite,
                    oda_exe=oda_exe,
                    oda_version=oda_version,
                    hide_oda_ui=hide_oda_ui,
                    logger=logger,
                    titleblock_settings=titleblock_settings,
                )
        if stage_progress:
            stage_progress(0, 0, "")
        return result
    except JobCancelled:
        _log(logger, "用户已取消，停止合成。")
        raise
    finally:
        source_docs.clear()
        shutil.rmtree(staging, ignore_errors=True)
        if template_staging is not None:
            shutil.rmtree(template_staging, ignore_errors=True)
