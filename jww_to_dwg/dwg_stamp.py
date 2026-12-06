"""Read DWG title-block ATTRIB or grouped single-line TEXT. No write-back."""

from __future__ import annotations

import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

import ezdxf

from jww_to_dwg.dwg_split_settings import companion_dxf_path_for_dwg
from jww_to_dwg.file_io import copy2_with_retry
from jww_to_dwg.oda_converter import convert_cad_folder
from jww_to_dwg.sheet_select import match_sheet_properties_by_wire
from jww_to_dwg.titleblock import (
    TempFrameRect,
    collect_modelspace_stamp_primitives,
    collect_modelspace_stamp_texts,
)
from jww_to_dwg.titleblock_settings import (
    STAMP_SOURCE_DWG,
    TitleblockSettings,
    describe_stamp_text_sheet_diff,
    detect_stamp_text_layout,
    drawing_number_from_stamp_items,
    format_stamp_sheet_label,
    parse_match_tolerance,
    parse_titleblock_range,
    resolved_wire_links,
    resolved_wire_targets,
    stamp_tag_kind,
    stamp_text_signature,
)

LogCallback = Callable[[str], None]
StepCallback = Callable[[str], None]

STAMP_MODE_ATTRIB = "attrib"
STAMP_MODE_TEXT = "text"
STAMP_MODE_EMPTY = "empty"

KIND_CANONICAL_TAG = {
    "number": "图号",
    "name": "图名",
    "revision": "版本号",
    "scale": "比例",
    "date": "日期",
    "customer": "客户名称",
    "project": "项目名称",
    "subitem": "子项名称",
}


def _log(logger: LogCallback | None, message: str) -> None:
    if logger:
        logger(message)


def canonical_stamp_tag(tag: str) -> str:
    name = str(tag or "").strip()
    if not name:
        return ""
    kind = stamp_tag_kind(name)
    return KIND_CANONICAL_TAG.get(kind, name)


def map_attrib_values_to_tags(raw: dict[str, str], tags: Sequence[str]) -> dict[str, str]:
    """Fill wanted tags from ATTRIB, matching exact names then same-kind aliases."""
    values: dict[str, str] = {}
    cleaned = {
        str(name).strip(): str(text or "").strip()
        for name, text in (raw or {}).items()
        if str(name).strip()
    }
    used: set[str] = set()
    for tag in tags:
        wanted = str(tag or "").strip()
        if not wanted:
            continue
        direct = cleaned.get(wanted, "")
        if direct:
            values[wanted] = direct
            used.add(wanted)
            continue
        kind = stamp_tag_kind(wanted)
        picked = ""
        picked_name = ""
        for name, text in cleaned.items():
            if name in used or not text:
                continue
            if stamp_tag_kind(name) == kind:
                picked = text
                picked_name = name
                break
        if picked:
            values[wanted] = picked
            used.add(picked_name)
        else:
            values[wanted] = ""
    return values


@dataclass(frozen=True)
class DwgStampSheet:
    source: str
    sheet_index: int
    mode: str
    attrib_tags: tuple[str, ...] = ()
    text_count: int = 0
    text_signature: tuple[tuple[int, int], ...] = ()
    texts: tuple[dict[str, Any], ...] = ()
    drawing_number: str = ""
    wired_values: tuple[tuple[str, str], ...] = ()
    missing_wired: tuple[str, ...] = ()


@dataclass
class DwgStampCheckResult:
    sheets: list[DwgStampSheet] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    majority_mode: str = STAMP_MODE_EMPTY
    majority_tags: tuple[str, ...] = ()
    majority_text_count: int = 0
    majority_signature: tuple[tuple[int, int], ...] = ()


def _majority(values: Sequence[Any]) -> Any | None:
    if not values:
        return None
    counts = Counter(values)
    return max(counts.items(), key=lambda item: (item[1], str(item[0])))[0]


