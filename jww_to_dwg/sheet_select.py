from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable

from jww_to_dwg.geometry_settings import JWW_LINE_COLOR_DEFS
from jww_to_dwg.jww_reader import JwwDocument, load_jww_document
from jww_to_dwg.text_encoding import repair_jww_simplified_chinese
from jww_to_dwg.titleblock import (
    CadFrameTemplate,
    TempFrameRect,
    collect_jww_point_xy,
    detect_temp_frame_rects,
    match_cad_frame,
    stamp_pair_local_xy,
    stamp_placement_from_frame,
)
from jww_to_dwg.titleblock_settings import (
    TitleblockSettings,
    WireTarget,
    detect_stamp_text_layout,
    describe_stamp_text_layout,
    parse_match_tolerance,
    parse_optional_jww_pn,
    parse_titleblock_range,
    resolved_wire_links,
    resolved_wire_targets,
    assign_stamp_indexes_for_file_sheets,
    assign_stamp_indexes_for_wire_targets,
    flag_file_stamp_suspects,
    sample_items_from_wire_targets,
    stamp_tag_kind,
    stamp_text_count_mismatch_logs,
)


LogCallback = Callable[[str], None]

A1_WIDTH_MM = 841.0
A1_HEIGHT_MM = 594.0
A1_AREA_MM2 = A1_WIDTH_MM * A1_HEIGHT_MM
STANDARD_A1_FACTORS: dict[tuple[int, int], float] = {
    (1189, 841): 2.0,
    (841, 1189): 2.0,
    (841, 594): 1.0,
    (594, 841): 1.0,
    (594, 420): 0.5,
    (420, 594): 0.5,
    (420, 297): 0.25,
    (297, 420): 0.25,
    (297, 210): 0.125,
    (210, 297): 0.125,
}
NAME_TAGS = ("图纸名称", "图名")
NUMBER_TAGS = ("图号",)
REVISION_TAGS = ("版本号", "版本")
DATE_TAGS = ("日期",)
CATALOG_NAME_MARK = "图纸目录"
CATALOG_A1_FACTOR = 0.25
_DATE_TEXT_RE = re.compile(
    r"^\s*\d{2,4}\s*[.\-/年]\s*\d{1,2}(?:\s*[.\-/月]\s*\d{1,2})?\s*日?\s*$"
)
CORE_DISPLAYED_TAGS = NAME_TAGS + NUMBER_TAGS + REVISION_TAGS


def _sheet_corner_points(entities: list[dict[str, Any]] | None, settings: TitleblockSettings) -> list[tuple[float, float]]:
    try:
        pn = parse_optional_jww_pn(getattr(settings, "pn", "") or "", label="pn（点色）")
    except ValueError:
        pn = None
    return collect_jww_point_xy(entities, pn=pn)


DEFAULT_SHEET_PANEL_HEIGHT = "280"
MIN_SHEET_PANEL_HEIGHT = 140
MAX_SHEET_PANEL_HEIGHT = 720
DEFAULT_SHEET_TREE_HEIGHT = 8
MIN_SHEET_TREE_HEIGHT = 3
MAX_SHEET_TREE_HEIGHT = 40
SHEET_TABLE_COLUMNS = ("sel", "index", "a1")
FIXED_SHEET_COLUMNS = SHEET_TABLE_COLUMNS
SHEET_TABLE_RESERVED_TITLES = {"转换", "序号", "折合A1", "sel", "index", "a1"}
DEFAULT_EXTRA_COLUMN_WIDTH = 130
DEFAULT_SHEET_COLUMN_WIDTHS = {
    "sel": 72,
    "index": 56,
    "a1": 80,
}


class NoSheetsSelected(Exception):
    """Raised when drawing-property conversion has no checked sheets."""


@dataclass
class DrawingSheet:
    index: int
    name: str = ""
    number: str = ""
    revision: str = ""
    a1: float = 0.0
    checked: bool = True
    min_x: float = 0.0
    min_y: float = 0.0
    max_x: float = 0.0
    max_y: float = 0.0
    fields: dict[str, str] = field(default_factory=dict)
    suspect_tags: list[str] = field(default_factory=list)

    @property
    def rect(self) -> TempFrameRect:
        return TempFrameRect(self.min_x, self.min_y, self.max_x, self.max_y)

    def field_value(self, tag: str) -> str:
        return str(self.fields.get(tag, "") or "").strip()

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": int(self.index),
            "name": self.name,
            "number": self.number,
            "revision": self.revision,
            "a1": float(self.a1),
            "checked": bool(self.checked),
            "min_x": float(self.min_x),
            "min_y": float(self.min_y),
            "max_x": float(self.max_x),
            "max_y": float(self.max_y),
            "fields": dict(self.fields),
            "suspect_tags": list(self.suspect_tags),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "DrawingSheet":
        if not isinstance(data, dict):
            return cls(index=1)
        try:
            index = int(data.get("index", 1) or 1)
        except (TypeError, ValueError):
            index = 1
        if index < 1:
            index = 1
        fields: dict[str, str] = {}
        raw_fields = data.get("fields")
        if isinstance(raw_fields, dict):
            for key, value in raw_fields.items():
                tag = str(key or "").strip()
                if tag:
                    fields[tag] = str(value or "").strip()
        suspects: list[str] = []
        raw_suspects = data.get("suspect_tags")
        if isinstance(raw_suspects, list):
            for item in raw_suspects:
                tag = str(item or "").strip()
                if tag and tag not in suspects:
                    suspects.append(tag)
        return cls(
            index=index,
            name=str(data.get("name", "") or ""),
            number=str(data.get("number", "") or ""),
            revision=str(data.get("revision", "") or ""),
            a1=_as_float(data.get("a1"), 0.0),
            checked=bool(data.get("checked", True)),
            min_x=_as_float(data.get("min_x"), 0.0),
            min_y=_as_float(data.get("min_y"), 0.0),
            max_x=_as_float(data.get("max_x"), 0.0),
            max_y=_as_float(data.get("max_y"), 0.0),
            fields=fields,
            suspect_tags=suspects,
        )


