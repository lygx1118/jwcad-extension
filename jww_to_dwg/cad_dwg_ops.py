"""Split / merge / catalog DWG files through a running AutoCAD or GstarCAD COM session.

This path does not use ODA File Converter, so encrypted workstations can still
open drawings that the licensed CAD already understands.
"""

from __future__ import annotations

import math
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from jww_to_dwg.cad_pdf_printer import (
    COM_CLOSE_RETRY_COUNT,
    COM_OPEN_RETRY_COUNT,
    COM_RETRY_DELAY_SECONDS,
    DOC_OPEN_SETTLE_SECONDS,
    PlotBounds,
    _call_with_retry,
    _is_call_rejected_error,
    cad_instance_label,
    is_cad_pdf_available,
    normalized_cad_application,
    resolve_running_cad,
)
from jww_to_dwg.dwg_merge_settings import (
    DwgMergeSettings,
    parse_frames_per_line,
    parse_merge_gap,
    resolve_merge_output_dir,
    resolve_merge_output_filename,
    validate_dwg_merge_settings,
)
from jww_to_dwg.dwg_merger import (
    extract_drawing_number,
    layout_frame_origins,
    merge_read_tags,
    sort_collected_frames,
    CollectedMergeFrame,
)
from jww_to_dwg.dwg_split_settings import (
    DwgSplitSettings,
    build_split_filename,
    dwg_output_dir_for,
)
from jww_to_dwg.dwg_splitter import (
    DwgSplitBatchResult,
    DwgSplitFileResult,
    FrameUnit,
    SHEET_SIZE_TOLERANCE_MM,
    _allocate_output_path,
    _outermost_rects,
    existing_frame_template,
    looks_like_sheet_rect,
    standard_sheet_sizes_mm,
)
from jww_to_dwg.job_control import JobCancelled, checkpoint
from jww_to_dwg.oda_converter import (
    DwgCadCompat,
    describe_dwg_too_new,
    dwg_too_new_for_cad,
)
from jww_to_dwg.catalog_writer import (
    CAD_CATALOG_NAME,
    CatalogText,
    analyze_catalog_table,
    catalog_body_entries,
    catalog_headers_from_dxf,
    catalog_headers_from_layout,
    catalog_read_tags,
    catalog_row_cells,
    catalog_stamp_values,
    fallback_catalog_headers,
    fill_catalog_template_dxf,
    find_catalog_frame_path,
    resolve_catalog_template_dxf,
    catalog_suite_stem,
    group_catalog_rows_by_suite,
    sheet_catalog_headers,
    sort_catalog_rows,
    write_catalog_csv,
    write_fallback_catalog_dxf,
)
from jww_to_dwg.output_naming import numbered_copy_stem
from jww_to_dwg.sheet_select import match_sheet_properties_by_wire
from jww_to_dwg.stage_progress import StageProgressTracker
from jww_to_dwg.titleblock import (
    COORD_TOLERANCE,
    CadFrameTemplate,
    TempFrameRect,
    match_cad_frame,
    resolve_stamp_placement,
)
from jww_to_dwg.titleblock_settings import (
    STAMP_SOURCE_DWG,
    TitleblockSettings,
    dwg_mode_is_read_only,
    parse_match_tolerance,
    parse_titleblock_range,
    resolved_wire_links,
    resolved_wire_targets,
    stamp_tag_kind,
)

try:
    import pythoncom
    import win32com.client
except ImportError:  # pragma: no cover
    pythoncom = None
    win32com = None

LogCallback = Callable[[str], None]
ProgressCallback = Callable[[int, int, str], None]
StageProgressCallback = ProgressCallback

AC_SELECTION_SET_CROSSING = 2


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


def _com_xy(value: Any) -> tuple[float, float] | None:
    if value is None:
        return None
    try:
        if isinstance(value, (list, tuple)) and len(value) >= 2:
            return float(value[0]), float(value[1])
        return float(value[0]), float(value[1])
    except Exception:
        try:
            return float(value.x), float(value.y)
        except Exception:
            return None


def _variant_point(x: float, y: float, z: float = 0.0) -> Any:
    if win32com is None or pythoncom is None:
        raise RuntimeError("当前 Python 环境未安装 pywin32，无法连接 CAD。")
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, (float(x), float(y), float(z)))


def entity_object_name(entity: Any) -> str:
    try:
        return str(getattr(entity, "ObjectName", "") or "")
    except Exception:
        return ""


def _name_has(entity: Any, *tokens: str) -> bool:
    name = entity_object_name(entity).casefold()
    return any(token in name for token in tokens)


def entity_bounding_rect(entity: Any) -> TempFrameRect | None:
    try:
        result = entity.GetBoundingBox()
        if isinstance(result, (list, tuple)) and len(result) >= 2:
            min_pt, max_pt = result[0], result[1]
        else:
            return None
    except TypeError:
        try:
            min_pt = [0.0, 0.0, 0.0]
            max_pt = [0.0, 0.0, 0.0]
            entity.GetBoundingBox(min_pt, max_pt)
        except Exception:
            return None
    except Exception:
        return None
    min_xy = _com_xy(min_pt)
    max_xy = _com_xy(max_pt)
    if min_xy is None or max_xy is None:
        return None
    min_x, min_y = min_xy
    max_x, max_y = max_xy
    if max_x - min_x <= COORD_TOLERANCE or max_y - min_y <= COORD_TOLERANCE:
        return None
    return TempFrameRect(min_x, min_y, max_x, max_y)


def iter_modelspace(doc: Any) -> Iterable[Any]:
    space = doc.ModelSpace
    count = int(space.Count)
    for index in range(count):
        try:
            yield space.Item(index)
        except Exception:
            continue


def templates_from_stored_sizes(settings: TitleblockSettings) -> list[CadFrameTemplate]:
    stored = dict(getattr(settings, "frame_file_sizes", {}) or {})
    by_fold = {str(path).casefold(): info for path, info in stored.items()}
    templates: list[CadFrameTemplate] = []
    for raw in settings.frame_files:
        path = Path(str(raw).strip())
        info = stored.get(str(path)) or stored.get(str(raw).strip()) or by_fold.get(str(path).casefold())
        if not info:
            continue
        try:
            width = float(str(info.get("width", "") or "").strip())
            height = float(str(info.get("height", "") or "").strip())
        except ValueError:
            continue
        if width <= 0 or height <= 0:
            continue
        templates.append(
            CadFrameTemplate(
                source_path=path,
                dxf_path=path,
                min_x=0.0,
                min_y=0.0,
                width=width,
                height=height,
            )
        )
    return templates