def check_dwg_wired_stamp_fields(
    sheets: Sequence[DwgStampSheet],
    wired_tags: Sequence[str],
) -> DwgStampCheckResult:
    """Only the DWG-mode wired fields; ignore ATTRIB and unwired TEXT."""
    tags = [str(tag).strip() for tag in wired_tags if str(tag).strip()]
    result = DwgStampCheckResult(
        sheets=list(sheets),
        majority_mode="wired",
        majority_tags=tuple(tags),
    )
    if not tags:
        result.warnings.append(
            "!! 请先在 DWG 图签预览中连线要检查的字段。不检查块属性和未连线文字。"
        )
        return result
    if not sheets:
        result.warnings.append("!! 未在任何 DWG 图框中读到图签文字。")
        return result
    tag_list = "、".join(tags)
    for item in sheets:
        base = f"{item.source} 第 {item.sheet_index} 张"
        label = format_stamp_sheet_label(
            base,
            list(item.texts),
            drawing_number=item.drawing_number,
        )
        missing = [str(tag) for tag in item.missing_wired if str(tag).strip()]
        if not missing:
            found = {
                str(name): str(value or "").strip()
                for name, value in item.wired_values
            }
            missing = [tag for tag in tags if not found.get(tag)]
        if item.mode == STAMP_MODE_EMPTY and missing == tags:
            result.warnings.append(
                f"!! {label}：图签范围内没有可识别的文字，已连线的「{tag_list}」都对不上。"
            )
            continue
        if missing:
            result.warnings.append(
                f"!! {label}：应在对应位置读到「{'、'.join(missing)}」，但没有对上。"
            )
    return result


def compare_dwg_stamp_sheets(sheets: Sequence[DwgStampSheet]) -> DwgStampCheckResult:
    result = DwgStampCheckResult(sheets=list(sheets))
    usable = [item for item in sheets if item.mode != STAMP_MODE_EMPTY]
    if not usable:
        if sheets:
            result.warnings.append("!! 未在任何 DWG 图框中读到图签属性或图签单行文字。")
        return result
    result.majority_mode = str(_majority([item.mode for item in usable]) or STAMP_MODE_EMPTY)
    if result.majority_mode == STAMP_MODE_ATTRIB:
        result.majority_tags = tuple(
            _majority([item.attrib_tags for item in usable if item.mode == STAMP_MODE_ATTRIB]) or ()
        )
    else:
        result.majority_text_count = int(
            _majority([item.text_count for item in usable if item.mode == STAMP_MODE_TEXT]) or 0
        )
        result.majority_signature = tuple(
            _majority(
                [item.text_signature for item in usable if item.mode == STAMP_MODE_TEXT]
            )
            or ()
        )
    ref_texts: list[dict[str, Any]] = []
    if result.majority_mode == STAMP_MODE_TEXT:
        for item in usable:
            if (
                item.mode == STAMP_MODE_TEXT
                and item.text_count == result.majority_text_count
                and item.text_signature == result.majority_signature
                and item.texts
            ):
                ref_texts = list(item.texts)
                break
    majority_layout = detect_stamp_text_layout(ref_texts) if ref_texts else None
    for item in sheets:
        base = f"{item.source} 第 {item.sheet_index} 张"
        label = format_stamp_sheet_label(
            base,
            list(item.texts),
            drawing_number=item.drawing_number,
        )
        if item.mode == STAMP_MODE_EMPTY:
            result.warnings.append(f"!! {label}：未读到图签属性和图签单行文字。")
            continue
        if item.mode != result.majority_mode:
            if result.majority_mode == STAMP_MODE_ATTRIB:
                expected = "块属性"
                actual = f"单行文字（{item.text_count} 条）"
            else:
                expected = f"单行文字（{result.majority_text_count} 条）"
                actual = "块属性"
            result.warnings.append(f"!! {label}：图签种类不同。本张为{actual}，多数图签为{expected}。")
            continue
        if item.mode == STAMP_MODE_ATTRIB and item.attrib_tags != result.majority_tags:
            extra = [name for name in item.attrib_tags if name not in result.majority_tags]
            missing = [name for name in result.majority_tags if name not in item.attrib_tags]
            bits: list[str] = []
            if extra:
                bits.append("多了「" + "、".join(extra) + "」")
            if missing:
                bits.append("少了「" + "、".join(missing) + "」")
            detail = "，".join(bits) if bits else "名称或个数不同"
            result.warnings.append(f"!! {label}：块属性标签数量或名称不同（{detail}）。")
        if item.mode == STAMP_MODE_TEXT:
            warning = describe_stamp_text_sheet_diff(
                label=base,
                items=list(item.texts),
                ref_items=ref_texts,
                count=item.text_count,
                majority_count=result.majority_text_count,
                layout=detect_stamp_text_layout(list(item.texts)) if item.texts else None,
                majority_layout=majority_layout,
                signature=item.text_signature,
                majority_signature=result.majority_signature,
            )
            if warning:
                result.warnings.append(warning)
            elif item.text_count != result.majority_text_count:
                result.warnings.append(
                    f"!! {label}：数量不同。本张 {item.text_count} 条，多数图签 {result.majority_text_count} 条。"
                )
            elif item.text_signature != result.majority_signature:
                result.warnings.append(f"!! {label}：位置不同。各字段相对格子位置与多数图签对不上。")
    return result