@dataclass
class SheetFileState:
    path: str
    sheets: list[DrawingSheet] = field(default_factory=list)
    scroll: float = 0.0
    sort_column: str = "index"
    sort_reverse: bool = False
    message: str = ""
    name: str = ""
    size: int = 0
    mtime_ns: int = 0

    def total_a1(self) -> float:
        return round(sum(item.a1 for item in self.sheets), 4)

    def checked_a1(self) -> float:
        return round(sum(item.a1 for item in self.sheets if item.checked), 4)

    def checked_count(self) -> int:
        return sum(1 for item in self.sheets if item.checked)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "sheets": [item.to_dict() for item in self.sheets],
            "scroll": float(self.scroll),
            "sort_column": self.sort_column,
            "sort_reverse": bool(self.sort_reverse),
            "message": self.message,
            "name": self.name or Path(self.path).name,
            "size": int(self.size),
            "mtime_ns": int(self.mtime_ns),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "SheetFileState":
        if not isinstance(data, dict):
            return cls(path="")
        sheets_raw = data.get("sheets", [])
        sheets: list[DrawingSheet] = []
        if isinstance(sheets_raw, list):
            for item in sheets_raw:
                sheet = DrawingSheet.from_dict(item)
                if sheet.index:
                    sheets.append(sheet)
        try:
            scroll = float(data.get("scroll", 0.0) or 0.0)
        except (TypeError, ValueError):
            scroll = 0.0
        sort_column = str(data.get("sort_column", "") or "index").strip() or "index"
        path = str(data.get("path", "") or "")
        try:
            size = int(data.get("size", 0) or 0)
        except (TypeError, ValueError):
            size = 0
        try:
            mtime_ns = int(data.get("mtime_ns", 0) or 0)
        except (TypeError, ValueError):
            mtime_ns = 0
        return cls(
            path=path,
            sheets=sheets,
            scroll=max(0.0, min(scroll, 1.0)),
            sort_column=sort_column,
            sort_reverse=bool(data.get("sort_reverse", False)),
            message=str(data.get("message", "") or ""),
            name=str(data.get("name", "") or Path(path).name),
            size=max(0, size),
            mtime_ns=max(0, mtime_ns),
        )


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_sheet_panel_height(value: str) -> int:
    text = str(value or "").strip() or DEFAULT_SHEET_PANEL_HEIGHT
    number = int(float(text))
    if number < MIN_SHEET_PANEL_HEIGHT or number > MAX_SHEET_PANEL_HEIGHT:
        raise ValueError(
            f"图纸属性表格高度必须在 {MIN_SHEET_PANEL_HEIGHT} 到 {MAX_SHEET_PANEL_HEIGHT} 像素之间。"
        )
    return number


def parse_sheet_tree_height(value: str | int | None) -> int:
    text = str(value or "").strip() or str(DEFAULT_SHEET_TREE_HEIGHT)
    number = int(float(text))
    if number < MIN_SHEET_TREE_HEIGHT or number > MAX_SHEET_TREE_HEIGHT:
        raise ValueError(
            f"图纸表可见行数必须在 {MIN_SHEET_TREE_HEIGHT} 到 {MAX_SHEET_TREE_HEIGHT} 之间。"
        )
    return number


def apply_file_stamp_suspects(sheets: list[DrawingSheet]) -> list[str]:
    """Mark fields that still disagree with the file-level majority."""
    value_maps: list[dict[str, str]] = []
    for sheet in sheets:
        values = dict(sheet.fields)
        if sheet.number and not any(stamp_tag_kind(tag) == "number" for tag in values):
            values["图号"] = sheet.number
        value_maps.append(values)
    flagged = flag_file_stamp_suspects(value_maps)
    logs: list[str] = []
    for sheet, tags in zip(sheets, flagged):
        sheet.suspect_tags = list(tags)
        if not tags:
            continue
        preview = "、".join(tags[:8])
        label = sheet.number or sheet.name or f"第{sheet.index}张图"
        logs.append(f"{label} 图签与本文件多数不一致：{preview}")
    return logs


def extra_sheet_columns(tags: list[str] | tuple[str, ...] | None) -> list[str]:
    """Catalog extras: skip 图纸名称 / 图号 / 版本号 already in the fallback header."""
    extra: list[str] = []
    seen: set[str] = set(FIXED_SHEET_COLUMNS) | set(SHEET_TABLE_RESERVED_TITLES)
    hidden = set(CORE_DISPLAYED_TAGS)
    for item in tags or []:
        name = str(item or "").strip()
        if not name or name in seen or name in hidden:
            continue
        extra.append(name)
        seen.add(name)
    return extra


def sheet_table_display_tags(
    settings: TitleblockSettings,
    templates: list[CadFrameTemplate] | None = None,
) -> list[str]:
    """Current stamp tag names, in table order. 折合A1 is added by the UI, not here."""
    _ = templates
    names: list[str] = []
    seen: set[str] = set()
    for tag in list(settings.selected_attrib_tags) + list(settings.wire_links or {}):
        name = str(tag).strip()
        if not name or name in seen or name in SHEET_TABLE_RESERVED_TITLES:
            continue
        names.append(name)
        seen.add(name)
    return names


def sheet_table_extra_tags(
    settings: TitleblockSettings,
    templates: list[CadFrameTemplate] | None = None,
) -> list[str]:
    """Same as display tags: the statistics table follows current label names."""
    return sheet_table_display_tags(settings, templates)


def sheet_column_value(sheet: DrawingSheet, column: str) -> str:
    key = str(column or "").strip()
    if key in {"index", "序号"}:
        return str(sheet.index)
    if key in {"a1", "折合A1"}:
        return format_a1(sheet.a1)
    kind = stamp_tag_kind(key)
    if kind == "name":
        return sheet.field_value(key) or sheet.name
    if kind == "number":
        return sheet.field_value(key) or sheet.number
    if kind == "revision":
        return sheet.field_value(key) or sheet.revision
    return sheet.field_value(key)


def normalize_sheet_column_widths(raw: Any) -> dict[str, int]:
    widths = dict(DEFAULT_SHEET_COLUMN_WIDTHS)
    if not isinstance(raw, dict):
        return widths
    for key, value in raw.items():
        name = str(key or "").strip()
        if not name:
            continue
        default = widths.get(name, DEFAULT_EXTRA_COLUMN_WIDTH)
        try:
            number = int(float(value if value not in (None, "") else default))
        except (TypeError, ValueError):
            continue
        widths[name] = max(36, min(number, 800))
    return widths


