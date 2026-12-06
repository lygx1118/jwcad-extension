"""Drawing-list (图纸目录) CSV/DWG writer for split and merge.

If the titleblock file list contains a DWG whose name includes「图纸目录」,
the catalog drawing is filled from that template's table and stamp, and CSV
uses the same columns. Otherwise only a CSV table is written, using the
sheet-select grid columns.
"""

from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Sequence

from jww_to_dwg.sheet_select import (
    CATALOG_NAME_MARK,
    a1_equivalent,
    extra_sheet_columns,
    format_a1,
    format_year_month,
    natural_sort_key,
    sheet_table_extra_tags,
)
from jww_to_dwg.titleblock_settings import stamp_serial_prefix, stamp_tag_kind

CAD_CATALOG_NAME = "图纸目录"

FIXED_CATALOG_COLUMNS = ("序号", "图纸名称", "图号", "版本号", "折合A1")

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_SERIAL_RE = re.compile(r"^\d{1,3}$")
_SPACE_RE = re.compile(r"\s+")

_HEADER_EXACT = {
    "序号": "序号",
    "图纸名称": "图纸名称",
    "图名": "图纸名称",
    "图号": "图号",
    "图纸编号": "图号",
    "版本号": "版本号",
    "版本": "版本号",
    "折合A1": "折合A1",
    "折合a1": "折合A1",
    "备注": "备注",
    "图纸张数": "张数",
    "张数": "张数",
}


@dataclass
class CatalogText:
    x: float
    y: float
    height: float
    content: str
    style: str = "Standard"
    layer: str = "0"
    width: float = 0.7


# Default cell geometry used when a scheme's 图纸目录 is an empty table.
# 中冶北方等方案的目录图结构类似：序号下移 1.5 mm 作基线，名称 5 / 图号 3.5 / 其余 4，宽高比 0.7。
# 字体、样式取当前方案目录图里已有的文字样式，不写死某一套 SHX。
CATALOG_BODY_WIDTH = 0.7
CATALOG_BODY_Y_SHIFT = -1.5
CATALOG_BODY_COLOR = 7  # ACI white
CATALOG_TOTAL_SKIP_ROWS = 2
CATALOG_FIELD_TEXT = {
    "图纸名称": {"height": 5.0, "pad": 5.0},
    "图号": {"height": 3.5, "pad": 2.0},
    "张数": {"height": 4.0, "pad": 4.0},
    "折合A1": {"height": 4.0, "pad": 1.0},
    "版本号": {"height": 4.0, "pad": 4.0},
    "备注": {"height": 4.0, "pad": 2.0},
}


def format_catalog_a1(value: float) -> str:
    """Match the standard catalog: 1.0 / 0.5 / 0.25 / 4.75."""
    number = float(value)
    if abs(number - round(number)) < 1e-9:
        return f"{int(round(number))}.0"
    return format_a1(number)


def catalog_field_text_spec(field: str) -> dict[str, float]:
    return dict(CATALOG_FIELD_TEXT.get(field, {"height": 4.0, "pad": 2.0}))


@dataclass
class CatalogColumn:
    field: str
    x: float
    width: float = 40.0
    header: str = ""
    height: float = 4.0
    width_factor: float = CATALOG_BODY_WIDTH
    style: str = ""


@dataclass
class CatalogSlot:
    serial: int
    y: float
    height: float
    columns: tuple[CatalogColumn, ...]
    style: str = "Standard"
    layer: str = "0"


@dataclass
class CatalogLayout:
    slots: list[CatalogSlot] = field(default_factory=list)
    block_name: str = ""
    body_style: str = ""
    body_width: float = CATALOG_BODY_WIDTH
    body_y_shift: float = CATALOG_BODY_Y_SHIFT

    def ordered_slots(self) -> list[CatalogSlot]:
        return sorted(self.slots, key=lambda item: item.serial)


def find_catalog_frame_path(frame_files: Sequence[Any] | None) -> Path | None:
    """Pick the titleblock DWG/DXF whose filename is the drawing catalog."""
    hits: list[Path] = []
    for raw in frame_files or []:
        path = Path(str(raw).strip())
        if not path.name:
            continue
        if CATALOG_NAME_MARK not in path.stem:
            continue
        hits.append(path)
    if not hits:
        return None
    preferred = [path for path in hits if "总图纸目录" not in path.stem]
    pool = preferred or hits
    pool.sort(key=lambda path: (len(path.stem), path.stem.casefold()))
    return pool[0]