def read_all_insert_attrib_values(insert: Any) -> dict[str, str]:
    values: dict[str, str] = {}
    attribs = []
    try:
        attribs = list(insert.attribs)
    except Exception:
        attribs = []
    for attrib in attribs:
        try:
            tag = str(getattr(attrib.dxf, "tag", "") or "").strip()
            text = str(getattr(attrib.dxf, "text", "") or "").strip()
        except Exception:
            continue
        if tag:
            values[tag] = text
    return values


def classify_frame_stamp(
    doc: ezdxf.document.Drawing,
    frame: Any,
    *,
    titleblock_settings: TitleblockSettings | None,
) -> tuple[str, dict[str, str], list[dict[str, Any]]]:
    from jww_to_dwg.dwg_splitter import _find_frame_insert

    insert = _find_frame_insert(doc, frame)
    attribs = read_all_insert_attrib_values(insert) if insert is not None else {}
    texts: list[dict[str, Any]] = []
    if titleblock_settings is not None:
        try:
            range_x = parse_titleblock_range(titleblock_settings.range_x, label="图签范围 X")
            range_y = parse_titleblock_range(titleblock_settings.range_y, label="图签范围 Y")
        except ValueError:
            range_x, range_y = 180.0, 70.0
        texts = collect_modelspace_stamp_texts(
            doc, frame.rect, range_x=range_x, range_y=range_y
        )
    if any(str(value or "").strip() for value in attribs.values()) or attribs:
        return STAMP_MODE_ATTRIB, attribs, texts
    if texts:
        return STAMP_MODE_TEXT, attribs, texts
    return STAMP_MODE_EMPTY, attribs, texts


def read_frame_stamp_values(
    doc: ezdxf.document.Drawing,
    frame: Any,
    tags: Sequence[str],
    titleblock_settings: TitleblockSettings | None = None,
) -> dict[str, str]:
    wanted = [str(tag).strip() for tag in tags if str(tag).strip()]
    _mode, attribs, texts = classify_frame_stamp(
        doc, frame, titleblock_settings=titleblock_settings
    )
    mapped = map_attrib_values_to_tags(attribs, wanted)
    text_values: dict[str, str] = {}
    if titleblock_settings is not None and texts:
        dwg_targets = resolved_wire_targets(titleblock_settings, job=STAMP_SOURCE_DWG)
        text_values = match_sheet_properties_by_wire(
            texts,
            resolved_wire_links(titleblock_settings),
            targets=dwg_targets or resolved_wire_targets(titleblock_settings),
            sample_items=list(getattr(titleblock_settings, "wire_stamp_items", []) or []),
        )
    values: dict[str, str] = {}
    for tag in wanted:
        attrib = str(mapped.get(tag, "") or "").strip()
        text = str(text_values.get(tag, "") or "").strip()
        values[tag] = text or attrib
    return values