def source_file_signature(path: str | Path) -> dict[str, Any] | None:
    target = Path(path)
    try:
        stat = target.stat()
    except OSError:
        return None
    if not target.is_file():
        return None
    return {
        "path": str(target),
        "name": target.name,
        "size": int(stat.st_size),
        "mtime_ns": int(getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1_000_000_000))),
    }


def attach_source_signature(state: SheetFileState) -> SheetFileState:
    signature = source_file_signature(state.path)
    if signature is None:
        state.name = Path(state.path).name
        state.size = 0
        state.mtime_ns = 0
        return state
    state.path = str(signature["path"])
    state.name = str(signature["name"])
    state.size = int(signature["size"])
    state.mtime_ns = int(signature["mtime_ns"])
    return state


def sheet_cache_matches_sources(states: list[SheetFileState], paths: list[str]) -> bool:
    if len(states) != len(paths):
        return False
    for state, path in zip(states, paths):
        current = source_file_signature(path)
        if current is None:
            return False
        if str(Path(state.path)).casefold() != str(Path(path)).casefold():
            return False
        saved_name = (state.name or Path(state.path).name).casefold()
        if saved_name != str(current["name"]).casefold():
            return False
        if int(state.size) != int(current["size"]):
            return False
        if int(state.mtime_ns) <= 0 or int(state.mtime_ns) != int(current["mtime_ns"]):
            return False
    return True


def sheet_table_needs_reset(states: list[SheetFileState], paths: list[str]) -> bool:
    """True when the drawing-property table must be cleared for a new/changed file set."""
    current_keys = [str(Path(path)).casefold() for path in paths]
    previous_keys = [str(Path(item.path)).casefold() for item in states]
    had_sheets = any(bool(item.sheets) for item in states)
    if previous_keys == current_keys and not had_sheets:
        return False
    return not sheet_cache_matches_sources(states, paths)


SHEET_TABLE_DWG_PAGES = (
    ("split", "拆分 DWG"),
    ("merge", "合成 DWG"),
    ("print", "打印 PDF"),
)


def resolve_sheet_table_dwg_page(available: list[str], current: str) -> str:
    pages = [str(item).strip() for item in available if str(item).strip()]
    wanted = str(current or "").strip()
    if wanted in pages:
        return wanted
    return pages[0] if pages else "split"


def parse_sheet_file_states(raw: Any) -> list[SheetFileState]:
    states: list[SheetFileState] = []
    if not isinstance(raw, list):
        return states
    seen: set[str] = set()
    for item in raw:
        state = SheetFileState.from_dict(item)
        path = str(Path(state.path)) if state.path else ""
        if not path or path.casefold() in seen:
            continue
        state.path = path
        seen.add(path.casefold())
        states.append(state)
    return states


def format_a1(value: float) -> str:
    text = f"{float(value):.3f}".rstrip("0").rstrip(".")
    return text if text else "0"


def format_sheet_total_summary(state: SheetFileState) -> str:
    if not state.sheets:
        return state.message or "尚未读取图纸属性。"
    total = format_a1(state.total_a1())
    checked = format_a1(state.checked_a1())
    count = state.checked_count()
    summary = f"总计折合A1：{total}（共勾选了{count}张图，小计{checked}A1）"
    suspect_sheets = sum(1 for item in state.sheets if item.suspect_tags)
    suspect_fields = sum(len(item.suspect_tags) for item in state.sheets)
    if suspect_fields:
        summary += f"；有{suspect_sheets}张图共{suspect_fields}处与本文件多数图签不一致，已标黄加粗"
    return summary


def a1_equivalent(width: float, height: float, *, tolerance: float = 5.0) -> float:
    width = abs(float(width))
    height = abs(float(height))
    for (ref_w, ref_h), factor in STANDARD_A1_FACTORS.items():
        if abs(width - ref_w) <= tolerance and abs(height - ref_h) <= tolerance:
            return factor
    area = width * height
    if area <= 0:
        return 0.0
    return round(area / A1_AREA_MM2, 4)


def sort_frame_rects(rects: list[TempFrameRect]) -> list[TempFrameRect]:
    if not rects:
        return []
    items = sorted(rects, key=lambda rect: (-rect.max_y, rect.min_x))
    groups: list[list[TempFrameRect]] = []
    current = [items[0]]
    row_tol = max(items[0].height * 0.5, 1.0)
    for rect in items[1:]:
        if abs(rect.max_y - current[-1].max_y) <= row_tol:
            current.append(rect)
        else:
            groups.append(current)
            current = [rect]
            row_tol = max(rect.height * 0.5, 1.0)
    groups.append(current)
    ordered: list[TempFrameRect] = []
    for group in groups:
        group.sort(key=lambda rect: rect.min_x)
        ordered.extend(group)
    return ordered


def _rect_key(rect: TempFrameRect) -> tuple[float, float, float, float]:
    return (
        round(rect.min_x, 1),
        round(rect.min_y, 1),
        round(rect.max_x, 1),
        round(rect.max_y, 1),
    )


def _text_center(entity: dict[str, Any]) -> tuple[float, float] | None:
    if str(entity.get("type", "")).upper() != "TEXT":
        return None
    try:
        x = float(entity.get("x"))
        y = float(entity.get("y"))
    except (TypeError, ValueError, TypeError):
        return None
    try:
        end_x = float(entity["end_x"])
        end_y = float(entity.get("end_y", y))
        return ((x + end_x) * 0.5, (y + end_y) * 0.5)
    except (KeyError, TypeError, ValueError):
        return (x, y)


def _pick_tag_value(values: dict[str, str], tags: tuple[str, ...]) -> str:
    for tag in tags:
        text = str(values.get(tag, "") or "").strip()
        if text:
            return text
    return ""