def catalog_read_tags(naming_tags: Sequence[str] | None = None) -> list[str]:
    """Tags to read from each frame so catalog columns can be filled."""
    tags: list[str] = []
    seen: set[str] = set()
    for name in list(naming_tags or []) + list(fallback_catalog_headers(naming_tags)) + [
        "图名",
        "图纸名称",
        "版本",
        "客户图号",
        "客户名称",
        "项目名称",
        "子项名称",
        "比例",
        "日期",
        "张数",
        "备注",
    ]:
        text = str(name or "").strip()
        if not text or text in seen or text in {"序号", "折合A1"}:
            continue
        tags.append(text)
        seen.add(text)
    return tags


def fallback_catalog_headers(tags: Sequence[str] | None = None) -> list[str]:
    """Columns of the titleblock-page sheet table, used only without a catalog DWG."""
    headers = list(FIXED_CATALOG_COLUMNS)
    for name in extra_sheet_columns(list(tags or [])):
        if name not in headers:
            headers.append(name)
    return headers


def sheet_catalog_headers(
    titleblock_settings: Any | None = None,
    tags: Sequence[str] | None = None,
) -> list[str]:
    extra = list(tags or [])
    if titleblock_settings is not None:
        extra = sheet_table_extra_tags(titleblock_settings)
    return fallback_catalog_headers(extra)


def catalog_headers_from_layout(layout: CatalogLayout) -> list[str]:
    slots = layout.ordered_slots() if layout is not None else []
    if not slots:
        return list(FIXED_CATALOG_COLUMNS)
    headers = ["序号"]
    seen = {"序号"}
    for column in slots[0].columns:
        field = str(column.field or "").strip()
        if not field or field in seen:
            continue
        headers.append(field)
        seen.add(field)
    return headers


def catalog_headers_from_dxf(source_dxf: Path) -> list[str]:
    import ezdxf

    doc = ezdxf.readfile(str(source_dxf))
    block = pick_catalog_block(doc)
    if block is None:
        return []
    return catalog_headers_from_layout(layout_from_dxf_block(block))


def catalog_total_row(rows: Sequence[Any], headers: Sequence[str]) -> dict[str, str]:
    total_a1 = 0.0
    for row in rows:
        total_a1 += a1_equivalent(
            float(getattr(row, "width", 0.0) or 0.0),
            float(getattr(row, "height", 0.0) or 0.0),
        )
    cells = {header: "" for header in headers}
    if "图号" in cells:
        cells["图号"] = "合计："
    if "张数" in cells:
        cells["张数"] = str(len(rows))
    if "折合A1" in cells:
        cells["折合A1"] = format_catalog_a1(total_a1)
    return cells


def _row_value(row: Any, field: str) -> str:
    values = getattr(row, "values", None) or {}
    if not isinstance(values, dict):
        values = {}
    if field == "序号":
        return ""
    if field == "图纸名称":
        return str(
            getattr(row, "drawing_name", "")
            or values.get("图纸名称", "")
            or values.get("图名", "")
            or ""
        ).strip()
    if field == "图号":
        return str(getattr(row, "drawing_number", "") or values.get("图号", "") or "").strip()
    if field == "版本号":
        return str(values.get("版本号", "") or values.get("版本", "") or "").strip()
    if field == "折合A1":
        width = float(getattr(row, "width", 0.0) or 0.0)
        height = float(getattr(row, "height", 0.0) or 0.0)
        return format_catalog_a1(a1_equivalent(width, height))
    if field == "张数":
        return "1"
    if field == "备注":
        return ""
    if field == "文件名":
        return str(getattr(row, "filename", "") or "")
    if field == "源文件":
        source = getattr(row, "source", None)
        return source.name if hasattr(source, "name") else str(source or "")
    if field == "图幅宽mm":
        return f"{float(getattr(row, 'width', 0.0) or 0.0):.0f}"
    if field == "图幅高mm":
        return f"{float(getattr(row, 'height', 0.0) or 0.0):.0f}"
    return str(values.get(field, "") or "").strip()


def catalog_row_cells(row: Any, index: int, headers: Sequence[str]) -> dict[str, str]:
    data = {header: _row_value(row, header) for header in headers}
    data["序号"] = str(index)
    return data