def _sheet_from_frame(
    source_name: str,
    sheet_index: int,
    doc: ezdxf.document.Drawing,
    frame: Any,
    titleblock_settings: TitleblockSettings | None,
    *,
    targets: dict[str, Any] | None = None,
    sample_items: list[dict[str, Any]] | None = None,
) -> DwgStampSheet:
    texts: list[dict[str, Any]] = []
    if titleblock_settings is not None:
        try:
            range_x = parse_titleblock_range(titleblock_settings.range_x, label="图签范围 X")
            range_y = parse_titleblock_range(titleblock_settings.range_y, label="图签范围 Y")
        except ValueError:
            range_x, range_y = 180.0, 70.0
        texts = collect_modelspace_stamp_texts(
            doc, frame.rect, range_x=range_x, range_y=range_y
        )
    count, signature = stamp_text_signature(texts)
    mode = STAMP_MODE_TEXT if texts else STAMP_MODE_EMPTY
    wired: dict[str, str] = {}
    missing: list[str] = []
    if targets:
        wired = match_sheet_properties_by_wire(
            texts,
            {},
            targets=targets,
            sample_items=sample_items,
        )
        missing = [
            str(tag)
            for tag in targets
            if not str(wired.get(str(tag), "") or "").strip()
        ]
    drawing_number = ""
    for tag, value in wired.items():
        if stamp_tag_kind(str(tag)) == "number" and str(value or "").strip():
            drawing_number = str(value).strip()
            break
    if not drawing_number:
        drawing_number = drawing_number_from_stamp_items(texts)
    return DwgStampSheet(
        source=source_name,
        sheet_index=sheet_index,
        mode=mode,
        text_count=count,
        text_signature=signature,
        texts=tuple(texts),
        drawing_number=drawing_number,
        wired_values=tuple((str(name), str(value)) for name, value in wired.items()),
        missing_wired=tuple(missing),
    )


def _looks_like_stamp_rect(rect: TempFrameRect, range_x: float, range_y: float) -> bool:
    width = float(rect.width)
    height = float(rect.height)
    if width < 40.0 or height < 20.0:
        return False
    if width > max(float(range_x), 80.0) + 90.0:
        return False
    if height > max(float(range_y), 40.0) + 60.0:
        return False
    return True


def _insert_attrib_score(insert: Any) -> int:
    try:
        attribs = list(insert.attribs)
    except Exception:
        return 0
    tags = 0
    filled = 0
    for attrib in attribs:
        try:
            tag = str(getattr(attrib.dxf, "tag", "") or "").strip()
            text = str(getattr(attrib.dxf, "text", "") or "").strip()
        except Exception:
            continue
        if tag:
            tags += 1
        if text:
            filled += 1
    return filled * 10 + tags


def iter_dwg_layouts(doc: ezdxf.document.Drawing) -> list[Any]:
    papers: list[Any] = []
    models: list[Any] = []
    seen: set[int] = set()
    try:
        layouts = list(doc.layouts)
    except Exception:
        layouts = [doc.modelspace()]
    for layout in layouts:
        marker = id(layout)
        if marker in seen:
            continue
        seen.add(marker)
        name = str(getattr(layout, "name", "") or "").upper()
        is_model = bool(getattr(layout, "is_modelspace", False)) or name in {"MODEL", "MODELSPACE"}
        if is_model:
            models.append(layout)
        else:
            papers.append(layout)
    return papers + models or [doc.modelspace()]


def locate_layout_stamp_rect(
    layout: Any,
    settings: TitleblockSettings,
    range_x: float,
    range_y: float,
) -> tuple[TempFrameRect, bool] | None:
    """Return (rect, crop_br). crop_br False means the rect already is the title block."""
    from jww_to_dwg.dwg_splitter import (
        _insert_bbox_rect,
        looks_like_sheet_rect,
        standard_sheet_sizes_mm,
    )

    sizes = standard_sheet_sizes_mm(settings)
    best: tuple[int, TempFrameRect] | None = None
    try:
        inserts = list(layout.query("INSERT"))
    except Exception:
        inserts = []
    for insert in inserts:
        score = _insert_attrib_score(insert)
        if score <= 0:
            continue
        box = _insert_bbox_rect(insert)
        if box is None:
            continue
        if best is None or score > best[0]:
            best = (score, box)
    if best is not None:
        box = best[1]
        if looks_like_sheet_rect(box, sizes=sizes):
            return box, True
        if _looks_like_stamp_rect(box, range_x, range_y):
            return box, False
        return box, True
    paper: TempFrameRect | None = None
    for insert in inserts:
        box = _insert_bbox_rect(insert)
        if box is not None and looks_like_sheet_rect(box, sizes=sizes):
            if paper is None or box.width * box.height > paper.width * paper.height:
                paper = box
    if paper is not None:
        return paper, True
    stamp_boxes: list[TempFrameRect] = []
    for insert in inserts:
        box = _insert_bbox_rect(insert)
        if box is not None and _looks_like_stamp_rect(box, range_x, range_y):
            stamp_boxes.append(box)
    if stamp_boxes:
        return max(stamp_boxes, key=lambda item: item.width * item.height), False
    try:
        from ezdxf import bbox as ezdxf_bbox

        ext = ezdxf_bbox.extents(layout, fast=True)
        if ext is not None and getattr(ext, "has_data", False):
            extent = TempFrameRect(
                float(ext.extmin.x),
                float(ext.extmin.y),
                float(ext.extmax.x),
                float(ext.extmax.y),
            )
            if looks_like_sheet_rect(extent, sizes=sizes):
                return extent, True
            if _looks_like_stamp_rect(extent, range_x, range_y):
                return extent, False
    except Exception:
        pass
    return None