def detect_cad_existing_frame_units(
    doc: Any,
    titleblock_settings: TitleblockSettings | None = None,
    *,
    templates: list[CadFrameTemplate] | None = None,
    match_tolerance: float | None = None,
) -> list[FrameUnit]:
    if match_tolerance is None:
        if titleblock_settings is not None:
            match_tolerance = parse_match_tolerance(titleblock_settings.match_tolerance)
        else:
            match_tolerance = SHEET_SIZE_TOLERANCE_MM
    sizes = standard_sheet_sizes_mm(titleblock_settings, templates)
    candidates: list[TempFrameRect] = []
    seen: list[TempFrameRect] = []
    insert_handles: list[tuple[TempFrameRect, str]] = []
    for entity in iter_modelspace(doc):
        if not _name_has(entity, "polyline", "lwpolyline", "blockreference", "insert"):
            continue
        rect = entity_bounding_rect(entity)
        if rect is None or not looks_like_sheet_rect(rect, sizes=sizes, tolerance=match_tolerance):
            continue
        if _name_has(entity, "blockreference", "insert"):
            handle = ""
            try:
                handle = str(getattr(entity, "Handle", "") or "")
            except Exception:
                handle = ""
            if handle:
                insert_handles.append((rect, handle))
        if any(_same_rect(rect, item) for item in seen):
            continue
        seen.append(rect)
        candidates.append(rect)
    candidates = _outermost_rects(candidates)
    units: list[FrameUnit] = []
    for rect in candidates:
        handle = ""
        for box, item_handle in insert_handles:
            if _same_rect(box, rect):
                handle = item_handle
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
    return annotate_cad_frame_orientation(doc, units, titleblock_settings)


def detect_cad_frame_units(
    doc: Any,
    templates: list[CadFrameTemplate],
    tolerance: float,
    *,
    titleblock_settings: TitleblockSettings | None = None,
) -> list[FrameUnit]:
    return detect_cad_existing_frame_units(
        doc,
        titleblock_settings,
        templates=templates,
        match_tolerance=tolerance,
    )


def annotate_cad_frame_orientation(
    doc: Any,
    units: list[FrameUnit],
    settings: TitleblockSettings | None,
) -> list[FrameUnit]:
    if not units:
        return units
    try:
        range_x = parse_titleblock_range(settings.range_x, label="图签范围 X") if settings else 180.0
        range_y = parse_titleblock_range(settings.range_y, label="图签范围 Y") if settings else 70.0
    except Exception:
        range_x, range_y = 180.0, 70.0
    points: list[tuple[float, float]] = []
    texts: list[_CadTextSample] = []
    for entity in iter_modelspace(doc):
        if _name_has(entity, "point"):
            xy = _com_xy(getattr(entity, "Coordinates", None) or getattr(entity, "InsertionPoint", None))
            if xy is not None:
                points.append(xy)
        if _name_has(entity, "text") and "table" not in entity_object_name(entity).casefold():
            sample = _cad_text_sample(entity)
            if sample is not None:
                texts.append(sample)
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
            FrameUnit(rect=rect, template=unit.template, anchor_handle=unit.anchor_handle)
        )
    return annotated


class _CadTextDxf:
    def __init__(self, text: str, x: float, y: float) -> None:
        self.text = text
        self.insert = type("P", (), {"x": x, "y": y})()
        self.rotation = 0.0


class _CadTextSample:
    def __init__(self, text: str, x: float, y: float) -> None:
        self.dxf = _CadTextDxf(text, x, y)

    def dxftype(self) -> str:
        return "TEXT"


def _cad_text_sample(entity: Any) -> _CadTextSample | None:
    try:
        content = str(getattr(entity, "TextString", "") or "").strip()
    except Exception:
        content = ""
    if not content:
        return None
    xy = _com_xy(getattr(entity, "InsertionPoint", None))
    if xy is None:
        return None
    return _CadTextSample(content, xy[0], xy[1])


def collect_cad_entities_in_rect(doc: Any, rect: TempFrameRect, *, margin: float = 1.0) -> list[Any]:
    collected: list[Any] = []
    for entity in iter_modelspace(doc):
        box = entity_bounding_rect(entity)
        if box is None:
            xy = _com_xy(getattr(entity, "InsertionPoint", None))
            if xy is None:
                continue
            cx, cy = xy
        else:
            cx = (box.min_x + box.max_x) * 0.5
            cy = (box.min_y + box.max_y) * 0.5
        if (
            rect.min_x - margin <= cx <= rect.max_x + margin
            and rect.min_y - margin <= cy <= rect.max_y + margin
        ):
            collected.append(entity)
    return collected


def read_cad_insert_all_attrib_values(insert: Any) -> dict[str, str]:
    values: dict[str, str] = {}
    attribs = []
    try:
        attribs = list(insert.GetAttributes())
    except Exception:
        attribs = []
    for attrib in attribs:
        try:
            tag = str(getattr(attrib, "TagString", "") or "").strip()
            text = str(getattr(attrib, "TextString", "") or "").strip()
        except Exception:
            continue
        if tag:
            values[tag] = text
    return values


def read_cad_insert_attrib_values(insert: Any, tags: list[str]) -> dict[str, str]:
    from jww_to_dwg.dwg_stamp import map_attrib_values_to_tags

    return map_attrib_values_to_tags(read_cad_insert_all_attrib_values(insert), tags)


def read_cad_frame_naming_values(
    doc: Any,
    frame: FrameUnit,
    tags: list[str],
    titleblock_settings: TitleblockSettings | None = None,
) -> dict[str, str]:
    wanted = [str(tag).strip() for tag in tags if str(tag).strip()]
    attrib_values: dict[str, str] = {}
    for entity in iter_modelspace(doc):
        if not _name_has(entity, "blockreference", "insert"):
            continue
        handle = ""
        try:
            handle = str(getattr(entity, "Handle", "") or "")
        except Exception:
            handle = ""
        if frame.anchor_handle and handle == frame.anchor_handle:
            attrib_values = read_cad_insert_attrib_values(entity, wanted)
            break
        box = entity_bounding_rect(entity)
        if box is not None and _same_rect(box, frame.rect):
            attrib_values = read_cad_insert_attrib_values(entity, wanted)
            break
    text_values: dict[str, str] = {}
    if titleblock_settings is not None:
        try:
            range_x = parse_titleblock_range(titleblock_settings.range_x, label="图签范围 X")
            range_y = parse_titleblock_range(titleblock_settings.range_y, label="图签范围 Y")
        except ValueError:
            range_x, range_y = 180.0, 70.0
        placement = resolve_stamp_placement(frame.rect, range_x, range_y)
        search = placement.search
        items: list[dict[str, Any]] = []
        for entity in iter_modelspace(doc):
            sample = _cad_text_sample(entity) if _name_has(entity, "text") else None
            if sample is None:
                continue
            x = float(sample.dxf.insert.x)
            y = float(sample.dxf.insert.y)
            if not (
                search.min_x - 1.0 <= x <= search.max_x + 1.0
                and search.min_y - 1.0 <= y <= search.max_y + 1.0
            ):
                continue
            items.append(
                {
                    "content": sample.dxf.text,
                    "local_x": x - search.min_x,
                    "local_y": y - search.min_y,
                }
            )
        items.sort(key=lambda item: (-round(float(item["local_y"]), 2), round(float(item["local_x"]), 2)))
        text_values = match_sheet_properties_by_wire(
            items,
            resolved_wire_links(titleblock_settings),
            targets=resolved_wire_targets(titleblock_settings, job=STAMP_SOURCE_DWG)
            or resolved_wire_targets(titleblock_settings),
            sample_items=list(getattr(titleblock_settings, "wire_stamp_items", []) or []),
        )
    values: dict[str, str] = {}
    for tag in wanted:
        values[tag] = str(attrib_values.get(tag, "") or "").strip() or str(text_values.get(tag, "") or "").strip()
    return values