def catalog_row_number(row: Any) -> str:
    number = str(getattr(row, "drawing_number", "") or "").strip()
    if number:
        return number
    values = getattr(row, "values", None) or {}
    if isinstance(values, dict):
        return str(values.get("图号", "") or "").strip()
    return ""


def catalog_row_sort_key(row: Any) -> tuple[Any, ...]:
    number = catalog_row_number(row)
    empty = 1 if not number else 0
    return (empty, natural_sort_key(number))


def sort_catalog_rows(rows: Sequence[Any]) -> list[Any]:
    """Ascending drawing-number order; sheets without a number go last."""
    return sorted(rows, key=catalog_row_sort_key)


def catalog_suite_key(row: Any) -> tuple[str, ...]:
    """Suite identity: drawing number without the last page segment."""
    prefix = stamp_serial_prefix(catalog_row_number(row))
    if prefix:
        return prefix
    number = catalog_row_number(row)
    return (number,) if number else ("",)


def catalog_suite_stem(key: tuple[str, ...], *, multi: bool) -> str:
    if not multi:
        return CAD_CATALOG_NAME
    joined = "-".join(part for part in key if part).strip() or "其它"
    joined = re.sub(r'[<>:"/\\|?*]+', "-", joined).strip(" .") or "其它"
    return f"{CAD_CATALOG_NAME}-{joined}"


def group_catalog_rows_by_suite(rows: Sequence[Any]) -> list[tuple[tuple[str, ...], list[Any]]]:
    """One group per suite (same number prefix, different last segment)."""
    buckets: dict[tuple[str, ...], list[Any]] = {}
    for row in rows:
        key = catalog_suite_key(row)
        buckets.setdefault(key, []).append(row)

    def group_sort_key(item: tuple[tuple[str, ...], list[Any]]) -> tuple[Any, ...]:
        key, _rows = item
        empty = 1 if key == ("",) else 0
        return (empty, natural_sort_key("-".join(key)))

    return [
        (key, sort_catalog_rows(group))
        for key, group in sorted(buckets.items(), key=group_sort_key)
    ]


def catalog_stamp_values(rows: Sequence[Any], *, when: date | None = None) -> dict[str, str]:
    """Title-block attributes for a generated catalog sheet."""
    counters: dict[str, Counter[str]] = defaultdict(Counter)
    prefixes: Counter[tuple[str, ...]] = Counter()
    for row in rows:
        values = dict(getattr(row, "values", None) or {})
        number = str(getattr(row, "drawing_number", "") or values.get("图号", "") or "").strip()
        if number:
            values.setdefault("图号", number)
        name = str(getattr(row, "drawing_name", "") or "").strip()
        if name:
            values.setdefault("图名", name)
        prefix = stamp_serial_prefix(number)
        if prefix:
            prefixes[prefix] += 1
        for tag, raw in values.items():
            text = str(raw or "").strip()
            if not text:
                continue
            counters[str(tag)].update([text])
            kind = stamp_tag_kind(str(tag))
            if kind != "other":
                counters[kind].update([text])

    def _majority(*keys: str) -> str:
        combined: Counter[str] = Counter()
        for key in keys:
            combined.update(counters.get(key, Counter()))
        if not combined:
            return ""
        return combined.most_common(1)[0][0]

    catalog_number = ""
    if prefixes:
        parts = prefixes.most_common(1)[0][0]
        catalog_number = "-".join(parts) + "-1"
    stamp = {
        "图名": CATALOG_NAME_MARK,
        "图纸名称": CATALOG_NAME_MARK,
        "日期": format_year_month(when),
        "图号": catalog_number or _majority("图号", "number"),
        "客户名称": _majority("客户名称", "customer"),
        "项目名称": _majority("项目名称", "project"),
        "子项名称": _majority("子项名称", "subitem"),
        "版本号": _majority("版本号", "revision"),
        "版本": _majority("版本号", "revision"),
        "比例": _majority("比例", "scale") or "1:1",
    }
    return {key: value for key, value in stamp.items() if value}