def _doc_extent_rect(doc: ezdxf.document.Drawing) -> TempFrameRect | None:
    from ezdxf import bbox

    try:
        ext = bbox.extents(doc.modelspace(), fast=True)
    except Exception:
        return None
    if ext is None or not getattr(ext, "has_data", False):
        return None
    min_x = float(ext.extmin.x)
    min_y = float(ext.extmin.y)
    max_x = float(ext.extmax.x)
    max_y = float(ext.extmax.y)
    if max_x - min_x < 1.0 or max_y - min_y < 1.0:
        return None
    return TempFrameRect(min_x, min_y, max_x, max_y)


def _read_dxf_document(path: Path) -> ezdxf.document.Drawing:
    try:
        return ezdxf.readfile(str(path))
    except Exception:
        from ezdxf import recover

        doc, _auditor = recover.readfile(str(path))
        return doc


def _preview_source_sort_key(path: Path) -> tuple[int, int, int]:
    suffix = path.suffix.lower()
    companion = companion_dxf_path_for_dwg(path)
    ready = 0 if suffix == ".dxf" or (companion is not None and companion.is_file()) else 1
    kind = 0 if suffix == ".dxf" else 1
    try:
        size = int(path.stat().st_size)
    except OSError:
        size = 10**18
    return (ready, kind, size)


def _open_dwg_as_dxf(
    source: Path,
    *,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool,
    staging: Path,
) -> ezdxf.document.Drawing:
    if source.suffix.lower() == ".dxf" and source.is_file():
        return _read_dxf_document(source)
    cached = companion_dxf_path_for_dwg(source)
    if cached is not None and cached.is_file():
        return _read_dxf_document(cached)
    if oda_exe is None or not Path(oda_exe).is_file():
        raise FileNotFoundError("未找到 ODA File Converter，无法读取 DWG 图签。")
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
        audit=False,
        hide_ui=hide_oda_ui,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or str(completed.returncode)).strip()
        raise RuntimeError(f"ODA 读取 {source.name} 失败：{detail}")
    dxf_path = output_dir / f"{source.stem}.dxf"
    if not dxf_path.is_file():
        raise FileNotFoundError(f"ODA 未写出 {dxf_path.name}")
    return _read_dxf_document(dxf_path)


