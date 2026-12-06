from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from jww_to_dwg.dxf_writer import write_entities_to_dxf
from jww_to_dwg.dwg_split_settings import (
    DEFAULT_NAMING_SEPARATOR,
    DXF_OUTPUT_DIRNAME,
    DWG_OUTPUT_DIRNAME,
    build_split_filename,
    dxf_output_dir_for,
    dwg_output_dir_for,
    output_base_dir_for_jww,
)
from jww_to_dwg.entity_processor import load_rules, process_document
from jww_to_dwg.file_io import copy2_with_retry
from jww_to_dwg.geometry_settings import LineCircleArcSettings, apply_line_circle_arc_settings, apply_point_diameter_settings
from jww_to_dwg.jww_reader import load_jww_document
from jww_to_dwg.text_encoding import repair_entity_text_contents
from jww_to_dwg.text_settings import TextSettings, apply_text_settings
from jww_to_dwg.dimension_settings import DimensionSettings
from jww_to_dwg.titleblock import (
    apply_titleblocks_to_dxf,
    describe_cad_frame_sizes,
    detect_temp_frame_rects,
    load_cad_frame_templates,
    partition_temp_frame_rects,
    strip_temp_frame_entities,
    unrotate_stamp_rotated_frames,
)
from jww_to_dwg.sheet_select import (
    NoSheetsSelected,
    filter_entities_by_selected_sheets,
    format_year_month,
    selected_rects_for_source,
    update_drawing_catalog_dates,
)
from jww_to_dwg.titleblock_settings import (
    TitleblockSettings,
    describe_temp_frame_filter,
    parse_match_tolerance,
)
from jww_to_dwg.oda_converter import (
    cleanup_directory,
    convert_dxf_folder_to_dwg,
    dxf_version_for_oda,
    find_oda_executable,
)
from jww_to_dwg.job_control import JobCancelled, checkpoint
from jww_to_dwg.output_naming import numbered_copy_stem
from jww_to_dwg.stage_progress import StageProgressTracker


LogCallback = Callable[[str], None]
ProgressCallback = Callable[[int, int, str], None]
StageProgressCallback = ProgressCallback

CONVERT_NAME_SOURCE = "source"
CONVERT_NAME_TAGS = "tags"
CONVERT_NAME_LABELS = {
    CONVERT_NAME_SOURCE: "沿用 JWW 文件名",
    CONVERT_NAME_TAGS: "按图签命名（整套图号）",
}


def normalize_convert_name_mode(value: str | None) -> str:
    text = str(value or "").strip().casefold()
    if text in {CONVERT_NAME_TAGS, "tag", "tags", "split", "naming", "规则"}:
        return CONVERT_NAME_TAGS
    return CONVERT_NAME_SOURCE


def resolve_converted_output_stem(
    source_stem: str,
    *,
    name_mode: str,
    naming_tags: list[str],
    naming_separator: str,
    frame_values: list[dict[str, str]] | None = None,
) -> str:
    """Pick the converted DWG/DXF stem: JWW name, or split-style titleblock tags."""
    fallback = str(source_stem or "").strip() or "drawing"
    if normalize_convert_name_mode(name_mode) != CONVERT_NAME_TAGS:
        return fallback
    tags = [str(tag).strip() for tag in naming_tags if str(tag).strip()]
    if not tags:
        return fallback
    from jww_to_dwg.dwg_merge_settings import aggregate_merge_naming_values

    # Whole-file output is one DWG for many sheets: 图号 uses the suite number
    # (drop the last segment, e.g. 125C-2H-10-5 → 125C-2H-10).
    aggregated = aggregate_merge_naming_values(list(frame_values or []), tags)
    try:
        name = build_split_filename(
            tags,
            aggregated,
            naming_separator or DEFAULT_NAMING_SEPARATOR,
            extension=".dwg",
        )
    except ValueError:
        return fallback
    stem = Path(name).stem
    return stem if stem else fallback


def collect_dxf_frame_naming_values(
    dxf_path: Path,
    *,
    templates,
    match_tolerance: float,
    naming_tags: list[str],
    titleblock_settings: TitleblockSettings | None,
) -> list[dict[str, str]]:
    tags = [str(tag).strip() for tag in naming_tags if str(tag).strip()]
    if not dxf_path.is_file() or not tags or not templates:
        return []
    import ezdxf

    from jww_to_dwg.dwg_splitter import detect_frame_units, read_frame_unit_naming_values

    doc = ezdxf.readfile(str(dxf_path))
    frames = detect_frame_units(doc, templates, match_tolerance)
    return [
        read_frame_unit_naming_values(doc, frame, tags, titleblock_settings)
        for frame in frames
    ]