def apply_catalog_stamp_attribs(insert: Any, stamp: dict[str, str]) -> None:
    """Write stamp values and keep each ATTRIB 中中 in its title-block cell."""
    from jww_to_dwg.titleblock import (
        TempFrameRect,
        _apply_attrib_middle_center_insert,
        _attrib_middle_center_world_point,
        _collect_insert_vertical_lines,
        _insert_point,
        _refresh_insert_attrib_placements,
        _write_insert_attrib_values,
    )

    if not stamp:
        return
    ox = oy = 0.0
    try:
        loc = insert.dxf.insert
        ox, oy = float(loc.x), float(loc.y)
    except Exception:
        pass
    search = TempFrameRect(ox - 20.0, oy - 20.0, ox + 450.0, oy + 330.0)
    selected = {str(tag).strip() for tag in stamp if str(tag).strip()}
    _write_insert_attrib_values(
        insert,
        stamp,
        selected,
        cell_verticals=_collect_insert_vertical_lines(insert, search),
        auto_fill_styles=True,
        cell_fit_only=True,
    )
    for attrib in insert.attribs:
        tag = str(attrib.dxf.tag or "").strip()
        if tag not in selected:
            continue
        if not str(getattr(attrib.dxf, "text", "") or "").strip():
            continue
        center = _attrib_middle_center_world_point(insert, attrib) or _insert_point(attrib)
        if center is None:
            continue
        _apply_attrib_middle_center_insert(attrib, center)
    _refresh_insert_attrib_placements(insert, selected)


def write_catalog_csv(
    path: Path,
    rows: Sequence[Any],
    tags: Sequence[str] | None = None,
    *,
    headers: Sequence[str] | None = None,
    include_total: bool = False,
) -> None:
    rows = sort_catalog_rows(rows)
    fieldnames = list(headers) if headers else fallback_catalog_headers(tags)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for index, row in enumerate(rows, start=1):
            writer.writerow(catalog_row_cells(row, index, fieldnames))
        if include_total:
            blank = {name: "" for name in fieldnames}
            for _ in range(CATALOG_TOTAL_SKIP_ROWS):
                writer.writerow(blank)
            writer.writerow(catalog_total_row(rows, fieldnames))


def _normalize_header(text: str) -> str:
    return _SPACE_RE.sub("", str(text or "").strip())


def classify_catalog_header(text: str) -> str | None:
    raw = str(text or "").strip()
    if not raw or not _CJK_RE.search(raw):
        return None
    normalized = _normalize_header(raw)
    if normalized in _HEADER_EXACT:
        return _HEADER_EXACT[normalized]
    for key, field in _HEADER_EXACT.items():
        if key and key in normalized:
            if key == "图号" and "客户图号" in normalized:
                return None
            if key in {"版本", "张数", "序号"} and len(normalized) > len(key) + 2:
                continue
            return field
    return None


def _cluster_x(values: Iterable[float], tol: float = 4.0) -> list[list[float]]:
    ordered = sorted(values)
    if not ordered:
        return []
    groups: list[list[float]] = [[ordered[0]]]
    for value in ordered[1:]:
        if abs(value - groups[-1][-1]) <= tol:
            groups[-1].append(value)
        else:
            groups.append([value])
    return groups


def _mean(values: Sequence[float]) -> float:
    return sum(values) / float(len(values))


def _vertical_grid_xs(entities: Iterable[Any], *, min_length: float = 80.0) -> list[float]:
    lengths: dict[float, float] = defaultdict(float)
    for entity in entities:
        segs: list[tuple[float, float, float, float]] = []
        kind = ""
        try:
            kind = entity.dxftype()
        except Exception:
            continue
        if kind == "LINE":
            try:
                start = entity.dxf.start
                end = entity.dxf.end
                segs.append((float(start.x), float(start.y), float(end.x), float(end.y)))
            except Exception:
                continue
        elif kind == "LWPOLYLINE":
            try:
                points = list(entity.get_points("xy"))
            except Exception:
                continue
            if len(points) < 2:
                continue
            pairs = list(zip(points, points[1:]))
            try:
                closed = bool(entity.closed)
            except Exception:
                closed = False
            if closed:
                pairs.append((points[-1], points[0]))
            for (x1, y1), (x2, y2) in pairs:
                segs.append((float(x1), float(y1), float(x2), float(y2)))
        for x1, y1, x2, y2 in segs:
            if abs(x1 - x2) <= 0.4 and abs(y2 - y1) >= 40.0:
                key = round((x1 + x2) * 0.5, 0)
                lengths[key] += abs(y2 - y1)
    return sorted(x for x, length in lengths.items() if length >= min_length)