def _assign_sheet_texts(
    texts: list[dict[str, Any]],
    *,
    rect: TempFrameRect,
    local_points: dict[str, tuple[float, float]],
    tolerance: float,
) -> dict[str, tuple[dict[str, Any], str]]:
    if not local_points:
        return {}
    candidates: list[tuple[dict[str, Any], tuple[float, float], str]] = []
    for entity in texts:
        point = _text_center(entity)
        if point is None:
            continue
        if not (
            rect.min_x - 2.0 <= point[0] <= rect.max_x + 2.0
            and rect.min_y - 2.0 <= point[1] <= rect.max_y + 2.0
        ):
            continue
        content = repair_jww_simplified_chinese(str(entity.get("content", "") or "")).strip()
        if content:
            candidates.append((entity, point, content))
    pairs: list[tuple[float, str, int, dict[str, Any], str]] = []
    for tag, local in local_points.items():
        world = (rect.min_x + local[0], rect.min_y + local[1])
        for index, (entity, point, content) in enumerate(candidates):
            dist = ((world[0] - point[0]) ** 2 + (world[1] - point[1]) ** 2) ** 0.5
            if dist <= tolerance:
                pairs.append((dist, tag, index, entity, content))
    pairs.sort(key=lambda item: item[0])
    filled: dict[str, tuple[dict[str, Any], str]] = {}
    used_tags: set[str] = set()
    used_texts: set[int] = set()
    for _dist, tag, index, entity, content in pairs:
        if tag in used_tags or index in used_texts:
            continue
        filled[tag] = (entity, content)
        used_tags.add(tag)
        used_texts.add(index)
    return filled


def collect_stamp_text_items(
    texts: list[dict[str, Any]],
    *,
    rect: TempFrameRect,
    range_x: float,
    range_y: float,
    points: list[tuple[float, float]] | None = None,
) -> list[dict[str, Any]]:
    """Stamp-range TEXT entities, top-to-bottom then left-to-right."""
    placement = stamp_placement_from_frame(
        rect, range_x, range_y, points=points, texts=texts
    )
    stamp = placement.search
    ranked: list[tuple[tuple[float, float], dict[str, Any]]] = []
    for entity in texts:
        point = _text_center(entity)
        if point is None:
            continue
        if not (
            stamp.min_x - 2.0 <= point[0] <= stamp.max_x + 2.0
            and stamp.min_y - 2.0 <= point[1] <= stamp.max_y + 2.0
        ):
            continue
        content = repair_jww_simplified_chinese(str(entity.get("content", "") or "")).strip()
        if not content:
            continue
        local_x, local_y = stamp_pair_local_xy(point[0], point[1], placement)
        try:
            start_x = float(entity.get("x"))
            start_y = float(entity.get("y"))
        except (TypeError, ValueError):
            start_x, start_y = point
        try:
            end_x = float(entity["end_x"])
            end_y = float(entity.get("end_y", start_y))
        except (KeyError, TypeError, ValueError):
            end_x, end_y = start_x, start_y
        left_x, left_y = stamp_pair_local_xy(start_x, start_y, placement)
        right_x, right_y = stamp_pair_local_xy(end_x, end_y, placement)
        ranked.append(((-round(local_y, 2), round(local_x, 2)), {
            "content": content,
            "x": point[0],
            "y": point[1],
            "local_x": local_x,
            "local_y": local_y,
            "local_left": min(left_x, right_x),
            "local_right": max(left_x, right_x),
            "local_bottom": min(left_y, right_y),
            "local_top": max(left_y, right_y),
            "entity": entity,
        }))
    ranked.sort(key=lambda item: item[0])
    return [item[1] for item in ranked]


def _snapshot_pen_hex(entity: dict[str, Any] | None = None, pen: int | None = None) -> str:
    """JWW screen pens on white paper: light pens become dark so the crop stays visible."""
    value = pen
    if value is None and entity is not None:
        raw = entity.get("pen_color")
        if raw is None and isinstance(entity.get("base"), dict):
            raw = entity["base"].get("pen_color")
        try:
            value = int(raw)
        except (TypeError, ValueError):
            value = None
    swatch = "#222222"
    if value is not None:
        for item in JWW_LINE_COLOR_DEFS:
            if str(item.get("id", "")) == str(value):
                swatch = str(item.get("swatch", swatch) or swatch)
                break
    text = swatch.lstrip("#")
    if len(text) != 6:
        return "#222222"
    red, green, blue = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    if (red + green + blue) / 3.0 > 168:
        return f"#{max(red // 3, 18):02X}{max(green // 3, 18):02X}{max(blue // 3, 18):02X}"
    return swatch


def _segment_hits_stamp(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    stamp: TempFrameRect,
    *,
    margin: float = 2.0,
) -> bool:
    min_x = stamp.min_x - margin
    max_x = stamp.max_x + margin
    min_y = stamp.min_y - margin
    max_y = stamp.max_y + margin
    if (min_x <= x1 <= max_x and min_y <= y1 <= max_y) or (
        min_x <= x2 <= max_x and min_y <= y2 <= max_y
    ):
        return True
    if max(x1, x2) < min_x or min(x1, x2) > max_x or max(y1, y2) < min_y or min(y1, y2) > max_y:
        return False
    return True