@dataclass
class ConversionOptions:
    output_dir: Path | None = None
    same_as_jww: bool = True
    rules_path: Path | None = None
    oda_exe: Path | None = None
    oda_version: str = "ACAD2018"
    keep_dxf: bool = True
    overwrite_same_name: bool = False
    hide_oda_ui: bool = False
    dxf_version: str = "AC1024"
    cleanup_staging: bool = True
    line_circle_arc: LineCircleArcSettings | None = None
    text_settings: TextSettings | None = None
    dimension_settings: DimensionSettings | None = None
    titleblock_settings: TitleblockSettings | None = None
    name_mode: str = CONVERT_NAME_SOURCE
    naming_tags: list[str] = field(default_factory=list)
    naming_separator: str = DEFAULT_NAMING_SEPARATOR

    def normalized_name_mode(self) -> str:
        return normalize_convert_name_mode(self.name_mode)

    def uses_tag_naming(self) -> bool:
        return self.normalized_name_mode() == CONVERT_NAME_TAGS


@dataclass
class FileConversionResult:
    source: Path
    dxf_path: Path | None = None
    dwg_path: Path | None = None
    success: bool = False
    message: str = ""
    stats: dict[str, Any] = field(default_factory=dict)


@dataclass
class BatchConversionResult:
    results: list[FileConversionResult] = field(default_factory=list)
    success_count: int = 0
    failure_count: int = 0


def _log(logger: LogCallback | None, message: str) -> None:
    if logger:
        logger(message)


def oda_process_detail(completed: Any) -> str:
    stderr = str(getattr(completed, "stderr", "") or "").strip()
    stdout = str(getattr(completed, "stdout", "") or "").strip()
    code = getattr(completed, "returncode", None)
    return stderr or stdout or f"返回码 {code}"


def _log_temp_frame_size_filter(
    logger: LogCallback | None,
    *,
    detected: list,
    matched: list,
    unmatched: list,
    templates: list,
) -> None:
    if not detected:
        return
    allowed = describe_cad_frame_sizes(templates)
    _log(logger, f"识别到临时图框矩形 {len(detected)} 个。")
    _log(logger, f"外部 CAD 图框允许尺寸：{allowed}")
    if matched:
        sizes = "；".join(f"{item.width:.3f} x {item.height:.3f} mm" for item in matched)
        _log(logger, f"其中 {len(matched)} 个尺寸符合，将套入 CAD 图框（{sizes}）。")
    if unmatched:
        for rect in unmatched:
            _log(
                logger,
                f"  !! 临时图框 {rect.width:.3f} x {rect.height:.3f} mm "
                "与外部 CAD 图框尺寸不符，框套失败（保留原临时图框线）。",
            )
        _log(logger, f"共有 {len(unmatched)} 个临时图框框套失败。")