def _cell_left(x: float, grid: Sequence[float], pad: float = 1.5) -> tuple[float, float]:
    if len(grid) < 2:
        return x, 40.0
    left = None
    right = None
    for edge in grid:
        if edge <= x + 1.0:
            left = edge
        elif right is None and edge > x:
            right = edge
            break
    if left is None or right is None:
        return x, 40.0
    width = max(right - left, 4.0)
    return float(left) + pad, width


def _merge_stacked_headers(texts: Sequence[CatalogText], *, y_span: float = 8.0) -> list[CatalogText]:
    by_x: dict[int, list[CatalogText]] = defaultdict(list)
    for item in texts:
        by_x[int(round(item.x))].append(item)
    merged: list[CatalogText] = []
    used: set[int] = set()
    for item in texts:
        key = id(item)
        if key in used:
            continue
        group = [
            other
            for other in by_x[int(round(item.x))]
            if abs(other.x - item.x) <= 2.0 and abs(other.y - item.y) <= y_span
        ]
        group.sort(key=lambda text: -text.y)
        if len(group) >= 2:
            combined = _normalize_header("".join(part.content for part in group))
            field = classify_catalog_header(combined)
            if field:
                top = group[0]
                merged.append(
                    CatalogText(
                        x=_mean([part.x for part in group]),
                        y=_mean([part.y for part in group]),
                        height=max(part.height for part in group),
                        content=combined,
                        style=top.style,
                        layer=top.layer,
                    )
                )
                used.update(id(part) for part in group)
                continue
        merged.append(item)
        used.add(key)
    return merged


def analyze_catalog_table(
    texts: Sequence[CatalogText],
    *,
    grid_xs: Sequence[float] | None = None,
) -> CatalogLayout:
    """Find serial rows and data columns from a catalog titleblock."""
    serial_candidates = [
        item
        for item in texts
        if _SERIAL_RE.fullmatch(item.content or "")
        and 1 <= int(item.content) <= 200
        and 1.0 <= item.height <= 5.0
    ]
    columns_by_x: list[list[CatalogText]] = []
    for group in _cluster_x((item.x for item in serial_candidates), tol=5.0):
        cluster_x = _mean(group)
        cluster = [item for item in serial_candidates if abs(item.x - cluster_x) <= 5.0]
        cluster.sort(key=lambda item: -item.y)
        numbers = [int(item.content) for item in cluster]
        if len(numbers) < 5:
            continue
        diffs = [abs(numbers[index] - numbers[index + 1]) for index in range(len(numbers) - 1)]
        if diffs and sum(1 for diff in diffs if diff == 1) < len(diffs) * 0.6:
            continue
        columns_by_x.append(cluster)
    if not columns_by_x:
        return CatalogLayout()

    header_source = _merge_stacked_headers(
        [item for item in texts if classify_catalog_header(item.content)]
    )
    grid = list(grid_xs or [])
    slots: list[CatalogSlot] = []
    for cluster in columns_by_x:
        min_x = min(item.x for item in cluster) - 8.0
        max_x = max(item.x for item in cluster) + 180.0
        max_y = max(item.y for item in cluster)
        headers = [
            item
            for item in header_source
            if min_x - 5.0 <= item.x <= max_x + 20.0 and item.y >= max_y - 2.0
        ]
        field_of: dict[str, CatalogText] = {}
        for header in headers:
            field = classify_catalog_header(header.content)
            if not field or field == "序号":
                continue
            previous = field_of.get(field)
            if previous is None or header.y > previous.y:
                field_of[field] = header
        columns: list[CatalogColumn] = []
        for field, header in field_of.items():
            spec = catalog_field_text_spec(field)
            left, width = _cell_left(header.x, grid, pad=float(spec["pad"]))
            columns.append(
                CatalogColumn(
                    field=field,
                    x=left,
                    width=width,
                    header=header.content,
                    height=float(spec["height"]),
                )
            )
        columns.sort(key=lambda item: item.x)
        col_tuple = tuple(columns)
        seen_serial: set[int] = set()
        for item in cluster:
            serial = int(item.content)
            if serial in seen_serial:
                continue
            seen_serial.add(serial)
            slots.append(
                CatalogSlot(
                    serial=serial,
                    y=item.y,
                    height=item.height,
                    columns=col_tuple,
                    style=item.style,
                    layer=item.layer,
                )
            )
    return CatalogLayout(slots=slots)