@dataclass
class CatalogRow:
    source: Path
    filename: str
    values: dict[str, str]
    width: float
    height: float
    drawing_number: str = ""
    drawing_name: str = ""

    def as_csv_dict(self, tags: list[str]) -> dict[str, str]:
        headers = fallback_catalog_headers(tags)
        return catalog_row_cells(self, 0, headers)


def catalog_rows_from_frames(
    source: Path,
    frames: list[FrameUnit],
    values_list: list[dict[str, str]],
    output_names: list[str],
) -> list[CatalogRow]:
    rows: list[CatalogRow] = []
    for frame, values, name in zip(frames, values_list, output_names):
        number = ""
        drawing_name = ""
        for tag, value in values.items():
            text = str(value or "").strip()
            if not text:
                continue
            kind = stamp_tag_kind(tag)
            if kind == "number" and not number:
                number = text
            if kind == "name" and not drawing_name:
                drawing_name = text
        if not number:
            number = str(values.get("图号", "") or "").strip()
        if not drawing_name:
            drawing_name = str(values.get("图名", "") or values.get("图纸名称", "") or "").strip()
        rows.append(
            CatalogRow(
                source=source,
                filename=name,
                values=values,
                width=frame.rect.width,
                height=frame.rect.height,
                drawing_number=number,
                drawing_name=drawing_name,
            )
        )
    return sort_catalog_rows(rows)


def allocate_catalog_paths(
    output_dir: Path,
    *,
    overwrite: bool,
    stem: str | None = None,
) -> tuple[Path, Path]:
    base = str(stem or CAD_CATALOG_NAME).strip() or CAD_CATALOG_NAME
    csv_path = output_dir / f"{base}.csv"
    dwg_path = output_dir / f"{base}.dwg"
    if not overwrite:
        index = 1
        while csv_path.is_file() or dwg_path.is_file():
            csv_path = output_dir / f"{numbered_copy_stem(base, index)}.csv"
            dwg_path = output_dir / f"{numbered_copy_stem(base, index)}.dwg"
            index += 1
    return csv_path, dwg_path


def write_catalog_dxf(
    path: Path,
    rows: list[CatalogRow],
    tags: list[str] | None = None,
    *,
    headers: list[str] | None = None,
) -> None:
    """Fallback table when no catalog titleblock file is configured."""
    write_fallback_catalog_dxf(path, rows, tags, headers=headers)


def cad_plot_bounds_from_frames(frames: list[FrameUnit], doc: Any) -> PlotBounds:
    if len(frames) == 1:
        rect = frames[0].rect
        return rect.min_x, rect.min_y, rect.max_x, rect.max_y
    min_x = min_y = None
    max_x = max_y = None
    for entity in iter_modelspace(doc):
        box = entity_bounding_rect(entity)
        if box is None:
            continue
        min_x = box.min_x if min_x is None else min(min_x, box.min_x)
        min_y = box.min_y if min_y is None else min(min_y, box.min_y)
        max_x = box.max_x if max_x is None else max(max_x, box.max_x)
        max_y = box.max_y if max_y is None else max(max_y, box.max_y)
    if min_x is None or min_y is None or max_x is None or max_y is None:
        raise RuntimeError("无法从 CAD 文档确定打印窗口范围。")
    return float(min_x), float(min_y), float(max_x), float(max_y)