def convert_jww_to_dxf(
    source_path: Path,
    dxf_path: Path,
    rules: dict[str, Any],
    *,
    dxf_version: str,
    line_circle_arc_settings: LineCircleArcSettings | None = None,
    text_settings: TextSettings | None = None,
    dimension_settings: DimensionSettings | None = None,
    titleblock_settings: TitleblockSettings | None = None,
    oda_exe: Path | None = None,
    oda_version: str = "ACAD2018",
    hide_oda_ui: bool = False,
    frame_templates: list | None = None,
    logger: LogCallback | None = None,
    stage_progress: StageProgressCallback | None = None,
) -> dict[str, Any]:
    checkpoint()
    tracker = StageProgressTracker(stage_progress)
    tracker.set_total(12)

    document = load_jww_document(
        source_path,
        logger=logger,
        on_step=tracker.step,
    )
    frame_cfg = titleblock_settings or TitleblockSettings()
    temp_rects_detected: list = []
    temp_rects: list = []
    temp_rects_unmatched: list = []
    frame_line_count = 0
    frame_template_staging: Path | None = None
    frame_templates_resolved = frame_templates
    update_catalog_date = bool(frame_cfg.enabled and getattr(frame_cfg, "update_catalog_date", False))
    skip_outside_frames = bool(frame_cfg.enabled and getattr(frame_cfg, "skip_outside_frames", False))
    need_frames = bool(
        frame_cfg.enabled
        or getattr(frame_cfg, "select_by_drawing_props", False)
        or update_catalog_date
    )
    if need_frames:
        tracker.step("正在识别临时图框...")
        temp_rects_detected, frame_line_count = detect_temp_frame_rects(
            document.entities,
            frame_cfg,
            raw_entities=document.raw_entities,
        )
        if (frame_cfg.enabled or update_catalog_date) and temp_rects_detected and frame_templates_resolved is None:
            tracker.indeterminate("正在加载 CAD 图框模板...")
            frame_templates_resolved, frame_template_staging = load_cad_frame_templates(
                frame_cfg,
                oda_exe=oda_exe,
                oda_version=oda_version,
                logger=logger,
                hide_oda_ui=hide_oda_ui,
                stage_progress=tracker.phase,
            )
        if temp_rects_detected and frame_templates_resolved:
            tracker.step("正在匹配 CAD 图框尺寸...")
            tolerance = parse_match_tolerance(frame_cfg.match_tolerance)
            temp_rects, temp_rects_unmatched = partition_temp_frame_rects(
                temp_rects_detected,
                frame_templates_resolved,
                tolerance,
            )
            _log_temp_frame_size_filter(
                logger,
                detected=temp_rects_detected,
                matched=temp_rects,
                unmatched=temp_rects_unmatched,
                templates=frame_templates_resolved,
            )
        elif temp_rects_detected:
            temp_rects = list(temp_rects_detected)
            sizes = "；".join(f"{item.width:.3f} x {item.height:.3f} mm" for item in temp_rects_detected)
            _log(logger, f"识别到临时图框 {len(temp_rects_detected)} 个（{sizes}）。")
        elif frame_line_count:
            _log(
                logger,
                f"找到临时图框线 {frame_line_count} 条"
                f"（{describe_temp_frame_filter(frame_cfg)}），"
                "但未能围成矩形，无法套 CAD 图框。图框线本身可以不转换。",
            )
        else:
            _log(
                logger,
                "未找到用户指定的 JWW 临时图框线"
                f"（{describe_temp_frame_filter(frame_cfg)}）。图形仍继续转换。",
            )
    else:
        tracker.step("跳过临时图框识别")
    if getattr(frame_cfg, "select_by_drawing_props", False) and temp_rects_detected:
        selected_rects = selected_rects_for_source(source_path, frame_cfg, temp_rects_detected)
        if selected_rects is not None:
            if not selected_rects:
                raise NoSheetsSelected("未勾选任何图纸，已跳过该文件。")
            kept_keys = {
                (round(item.min_x, 1), round(item.min_y, 1), round(item.max_x, 1), round(item.max_y, 1))
                for item in selected_rects
            }
            unselected = [
                item
                for item in temp_rects_detected
                if (round(item.min_x, 1), round(item.min_y, 1), round(item.max_x, 1), round(item.max_y, 1))
                not in kept_keys
            ]
            document.entities, removed_sheets = filter_entities_by_selected_sheets(
                document.entities,
                temp_rects_detected,
                selected_rects,
            )
            temp_rects_detected = list(selected_rects)
            temp_rects = [
                item
                for item in temp_rects
                if (round(item.min_x, 1), round(item.min_y, 1), round(item.max_x, 1), round(item.max_y, 1))
                in kept_keys
            ]
            temp_rects_unmatched = [
                item
                for item in temp_rects_unmatched
                if (round(item.min_x, 1), round(item.min_y, 1), round(item.max_x, 1), round(item.max_y, 1))
                in kept_keys
            ]
            _log(
                logger,
                f"按图纸属性转换：保留 {len(selected_rects)} 张，删除 {len(unselected)} 张"
                f"（删除图元 {removed_sheets} 个）。",
            )
    if skip_outside_frames:
        if temp_rects_detected:
            document.entities, removed_outside = filter_entities_by_selected_sheets(
                document.entities,
                temp_rects_detected,
                temp_rects_detected,
                keep_outside=False,
            )
            _log(logger, f"图框外边的图形不转换：删除图元 {removed_outside} 个。")
        else:
            _log(logger, "已勾选图框外边的图形不转换，但未识别到图框，图形仍全部转换。")
    if update_catalog_date:
        if temp_rects_detected:
            changed_dates = update_drawing_catalog_dates(
                document.entities,
                temp_rects_detected,
                frame_cfg,
                templates=frame_templates_resolved,
            )
            if changed_dates:
                _log(
                    logger,
                    f"图纸目录日期已改为 {format_year_month()}：{changed_dates} 处。",
                )
            else:
                _log(logger, "已勾选更改图纸目录日期，但未找到符合条件的图纸目录。")
        else:
            _log(logger, "已勾选更改图纸目录日期，但未识别到图框，日期未改。")
    if (
        frame_cfg.enabled
        and bool(getattr(frame_cfg, "unrotate_cw90_frames", False))
        and temp_rects_detected
    ):
        tracker.step("正在把顺时针转过 90° 的图框摆正...")
        old_detected = list(temp_rects_detected)
        document.entities, new_detected, unrotated = unrotate_stamp_rotated_frames(
            document.entities,
            old_detected,
        )
        remap = {id(old): new for old, new in zip(old_detected, new_detected)}
        temp_rects_detected = new_detected
        temp_rects = [remap.get(id(item), item) for item in temp_rects]
        temp_rects_unmatched = [remap.get(id(item), item) for item in temp_rects_unmatched]
        if unrotated:
            _log(
                logger,
                f"已将 {unrotated} 张顺时针转过 90° 的图框摆正为横版，并避开相邻图框。",
            )
        else:
            _log(logger, "已勾选摆正转过 90° 的图框，但本文件没有此类图框。")
    tracker.step("正在处理线色、线型与点径...")
    geometry_settings = line_circle_arc_settings or LineCircleArcSettings()
    entities, geometry_stats = apply_line_circle_arc_settings(
        document.entities,
        geometry_settings,
    )
    tracker.step("正在处理尺寸标注...")
    text_cfg = text_settings or TextSettings()
    layers, entities, process_stats = process_document(
        document.layers,
        entities,
        rules,
        dimension_settings=dimension_settings,
        progress=tracker.phase,
        text_settings=text_cfg,
    )
    tracker.step("正在处理文字样式...")
    entities, point_stats = apply_point_diameter_settings(
        entities,
        geometry_settings,
    )
    entities, text_stats = apply_text_settings(entities, text_cfg)
    text_stats["text_replaced"] = int(text_stats.get("text_replaced", 0) or 0) + int(
        process_stats.get("text_replaced", 0) or 0
    )
    frame_removed = 0
    if frame_cfg.enabled and temp_rects:
        tracker.step("正在删除临时图框线...")
        entities, frame_removed = strip_temp_frame_entities(entities, temp_rects, frame_cfg)
        _log(logger, f"已删除临时图框线 {frame_removed} 条。")
    tracker.step("正在恢复简体中文文字...")
    text_repaired = repair_entity_text_contents(
        entities,
        byte_repairs=getattr(document, "byte_repairs", None),
        file_bytes=getattr(document, "file_bytes", None) or None,
    )
    if logger and text_repaired:
        _log(logger, f"已按简体中文恢复图面文字 {text_repaired} 处。")
    tracker.step("正在写出 DXF 文件...")
    write_stats = write_entities_to_dxf(
        dxf_path,
        layers,
        entities,
        dxf_version=dxf_version,
        text_settings=text_cfg,
    )
    frame_stats = {
        "frames_detected": len(temp_rects_detected),
        "frames_found": len(temp_rects),
        "frames_inserted": 0,
        "frames_unmatched": len(temp_rects_unmatched),
        "frames_removed": frame_removed,
    }
    if frame_cfg.enabled and temp_rects:
        try:
            titleblock_steps = 2 + len(temp_rects) * 4
            tracker.add_steps(titleblock_steps)
            frame_stats.update(
                apply_titleblocks_to_dxf(
                    dxf_path,
                    temp_rects,
                    frame_cfg,
                    oda_exe=oda_exe,
                    oda_version=oda_version,
                    templates=frame_templates_resolved,
                    logger=logger,
                    text_settings=text_cfg,
                    hide_oda_ui=hide_oda_ui,
                    on_step=tracker.step,
                )
            )
            frame_stats["frames_removed"] = frame_removed
            frame_stats["frames_detected"] = len(temp_rects_detected)
            frame_stats["frames_found"] = len(temp_rects)
            frame_stats["frames_unmatched"] = len(temp_rects_unmatched)
        finally:
            if frame_template_staging is not None:
                shutil.rmtree(frame_template_staging, ignore_errors=True)
    else:
        if frame_template_staging is not None:
            shutil.rmtree(frame_template_staging, ignore_errors=True)
        tracker.step("正在完成 DXF 生成...")
    if logger:
        big_font = text_cfg.big_font if text_cfg.use_big_font else "（未使用）"
        logger(
            f"文字样式 {text_cfg.style_name}：SHX 字体 {text_cfg.shx_font}，大字体 {big_font}"
        )
    return {
        "read": document.stats(),
        "geometry": {**geometry_stats, **point_stats, **text_stats},
        "process": process_stats,
        "write": write_stats,
        "titleblock": frame_stats,
    }