def collect_jww_stamp_primitives(
    entities: list[dict[str, Any]],
    *,
    rect: TempFrameRect,
    range_x: float,
    range_y: float,
    points: list[tuple[float, float]] | None = None,
) -> list[dict[str, Any]]:
    """Stamp-range JWW lines/cells in unrotated local millimetres."""
    texts = [entity for entity in entities if str(entity.get("type", "")).upper() == "TEXT"]
    placement = stamp_placement_from_frame(
        rect, range_x, range_y, points=points, texts=texts
    )
    stamp = placement.search
    primitives: list[dict[str, Any]] = []

    def to_local(x: float, y: float) -> tuple[float, float]:
        return stamp_pair_local_xy(x, y, placement)

    def add_line(
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        color: str,
        width: float = 0.0,
    ) -> None:
        if not _segment_hits_stamp(x1, y1, x2, y2, stamp):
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
                "width": width,
            }
        )

    for entity in entities:
        kind = str(entity.get("type", "")).upper()
        color = _snapshot_pen_hex(entity)
        try:
            width = abs(float(entity.get("constant_width", 0.0) or 0.0))
        except (TypeError, ValueError):
            width = 0.0
        try:
            if kind == "LINE":
                add_line(
                    float(entity.get("x1", entity.get("start_x"))),
                    float(entity.get("y1", entity.get("start_y"))),
                    float(entity.get("x2", entity.get("end_x"))),
                    float(entity.get("y2", entity.get("end_y"))),
                    color=color,
                    width=width,
                )
            elif kind == "LWPOLYLINE":
                pts = [
                    (float(point["x"]), float(point["y"]))
                    for point in entity.get("points", [])
                    if isinstance(point, dict) and "x" in point and "y" in point
                ]
                for index in range(len(pts) - 1):
                    add_line(
                        pts[index][0],
                        pts[index][1],
                        pts[index + 1][0],
                        pts[index + 1][1],
                        color=color,
                        width=width,
                    )
                if bool(entity.get("closed")) and len(pts) >= 2:
                    add_line(pts[-1][0], pts[-1][1], pts[0][0], pts[0][1], color=color, width=width)
            elif kind == "CIRCLE":
                cx = float(entity["center_x"])
                cy = float(entity["center_y"])
                radius = abs(float(entity["radius"]))
                if _segment_hits_stamp(cx - radius, cy, cx + radius, cy, stamp, margin=radius):
                    local = to_local(cx, cy)
                    primitives.append(
                        {"type": "circle", "x": local[0], "y": local[1], "r": radius, "color": color}
                    )
            elif kind == "ARC":
                cx = float(entity["center_x"])
                cy = float(entity["center_y"])
                radius = abs(float(entity["radius"]))
                start = float(entity["start_angle"])
                end = float(entity["end_angle"])
                span = end - start
                while span <= 0.0:
                    span += 360.0
                steps = max(8, int(span / 8.0))
                poly: list[tuple[float, float]] = []
                hits = False
                for step in range(steps + 1):
                    angle = math.radians(start + span * step / steps)
                    wx = cx + radius * math.cos(angle)
                    wy = cy + radius * math.sin(angle)
                    if stamp.min_x - radius <= wx <= stamp.max_x + radius and (
                        stamp.min_y - radius <= wy <= stamp.max_y + radius
                    ):
                        hits = True
                    poly.append(to_local(wx, wy))
                if hits and len(poly) >= 2:
                    primitives.append({"type": "poly", "points": poly, "color": color})
            elif kind == "SOLID":
                pts = [
                    (float(entity["x1"]), float(entity["y1"])),
                    (float(entity["x2"]), float(entity["y2"])),
                    (float(entity["x3"]), float(entity["y3"])),
                    (float(entity["x4"]), float(entity["y4"])),
                ]
                if any(_segment_hits_stamp(x, y, x, y, stamp) for x, y in pts):
                    primitives.append(
                        {"type": "fill", "points": [to_local(x, y) for x, y in pts], "color": color}
                    )
            elif kind == "FILLED_POLYGON":
                pts = [
                    (float(point["x"]), float(point["y"]))
                    for point in entity.get("points", [])
                    if isinstance(point, dict) and "x" in point and "y" in point
                ]
                if len(pts) >= 3 and any(_segment_hits_stamp(x, y, x, y, stamp) for x, y in pts):
                    primitives.append(
                        {"type": "fill", "points": [to_local(x, y) for x, y in pts], "color": color}
                    )
            elif kind == "TEXT":
                content = repair_jww_simplified_chinese(str(entity.get("content", "") or "")).strip()
                if not content:
                    continue
                insert_x = float(entity.get("x", entity.get("start_x")))
                insert_y = float(entity.get("y", entity.get("start_y")))
                if not _segment_hits_stamp(insert_x, insert_y, insert_x, insert_y, stamp, margin=8.0):
                    center = _text_center(entity)
                    if center is None or not _segment_hits_stamp(
                        center[0], center[1], center[0], center[1], stamp, margin=8.0
                    ):
                        continue
                try:
                    text_height = float(entity.get("height", entity.get("size_y", 2.5)) or 2.5)
                except (TypeError, ValueError):
                    text_height = 2.5
                try:
                    rotation = float(entity.get("rotation", 0.0) or 0.0)
                except (TypeError, ValueError):
                    rotation = 0.0
                if placement.rotated:
                    rotation += 90.0
                local = to_local(insert_x, insert_y)
                primitives.append(
                    {
                        "type": "text",
                        "x": local[0],
                        "y": local[1],
                        "content": content,
                        "height": max(text_height, 0.5),
                        "rotation": rotation,
                        "anchor": "sw",
                        "color": color,
                    }
                )
        except (KeyError, TypeError, ValueError):
            continue
        if len(primitives) >= 4000:
            break
    return primitives