def collect_dxf_block_texts(block: Any, ox: float = 0.0, oy: float = 0.0) -> list[CatalogText]:
    items: list[CatalogText] = []
    for entity in block:
        try:
            kind = entity.dxftype()
        except Exception:
            continue
        if kind in {"TEXT", "MTEXT", "ATTDEF"}:
            try:
                insert = entity.dxf.insert
                x = float(insert.x) + ox
                y = float(insert.y) + oy
            except Exception:
                continue
            if kind == "MTEXT":
                content = str(getattr(entity, "text", "") or "")
            else:
                content = str(entity.dxf.text or "")
            content = content.replace("\n", "").strip()
            if not content:
                continue
            try:
                height = float(entity.dxf.height)
            except Exception:
                height = 2.0
            style = str(getattr(entity.dxf, "style", "") or "Standard")
            layer = str(getattr(entity.dxf, "layer", "") or "0")
            try:
                width_factor = float(entity.dxf.width)
            except Exception:
                width_factor = CATALOG_BODY_WIDTH
            items.append(
                CatalogText(
                    x=x,
                    y=y,
                    height=height,
                    content=content,
                    style=style,
                    layer=layer,
                    width=width_factor if width_factor > 0 else CATALOG_BODY_WIDTH,
                )
            )
    return items


def layout_from_dxf_block(block: Any) -> CatalogLayout:
    texts = collect_dxf_block_texts(block)
    grid = _vertical_grid_xs(block)
    layout = analyze_catalog_table(texts, grid_xs=grid)
    try:
        layout.block_name = str(block.name)
    except Exception:
        layout.block_name = ""
    return layout


def pick_catalog_block(doc: Any) -> Any | None:
    best = None
    best_count = 0
    for block in doc.blocks:
        name = str(block.name)
        if name.startswith("*"):
            continue
        layout = layout_from_dxf_block(block)
        count = len(layout.slots)
        if count > best_count:
            best = block
            best_count = count
    if best_count < 5:
        return None
    return best


def _style_names(doc: Any) -> set[str]:
    names: set[str] = set()
    try:
        for style in doc.styles:
            names.add(str(style.dxf.name))
    except Exception:
        pass
    return names


def resolve_catalog_body_style(doc: Any, layout: CatalogLayout) -> str:
    """Pick a text style already defined on this scheme's catalog drawing."""
    names = {item.casefold(): item for item in _style_names(doc)}
    preferred: list[str] = []
    if layout.body_style:
        preferred.append(layout.body_style)
    slots = layout.ordered_slots()
    if slots:
        preferred.append(slots[0].style)
        for column in slots[0].columns:
            if column.style:
                preferred.append(column.style)
    preferred.extend(("HZ", "HZTXT", "Standard", "STANDARD"))
    for name in preferred:
        key = str(name or "").strip()
        if not key:
            continue
        if key in names:
            return names[key]
        folded = names.get(key.casefold())
        if folded:
            return folded
    if names:
        return next(iter(names.values()))
    return "Standard"


def apply_sample_body_texts(layout: CatalogLayout, samples: Sequence[CatalogText]) -> None:
    """If this scheme's catalog already has filled cells, copy height / width / style."""
    slots = layout.ordered_slots()
    if not slots or not samples:
        return
    learned: dict[str, CatalogText] = {}
    y_shifts: list[float] = []
    for sample in samples:
        if not str(sample.content or "").strip():
            continue
        if _SERIAL_RE.fullmatch(sample.content) or classify_catalog_header(sample.content):
            continue
        nearest = min(slots, key=lambda slot: abs(slot.y - sample.y))
        if abs(nearest.y - sample.y) > 4.0:
            continue
        if not nearest.columns:
            continue
        column = min(nearest.columns, key=lambda item: abs(item.x - sample.x))
        if abs(column.x - sample.x) > max(column.width, 12.0):
            continue
        learned.setdefault(column.field, sample)
        y_shifts.append(sample.y - nearest.y)
    if y_shifts:
        layout.body_y_shift = _mean(y_shifts)
    if not learned:
        return
    for slot in slots:
        slot.columns = tuple(
            CatalogColumn(
                field=column.field,
                x=column.x,
                width=column.width,
                header=column.header,
                height=learned[column.field].height if column.field in learned else column.height,
                width_factor=(
                    learned[column.field].width if column.field in learned else column.width_factor
                ),
                style=learned[column.field].style if column.field in learned else column.style,
            )
            for column in slot.columns
        )
    first = next(iter(learned.values()))
    layout.body_style = first.style
    layout.body_width = first.width or layout.body_width