def _report_progress(
    progress: ProgressCallback | None,
    current: int,
    total: int,
    message: str,
) -> None:
    checkpoint()
    if progress:
        progress(current, total, message)


def _report_stage(
    stage_progress: StageProgressCallback | None,
    current: int,
    total: int,
    message: str,
) -> None:
    checkpoint()
    if stage_progress:
        stage_progress(current, total, message)


def _log_conversion_result(
    logger: LogCallback | None,
    *,
    input_files: list[Path],
    batch: BatchConversionResult,
    frame_cfg: TitleblockSettings | None,
) -> None:
    _log(logger, "========== 转换结果 ==========")
    _log(
        logger,
        f"文件：共 {len(input_files)} 个，成功 {batch.success_count} 个，失败 {batch.failure_count} 个。",
    )
    if frame_cfg is None or not frame_cfg.enabled:
        return
    found_total = 0
    detected_total = 0
    inserted_total = 0
    unmatched_total = 0
    attribs_expected_total = 0
    attribs_filled_total = 0
    attribs_missing_total = 0
    attrib_leftover_total = 0
    attrib_issue_files: list[str] = []
    missing_names: list[str] = []
    for item in batch.results:
        titleblock = item.stats.get("titleblock") or {}
        detected = int(titleblock.get("frames_detected", titleblock.get("frames_found", 0)) or 0)
        found = int(titleblock.get("frames_found", 0) or 0)
        detected_total += detected
        found_total += found
        inserted_total += int(titleblock.get("frames_inserted", 0) or 0)
        unmatched_total += int(titleblock.get("frames_unmatched", 0) or 0)
        expected = int(titleblock.get("attribs_expected", 0) or 0)
        filled = int(titleblock.get("attribs_filled", 0) or 0)
        missing = int(titleblock.get("attribs_missing", 0) or 0)
        leftover = int(titleblock.get("attrib_leftover_texts", 0) or 0)
        attribs_expected_total += expected
        attribs_filled_total += filled
        attribs_missing_total += missing
        attrib_leftover_total += leftover
        if expected and (missing or leftover or filled < expected):
            attrib_issue_files.append(item.source.name)
        if item.stats and detected == 0 and found == 0:
            missing_names.append(item.source.name)
    if detected_total:
        _log(logger, f"套图框：识别临时图框矩形 {detected_total} 个，尺寸符合 {found_total} 个，已套上 {inserted_total} 个。")
    else:
        _log(logger, f"套图框：找到临时图框 {found_total} 个，已套上 {inserted_total} 个。")
    if unmatched_total:
        _log(logger, f"  !! 套图框：共有 {unmatched_total} 个临时图框框套失败（尺寸与外部 CAD 图框不符）。")
    if attribs_expected_total:
        _log(
            logger,
            "图签回写："
            f"应回写 {attribs_expected_total} 项，成功 {attribs_filled_total} 项，"
            f"缺少 {attribs_missing_total} 项，未对应单行文字 {attrib_leftover_total} 条。",
        )
        if attribs_missing_total or attrib_leftover_total or attribs_filled_total < attribs_expected_total:
            preview = "、".join(attrib_issue_files[:8])
            if len(attrib_issue_files) > 8:
                preview += "…"
            _log(
                logger,
                f"  !! 图签回写异常：{len(attrib_issue_files)} 个文件存在未写满或多余文字"
                f"（{preview}）。",
            )
    if missing_names:
        _log(
            logger,
            "未找到用户指定的 JWW 临时图框线"
            f"（{describe_temp_frame_filter(frame_cfg)}）。"
            f"涉及文件 {len(missing_names)} 个：{', '.join(missing_names)}",
        )
    elif detected_total == 0 and found_total == 0:
        _log(
            logger,
            "未找到用户指定的 JWW 临时图框线"
            f"（{describe_temp_frame_filter(frame_cfg)}）。",
        )