def scan_jww_stamp_texts(
    paths: list[str | Path],
    settings: TitleblockSettings,
    *,
    on_step: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Collect stamp texts for every detected sheet in the given JWW files."""
    try:
        range_x = parse_titleblock_range(settings.range_x, label="图签范围 X")
        range_y = parse_titleblock_range(settings.range_y, label="图签范围 Y")
    except ValueError:
        range_x, range_y = 190.0, 80.0
    rows: list[dict[str, Any]] = []
    for path in paths:
        source = Path(path)
        if on_step:
            on_step(f"正在检查图签文字：{source.name}")
        document = load_jww_document(source)
        rects, _line_count = detect_temp_frame_rects(
            document.entities,
            settings,
            raw_entities=document.raw_entities,
        )
        rects = sort_frame_rects(rects)
        texts = [entity for entity in document.entities if str(entity.get("type", "")).upper() == "TEXT"]
        points = _sheet_corner_points(document.entities, settings)
        for index, rect in enumerate(rects, start=1):
            items = collect_stamp_text_items(
                texts, rect=rect, range_x=range_x, range_y=range_y, points=points
            )
            rows.append(
                {
                    "path": str(source),
                    "index": index,
                    "label": f"{source.name} 第{index}张图",
                    "count": len(items),
                    "items": items,
                }
            )
    return rows


def pick_representative_stamp_texts(
    paths: list[str | Path],
    settings: TitleblockSettings,
    *,
    on_step: Callable[[str], None] | None = None,
) -> dict[str, Any] | None:
    """First sheet that has stamp-range text; crop is a true geometry snapshot."""
    try:
        range_x = parse_titleblock_range(settings.range_x, label="图签范围 X")
        range_y = parse_titleblock_range(settings.range_y, label="图签范围 Y")
    except ValueError:
        range_x, range_y = 190.0, 80.0
    for path in paths:
        source = Path(path)
        if on_step:
            on_step(f"正在读取图签快照：{source.name}")
        document = load_jww_document(source)
        rects, _line_count = detect_temp_frame_rects(
            document.entities,
            settings,
            raw_entities=document.raw_entities,
        )
        rects = sort_frame_rects(rects)
        texts = [entity for entity in document.entities if str(entity.get("type", "")).upper() == "TEXT"]
        points = _sheet_corner_points(document.entities, settings)
        for index, rect in enumerate(rects, start=1):
            items = collect_stamp_text_items(
                texts, rect=rect, range_x=range_x, range_y=range_y, points=points
            )
            if not items:
                continue
            return {
                "path": str(source),
                "index": index,
                "label": f"{source.name} 第{index}张图",
                "count": len(items),
                "items": items,
                "primitives": collect_jww_stamp_primitives(
                    document.entities,
                    rect=rect,
                    range_x=range_x,
                    range_y=range_y,
                    points=points,
                ),
            }
    return None


def majority_stamp_text_count(named_counts: list[tuple[str, int]]) -> int | None:
    if not named_counts:
        return None
    tallies: dict[int, int] = {}
    for _name, count in named_counts:
        value = int(count)
        tallies[value] = tallies.get(value, 0) + 1
    return max(tallies, key=lambda value: (tallies[value], -value))


def match_sheet_properties_by_wire(
    items: list[dict[str, Any]],
    links: dict[str, int] | dict[str, Any],
    *,
    targets: dict[str, Any] | None = None,
    sample_items: list[dict[str, Any]] | None = None,
    tolerance: float | None = None,
) -> dict[str, str]:
    _ = tolerance
    values: dict[str, str] = {}
    resolved: dict[str, WireTarget] = {}
    if targets:
        resolved = dict(targets)
    else:
        for tag, index in links.items():
            try:
                resolved[str(tag)] = WireTarget(index=int(index), text="", x=None, y=None)
            except (TypeError, ValueError):
                continue
    assigned = assign_stamp_indexes_for_wire_targets(
        items,
        resolved,
        sample_items=sample_items,
    )
    for tag, index in assigned.items():
        content = str(items[index].get("content", "") or "").strip()
        if content:
            values[str(tag)] = content
    return values


def match_sheet_properties(
    texts: list[dict[str, Any]],
    *,
    rect: TempFrameRect,
    local_points: dict[str, tuple[float, float]],
    tolerance: float,
) -> dict[str, str]:
    assigned = _assign_sheet_texts(
        texts,
        rect=rect,
        local_points=local_points,
        tolerance=tolerance,
    )
    return {tag: content for tag, (_entity, content) in assigned.items()}


def format_year_month(when: date | None = None) -> str:
    """Current year and month, for example 2026.10."""
    current = when or date.today()
    return f"{current.year}.{current.month}"


def _looks_like_date_text(content: str) -> bool:
    return _DATE_TEXT_RE.match(str(content or "").strip()) is not None


def _bottom_right_date_entity(
    texts: list[dict[str, Any]],
    rect: TempFrameRect,
    settings: TitleblockSettings,
    *,
    points: list[tuple[float, float]] | None = None,
) -> dict[str, Any] | None:
    from jww_to_dwg.titleblock_settings import parse_titleblock_range

    try:
        range_x = parse_titleblock_range(settings.range_x, label="图签范围 X")
        range_y = parse_titleblock_range(settings.range_y, label="图签范围 Y")
    except ValueError:
        range_x, range_y = 190.0, 80.0
    placement = stamp_placement_from_frame(
        rect, range_x, range_y, points=points, texts=texts
    )
    stamp = placement.search
    if placement.rotated:
        anchor = (stamp.min_x, stamp.min_y)
    else:
        anchor = (stamp.max_x, stamp.min_y)
    best: dict[str, Any] | None = None
    best_score: float | None = None
    for entity in texts:
        point = _text_center(entity)
        if point is None or not _point_in_rect(point, stamp, margin=2.0):
            continue
        content = repair_jww_simplified_chinese(str(entity.get("content", "") or "")).strip()
        if not _looks_like_date_text(content):
            continue
        score = (anchor[0] - point[0]) ** 2 + (anchor[1] - point[1]) ** 2
        if best_score is None or score < best_score:
            best = entity
            best_score = score
    return best


def update_drawing_catalog_dates(
    entities: list[dict[str, Any]],
    rects: list[TempFrameRect],
    settings: TitleblockSettings,
    *,
    templates: list[CadFrameTemplate] | None = None,
    when: date | None = None,
) -> int:
    """Rewrite the bottom-right date on 0.25 A1 sheets named as a drawing catalog."""
    if not rects:
        return 0
    try:
        size_tol = parse_match_tolerance(settings.match_tolerance)
    except ValueError:
        size_tol = 2.0
    try:
        range_x = parse_titleblock_range(settings.range_x, label="图签范围 X")
        range_y = parse_titleblock_range(settings.range_y, label="图签范围 Y")
    except ValueError:
        range_x, range_y = 190.0, 80.0
    year_month = format_year_month(when)
    texts = [entity for entity in entities if str(entity.get("type", "")).upper() == "TEXT"]
    points = _sheet_corner_points(entities, settings)
    _ = templates
    wire_links = resolved_wire_links(settings)
    wire_targets = resolved_wire_targets(settings)
    changed = 0
    for rect in rects:
        if not math.isclose(
            a1_equivalent(rect.width, rect.height, tolerance=max(size_tol, 5.0)),
            CATALOG_A1_FACTOR,
            abs_tol=1e-6,
        ):
            continue
        items = collect_stamp_text_items(
            texts, rect=rect, range_x=range_x, range_y=range_y, points=points
        )
        assigned = assign_stamp_indexes_for_wire_targets(
            items,
            wire_targets or {
                tag: WireTarget(index=index, text="", x=None, y=None)
                for tag, index in wire_links.items()
            },
            sample_items=getattr(settings, "wire_stamp_items", None),
        )
        values = {
            tag: str(items[index].get("content", "") or "").strip()
            for tag, index in assigned.items()
            if 0 <= index < len(items)
        }
        name = _pick_tag_value(values, NAME_TAGS)
        if CATALOG_NAME_MARK not in name:
            continue
        date_entity: dict[str, Any] | None = None
        for tag in DATE_TAGS:
            index = assigned.get(tag)
            if index is None or index < 0 or index >= len(items):
                continue
            entity = items[index].get("entity")
            if isinstance(entity, dict):
                date_entity = entity
                break
        if date_entity is None:
            date_entity = _bottom_right_date_entity(texts, rect, settings, points=points)
        if date_entity is None:
            continue
        if str(date_entity.get("content", "") or "") == year_month:
            continue
        date_entity["content"] = year_month
        changed += 1
    return changed


def _point_on_circle(cx: float, cy: float, radius: float, degrees: float) -> tuple[float, float]:
    angle = math.radians(degrees)
    return (cx + radius * math.cos(angle), cy + radius * math.sin(angle))


def _arc_visible_points(entity: dict[str, Any]) -> list[tuple[float, float]]:
    """Sample the visible ARC, not the geometric center (often outside the sheet)."""
    try:
        cx = float(entity["center_x"])
        cy = float(entity["center_y"])
        radius = abs(float(entity["radius"]))
    except (KeyError, TypeError, ValueError):
        return []
    try:
        start = float(entity["start_angle"])
        end = float(entity["end_angle"])
    except (KeyError, TypeError, ValueError):
        return [(cx, cy)]
    sweep = (end - start) % 360.0
    if sweep < 1e-6:
        sweep = 360.0
    steps = 4
    return [_point_on_circle(cx, cy, radius, start + sweep * (index / steps)) for index in range(steps + 1)]


def _entity_points(entity: dict[str, Any]) -> list[tuple[float, float]]:
    entity_type = str(entity.get("type", "")).upper()
    points: list[tuple[float, float]] = []

    def add(x_key: str, y_key: str) -> None:
        try:
            points.append((float(entity[x_key]), float(entity[y_key])))
        except (KeyError, TypeError, ValueError):
            return

    if entity_type == "LINE":
        add("x1", "y1")
        add("x2", "y2")
        return points
    if entity_type == "TEXT":
        center = _text_center(entity)
        return [center] if center is not None else []
    if entity_type in {"POINT", "SOLID_DISK"}:
        add("x", "y")
        return points
    if entity_type == "ARC" and not bool(entity.get("is_full_circle")):
        return _arc_visible_points(entity)
    if entity_type in {"CIRCLE", "ARC", "ELLIPSE"}:
        add("center_x", "center_y")
        return points
    if entity_type == "SOLID":
        add("x1", "y1")
        add("x2", "y2")
        add("x3", "y3")
        add("x4", "y4")
        return points
    if entity_type in {"LWPOLYLINE", "FILLED_POLYGON"}:
        for item in entity.get("points", []) or []:
            if not isinstance(item, dict):
                continue
            try:
                points.append((float(item["x"]), float(item["y"])))
            except (KeyError, TypeError, ValueError):
                continue
        return points
    add("x", "y")
    add("x1", "y1")
    return points


def entity_representative_point(entity: dict[str, Any]) -> tuple[float, float] | None:
    points = _entity_points(entity)
    if not points:
        return None
    xs = [item[0] for item in points]
    ys = [item[1] for item in points]
    return (sum(xs) / len(xs), sum(ys) / len(ys))


def _point_in_rect(point: tuple[float, float], rect: TempFrameRect, *, margin: float = 1.0) -> bool:
    x, y = point
    return (
        rect.min_x - margin <= x <= rect.max_x + margin
        and rect.min_y - margin <= y <= rect.max_y + margin
    )


def smallest_containing_rect(
    point: tuple[float, float],
    rects: list[TempFrameRect],
    *,
    margin: float = 1.0,
) -> TempFrameRect | None:
    containing = [rect for rect in rects if _point_in_rect(point, rect, margin=margin)]
    if not containing:
        return None
    containing.sort(key=lambda rect: (rect.width * rect.height, rect.width, rect.height))
    return containing[0]


def filter_entities_by_selected_sheets(
    entities: list[dict[str, Any]],
    all_rects: list[TempFrameRect],
    selected_rects: list[TempFrameRect],
    *,
    keep_outside: bool = True,
) -> tuple[list[dict[str, Any]], int]:
    if not all_rects:
        return list(entities), 0
    selected_keys = {_rect_key(rect) for rect in selected_rects}
    kept: list[dict[str, Any]] = []
    removed = 0
    for entity in entities:
        points = _entity_points(entity)
        if not points:
            kept.append(entity)
            continue
        selected_hit = False
        any_hit = False
        for point in points:
            owner = smallest_containing_rect(point, all_rects)
            if owner is None:
                continue
            any_hit = True
            if _rect_key(owner) in selected_keys:
                selected_hit = True
                break
        if selected_hit:
            kept.append(entity)
        elif any_hit:
            removed += 1
        elif keep_outside:
            kept.append(entity)
        else:
            removed += 1
    return kept, removed


def natural_sort_key(text: str) -> tuple[Any, ...]:
    """Sort mixed text so numeric runs compare by value: 9 before 10."""
    parts = re.split(r"(\d+)", str(text or ""))
    key: list[Any] = []
    for part in parts:
        if not part:
            continue
        if part.isdigit():
            key.append((1, int(part)))
        else:
            key.append((0, part.casefold()))
    return tuple(key)


def sort_drawing_sheets(
    sheets: list[DrawingSheet],
    column: str,
    reverse: bool = False,
) -> list[DrawingSheet]:
    key = str(column or "index").strip() or "index"

    def item_key(sheet: DrawingSheet) -> tuple[Any, ...]:
        if key == "sel":
            return (0 if sheet.checked else 1, sheet.index)
        if key == "index":
            return (sheet.index,)
        if key == "a1":
            return (sheet.a1, sheet.index)
        kind = stamp_tag_kind(key)
        if key == "number" or kind == "number":
            return (natural_sort_key(sheet.number or sheet.field_value(key)), sheet.index)
        if key == "revision" or kind == "revision":
            return ((sheet.revision or sheet.field_value(key)).casefold(), sheet.index)
        if key == "name" or kind == "name":
            return ((sheet.name or sheet.field_value(key)).casefold(), sheet.index)
        return (natural_sort_key(sheet.field_value(key)), sheet.index)

    return sorted(sheets, key=item_key, reverse=bool(reverse))


def restore_checked_state(
    detected: list[DrawingSheet],
    saved: list[DrawingSheet] | None,
) -> list[DrawingSheet]:
    if not saved:
        return detected
    by_rect = {_rect_key(item.rect): item for item in saved}
    by_number: dict[str, DrawingSheet] = {}
    for item in saved:
        number = item.number.strip()
        if number and number not in by_number:
            by_number[number] = item
    used: set[int] = set()
    restored: list[DrawingSheet] = []
    for index, sheet in enumerate(detected):
        match = by_rect.get(_rect_key(sheet.rect))
        if match is None and sheet.number.strip():
            candidate = by_number.get(sheet.number.strip())
            if candidate is not None and id(candidate) not in used:
                match = candidate
        if match is None and index < len(saved):
            match = saved[index]
        if match is not None:
            sheet.checked = bool(match.checked)
            used.add(id(match))
        restored.append(sheet)
    return restored


def _direct_template_match(
    rect: TempFrameRect,
    templates: list[CadFrameTemplate],
    tolerance: float,
) -> CadFrameTemplate | None:
    template = match_cad_frame(rect, templates, tolerance)
    if template is None:
        return None
    if abs(rect.width - template.width) <= tolerance and abs(rect.height - template.height) <= tolerance:
        return template
    return None


def parse_drawing_sheets_from_document(
    document: JwwDocument,
    settings: TitleblockSettings,
    *,
    templates: list[CadFrameTemplate] | None = None,
    tag_points_by_template: dict[Path, dict[str, tuple[float, float]]] | None = None,
    on_step: Callable[[str], None] | None = None,
) -> tuple[list[DrawingSheet], str]:
    if on_step:
        on_step("正在识别图纸图框...")
    rects, line_count = detect_temp_frame_rects(
        document.entities,
        settings,
        raw_entities=document.raw_entities,
    )
    rects = sort_frame_rects(rects)
    if not rects:
        if line_count:
            return [], f"找到临时图框线 {line_count} 条，但未能围成矩形。"
        return [], "未找到用户指定的临时图框线。"
    try:
        size_tol = parse_match_tolerance(settings.match_tolerance)
    except ValueError:
        size_tol = 2.0
    texts = [entity for entity in document.entities if str(entity.get("type", "")).upper() == "TEXT"]
    points = _sheet_corner_points(document.entities, settings)
    _ = templates
    _ = tag_points_by_template
    sheets: list[DrawingSheet] = []
    try:
        range_x = parse_titleblock_range(settings.range_x, label="图签范围 X")
        range_y = parse_titleblock_range(settings.range_y, label="图签范围 Y")
    except ValueError:
        range_x, range_y = 190.0, 80.0
    wire_links = resolved_wire_links(settings)
    wire_targets = resolved_wire_targets(settings)
    if not wire_targets and wire_links:
        wire_targets = {
            tag: WireTarget(index=index, text="", x=None, y=None)
            for tag, index in wire_links.items()
        }
    item_rows = [
        collect_stamp_text_items(
            texts, rect=rect, range_x=range_x, range_y=range_y, points=points
        )
        for rect in rects
    ]
    assigned_rows: list[dict[str, int]] = [{} for _ in item_rows]
    hint_logs: list[str] = []
    if wire_targets:
        assigned_rows, hint_logs = assign_stamp_indexes_for_file_sheets(
            item_rows,
            wire_targets,
            sample_items=getattr(settings, "wire_stamp_items", None),
        )
    for index, rect in enumerate(rects, start=1):
        items = item_rows[index - 1]
        assigned = assigned_rows[index - 1]
        values = {
            tag: str(items[item_index].get("content", "") or "").strip()
            for tag, item_index in assigned.items()
            if 0 <= item_index < len(items) and str(items[item_index].get("content", "") or "").strip()
        }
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
    suspect_logs = apply_file_stamp_suspects(sheets)
    if on_step:
        for line in hint_logs + suspect_logs:
            on_step(line)
    return sheets, f"已解析 {len(sheets)} 张图纸。"


def parse_drawing_sheets_from_file(
    path: str | Path,
    settings: TitleblockSettings,
    *,
    templates: list[CadFrameTemplate] | None = None,
    tag_points_by_template: dict[Path, dict[str, tuple[float, float]]] | None = None,
    logger: LogCallback | None = None,
    on_step: Callable[[str], None] | None = None,
) -> tuple[list[DrawingSheet], str]:
    document = load_jww_document(path, logger=logger, on_step=on_step)
    sheets, message = parse_drawing_sheets_from_document(
        document,
        settings,
        templates=templates,
        tag_points_by_template=tag_points_by_template,
        on_step=on_step,
    )
    if logger and (resolved_wire_targets(settings) or resolved_wire_links(settings)):
        try:
            range_x = parse_titleblock_range(settings.range_x, label="图签范围 X")
            range_y = parse_titleblock_range(settings.range_y, label="图签范围 Y")
        except ValueError:
            range_x, range_y = 190.0, 80.0
        texts = [entity for entity in document.entities if str(entity.get("type", "")).upper() == "TEXT"]
        points = _sheet_corner_points(document.entities, settings)
        counts: list[tuple[str, int]] = []
        for sheet in sheets:
            items = collect_stamp_text_items(
                texts, rect=sheet.rect, range_x=range_x, range_y=range_y, points=points
            )
            label = sheet.number or sheet.name or f"第{sheet.index}张图"
            counts.append((f"{Path(path).name} {label}", len(items)))
        ref = None
        count_text = str(getattr(settings, "wire_text_count", "") or "").strip()
        if count_text:
            try:
                ref = int(count_text)
            except ValueError:
                ref = None
        sample = list(getattr(settings, "wire_stamp_items", []) or [])
        if not sample:
            sample = sample_items_from_wire_targets(resolved_wire_targets(settings))
        layout = detect_stamp_text_layout(sample)
        logger(describe_stamp_text_layout(layout, len(sample) if sample else (ref or 0)))
        for line in stamp_text_count_mismatch_logs(counts, reference=ref):
            logger(line)
    return sheets, message


def selected_rects_for_source(
    source: Path,
    settings: TitleblockSettings,
    detected: list[TempFrameRect],
) -> list[TempFrameRect] | None:
    if not getattr(settings, "select_by_drawing_props", False):
        return None
    if not detected:
        return None
    target = str(Path(source))
    saved: list[DrawingSheet] = []
    for state in getattr(settings, "sheet_files", []) or []:
        if str(Path(state.path)) == target or str(state.path).casefold() == target.casefold():
            saved = list(state.sheets)
            break
    if not saved:
        return None
    detected_sheets = [
        DrawingSheet(
            index=index,
            min_x=rect.min_x,
            min_y=rect.min_y,
            max_x=rect.max_x,
            max_y=rect.max_y,
        )
        for index, rect in enumerate(sort_frame_rects(detected), start=1)
    ]
    restored = restore_checked_state(detected_sheets, saved)
    return [item.rect for item in restored if item.checked]


def sheet_state_for_path(states: list[SheetFileState], path: str) -> SheetFileState | None:
    target = str(Path(path)).casefold()
    for state in states:
        if str(Path(state.path)).casefold() == target:
            return state
    return None