def pick_representative_dwg_stamp_texts(
    paths: Sequence[Path],
    settings: TitleblockSettings,
    *,
    oda_exe: Path | None,
    oda_version: str = "ACAD2018",
    hide_oda_ui: bool = True,
    on_step: StepCallback | None = None,
) -> dict[str, Any] | None:
    """Random usable sheet: true stamp crop. Does not write ATTRIB."""
    files = [Path(path) for path in paths if Path(path).is_file()]
    if not files:
        return None
    try:
        range_x = parse_titleblock_range(settings.range_x, label="图签范围 X")
        range_y = parse_titleblock_range(settings.range_y, label="图签范围 Y")
    except ValueError:
        range_x, range_y = 180.0, 70.0
    files.sort(key=_preview_source_sort_key)
    last_error: Exception | None = None
    for path in files:
        if on_step:
            on_step(f"正在读取 DWG 图签快照：{path.name}")
        staging = Path(tempfile.mkdtemp(prefix="jww_dwg_stamp_preview_"))
        try:
            doc = _open_dwg_as_dxf(
                path,
                oda_exe=oda_exe,
                oda_version=oda_version,
                hide_oda_ui=hide_oda_ui,
                staging=staging,
            )
            best_sample: dict[str, Any] | None = None
            best_score = -1
            for layout_index, layout in enumerate(iter_dwg_layouts(doc), start=1):
                located = locate_layout_stamp_rect(layout, settings, range_x, range_y)
                if located is None:
                    continue
                rect, crop_br = located
                try:
                    items = collect_modelspace_stamp_texts(
                        doc,
                        rect,
                        range_x=range_x,
                        range_y=range_y,
                        layout=layout,
                        crop_br=crop_br,
                        use_corner_points=False,
                    )
                except Exception:
                    items = []
                primitives: list[dict[str, Any]] = []
                try:
                    primitives = collect_modelspace_stamp_primitives(
                        doc,
                        rect,
                        range_x=range_x,
                        range_y=range_y,
                        layout=layout,
                        crop_br=crop_br,
                        use_corner_points=False,
                    )
                except Exception:
                    primitives = []
                if not items and not primitives:
                    continue
                score = len(primitives) + 8 * len(items)
                if score <= best_score:
                    continue
                best_score = score
                search_w = float(rect.width) if not crop_br else float(range_x)
                search_h = float(rect.height) if not crop_br else float(range_y)
                if crop_br:
                    search_w = min(search_w, float(rect.width))
                    search_h = min(search_h, float(rect.height))
                clean_items = [
                    {key: value for key, value in item.items() if key != "entity"}
                    for item in items
                ]
                best_sample = {
                    "label": f"{path.name} 第 {layout_index} 张",
                    "count": len(clean_items),
                    "items": clean_items,
                    "primitives": primitives,
                    "stamp_width": search_w,
                    "stamp_height": search_h,
                }
                if items:
                    return best_sample
            if best_sample is not None:
                return best_sample
        except Exception as exc:
            last_error = exc
            continue
        finally:
            import shutil

            shutil.rmtree(staging, ignore_errors=True)
    if last_error is not None:
        raise last_error
    return None


def inspect_dwg_stamps(
    dwg_files: Sequence[Path],
    *,
    titleblock_settings: TitleblockSettings,
    oda_exe: Path | None,
    oda_version: str = "ACAD2018",
    hide_oda_ui: bool = True,
    logger: LogCallback | None = None,
    on_step: StepCallback | None = None,
    progress: Callable[[int, int, str], None] | None = None,
    stage_progress: Callable[[int, int, str], None] | None = None,
) -> DwgStampCheckResult:
    from jww_to_dwg.dwg_splitter import detect_frame_units
    from jww_to_dwg.titleblock import load_cad_frame_templates

    paths = [Path(path) for path in dwg_files if Path(path).is_file()]
    if not paths:
        result = DwgStampCheckResult()
        result.warnings.append("!! 没有可检查的 DWG 文件。")
        return result
    targets = resolved_wire_targets(titleblock_settings, job=STAMP_SOURCE_DWG)
    if not targets:
        result = DwgStampCheckResult(majority_mode="wired")
        result.warnings.append(
            "!! 请先在 DWG 图签预览中连线要检查的字段。不检查块属性和未连线文字。"
        )
        return result
    sample_items = list(getattr(titleblock_settings, "wire_stamp_items", []) or [])
    tolerance = parse_match_tolerance(getattr(titleblock_settings, "match_tolerance", "2"))
    frame_files = [
        str(path).strip()
        for path in getattr(titleblock_settings, "frame_files", []) or []
        if str(path).strip()
    ]
    templates: list = []
    staging_templates = None
    total = max(len(paths), 1)
    if progress:
        progress(0, total, "准备检查 DWG 图签...")
    if frame_files:
        if stage_progress:
            stage_progress(0, 0, "正在准备 CAD 图框...")
        templates, staging_templates = load_cad_frame_templates(
            titleblock_settings,
            oda_exe=oda_exe,
            oda_version=oda_version,
            hide_oda_ui=hide_oda_ui,
            logger=logger,
            progress=stage_progress,
            stage_progress=stage_progress,
        )
    sheets: list[DwgStampSheet] = []
    try:
        for index, path in enumerate(paths, start=1):
            heading = f"正在检查 DWG 图签（{index}/{len(paths)}）：{path.name}"
            if on_step:
                on_step(heading)
            if progress:
                progress(index - 1, total, heading)
            if stage_progress:
                stage_progress(0, 0, heading)
            _log(logger, f"检查 DWG 图签：{path.name}")
            staging = Path(tempfile.mkdtemp(prefix="jww_dwg_stamp_"))
            try:
                doc = _open_dwg_as_dxf(
                    path,
                    oda_exe=oda_exe,
                    oda_version=oda_version,
                    hide_oda_ui=hide_oda_ui,
                    staging=staging,
                )
                frames = detect_frame_units(
                    doc,
                    templates,
                    tolerance,
                    titleblock_settings=titleblock_settings,
                )
                if not frames:
                    sheets.append(
                        DwgStampSheet(
                            source=path.name,
                            sheet_index=1,
                            mode=STAMP_MODE_EMPTY,
                            missing_wired=tuple(targets),
                        )
                    )
                    _log(logger, f"  !! {path.name} 未找到已有图框。")
                    continue
                for index, frame in enumerate(frames, start=1):
                    sheets.append(
                        _sheet_from_frame(
                            path.name,
                            index,
                            doc,
                            frame,
                            titleblock_settings,
                            targets=targets,
                            sample_items=sample_items,
                        )
                    )
            finally:
                import shutil

                shutil.rmtree(staging, ignore_errors=True)
    finally:
        if staging_templates is not None:
            import shutil

            shutil.rmtree(staging_templates, ignore_errors=True)
    if progress:
        progress(total, total, "DWG 图签检查完成")
    result = check_dwg_wired_stamp_fields(sheets, list(targets))
    if not result.warnings and sheets:
        extra = "、".join(result.majority_tags) or "已连线字段"
        _log(logger, f"各张 DWG 已连线字段均能对上（{len(sheets)} 张：{extra}）。")
    return result