def catalog_insert_origin(doc: Any, block_name: str) -> tuple[float, float]:
    for insert in doc.modelspace().query("INSERT"):
        if str(insert.dxf.name) != str(block_name):
            continue
        point = insert.dxf.insert
        return float(point.x), float(point.y)
    return 0.0, 0.0


def catalog_body_placement(
    slot: CatalogSlot,
    column: CatalogColumn,
    *,
    y_shift: float = CATALOG_BODY_Y_SHIFT,
) -> tuple[float, float, float, float]:
    """Return local (x, y, height, width_factor) for a table cell."""
    return (
        float(column.x),
        float(slot.y) + float(y_shift),
        float(column.height or 4.0),
        float(column.width_factor or CATALOG_BODY_WIDTH),
    )


def catalog_body_entries(
    rows: Sequence[Any],
    slots: Sequence[CatalogSlot],
    *,
    layout: CatalogLayout | None = None,
) -> list[dict[str, Any]]:
    """Modelspace TEXT records using this scheme's catalog cell geometry."""
    rows = sort_catalog_rows(rows)
    entries: list[dict[str, Any]] = []
    y_shift = layout.body_y_shift if layout is not None else CATALOG_BODY_Y_SHIFT
    body_style = (layout.body_style if layout is not None else "") or ""
    used = list(zip(rows, slots))
    for row, slot in used:
        cells = catalog_row_cells(row, slot.serial, [col.field for col in slot.columns])
        for column in slot.columns:
            if column.field == "序号":
                continue
            value = str(cells.get(column.field, "") or "").strip()
            if not value:
                continue
            x, y, height, width = catalog_body_placement(slot, column, y_shift=y_shift)
            entries.append(
                {
                    "text": value,
                    "x": x,
                    "y": y,
                    "height": height,
                    "width": width,
                    "field": column.field,
                    "layer": slot.layer or "0",
                    "style": column.style or body_style,
                    "color": CATALOG_BODY_COLOR,
                }
            )
    remaining = [slot for slot in slots if all(slot is not used_slot for _row, used_slot in used)]
    if used and remaining:
        skip = min(CATALOG_TOTAL_SKIP_ROWS, max(len(remaining) - 1, 0))
        total_slot = remaining[skip]
        total_a1 = 0.0
        total_count = 0
        for row in rows:
            width = float(getattr(row, "width", 0.0) or 0.0)
            height = float(getattr(row, "height", 0.0) or 0.0)
            total_a1 += a1_equivalent(width, height)
            total_count += 1
        totals = {
            "图号": "合计：",
            "张数": str(total_count),
            "折合A1": format_catalog_a1(total_a1),
        }
        for column in total_slot.columns:
            value = totals.get(column.field, "")
            if not value:
                continue
            x, y, height, width = catalog_body_placement(total_slot, column, y_shift=y_shift)
            if column.field == "图号":
                x = column.x + 17.0
                height = max(height, 5.0)
            entries.append(
                {
                    "text": value,
                    "x": x,
                    "y": y,
                    "height": height,
                    "width": width,
                    "field": column.field,
                    "layer": total_slot.layer or "0",
                    "style": column.style or body_style,
                    "color": CATALOG_BODY_COLOR,
                }
            )
    return entries