def _unique_stem(source: Path, used: set[str]) -> str:
    base = source.stem or "drawing"
    name = base
    index = 1
    while name.lower() in used:
        index += 1
        name = f"{base}_{index}"
    used.add(name.lower())
    return name


def dxf_output_dir_for_jww(jww_path: Path, custom_output: Path | None = None) -> Path:
    return dxf_output_dir_for(output_base_dir_for_jww(jww_path, custom_output))


def _output_stem_taken(
    target_dir: Path,
    stem: str,
    *,
    check_dxf: bool,
    dxf_output_dir: Path | None = None,
    reserved: set[str],
) -> bool:
    if stem.casefold() in reserved:
        return True
    if (target_dir / f"{stem}.dwg").exists():
        return True
    if check_dxf and dxf_output_dir is not None and (dxf_output_dir / f"{stem}.dxf").exists():
        return True
    return False


def allocate_output_stem(
    target_dir: Path,
    stem: str,
    *,
    overwrite: bool,
    check_dxf: bool,
    dxf_output_dir: Path | None = None,
    reserved: set[str],
) -> tuple[str, bool]:
    """Pick 00.dwg, or 00-(1).dwg if the name is taken and overwrite is off."""
    base = stem or "drawing"
    taken = _output_stem_taken(
        target_dir,
        base,
        check_dxf=check_dxf,
        dxf_output_dir=dxf_output_dir,
        reserved=reserved,
    )
    if not taken or (overwrite and base.casefold() not in reserved):
        reserved.add(base.casefold())
        return base, False
    index = 1
    while True:
        name = numbered_copy_stem(base, index)
        if not _output_stem_taken(
            target_dir,
            name,
            check_dxf=check_dxf,
            dxf_output_dir=dxf_output_dir,
            reserved=reserved,
        ):
            reserved.add(name.casefold())
            return name, True
        index += 1