def parse_drawing_sheets_from_dwg(
    path: str | Path,
    settings: TitleblockSettings,
    *,
    oda_exe: Path | None,
    oda_version: str = "ACAD2018",
    hide_oda_ui: bool = True,
    templates: list | None = None,
    logger: LogCallback | None = None,
    on_step: StepCallback | None = None,
) -> tuple[list, str]:
    """Read-only: detect existing frames and stamp fields. Does not write DWG."""
    from jww_to_dwg.dwg_splitter import detect_frame_units
    from jww_to_dwg.sheet_select import (
        DrawingSheet,
        NAME_TAGS,
        NUMBER_TAGS,
        REVISION_TAGS,
        a1_equivalent,
        apply_file_stamp_suspects,
        sheet_table_extra_tags,
        _pick_tag_value,
    )
    import shutil

    source = Path(path)
    if on_step:
        on_step(f"正在读取 DWG 图纸属性：{source.name}")
    if not source.is_file():
        return [], f"找不到文件：{source.name}"
    staging = Path(tempfile.mkdtemp(prefix="jww_dwg_sheets_"))
    try:
        doc = _open_dwg_as_dxf(
            source,
            oda_exe=oda_exe,
            oda_version=oda_version,
            hide_oda_ui=hide_oda_ui,
            staging=staging,
        )
        frames = detect_frame_units(
            doc,
            list(templates or []),
            parse_match_tolerance(getattr(settings, "match_tolerance", "2")),
            titleblock_settings=settings,
        )
        if not frames:
            return [], f"{source.name} 未识别到已有图框。"
        tags = sheet_table_extra_tags(settings)
        wanted = list(tags) or list(getattr(settings, "all_attrib_tags", []) or [])
        try:
            size_tol = parse_match_tolerance(settings.match_tolerance)
        except ValueError:
            size_tol = 2.0
        sheets: list[DrawingSheet] = []
        for index, frame in enumerate(frames, start=1):
            rect = frame.rect
            values = read_frame_stamp_values(doc, frame, wanted, settings)
            sheets.append(
                DrawingSheet(
                    index=index,
                    name=_pick_tag_value(values, NAME_TAGS),
                    number=_pick_tag_value(values, NUMBER_TAGS),
                    revision=_pick_tag_value(values, REVISION_TAGS),
                    a1=a1_equivalent(rect.width, rect.height, tolerance=max(size_tol, 5.0)),
                    checked=True,
                    min_x=rect.min_x,
                    min_y=rect.min_y,
                    max_x=rect.max_x,
                    max_y=rect.max_y,
                    fields=dict(values),
                )
            )
        apply_file_stamp_suspects(sheets)
        return sheets, f"已解析 {len(sheets)} 张图纸。"
    finally:
        shutil.rmtree(staging, ignore_errors=True)