@dataclass
class CadDwgSession:
    application: str = "AutoCAD"
    logger: LogCallback | None = None
    cad: object | None = None
    oda_exe: Path | None = None
    hide_oda_ui: bool = True
    _compat: DwgCadCompat | None = field(default=None, init=False, repr=False)

    def connect(self) -> None:
        if not is_cad_pdf_available():
            raise RuntimeError("当前 Python 环境未安装 pywin32，无法连接 CAD。")
        pythoncom.CoInitialize()
        selected = normalized_cad_application(self.application)
        connected, self.cad = resolve_running_cad(self.application)
        if connected != selected:
            _log(
                self.logger,
                f"所选「{selected}」未运行，已改连正在运行的{cad_instance_label(self.cad, connected)}。",
            )
        self.application = connected
        _log(self.logger, f"已连接后台 CAD：{cad_instance_label(self.cad, self.application)}。")

    def close(self) -> None:
        self.cad = None
        if self._compat is not None:
            self._compat.close()
            self._compat = None
        if pythoncom is not None:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass

    def _cad_version(self) -> str:
        if self.cad is None:
            return ""
        try:
            return str(self.cad.Version or "")
        except Exception:
            return ""

    def _path_for_cad(self, path: Path) -> Path:
        if self._compat is None:
            self._compat = DwgCadCompat(
                oda_exe=self.oda_exe,
                hide_ui=self.hide_oda_ui,
                logger=lambda message: _log(self.logger, message),
            )
        return self._compat.path_for(path, self._cad_version())

    def __enter__(self) -> "CadDwgSession":
        self.connect()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def find_open_document(self, path: Path) -> object | None:
        if self.cad is None:
            return None
        target = str(path.resolve()).casefold()
        try:
            documents = self.cad.Documents
            count = int(documents.Count)
        except Exception:
            return None
        for index in range(count):
            try:
                doc = documents.Item(index)
                name = str(doc.FullName or "").casefold()
            except Exception:
                continue
            if name == target:
                return doc
        return None

    def open_document(self, path: Path) -> object:
        if self.cad is None:
            raise RuntimeError("尚未连接 CAD。")
        open_path = self._path_for_cad(path)
        existing = self.find_open_document(open_path) or self.find_open_document(path)
        if existing is not None:
            return existing
        last_exc: Exception | None = None
        for attempt in range(COM_OPEN_RETRY_COUNT + 1):
            try:
                doc = self.cad.Documents.Open(str(open_path))
                time.sleep(DOC_OPEN_SETTLE_SECONDS)
                return doc
            except Exception as exc:  # pragma: no cover
                last_exc = exc
                if attempt < COM_OPEN_RETRY_COUNT and _is_call_rejected_error(exc):
                    time.sleep(COM_RETRY_DELAY_SECONDS)
                    continue
                break
        extra = ""
        try:
            if dwg_too_new_for_cad(path, self._cad_version()):
                extra = " " + describe_dwg_too_new(path, self._cad_version())
        except Exception:
            extra = ""
        raise RuntimeError(f"CAD 无法打开 {path.name}：{last_exc}{extra}") from last_exc

    def close_document(self, doc: object) -> None:
        for attempt in range(COM_CLOSE_RETRY_COUNT + 1):
            try:
                doc.Close(False)
                time.sleep(0.3)
                return
            except Exception as exc:  # pragma: no cover
                if attempt < COM_CLOSE_RETRY_COUNT and _is_call_rejected_error(exc):
                    time.sleep(COM_RETRY_DELAY_SECONDS)
                    continue
                _log(self.logger, f"!! CAD 未能关闭文档：{exc}")
                return

    def new_document(self) -> object:
        if self.cad is None:
            raise RuntimeError("尚未连接 CAD。")
        return _call_with_retry(lambda: self.cad.Documents.Add())

    def zoom_extents(self, doc: object) -> None:
        try:
            doc.Activate()
        except Exception:
            pass
        try:
            self.cad.ZoomExtents()
        except Exception:
            try:
                doc.SendCommand("_ZOOM _E ")
                time.sleep(0.2)
            except Exception:
                pass

    def wblock_rect(self, source_doc: object, rect: TempFrameRect, target: Path) -> None:
        if target.exists():
            target.unlink()
        target.parent.mkdir(parents=True, exist_ok=True)
        ss_name = f"JWW_{int(time.time() * 1000) % 100000}_{id(rect) % 999}"
        selection = None
        try:
            try:
                source_doc.SelectionSets.Item(ss_name).Delete()
            except Exception:
                pass
            selection = source_doc.SelectionSets.Add(ss_name)
            pt1 = _variant_point(rect.min_x, rect.min_y)
            pt2 = _variant_point(rect.max_x, rect.max_y)
            selection.Select(AC_SELECTION_SET_CROSSING, pt1, pt2)
            if int(getattr(selection, "Count", 0) or 0) <= 0:
                raise RuntimeError("图框窗口内没有可选中的图元。")
            _call_with_retry(lambda: source_doc.Wblock(str(target.resolve()), selection))
        finally:
            if selection is not None:
                try:
                    selection.Delete()
                except Exception:
                    pass

    def copy_entities_to_doc(
        self,
        source_doc: object,
        entities: list[Any],
        target_doc: object,
        dx: float,
        dy: float,
    ) -> int:
        if not entities:
            return 0
        arr = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, tuple(entities))
        copied = _call_with_retry(lambda: source_doc.CopyObjects(arr, target_doc.ModelSpace))
        items: list[Any] = []
        if copied is None:
            return 0
        if isinstance(copied, (list, tuple)):
            items = list(copied)
        else:
            try:
                items = [copied.Item(index) for index in range(int(copied.Count))]
            except Exception:
                items = [copied]
        if abs(dx) > 1e-9 or abs(dy) > 1e-9:
            start = _variant_point(0.0, 0.0)
            end = _variant_point(dx, dy)
            for item in items:
                try:
                    item.Move(start, end)
                except Exception:
                    continue
        return len(items)

    def rotate_modelspace_ccw90(self, doc: object, rect: TempFrameRect) -> None:
        cx = (rect.min_x + rect.max_x) * 0.5
        cy = (rect.min_y + rect.max_y) * 0.5
        pivot = _variant_point(cx, cy)
        angle = math.pi / 2.0
        for entity in list(iter_modelspace(doc)):
            try:
                entity.Rotate(pivot, angle)
            except Exception:
                continue

    def save_as(self, doc: object, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.zoom_extents(doc)
        _call_with_retry(lambda: doc.SaveAs(str(path.resolve())))

    def measure_template_size(self, path: Path) -> tuple[float, float]:
        opened = self.find_open_document(path) is None
        doc = self.open_document(path)
        try:
            min_x = min_y = None
            max_x = max_y = None
            for entity in iter_modelspace(doc):
                box = entity_bounding_rect(entity)
                if box is None:
                    continue
                min_x = box.min_x if min_x is None else min(min_x, box.min_x)
                min_y = box.min_y if min_y is None else min(min_y, box.min_y)
                max_x = box.max_x if max_x is None else max(max_x, box.max_x)
                max_y = box.max_y if max_y is None else max(max_y, box.max_y)
            if min_x is None:
                raise RuntimeError(f"无法测量图框尺寸：{path.name}")
            return float(max_x - min_x), float(max_y - min_y)
        finally:
            if opened:
                self.close_document(doc)

    def write_catalog_dwg(
        self,
        path: Path,
        rows: list[CatalogRow],
        tags: list[str] | None = None,
        *,
        headers: list[str] | None = None,
    ) -> None:
        rows = sort_catalog_rows(rows)
        headers = list(headers) if headers else fallback_catalog_headers(tags)
        doc = self.new_document()
        try:
            space = doc.ModelSpace
            origin = _variant_point(12.0, 286.0)
            try:
                space.AddText(CAD_CATALOG_NAME, origin, 6.0)
            except Exception:
                pass
            widths = {
                "序号": 16.0,
                "图纸名称": 72.0,
                "图号": 52.0,
                "版本号": 18.0,
                "折合A1": 20.0,
                "客户名称": 48.0,
                "项目名称": 52.0,
                "子项名称": 40.0,
                "比例": 18.0,
                "日期": 22.0,
            }
            col_widths = [widths.get(name, 36.0) for name in headers]
            y = 272.0
            x0 = 12.0
            cursor = x0
            for header, width in zip(headers, col_widths):
                try:
                    space.AddText(header, _variant_point(cursor, y), 3.0)
                except Exception:
                    pass
                cursor += width
            y -= 7.0
            for index, row in enumerate(rows, start=1):
                cells = catalog_row_cells(row, index, headers)
                cursor = x0
                for header, width in zip(headers, col_widths):
                    try:
                        space.AddText(str(cells.get(header, "") or ""), _variant_point(cursor, y), 2.5)
                    except Exception:
                        pass
                    cursor += width
                y -= 6.5
                if y < 12.0:
                    break
            if path.exists():
                path.unlink()
            self.save_as(doc, path)
        finally:
            self.close_document(doc)

    def fill_catalog_template_dwg(
        self, template: Path, dest: Path, rows: list[CatalogRow]
    ) -> tuple[int, list[str]]:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.resolve() != template.resolve():
            if dest.exists():
                dest.unlink()
            shutil.copy2(template, dest)
        opened = self.find_open_document(dest) is None
        doc = self.open_document(dest)
        try:
            written, headers = _fill_catalog_doc_via_cad(doc, rows)
            self.zoom_extents(doc)
            _call_with_retry(lambda: doc.Save())
            return written, headers
        finally:
            if opened:
                self.close_document(doc)


def load_templates_for_cad(
    settings: TitleblockSettings,
    session: CadDwgSession,
    logger: LogCallback | None = None,
) -> list[CadFrameTemplate]:
    templates = templates_from_stored_sizes(settings)
    if len(templates) == len([p for p in settings.frame_files if str(p).strip()]):
        for item in templates:
            _log(logger, f"图框尺寸 {item.source_path.name}：{item.width:.3f} x {item.height:.3f} mm（已缓存）")
        return templates
    files = [Path(str(path).strip()) for path in settings.frame_files if str(path).strip()]
    measured: list[CadFrameTemplate] = []
    for path in files:
        existing = next((item for item in templates if item.source_path.resolve() == path.resolve()), None)
        if existing is not None:
            measured.append(existing)
            continue
        width, height = session.measure_template_size(path)
        measured.append(
            CadFrameTemplate(
                source_path=path,
                dxf_path=path,
                min_x=0.0,
                min_y=0.0,
                width=width,
                height=height,
            )
        )
        _log(logger, f"图框尺寸 {path.name}：{width:.3f} x {height:.3f} mm（CAD 测量）")
    if not measured:
        raise ValueError("未能从 CAD 读取任何图框尺寸。请先在「套图框设置」页读取图框尺寸。")
    return measured


def resolve_plot_bounds_via_cad(
    session: CadDwgSession,
    dwg_path: Path,
    *,
    templates: list[CadFrameTemplate] | None = None,
    match_tolerance: float = 1.0,
    titleblock_settings: TitleblockSettings | None = None,
) -> PlotBounds:
    opened = session.find_open_document(dwg_path) is None
    doc = session.open_document(dwg_path)
    try:
        frames: list[FrameUnit] = []
        if templates:
            frames = detect_cad_frame_units(
                doc,
                templates,
                match_tolerance,
                titleblock_settings=titleblock_settings,
            )
        return cad_plot_bounds_from_frames(frames, doc)
    finally:
        if opened:
            session.close_document(doc)


def split_dwg_file_via_cad(
    source_dwg: Path,
    *,
    session: CadDwgSession,
    templates: list[CadFrameTemplate],
    settings: DwgSplitSettings,
    titleblock_settings: TitleblockSettings | None,
    match_tolerance: float,
    logger: LogCallback | None = None,
    stage_progress: StageProgressCallback | None = None,
) -> tuple[DwgSplitFileResult, list[CatalogRow]]:
    checkpoint()
    tracker = StageProgressTracker(stage_progress)
    result = DwgSplitFileResult(source=source_dwg)
    catalog: list[CatalogRow] = []
    if not source_dwg.is_file():
        result.message = f"找不到 DWG 文件：{source_dwg}"
        return result, catalog
    opened = session.find_open_document(source_dwg) is None
    tracker.set_total(3)
    tracker.step(f"正在用 CAD 打开 {source_dwg.name} ...")
    doc = session.open_document(source_dwg)
    try:
        tracker.step(f"正在识别 {source_dwg.name} 中的图框 ...")
        frames = detect_cad_frame_units(
            doc,
            templates,
            match_tolerance,
            titleblock_settings=titleblock_settings,
        )
        if not frames:
            result.message = (
                f"{source_dwg.name} 中未识别到图框。"
                "请确认 DWG 里已有图框。"
            )
            _log(logger, f"!! {result.message}")
            return result, catalog
        output_dir = dwg_output_dir_for(source_dwg.parent)
        output_dir.mkdir(parents=True, exist_ok=True)
        _log(logger, f"{source_dwg.name}：识别到 {len(frames)} 个图框单元，输出目录 {output_dir}")
        reserved: set[str] = set()
        names: list[str] = []
        values_list: list[dict[str, str]] = []
        kept_frames: list[FrameUnit] = []
        tracker.add_steps(len(frames) * 4)
        for index, frame in enumerate(frames, start=1):
            checkpoint()
            tracker.step(f"正在收集图框 {index}/{len(frames)} 内图元 ...")
            entities = collect_cad_entities_in_rect(doc, frame.rect)
            if not entities:
                _log(logger, f"  !! 图框 {index} 内没有图元，已跳过。")
                continue
            tracker.step(f"正在读取图框 {index}/{len(frames)} 图签命名 ...")
            try:
                attrib_values = read_cad_frame_naming_values(
                    doc, frame, catalog_read_tags(settings.selected_naming_tags), titleblock_settings
                )
                desired_name = build_split_filename(
                    settings.selected_naming_tags,
                    attrib_values,
                    settings.naming_separator,
                    extension=".dwg",
                )
            except ValueError as exc:
                _log(logger, f"  !! 图框 {index} 命名失败：{exc}")
                continue
            target_path = _allocate_output_path(
                output_dir,
                desired_name,
                overwrite=settings.overwrite,
                reserved=reserved,
            )
            tracker.step(f"正在写出图框 {index}/{len(frames)}：{target_path.name} ...")
            session.wblock_rect(doc, frame.rect, target_path)
            if (
                bool(getattr(titleblock_settings, "unrotate_cw90_frames", False))
                and not dwg_mode_is_read_only(titleblock_settings)
                and bool(getattr(frame.rect, "stamp_rotated", False))
            ):
                split_opened = session.find_open_document(target_path) is None
                split_doc = session.open_document(target_path)
                try:
                    session.rotate_modelspace_ccw90(split_doc, frame.rect)
                    session.zoom_extents(split_doc)
                    _call_with_retry(lambda: split_doc.Save())
                finally:
                    if split_opened:
                        session.close_document(split_doc)
            result.output_files.append(target_path)
            names.append(target_path.name)
            values_list.append(attrib_values)
            kept_frames.append(frame)
            _log(
                logger,
                f"  -> 图框 {index}：{frame.template.source_path.name} "
                f"（{frame.rect.width:.3f} x {frame.rect.height:.3f} mm）"
                f" -> {target_path.name}（{len(entities)} 个图元）",
            )
        if not result.output_files:
            result.message = f"{source_dwg.name} 识别到图框，但未能生成任何拆分文件。"
            _log(logger, f"!! {result.message}")
            return result, catalog
        catalog = catalog_rows_from_frames(source_dwg, kept_frames, values_list, names)
        result.success = True
        result.frame_count = len(frames)
        result.message = f"已拆分 {len(result.output_files)} 个文件到 {output_dir.name} 子目录。"
        return result, catalog
    finally:
        if opened:
            session.close_document(doc)


def _cad_block_texts_and_grid(block: Any) -> tuple[list[CatalogText], list[float]]:
    from collections import defaultdict

    texts: list[CatalogText] = []
    lengths: dict[float, float] = defaultdict(float)
    try:
        count = int(block.Count)
    except Exception:
        return texts, []
    for index in range(count):
        try:
            entity = block.Item(index)
        except Exception:
            continue
        name = entity_object_name(entity).casefold()
        if "text" in name and "table" not in name:
            try:
                content = str(getattr(entity, "TextString", "") or "").strip()
            except Exception:
                content = ""
            xy = _com_xy(getattr(entity, "InsertionPoint", None))
            try:
                height = float(getattr(entity, "Height", 2.0) or 2.0)
            except Exception:
                height = 2.0
            if content and xy is not None:
                texts.append(CatalogText(x=xy[0], y=xy[1], height=height, content=content))
        if "line" in name or "polyline" in name:
            start = _com_xy(getattr(entity, "StartPoint", None))
            end = _com_xy(getattr(entity, "EndPoint", None))
            if start is not None and end is not None:
                if abs(start[0] - end[0]) <= 0.4 and abs(end[1] - start[1]) >= 40.0:
                    key = round((start[0] + end[0]) * 0.5, 0)
                    lengths[key] += abs(end[1] - start[1])
            try:
                coords = list(getattr(entity, "Coordinates", []) or [])
            except Exception:
                coords = []
            points: list[tuple[float, float]] = []
            if coords and not isinstance(coords[0], (list, tuple)):
                for pos in range(0, len(coords) - 1, 2):
                    points.append((float(coords[pos]), float(coords[pos + 1])))
            for (x1, y1), (x2, y2) in zip(points, points[1:]):
                if abs(x1 - x2) <= 0.4 and abs(y2 - y1) >= 40.0:
                    key = round((x1 + x2) * 0.5, 0)
                    lengths[key] += abs(y2 - y1)
    grid = sorted(x for x, length in lengths.items() if length >= 80.0)
    return texts, grid


def _cad_apply_catalog_stamp_attribs(entity: Any, stamp: dict[str, str]) -> None:
    """Set catalog stamp ATTRIB values and keep AutoCAD 中中 (middle-center)."""
    try:
        attribs = list(entity.GetAttributes())
    except Exception:
        return
    pending: list[tuple[Any, str, Any]] = []
    for attrib in attribs:
        try:
            tag = str(getattr(attrib, "TagString", "") or "").strip()
        except Exception:
            continue
        value = stamp.get(tag) or stamp.get("版本号" if tag == "版本" else tag) or ""
        if not value:
            continue
        align_pt = None
        try:
            align_pt = attrib.TextAlignmentPoint
        except Exception:
            try:
                align_pt = attrib.InsertionPoint
            except Exception:
                align_pt = None
        pending.append((attrib, value, align_pt))
    for attrib, value, align_pt in pending:
        try:
            attrib.TextString = value
        except Exception:
            continue
        try:
            attrib.Alignment = 10  # acAlignmentMiddleCenter
        except Exception:
            pass
        if align_pt is not None:
            try:
                attrib.TextAlignmentPoint = align_pt
            except Exception:
                pass
        try:
            attrib.Update()
        except Exception:
            pass
    try:
        entity.Update()
    except Exception:
        pass


def _fill_catalog_doc_via_cad(doc: Any, rows: list[CatalogRow]) -> int:
    blocks = doc.Blocks
    best_block = None
    best_layout = None
    try:
        block_count = int(blocks.Count)
    except Exception:
        block_count = 0
    for index in range(block_count):
        try:
            block = blocks.Item(index)
            name = str(getattr(block, "Name", "") or "")
        except Exception:
            continue
        if name.startswith("*"):
            continue
        texts, grid = _cad_block_texts_and_grid(block)
        layout = analyze_catalog_table(texts, grid_xs=grid)
        if best_layout is None or len(layout.slots) > len(best_layout.slots):
            best_block = block
            best_layout = layout
    if best_block is None or best_layout is None or len(best_layout.slots) < 5:
        raise RuntimeError("图纸目录图框中未识别到表格序号行。")
    stamp = catalog_stamp_values(rows)
    origin_x = origin_y = 0.0
    block_name = str(getattr(best_block, "Name", "") or "")
    for entity in iter_modelspace(doc):
        if not _name_has(entity, "blockreference", "insert"):
            continue
        try:
            name = str(getattr(entity, "Name", "") or "")
        except Exception:
            name = ""
        if name != block_name:
            continue
        xy = _com_xy(getattr(entity, "InsertionPoint", None))
        if xy is not None:
            origin_x, origin_y = xy
            break
    written = 0
    space = doc.ModelSpace
    for entry in catalog_body_entries(rows, best_layout.ordered_slots(), layout=best_layout):
        try:
            text = space.AddText(
                str(entry["text"]),
                _variant_point(origin_x + float(entry["x"]), origin_y + float(entry["y"])),
                float(entry["height"]),
            )
            try:
                text.ScaleFactor = float(entry["width"])
            except Exception:
                pass
            try:
                text.Color = int(entry.get("color") or 7)
            except Exception:
                pass
            style_name = str(entry.get("style") or best_layout.body_style or "")
            if style_name:
                try:
                    text.StyleName = style_name
                except Exception:
                    pass
            written += 1
        except Exception:
            continue
    for entity in iter_modelspace(doc):
        if not _name_has(entity, "blockreference", "insert"):
            continue
        try:
            name = str(getattr(entity, "Name", "") or "")
        except Exception:
            name = ""
        if name != block_name:
            continue
        _cad_apply_catalog_stamp_attribs(entity, stamp)
    return written, catalog_headers_from_layout(best_layout)


def _catalog_template_path(titleblock_settings: TitleblockSettings | None) -> Path | None:
    if titleblock_settings is None:
        return None
    template = find_catalog_frame_path(titleblock_settings.frame_files)
    if template is None or not template.is_file():
        return None
    return template


def write_catalog_outputs(
    session: CadDwgSession,
    rows: list[CatalogRow],
    output_dir: Path,
    tags: list[str],
    *,
    overwrite: bool,
    logger: LogCallback | None = None,
    titleblock_settings: TitleblockSettings | None = None,
) -> list[Path]:
    if not rows:
        return []
    groups = group_catalog_rows_by_suite(rows)
    written: list[Path] = []
    for key, group in groups:
        stem = catalog_suite_stem(key, multi=len(groups) > 1)
        written.extend(
            _write_catalog_outputs_one(
                session,
                group,
                output_dir,
                tags,
                overwrite=overwrite,
                stem=stem,
                logger=logger,
                titleblock_settings=titleblock_settings,
            )
        )
    if len(groups) > 1:
        _log(logger, f"已按套图编号生成 {len(groups)} 份图纸目录。")
    return written


def _write_catalog_outputs_one(
    session: CadDwgSession,
    rows: list[CatalogRow],
    output_dir: Path,
    tags: list[str],
    *,
    overwrite: bool,
    stem: str,
    logger: LogCallback | None = None,
    titleblock_settings: TitleblockSettings | None = None,
) -> list[Path]:
    rows = sort_catalog_rows(rows)
    csv_path, dwg_path = allocate_catalog_paths(output_dir, overwrite=overwrite, stem=stem)
    sheet_headers = sheet_catalog_headers(titleblock_settings, tags)
    table_headers = sheet_headers
    include_total = False
    written: list[Path] = []
    template = _catalog_template_path(titleblock_settings)
    if template is not None:
        try:
            count, table_headers = session.fill_catalog_template_dwg(template, dwg_path, rows)
            include_total = True
            written.append(dwg_path)
            slots_note = f"，写入 {count} 处表格文字" if count else ""
            _log(
                logger,
                f"已按图框 {template.name} 生成图纸目录：{dwg_path.name}、{csv_path.name}{slots_note}",
            )
        except Exception as exc:
            _log(logger, f"图纸目录 DWG 未能按图框写出，已只写表格目录：{exc}")
            table_headers = sheet_headers
            include_total = False
    write_catalog_csv(
        csv_path,
        rows,
        tags,
        headers=table_headers or sheet_headers,
        include_total=include_total,
    )
    written.insert(0, csv_path)
    if template is None:
        _log(logger, f"外部图框无图纸目录文件，已生成表格目录：{csv_path.name}")
    elif dwg_path not in written:
        _log(logger, f"已生成表格目录：{csv_path.name}")
    return written


def write_catalog_outputs_via_oda(
    rows: list[CatalogRow],
    output_dir: Path,
    tags: list[str],
    *,
    overwrite: bool,
    oda_exe: Path,
    oda_version: str,
    hide_oda_ui: bool = False,
    logger: LogCallback | None = None,
    titleblock_settings: TitleblockSettings | None = None,
) -> list[Path]:
    """CSV always; 图纸目录.dwg only when a catalog titleblock file is present."""
    if not rows:
        return []
    groups = group_catalog_rows_by_suite(rows)
    written: list[Path] = []
    output_dir.mkdir(parents=True, exist_ok=True)
    for key, group in groups:
        stem = catalog_suite_stem(key, multi=len(groups) > 1)
        written.extend(
            _write_catalog_outputs_via_oda_one(
                group,
                output_dir,
                tags,
                overwrite=overwrite,
                stem=stem,
                oda_exe=oda_exe,
                oda_version=oda_version,
                hide_oda_ui=hide_oda_ui,
                logger=logger,
                titleblock_settings=titleblock_settings,
            )
        )
    if len(groups) > 1:
        _log(logger, f"已按套图编号生成 {len(groups)} 份图纸目录。")
    return written


def _write_catalog_outputs_via_oda_one(
    rows: list[CatalogRow],
    output_dir: Path,
    tags: list[str],
    *,
    overwrite: bool,
    stem: str,
    oda_exe: Path,
    oda_version: str,
    hide_oda_ui: bool = False,
    logger: LogCallback | None = None,
    titleblock_settings: TitleblockSettings | None = None,
) -> list[Path]:
    import tempfile

    from jww_to_dwg.dwg_splitter import _convert_single_dxf_to_dwg
    from jww_to_dwg.file_io import copy2_with_retry

    rows = sort_catalog_rows(rows)
    csv_path, dwg_path = allocate_catalog_paths(output_dir, overwrite=overwrite, stem=stem)
    sheet_headers = sheet_catalog_headers(titleblock_settings, tags)
    table_headers = sheet_headers
    include_total = False
    written: list[Path] = []
    template = _catalog_template_path(titleblock_settings)
    if template is not None:
        staging = Path(tempfile.mkdtemp(prefix="jww_catalog_"))
        try:
            dxf_path = staging / f"{stem}.dxf"
            source_dxf = resolve_catalog_template_dxf(
                template,
                oda_exe=oda_exe,
                oda_version=oda_version,
                hide_oda_ui=hide_oda_ui,
            )
            fill_catalog_template_dxf(source_dxf, dxf_path, rows, tags=tags)
            table_headers = catalog_headers_from_dxf(source_dxf) or sheet_headers
            include_total = True
            temp_dwg = _convert_single_dxf_to_dwg(
                dxf_path,
                oda_exe=oda_exe,
                oda_version=oda_version,
                staging=staging / "oda",
                hide_oda_ui=hide_oda_ui,
            )
            if dwg_path.exists():
                dwg_path.unlink()
            copy2_with_retry(temp_dwg, dwg_path)
            written.append(dwg_path)
            _log(
                logger,
                f"已按图框 {template.name} 生成图纸目录：{dwg_path.name}、{csv_path.name}",
            )
        except Exception as exc:
            _log(logger, f"图纸目录 DWG 未能按图框写出，已只写表格目录：{exc}")
            table_headers = sheet_headers
            include_total = False
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    write_catalog_csv(
        csv_path,
        rows,
        tags,
        headers=table_headers or sheet_headers,
        include_total=include_total,
    )
    written.insert(0, csv_path)
    if template is None:
        _log(logger, f"外部图框无图纸目录文件，已生成表格目录：{csv_path.name}")
    elif dwg_path not in written:
        _log(logger, f"已生成表格目录：{csv_path.name}")
    return written


def run_batch_dwg_split_via_cad(
    input_files: list[Path],
    *,
    titleblock_settings: TitleblockSettings,
    split_settings: DwgSplitSettings,
    oda_exe: Path | None = None,
    hide_oda_ui: bool = True,
    logger: LogCallback | None = None,
    progress: ProgressCallback | None = None,
    stage_progress: StageProgressCallback | None = None,
) -> DwgSplitBatchResult:
    batch = DwgSplitBatchResult()
    if not input_files:
        _log(logger, "错误：未选择任何 DWG 文件。")
        return batch
    tolerance = parse_match_tolerance(titleblock_settings.match_tolerance)
    application = str(split_settings.cad_application or "AutoCAD")
    catalog_rows: list[CatalogRow] = []
    with CadDwgSession(
        application=application,
        logger=logger,
        oda_exe=oda_exe,
        hide_oda_ui=hide_oda_ui,
    ) as session:
        frame_files = [str(path).strip() for path in titleblock_settings.frame_files if str(path).strip()]
        templates: list[CadFrameTemplate] = []
        if frame_files:
            if stage_progress:
                stage_progress(0, 0, "正在准备 CAD 图框尺寸...")
            templates = load_templates_for_cad(titleblock_settings, session, logger=logger)
        else:
            _log(logger, "按 DWG 内已有图框识别（不套 CAD 图框模板）。")
        total = len(input_files)
        for current, source in enumerate(input_files, start=1):
            checkpoint()
            if progress:
                progress(current - 1, total, f"正在拆分 {source.name} ({current}/{total})")
            _log(logger, f"[{current}/{total}] {source.name}")
            try:
                item, rows = split_dwg_file_via_cad(
                    source,
                    session=session,
                    templates=templates,
                    settings=split_settings,
                    titleblock_settings=titleblock_settings,
                    match_tolerance=tolerance,
                    logger=logger,
                    stage_progress=stage_progress,
                )
            except JobCancelled:
                _log(logger, "用户已取消，停止后续拆分。")
                raise
            except Exception as exc:
                item = DwgSplitFileResult(source=source, message=str(exc))
                rows = []
                _log(logger, f"!! {source.name} 拆分失败：{exc}")
            catalog_rows.extend(rows)
            batch.file_results.append(item)
            if item.success:
                batch.success_count += 1
                batch.split_file_count += len(item.output_files)
            else:
                batch.failure_count += 1
            if progress:
                progress(current, total, f"已完成 {current}/{total}：{source.name}")
        if split_settings.write_catalog and catalog_rows:
            output_dir = dwg_output_dir_for(input_files[0].parent)
            write_catalog_outputs(
                session,
                catalog_rows,
                output_dir,
                split_settings.selected_naming_tags,
                overwrite=split_settings.overwrite,
                logger=logger,
                titleblock_settings=titleblock_settings,
            )
    if stage_progress:
        stage_progress(0, 0, "")
    return batch


def run_dwg_merge_via_cad(
    input_files: list[Path],
    *,
    titleblock_settings: TitleblockSettings,
    merge_settings: DwgMergeSettings,
    split_settings: DwgSplitSettings | None = None,
    oda_exe: Path | None = None,
    hide_oda_ui: bool = True,
    logger: LogCallback | None = None,
    progress: ProgressCallback | None = None,
    stage_progress: StageProgressCallback | None = None,
):
    from jww_to_dwg.dwg_merger import DwgMergeResult

    result = DwgMergeResult(source_count=len(input_files))
    if not input_files:
        result.message = "未选择任何 DWG 文件。"
        _log(logger, f"错误：{result.message}")
        return result
    validate_dwg_merge_settings(merge_settings)
    layout_mode = merge_settings.normalized_layout()
    per_line = parse_frames_per_line(merge_settings.frames_per_line)
    gap = parse_merge_gap(merge_settings.gap_mm)
    output_dir = resolve_merge_output_dir(input_files, merge_settings)
    output_dir.mkdir(parents=True, exist_ok=True)
    tolerance = parse_match_tolerance(titleblock_settings.match_tolerance)
    number_tags = merge_read_tags(titleblock_settings, split_settings)
    application = str(merge_settings.cad_application or "AutoCAD")
    collected: list[CollectedMergeFrame] = []
    missing_total = 0
    catalog_rows: list[CatalogRow] = []
    with CadDwgSession(
        application=application,
        logger=logger,
        oda_exe=oda_exe,
        hide_oda_ui=hide_oda_ui,
    ) as session:
        frame_files = [str(path).strip() for path in titleblock_settings.frame_files if str(path).strip()]
        templates: list[CadFrameTemplate] = []
        if frame_files:
            templates = load_templates_for_cad(titleblock_settings, session, logger=logger)
        else:
            _log(logger, "按 DWG 内已有图框识别（不套 CAD 图框模板）。")
        target = session.new_document()
        opened_sources: list[tuple[object, bool]] = []
        try:
            total = len(input_files)
            _log(
                logger,
                f"开始 CAD 合成 DWG：{total} 个文件，间距 {gap:g} mm。",
            )
            for current, source in enumerate(input_files, start=1):
                checkpoint()
                if progress:
                    progress(current - 1, total, f"正在读取 {source.name} ({current}/{total})")
                opened = session.find_open_document(source) is None
                doc = session.open_document(source)
                opened_sources.append((doc, opened))
                frames = detect_cad_frame_units(
                    doc,
                    templates,
                    tolerance,
                    titleblock_settings=titleblock_settings,
                )
                if not frames:
                    raise ValueError(
                        f"{source.name} 中未找到与当前图框文件尺寸相符的图框单元。"
                    )
                missing = 0
                for index, frame in enumerate(frames):
                    entities = collect_cad_entities_in_rect(doc, frame.rect)
                    if not entities:
                        continue
                    values = read_cad_frame_naming_values(doc, frame, number_tags, titleblock_settings)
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
                    drawing_name = str(values.get("图名", "") or values.get("图纸名称", "") or "")
                    catalog_rows.append(
                        CatalogRow(
                            source=source,
                            filename=source.name,
                            values=values,
                            width=frame.rect.width,
                            height=frame.rect.height,
                            drawing_number=number,
                            drawing_name=drawing_name,
                        )
                    )
                missing_total += missing
                _log(
                    logger,
                    f"  识别到 {len(frames)} 个图框"
                    + (f"，其中 {missing} 个未读到图号" if missing else ""),
                )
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
            for index, item in enumerate(ordered):
                checkpoint()
                dest_x, dest_y = origins[index]
                dx = dest_x - item.frame.rect.min_x
                dy = dest_y - item.frame.rect.min_y
                imported = session.copy_entities_to_doc(item.doc, item.entities, target, dx, dy)
                _log(
                    logger,
                    f"  {index + 1}. {item.drawing_number or '（无图号）'}  <- {item.source.name} "
                    f"-> ({dest_x:.1f}, {dest_y:.1f})，{imported} 个图元",
                )
            if output_dwg.exists():
                output_dwg.unlink()
            session.save_as(target, output_dwg)
            result.success = True
            result.frame_count = len(ordered)
            result.output_dwg = output_dwg
            result.missing_number_count = missing_total
            result.message = f"已合成 {len(ordered)} 个图框到 {output_dwg}"
            _log(logger, result.message)
            if merge_settings.write_catalog and catalog_rows:
                tags = list(split_settings.selected_naming_tags) if split_settings else number_tags
                write_catalog_outputs(
                    session,
                    catalog_rows,
                    output_dwg.parent,
                    tags,
                    overwrite=merge_settings.overwrite,
                    logger=logger,
                    titleblock_settings=titleblock_settings,
                )
            return result
        finally:
            session.close_document(target)
            for doc, opened in opened_sources:
                if opened:
                    session.close_document(doc)
    return result