def fill_catalog_template_dxf(
    source_dxf: Path,
    output_dxf: Path,
    rows: Sequence[Any],
    *,
    tags: Sequence[str] | None = None,
) -> int:
    """Copy a catalog titleblock DXF and write row values into table cells."""
    import ezdxf

    from jww_to_dwg.dxf_writer import finalize_and_save_dxf

    _ = tags
    doc = ezdxf.readfile(str(source_dxf))
    block = pick_catalog_block(doc)
    if block is None:
        raise ValueError(f"图框 {source_dxf.name} 中未识别到图纸目录表格（序号行）。")
    layout = layout_from_dxf_block(block)
    slots = layout.ordered_slots()
    if not slots:
        raise ValueError(f"图框 {source_dxf.name} 中图纸目录表格没有可用行。")
    stamp = catalog_stamp_values(rows)
    origin_x, origin_y = catalog_insert_origin(doc, str(block.name))
    msp = doc.modelspace()
    samples = collect_dxf_block_texts(msp, 0.0, 0.0)
    local_samples = [
        CatalogText(
            x=item.x - origin_x,
            y=item.y - origin_y,
            height=item.height,
            content=item.content,
            style=item.style,
            layer=item.layer,
            width=item.width,
        )
        for item in samples
    ]
    apply_sample_body_texts(layout, local_samples + collect_dxf_block_texts(block))
    style_name = resolve_catalog_body_style(doc, layout)
    layout.body_style = style_name
    written = 0
    for entry in catalog_body_entries(rows, slots, layout=layout):
        attribs = {
            "insert": (origin_x + float(entry["x"]), origin_y + float(entry["y"])),
            "height": float(entry["height"]),
            "width": float(entry["width"]),
            "style": str(entry.get("style") or style_name),
            "layer": str(entry.get("layer") or "0"),
            "color": int(entry.get("color") or CATALOG_BODY_COLOR),
        }
        try:
            msp.add_text(str(entry["text"]), dxfattribs=attribs)
        except Exception:
            attribs.pop("style", None)
            msp.add_text(str(entry["text"]), dxfattribs=attribs)
        written += 1
    for insert in msp.query("INSERT"):
        if str(insert.dxf.name) != str(block.name):
            continue
        apply_catalog_stamp_attribs(insert, stamp)
    output_dxf.parent.mkdir(parents=True, exist_ok=True)
    finalize_and_save_dxf(doc, output_dxf)
    return written


def write_fallback_catalog_dxf(
    path: Path,
    rows: Sequence[Any],
    tags: Sequence[str] | None = None,
    *,
    headers: Sequence[str] | None = None,
) -> None:
    """Simple table matching the sheet-select columns, without a titleblock."""
    import ezdxf

    from jww_to_dwg.dxf_writer import finalize_and_save_dxf

    rows = sort_catalog_rows(rows)
    headers = list(headers) if headers else fallback_catalog_headers(tags)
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
    doc = ezdxf.new(dxfversion="AC1024")
    msp = doc.modelspace()
    msp.add_text(
        CAD_CATALOG_NAME,
        dxfattribs={"insert": (12.0, 286.0), "height": 6.0, "color": CATALOG_BODY_COLOR},
    )
    y = 272.0
    x0 = 12.0
    cursor = x0
    for header, width in zip(headers, col_widths):
        msp.add_text(
            header,
            dxfattribs={"insert": (cursor, y), "height": 3.0, "color": CATALOG_BODY_COLOR},
        )
        cursor += width
    y -= 7.0
    for index, row in enumerate(rows, start=1):
        cells = catalog_row_cells(row, index, headers)
        cursor = x0
        for header, width in zip(headers, col_widths):
            msp.add_text(
                str(cells.get(header, "") or ""),
                dxfattribs={"insert": (cursor, y), "height": 2.5, "color": CATALOG_BODY_COLOR},
            )
            cursor += width
        y -= 6.5
        if y < 12.0:
            break
    path.parent.mkdir(parents=True, exist_ok=True)
    finalize_and_save_dxf(doc, path)


def resolve_catalog_template_dxf(
    template: Path,
    *,
    oda_exe: Path | None = None,
    oda_version: str = "ACAD2018",
    hide_oda_ui: bool = True,
) -> Path:
    """Return a readable DXF for the catalog titleblock file."""
    from jww_to_dwg.titleblock import _dwg_cache_is_fresh, _frame_dxf_cache_path

    suffix = template.suffix.lower()
    if suffix == ".dxf":
        if not template.is_file():
            raise FileNotFoundError(f"找不到图纸目录图框：{template}")
        return template
    cached = _frame_dxf_cache_path(template)
    if _dwg_cache_is_fresh(template, cached):
        return cached
    if oda_exe is None:
        raise FileNotFoundError(
            f"图纸目录图框 {template.name} 没有可用 DXF 缓存，且未配置 ODA，无法按模板填写。"
        )
    import tempfile

    from jww_to_dwg.dwg_splitter import _convert_single_dwg_to_dxf

    staging = Path(tempfile.mkdtemp(prefix="jww_catalog_tpl_"))
    dxf_path = _convert_single_dwg_to_dxf(
        template,
        oda_exe=oda_exe,
        oda_version=oda_version,
        staging=staging,
        hide_oda_ui=hide_oda_ui,
    )
    cached.parent.mkdir(parents=True, exist_ok=True)
    import shutil

    shutil.copy2(dxf_path, cached)
    return cached