def run_batch_conversion(
    input_files: list[Path],
    options: ConversionOptions,
    logger: LogCallback | None = None,
    progress: ProgressCallback | None = None,
    stage_progress: StageProgressCallback | None = None,
) -> BatchConversionResult:
    batch = BatchConversionResult()
    if not input_files:
        _log(logger, "错误：未选择任何 JWW 文件。")
        return batch

    rules = load_rules(options.rules_path)
    oda_exe = options.oda_exe or find_oda_executable()
    if oda_exe is None:
        raise FileNotFoundError(
            "未找到 ODA File Converter，请在界面中指定 ODAFileConverter.exe 路径。"
        )

    staging_root = Path(tempfile.mkdtemp(prefix="jww_to_dwg_"))
    dxf_dir = staging_root / "dxf"
    dwg_dir = staging_root / "dwg"
    dxf_dir.mkdir(parents=True, exist_ok=True)
    dwg_dir.mkdir(parents=True, exist_ok=True)
    same_as_jww = bool(options.same_as_jww) or options.output_dir is None
    custom_output = None if same_as_jww else options.output_dir
    if custom_output is not None:
        custom_output.mkdir(parents=True, exist_ok=True)
        _log(
            logger,
            f"生成的 DWG 将保存在指定目录下的 {DWG_OUTPUT_DIRNAME} 子目录："
            f"{dwg_output_dir_for(custom_output)}",
        )
    else:
        _log(logger, f"生成的 DWG 将保存在各 JWW 文件同目录下的 {DWG_OUTPUT_DIRNAME} 子目录。")
    uses_tag_naming = options.uses_tag_naming()
    if uses_tag_naming:
        _log(
            logger,
            "输出 DWG 将按「文件命名」页勾选的图签标签命名"
            "（图框块属性，或连线定义的单行文字）。"
            "其中图号为这一套图的编号（去掉最后一段，如 125C-2H-10-5 → 125C-2H-10）。",
        )
    else:
        _log(logger, "输出 DWG 文件名沿用各 JWW 文件名。")
    if options.overwrite_same_name:
        _log(logger, "已勾选生成文件同名覆盖：目标目录中的同名 DWG 将被覆盖；Dxf 子目录中的同名 DXF 也将被覆盖。")
    else:
        _log(logger, "未勾选生成文件同名覆盖：若目标已有同名文件，将保存为 文件名-(1).dwg。")
    if options.keep_dxf:
        if custom_output is not None:
            _log(
                logger,
                f"中间 DXF 将保存到指定目录下的 {DXF_OUTPUT_DIRNAME} 子目录："
                f"{dxf_output_dir_for(custom_output)}",
            )
        else:
            _log(logger, f"中间 DXF 将保存到各 JWW 文件同目录下的 {DXF_OUTPUT_DIRNAME} 子目录。")

    dxf_version = dxf_version_for_oda(options.oda_version)
    _log(
        logger,
        f"中间 DXF 版本 {dxf_version}（对应 {options.oda_version}），"
        "代码页 ANSI_936（简体中文 GBK）。",
    )

    total_steps = len(input_files) + 1
    generated_dxf: list[Path] = []
    staging_stems: dict[Path, str] = {}
    used_stems: set[str] = set()
    frame_templates = None
    frame_staging = None
    frame_cfg = options.titleblock_settings
    try:
        has_frame_files = bool(
            frame_cfg is not None
            and any(str(path).strip() for path in (frame_cfg.frame_files or []))
        )
        if frame_cfg is not None and (frame_cfg.enabled or (uses_tag_naming and has_frame_files)):
            _log(logger, "正在读取 CAD 图框文件尺寸...")
            _report_stage(stage_progress, 0, 0, "正在读取 CAD 图框文件尺寸...")
            frame_templates, frame_staging = load_cad_frame_templates(
                frame_cfg,
                oda_exe=oda_exe,
                oda_version=options.oda_version,
                hide_oda_ui=options.hide_oda_ui,
                logger=logger,
                progress=progress,
                stage_progress=stage_progress,
            )
        for index, source in enumerate(input_files, start=1):
            result = FileConversionResult(source=source)
            staging_stem = _unique_stem(source, used_stems)
            staging_stems[source] = staging_stem
            dxf_path = dxf_dir / f"{staging_stem}.dxf"
            _report_progress(
                progress,
                index - 1,
                total_steps,
                f"正在读取并生成 DXF（{index}/{len(input_files)}）：{source.name}",
            )
            _log(logger, f"[{index}/{len(input_files)}] 处理：{source.name}")
            try:
                stats = convert_jww_to_dxf(
                    source,
                    dxf_path,
                    rules,
                    dxf_version=dxf_version,
                    line_circle_arc_settings=options.line_circle_arc,
                    text_settings=options.text_settings,
                    dimension_settings=options.dimension_settings,
                    titleblock_settings=options.titleblock_settings,
                    oda_exe=oda_exe,
                    oda_version=options.oda_version,
                    hide_oda_ui=options.hide_oda_ui,
                    frame_templates=frame_templates,
                    logger=logger,
                    stage_progress=stage_progress,
                )
                result.dxf_path = dxf_path
                result.stats = stats
                generated_dxf.append(dxf_path)
                dxf_line = (
                    "  -> DXF 已生成："
                    f"写出 {stats['write']['written']} 个，跳过 {stats['write']['skipped']} 个；"
                    f"尺寸线 {stats['process'].get('dimension_lines', 0)} 条，"
                    f"角度尺寸弧 {stats['process'].get('angular_dimension_arcs', 0)} 条，"
                    f"CAD尺寸 {stats['process'].get('cad_dimensions', 0)} 个"
                    f"（直线 {stats['process'].get('cad_linear_dimensions', 0)}，"
                    f"角度 {stats['process'].get('cad_angular_dimensions', 0)}，"
                    f"半径 {stats['process'].get('cad_radius_dimensions', 0)}，"
                    f"直径 {stats['process'].get('cad_diameter_dimensions', 0)}），"
                    f"箭头 {stats['process'].get('arrows_added', 0)} 个，"
                    f"45°小短线 {stats['process'].get('ticks_added', 0)} 条；"
                    f"实心点 {stats['geometry'].get('point_mapped', 0)} 个，"
                    f"未转换点 {stats['geometry'].get('point_removed', 0)} 个；"
                    f"文字 {stats['geometry'].get('text_mapped', 0)} 个，"
                    f"未转换文字 {stats['geometry'].get('text_removed', 0)} 个"
                    f"（图层过滤 {stats['geometry'].get('text_skipped_layer', 0)} 个）"
                    + (
                        f"；文字替换 {stats['geometry'].get('text_replaced', 0)} 条"
                        if int(stats['geometry'].get('text_replaced', 0) or 0)
                        else ""
                    )
                )
                titleblock = stats.get("titleblock") or {}
                if options.titleblock_settings and options.titleblock_settings.enabled:
                    detected = int(titleblock.get("frames_detected", titleblock.get("frames_found", 0)) or 0)
                    found = int(titleblock.get("frames_found", 0) or 0)
                    inserted = int(titleblock.get("frames_inserted", 0) or 0)
                    unmatched = int(titleblock.get("frames_unmatched", 0) or 0)
                    if detected or found:
                        if detected:
                            dxf_line += f"；临时图框 {detected} 个，尺寸符合 {found} 个，已套 CAD 图框 {inserted} 个"
                        else:
                            dxf_line += f"；临时图框 {found} 个，已套 CAD 图框 {inserted} 个"
                        if unmatched:
                            dxf_line += f"，框套失败 {unmatched} 个"
                        filled = int(titleblock.get("attribs_filled", 0) or 0)
                        removed = int(titleblock.get("texts_removed", 0) or 0)
                        expected = int(titleblock.get("attribs_expected", 0) or 0)
                        missing = int(titleblock.get("attribs_missing", 0) or 0)
                        leftover = int(titleblock.get("attrib_leftover_texts", 0) or 0)
                        selected_count = int(titleblock.get("selected_attrib_count", 0) or 0)
                        if selected_count or expected:
                            dxf_line += (
                                f"；图签连线 {selected_count} 种，应回写 {expected} 项，"
                                f"成功 {filled} 项，删除文字 {removed} 个"
                            )
                            if missing or leftover or (expected and filled < expected):
                                dxf_line += (
                                    f"（!! 缺少 {missing} 项，未对应文字 {leftover} 条）"
                                )
                        elif filled or removed:
                            dxf_line += f"，回写图签 {filled} 项，删除对应文字 {removed} 个"
                    else:
                        dxf_line += "；未找到指定的 JWW 临时图框线"
                _log(logger, dxf_line)
                skipped_entities = int(stats["write"].get("skipped", 0) or 0)
                if skipped_entities:
                    _log(
                        logger,
                        f"  !! DXF 写出时跳过 {skipped_entities} 个无法识别的图元。",
                    )
                dim_settings = options.dimension_settings
                if dim_settings is not None and bool(getattr(dim_settings, "rebuild_as_cad", False)):
                    process_stats = stats.get("process") or {}
                    detected = int(process_stats.get("cad_linear_detected", 0) or 0)
                    success = int(process_stats.get("cad_linear_dimensions", 0) or 0)
                    failed = int(process_stats.get("cad_linear_failed", max(detected - success, 0)) or 0)
                    _log(
                        logger,
                        (
                            f"  直线尺寸标注：JWW 检出 {detected} 段，"
                            f"成功转为 CAD 尺寸块 {success} 段，失败 {failed} 段。"
                        ),
                    )
            except NoSheetsSelected as exc:
                result.success = True
                result.message = str(exc)
                batch.results.append(result)
                batch.success_count += 1
                _log(logger, f"  警告：跳过 {result.source.name}：{exc}")
                continue
            except JobCancelled:
                _log(logger, "用户已取消，停止后续文件。")
                raise
            except Exception as exc:
                result.success = False
                result.message = str(exc)
                batch.results.append(result)
                batch.failure_count += 1
                _log(logger, f"  !! 失败：{exc}")
                continue

            batch.results.append(result)
            _report_progress(
                progress,
                index,
                total_steps,
                f"已完成 {index}/{len(input_files)} 个文件",
            )

        if not generated_dxf:
            skipped = [
                item for item in batch.results
                if item.success and item.dxf_path is None and "未勾选任何图纸" in (item.message or "")
            ]
            _report_progress(progress, total_steps, total_steps, "转换完成" if skipped else "转换中止")
            _report_stage(stage_progress, 0, 0, "")
            if skipped and len(skipped) == len(batch.results):
                _log(logger, "批量转换结束：所有文件均因未勾选图纸而跳过。")
            else:
                _log(logger, "批量转换中止：没有成功生成任何 DXF 文件。")
            _log_conversion_result(
                logger,
                input_files=input_files,
                batch=batch,
                frame_cfg=frame_cfg,
            )
            return batch

        _report_progress(
            progress,
            len(input_files),
            total_steps,
            f"正在调用 ODA 转换 {len(generated_dxf)} 个 DXF -> DWG ...",
        )
        _report_stage(
            stage_progress,
            0,
            0,
            f"正在调用 ODA 转换 {len(generated_dxf)} 个 DXF -> DWG ...",
        )
        _log(logger, f"调用 ODA 转换 {len(generated_dxf)} 个 DXF -> DWG ...")
        if options.hide_oda_ui:
            _log(logger, "已勾选隐藏 ODA 程序界面。")
        completed = convert_dxf_folder_to_dwg(
            dxf_dir,
            dwg_dir,
            oda_exe=oda_exe,
            output_version=options.oda_version,
            audit=True,
            hide_ui=options.hide_oda_ui,
        )
        if completed.returncode != 0:
            detail = oda_process_detail(completed)
            _log(logger, f"!! ODA 转换返回码 {completed.returncode}：{detail}")
            _log(logger, "!! 将尽量复制已经生成的 DWG，失败的文件单独记入结果，不中止整批。")

        successful_results = [item for item in batch.results if item.dxf_path is not None]
        output_stems: dict[Path, str] = {}
        reserved_by_dir: dict[str, set[str]] = {}
        overwrite = bool(options.overwrite_same_name)
        check_dxf = bool(options.keep_dxf)
        copy_total = len(successful_results)
        for copy_index, result in enumerate(successful_results, start=1):
            _report_stage(
                stage_progress,
                copy_index - 1,
                max(copy_total, 1),
                f"正在复制 DWG 到输出目录（{copy_index}/{copy_total}）...",
            )
            staging_stem = staging_stems[result.source]
            staged_dwg = dwg_dir / f"{staging_stem}.dwg"
            base_dir = output_base_dir_for_jww(result.source, custom_output)
            target_dir = dwg_output_dir_for(base_dir)
            target_dir.mkdir(parents=True, exist_ok=True)
            dxf_output_dir = dxf_output_dir_for(base_dir) if check_dxf else None
            if dxf_output_dir is not None:
                dxf_output_dir.mkdir(parents=True, exist_ok=True)
            dir_key = str(target_dir.resolve()).casefold()
            reserved = reserved_by_dir.setdefault(dir_key, set())
            desired_stem = result.source.stem
            if uses_tag_naming and result.dxf_path is not None:
                try:
                    frame_values = collect_dxf_frame_naming_values(
                        result.dxf_path,
                        templates=frame_templates,
                        match_tolerance=parse_match_tolerance(
                            getattr(frame_cfg, "match_tolerance", "2") if frame_cfg else "2"
                        ),
                        naming_tags=list(options.naming_tags),
                        titleblock_settings=frame_cfg,
                    )
                    tagged_stem = resolve_converted_output_stem(
                        result.source.stem,
                        name_mode=options.name_mode,
                        naming_tags=list(options.naming_tags),
                        naming_separator=options.naming_separator,
                        frame_values=frame_values,
                    )
                except Exception as exc:
                    tagged_stem = result.source.stem
                    _log(logger, f"  !! 未能按图签命名 {result.source.name}，沿用 JWW 文件名：{exc}")
                else:
                    if tagged_stem.casefold() != result.source.stem.casefold():
                        _log(logger, f"  按图签命名：{result.source.name} → {tagged_stem}.dwg")
                    elif not frame_values:
                        _log(
                            logger,
                            f"  !! 未读到图签命名值，{result.source.name} 仍使用 JWW 文件名。",
                        )
                desired_stem = tagged_stem
            out_stem, renamed = allocate_output_stem(
                target_dir,
                desired_stem,
                overwrite=overwrite,
                check_dxf=check_dxf,
                dxf_output_dir=dxf_output_dir,
                reserved=reserved,
            )
            output_stems[result.source] = out_stem
            final_dwg = target_dir / f"{out_stem}.dwg"
            if staged_dwg.is_file():
                if staged_dwg.resolve() != final_dwg.resolve():
                    copy2_with_retry(staged_dwg, final_dwg)
                result.dwg_path = final_dwg
                result.success = True
                result.message = "转换成功"
                batch.success_count += 1
                if renamed:
                    _log(
                        logger,
                        f"  目标已有 {result.source.stem}.dwg，未勾选同名覆盖，改为 {final_dwg.name}",
                    )
                _log(logger, f"  -> DWG 完成：{final_dwg}")
            else:
                result.success = False
                result.message = f"未找到输出 DWG：{result.source.stem}.dwg"
                batch.failure_count += 1
                _log(logger, f"  !! 未生成 DWG：{result.source.stem}.dwg")
            _report_stage(
                stage_progress,
                copy_index,
                max(copy_total, 1),
                f"已完成复制 DWG（{copy_index}/{copy_total}）",
            )

        if options.keep_dxf:
            for result in successful_results:
                if result.dxf_path is None or not result.dxf_path.is_file():
                    continue
                dxf_output_dir = dxf_output_dir_for(
                    output_base_dir_for_jww(result.source, custom_output)
                )
                dxf_output_dir.mkdir(parents=True, exist_ok=True)
                out_stem = output_stems.get(result.source, result.source.stem)
                target = dxf_output_dir / f"{out_stem}.dxf"
                copy2_with_retry(result.dxf_path, target)
                result.dxf_path = target
            _log(logger, f"中间 DXF 已保存到各 JWW 文件同目录下的 {DXF_OUTPUT_DIRNAME} 子目录。")

        _report_progress(progress, total_steps, total_steps, "转换完成")
        _report_stage(stage_progress, 0, 0, "")
        _log_conversion_result(
            logger,
            input_files=input_files,
            batch=batch,
            frame_cfg=frame_cfg,
        )
        return batch
    finally:
        if frame_staging is not None:
            cleanup_directory(frame_staging)
        cleanup_directory(staging_root)
