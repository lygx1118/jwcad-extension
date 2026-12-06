"""Build a drawing-list DWG aligned to the external 图纸目录 frame."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

import ezdxf

from jww_to_dwg.dxf_writer import finalize_and_save_dxf
from jww_to_dwg.sheet_select import a1_equivalent, format_year_month
from jww_to_dwg.titleblock import (
    CadFrameTemplate,
    TempFrameRect,
    _import_exploded_frame,
    cad_frame_place_matrix,
)
from jww_to_dwg.titleblock_settings import stamp_tag_kind

LogCallback = Callable[[str], None]

CATALOG_NAME_MARK = "图纸目录"
CATALOG_DATA_LAYER = "F-4"
CATALOG_TEXT_STYLE = "Standard"
CATALOG_WIDTH_FACTOR = 0.7
CATALOG_SCALE_TEXT = "1:1"
# 中冶北方图纸目录样例：图名 5 / 图号 3.5 / 张数·折合A1·版本 4，宽度因子 0.7。
COLUMN_TEXT_HEIGHT = {
    "name": 5.0,
    "number": 3.5,
    "pages": 4.0,
    "a1": 4.0,
    "revision": 4.0,
    "remark": 4.0,
}
DEFAULT_CELL_HEIGHT = 4.0
TOTAL_LABEL = "合计："

# Screenshot columns when the CAD frame has no catalog table (skip 转换).
FALLBACK_CATALOG_COLUMNS: tuple[tuple[str, str, float], ...] = (
    ("index", "序号", 16.0),
    ("name", "图纸名称", 68.0),
    ("number", "图号", 48.0),
    ("revision", "版本号", 22.0),
    ("a1", "折合A1", 22.0),
    ("customer", "客户名称", 48.0),
    ("project", "项目名称", 52.0),
    ("subitem", "子项名称", 40.0),
    ("scale", "比例", 22.0),
    ("date", "日期", 26.0),
)

_HEADER_KEY = {
    "序号": "index",
    "图纸名称": "name",
    "图名": "name",
    "图号": "number",
    "图纸编号": "number",
    "图纸张数": "pages",
    "张数": "pages",
    "版本": "revision",
    "版本号": "revision",
    "折合a1": "a1",
    "备注": "remark",
    "客户名称": "customer",
    "项目名称": "project",
    "子项名称": "subitem",
    "比例": "scale",
    "日期": "date",
}
_HEADER_FRAGMENTS = {"序", "号", "图纸", "张数", "图", "纸", "名称"}
_ENGLISH_HEADER = re.compile(r"^[A-Za-z0-9. /]+$")
_ROW_NUMBER = re.compile(r"^\d{1,3}$")
_SPACE = re.compile(r"\s+")


def _log(logger: LogCallback | None, message: str) -> None:
    if logger:
        logger(message)


def normalize_catalog_header(text: str) -> str:
    return _SPACE.sub("", str(text or "").strip())


def catalog_header_key(text: str) -> str | None:
    raw = normalize_catalog_header(text)
    if not raw:
        return None
    folded = raw.casefold()
    if folded in _HEADER_KEY:
        return _HEADER_KEY[folded]
    if raw in _HEADER_KEY:
        return _HEADER_KEY[raw]
    return None


def is_catalog_frame_name(path: Path | str) -> bool:
    return CATALOG_NAME_MARK in Path(path).name


@dataclass
class CatalogText:
    x: float
    y: float
    height: float
    text: str


@dataclass
class CatalogColumn:
    key: str
    title: str
    x: float
    y: float
    height: float = 3.0
    left: float | None = None
    right: float | None = None
    text_x: float | None = None
    text_height: float | None = None


@dataclass
class CatalogSlot:
    number: int
    x: float
    y: float
    height: float = 2.0
    text_y: float | None = None


@dataclass
class CatalogTable:
    columns: list[CatalogColumn]
    slots: list[CatalogSlot]
    header_y: float = 0.0


@dataclass
class CatalogLayout:
    tables: list[CatalogTable] = field(default_factory=list)

    @property
    def slot_count(self) -> int:
        return sum(len(table.slots) for table in self.tables)

    def columns_in_order(self) -> list[CatalogColumn]:
        if not self.tables:
            return []
        return list(self.tables[0].columns)

    def iter_slots(self) -> Iterable[tuple[CatalogTable, CatalogSlot]]:
        ordered = sorted(
            (
                (table, slot)
                for table in self.tables
                for slot in table.slots
            ),
            key=lambda item: item[1].number,
        )
        for item in ordered:
            yield item


def collect_dxf_catalog_texts(doc: ezdxf.document.Drawing) -> list[CatalogText]:
    samples: list[CatalogText] = []

    def walk(entity: Any) -> None:
        kind = str(entity.dxftype() or "").upper()
        if kind == "INSERT":
            try:
                children = list(entity.virtual_entities())
            except Exception:
                children = []
            for child in children:
                walk(child)
            return
        if kind == "MTEXT":
            raw = entity.text if hasattr(entity, "text") else str(getattr(entity.dxf, "text", "") or "")
            text = normalize_catalog_header(raw.replace("\\P", " "))
            insert = entity.dxf.insert
            height = float(getattr(entity.dxf, "char_height", 0) or 0)
            if text:
                samples.append(CatalogText(float(insert.x), float(insert.y), height, text))
            return
        if kind not in {"TEXT", "ATTRIB", "ATTDEF"}:
            return
        text = str(getattr(entity.dxf, "text", "") or "").strip()
        if not text:
            return
        insert = entity.dxf.insert
        height = float(getattr(entity.dxf, "height", 0) or 0)
        samples.append(
            CatalogText(float(insert.x), float(insert.y), height, text)
        )

    for entity in doc.modelspace():
        walk(entity)
    return samples


def _merge_header_fragments(texts: list[CatalogText]) -> list[CatalogText]:
    groups: dict[int, list[CatalogText]] = {}
    for item in texts:
        groups.setdefault(int(round(item.x / 2.0)), []).append(item)
    merged: list[CatalogText] = []
    for bucket in groups.values():
        bucket.sort(key=lambda item: -item.y)
        if len(bucket) == 1:
            merged.append(bucket[0])
            continue
        joined = normalize_catalog_header("".join(item.text for item in bucket))
        top = bucket[0]
        if catalog_header_key(joined) or joined in {"序号", "图纸张数", "图纸名称"}:
            merged.append(CatalogText(top.x, top.y, top.height, joined))
        else:
            merged.extend(bucket)
    return merged


def detect_catalog_table(texts: list[CatalogText]) -> CatalogLayout | None:
    """Find 序号/图名/图号 tables printed on an external catalog frame."""
    header_like: list[CatalogText] = []
    for item in texts:
        normalized = normalize_catalog_header(item.text)
        if not normalized or _ENGLISH_HEADER.match(normalized):
            continue
        if catalog_header_key(normalized) or normalized in _HEADER_FRAGMENTS:
            header_like.append(CatalogText(item.x, item.y, item.height, normalized))
    headers = [
        item
        for item in _merge_header_fragments(header_like)
        if catalog_header_key(item.text)
    ]
    if not headers:
        return None
    header_y = max(item.y for item in headers)
    headers = [item for item in headers if item.y >= header_y - 12.0]
    index_headers = [item for item in headers if catalog_header_key(item.text) == "index"]
    if not index_headers:
        return None
    index_headers.sort(key=lambda item: item.x)
    numbers = [
        item
        for item in texts
        if _ROW_NUMBER.match(normalize_catalog_header(item.text))
        and item.y < header_y - 3.0
        and item.height <= 3.2
    ]
    tables: list[CatalogTable] = []
    bounds = [item.x for item in index_headers] + [index_headers[-1].x + 220.0]
    for left_x, right_x in zip(bounds, bounds[1:]):
        columns_raw = [
            item
            for item in headers
            if left_x - 8.0 <= item.x < right_x - 8.0
        ]
        columns_raw.sort(key=lambda item: item.x)
        columns: list[CatalogColumn] = []
        seen: set[str] = set()
        for item in columns_raw:
            key = catalog_header_key(item.text)
            if key is None or key in seen:
                continue
            seen.add(key)
            columns.append(
                CatalogColumn(
                    key=key,
                    title=item.text if item.text != "图名" else "图纸名称",
                    x=item.x,
                    y=item.y,
                    height=item.height or 3.0,
                )
            )
        if not any(col.key == "index" for col in columns):
            continue
        index_col = next(col for col in columns if col.key == "index")
        slots: list[CatalogSlot] = []
        for item in numbers:
            if abs(item.x - index_col.x) > 10.0:
                continue
            slots.append(
                CatalogSlot(
                    number=int(normalize_catalog_header(item.text)),
                    x=item.x,
                    y=item.y,
                    height=item.height or 2.0,
                )
            )
        slots.sort(key=lambda item: item.number)
        if not slots:
            continue
        tables.append(CatalogTable(columns=columns, slots=slots, header_y=header_y))
    if not tables:
        return None
    return CatalogLayout(tables=tables)


def pick_catalog_template(templates: list[CadFrameTemplate] | None) -> CadFrameTemplate | None:
    items = [item for item in (templates or []) if item is not None]
    if not items:
        return None
    named = [item for item in items if is_catalog_frame_name(item.source_path)]
    if named:
        return named[0]
    for item in items:
        layout = _layout_from_template(item)
        if layout is not None:
            return item
    return None


def materialize_frame_template_dxf(
    template: CadFrameTemplate,
    *,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool,
    staging: Path,
    logger: LogCallback | None = None,
) -> CadFrameTemplate:
    """Ensure template.dxf_path is a readable DXF (convert DWG via ODA if needed)."""
    existing = catalog_frame_dxf_path(template)
    if existing is not None:
        return template
    source = template.source_path
    if oda_exe is None or not source.is_file():
        return template
    import shutil

    from jww_to_dwg.oda_converter import convert_cad_folder
    from jww_to_dwg.titleblock import explode_frame_dxf, measure_dxf_extents

    incoming = staging / "frame_in"
    outgoing = staging / "frame_out"
    incoming.mkdir(parents=True, exist_ok=True)
    outgoing.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, incoming / source.name)
    convert_cad_folder(
        incoming,
        outgoing,
        oda_exe=oda_exe,
        output_version=oda_version,
        output_type="DXF",
        audit=True,
        hide_ui=hide_oda_ui,
    )
    dxf_path = next(outgoing.glob("*.dxf"), None)
    if dxf_path is None or not dxf_path.is_file():
        _log(logger, f"未能把图框 {source.name} 转成 DXF，图纸目录可能无法套框。")
        return template
    explode_frame_dxf(dxf_path, logger=logger)
    min_x, min_y, width, height = measure_dxf_extents(dxf_path)
    return CadFrameTemplate(
        source_path=source,
        dxf_path=dxf_path,
        min_x=min_x,
        min_y=min_y,
        width=width,
        height=height,
    )


def prepare_templates_for_catalog(
    templates: list[CadFrameTemplate] | None,
    *,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool,
    staging: Path,
    logger: LogCallback | None = None,
) -> list[CadFrameTemplate]:
    items = list(templates or [])
    wanted = pick_catalog_template(items) or pick_fallback_frame_template(items)
    if wanted is None:
        return items
    ready = materialize_frame_template_dxf(
        wanted,
        oda_exe=oda_exe,
        oda_version=oda_version,
        hide_oda_ui=hide_oda_ui,
        staging=staging,
        logger=logger,
    )
    return [ready if item.source_path == wanted.source_path else item for item in items] or [ready]


def pick_fallback_frame_template(templates: list[CadFrameTemplate] | None) -> CadFrameTemplate | None:
    """A3-ish landscape frame when there is no catalog DWG."""
    items = [item for item in (templates or []) if item is not None]
    scored: list[tuple[float, CadFrameTemplate]] = []
    for item in items:
        dw = abs(float(item.width) - 420.0)
        dh = abs(float(item.height) - 297.0)
        if dw <= 8.0 and dh <= 8.0:
            scored.append((dw + dh, item))
    if scored:
        scored.sort(key=lambda pair: pair[0])
        return scored[0][1]
    return None


def catalog_frame_dxf_path(template: CadFrameTemplate | None) -> Path | None:
    if template is None:
        return None
    path = template.dxf_path
    if path is not None and path.is_file() and path.suffix.lower() == ".dxf":
        return path
    return None


def _layout_from_template(template: CadFrameTemplate) -> CatalogLayout | None:
    dxf_path = catalog_frame_dxf_path(template)
    if dxf_path is None:
        return None
    try:
        doc = ezdxf.readfile(str(dxf_path))
    except Exception:
        return None
    return detect_catalog_table(collect_dxf_catalog_texts(doc))


def format_catalog_a1(value: float) -> str:
    """Keep at least one decimal, matching 0.25 / 1.0 / 9.75 on the sample sheet."""
    text = f"{float(value):.4f}".rstrip("0")
    if text.endswith("."):
        text += "0"
    if "." not in text:
        text += ".0"
    return text


def _majority_text(values: list[str]) -> str:
    texts = [str(item or "").strip() for item in values if str(item or "").strip()]
    if not texts:
        return ""
    counts: dict[str, int] = {}
    for item in texts:
        counts[item] = counts.get(item, 0) + 1
    best = max(counts.values())
    for item in texts:
        if counts[item] == best:
            return item
    return texts[0]


def _row_values(row: Any) -> dict[str, str]:
    raw = dict(getattr(row, "values", {}) or {})
    return {str(key): str(value or "").strip() for key, value in raw.items()}


def _row_tag_value(row: Any, *names: str) -> str:
    values = _row_values(row)
    for name in names:
        text = values.get(name, "")
        if text:
            return text
    return ""


def catalog_field_value(row: Any, key: str, index: int) -> str:
    values = _row_values(row)
    drawing_name = str(
        getattr(row, "drawing_name", "") or values.get("图名") or values.get("图纸名称") or ""
    )
    drawing_number = str(getattr(row, "drawing_number", "") or values.get("图号") or "")
    width = float(getattr(row, "width", 0) or 0)
    height = float(getattr(row, "height", 0) or 0)
    if key == "index":
        return str(index)
    if key == "name":
        return drawing_name
    if key == "number":
        return drawing_number
    if key == "revision":
        return values.get("版本号") or values.get("版本") or values.get("版次") or ""
    if key == "a1":
        return format_catalog_a1(a1_equivalent(width, height))
    if key == "pages":
        return "1"
    if key == "remark":
        return ""
    if key == "customer":
        return values.get("客户名称") or values.get("客户") or ""
    if key == "project":
        return values.get("项目名称") or values.get("工程名称") or ""
    if key == "subitem":
        return values.get("子项名称") or values.get("子项") or ""
    if key == "scale":
        return values.get("比例") or ""
    if key == "date":
        return values.get("日期") or ""
    return values.get(key) or ""


def catalog_set_number(rows: list[Any]) -> str:
    from jww_to_dwg.dwg_merge_settings import strip_drawing_number_page

    numbers: list[str] = []
    for row in rows:
        number = str(getattr(row, "drawing_number", "") or _row_tag_value(row, "图号") or "")
        stripped = strip_drawing_number_page(number)
        if stripped:
            numbers.append(stripped)
    return _majority_text(numbers)


def catalog_stamp_values(rows: list[Any], template: CadFrameTemplate | None) -> dict[str, str]:
    """Titleblock values for the catalog sheet, taken from the whole set."""
    set_number = catalog_set_number(rows)
    drawing_number = f"{set_number}-1" if set_number else ""
    date_text = _majority_text([_row_tag_value(row, "日期") for row in rows]) or format_year_month()
    revision = _majority_text(
        [_row_tag_value(row, "版本", "版本号", "版次") for row in rows]
    )
    values = {
        "图名": CATALOG_NAME_MARK,
        "图纸名称": CATALOG_NAME_MARK,
        "图号": drawing_number,
        "比例": CATALOG_SCALE_TEXT,
        "日期": date_text,
        "版本": revision,
        "客户名称": _majority_text([_row_tag_value(row, "客户名称", "客户") for row in rows]),
        "项目名称": _majority_text(
            [_row_tag_value(row, "项目名称", "工程名称") for row in rows]
        ),
        "子项名称": _majority_text([_row_tag_value(row, "子项名称", "子项") for row in rows]),
        "专业": _majority_text([_row_tag_value(row, "专业") for row in rows]),
        "设计阶段": _majority_text([_row_tag_value(row, "设计阶段") for row in rows]),
    }
    return {key: text for key, text in values.items() if text}


def prepend_catalog_sheet_row(
    rows: list[Any],
    template: CadFrameTemplate | None,
) -> list[Any]:
    """First table row is the catalog itself, as on the 中冶北方 sample."""
    from jww_to_dwg.cad_dwg_ops import CatalogRow

    stamp = catalog_stamp_values(rows, template)
    width = float(template.width) if template is not None else 420.0
    height = float(template.height) if template is not None else 297.0
    self_row = CatalogRow(
        source=Path(),
        filename=f"{CATALOG_NAME_MARK}.dwg",
        values=stamp,
        width=width,
        height=height,
        drawing_number=str(stamp.get("图号") or ""),
        drawing_name=CATALOG_NAME_MARK,
    )
    rest = [
        row
        for row in rows
        if CATALOG_NAME_MARK not in str(getattr(row, "drawing_name", "") or "")
    ]
    return [self_row, *rest]


def _cluster_axis(values: list[float], tol: float = 0.45) -> list[float]:
    if not values:
        return []
    ordered = sorted(values)
    groups: list[list[float]] = [[ordered[0]]]
    for value in ordered[1:]:
        if abs(value - groups[-1][-1]) > tol:
            groups.append([value])
        else:
            groups[-1].append(value)
    return [sum(group) / len(group) for group in groups]


def collect_catalog_grid(doc: ezdxf.document.Drawing) -> tuple[list[float], list[float]]:
    verts: list[float] = []
    hors: list[float] = []

    def add_seg(x1: float, y1: float, x2: float, y2: float) -> None:
        if abs(x1 - x2) < 0.25 and abs(y1 - y2) > 4.0:
            verts.append((x1 + x2) / 2.0)
        if abs(y1 - y2) < 0.25 and abs(x1 - x2) > 4.0:
            hors.append((y1 + y2) / 2.0)

    def walk(entity: Any) -> None:
        kind = str(entity.dxftype() or "").upper()
        if kind == "INSERT":
            try:
                children = list(entity.virtual_entities())
            except Exception:
                children = []
            for child in children:
                walk(child)
            return
        if kind == "LINE":
            add_seg(
                float(entity.dxf.start.x),
                float(entity.dxf.start.y),
                float(entity.dxf.end.x),
                float(entity.dxf.end.y),
            )
            return
        if kind not in {"LWPOLYLINE", "POLYLINE"}:
            return
        try:
            points = list(entity.get_points("xy"))
        except Exception:
            return
        closed = bool(getattr(entity, "closed", False) or getattr(entity.dxf, "closed", False))
        if closed and points:
            points = list(points) + [points[0]]
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            add_seg(float(x1), float(y1), float(x2), float(y2))

    for entity in doc.modelspace():
        walk(entity)
    return _cluster_axis(verts), _cluster_axis(hors)


def column_text_x(key: str, left: float, right: float, header_x: float) -> float:
    width = right - left
    if width <= 1.0:
        return header_x
    if key == "name":
        return left + 5.0
    if key == "number":
        return left + 2.0
    if key == "a1":
        return left + 1.0
    if key in {"pages", "revision", "remark"}:
        return left + 4.0
    return header_x


def column_text_height(key: str) -> float:
    return float(COLUMN_TEXT_HEIGHT.get(key, DEFAULT_CELL_HEIGHT))


def refine_catalog_layout(doc: ezdxf.document.Drawing, layout: CatalogLayout) -> CatalogLayout:
    """Place cells like the sample: left-aligned in grid, baseline 1 mm above the row line."""
    verts, hors = collect_catalog_grid(doc)
    for table in layout.tables:
        for column in table.columns:
            left_choices = [x for x in verts if column.x - 90.0 <= x <= column.x + 0.5]
            left = max(left_choices) if left_choices else None
            origin = left if left is not None else column.x
            right_choices = [x for x in verts if origin + 1.0 < x <= origin + 120.0]
            right = min(right_choices) if right_choices else None
            column.left = left
            column.right = right
            if left is not None and right is not None:
                column.text_x = column_text_x(column.key, left, right, column.x)
            else:
                column.text_x = column.x
            column.text_height = column_text_height(column.key)
        for slot in table.slots:
            below = [y for y in hors if slot.y - 8.0 <= y <= slot.y + 0.2]
            slot.text_y = (max(below) + 1.0) if below else slot.y - 1.5
    return layout


def catalog_csv_headers(layout: CatalogLayout | None) -> list[str]:
    if layout is not None and layout.columns_in_order():
        titles = [col.title for col in layout.columns_in_order()]
        if "文件名" not in titles:
            titles.append("文件名")
        return titles
    titles = [title for _key, title, _width in FALLBACK_CATALOG_COLUMNS]
    titles.append("文件名")
    return titles


def catalog_csv_row(row: Any, headers: list[str], index: int) -> dict[str, str]:
    key_by_title = {title: key for key, title, _width in FALLBACK_CATALOG_COLUMNS}
    key_by_title.update(
        {
            "图名": "name",
            "版本": "revision",
            "图纸张数": "pages",
            "张数": "pages",
            "备注": "remark",
        }
    )
    data: dict[str, str] = {}
    for title in headers:
        if title == "文件名":
            data[title] = str(getattr(row, "filename", "") or "")
            continue
        key = key_by_title.get(title) or catalog_header_key(title) or title
        data[title] = catalog_field_value(row, key, index)
    return data


def _ensure_data_layer(doc: ezdxf.document.Drawing) -> None:
    if CATALOG_DATA_LAYER in doc.layers:
        return
    try:
        doc.layers.add(CATALOG_DATA_LAYER)
    except Exception:
        pass


def _style_name(doc: ezdxf.document.Drawing) -> str:
    names = {str(style.dxf.name) for style in doc.styles}
    if CATALOG_TEXT_STYLE in names:
        return CATALOG_TEXT_STYLE
    if "HZ" in names:
        return "HZ"
    return "Standard"


def _add_text(
    msp: Any,
    text: str,
    x: float,
    y: float,
    height: float,
    *,
    style: str = CATALOG_TEXT_STYLE,
    width: float = CATALOG_WIDTH_FACTOR,
    layer: str = CATALOG_DATA_LAYER,
) -> None:
    content = str(text or "").strip()
    if not content:
        return
    attribs = {
        "insert": (float(x), float(y)),
        "height": max(float(height), 1.5),
        "style": style,
        "layer": layer,
    }
    entity = msp.add_text(content, dxfattribs=attribs)
    try:
        entity.dxf.width = float(width)
    except Exception:
        pass


def _fill_stamp_attribs(doc: ezdxf.document.Drawing, values: dict[str, str] | None = None) -> None:
    payload = dict(values or {})
    if "图名" not in payload:
        payload["图名"] = CATALOG_NAME_MARK
    if "日期" not in payload:
        payload["日期"] = format_year_month()
    if "比例" not in payload:
        payload["比例"] = CATALOG_SCALE_TEXT
    for insert in doc.modelspace().query("INSERT"):
        for attrib in insert.attribs:
            tag = str(getattr(attrib.dxf, "tag", "") or "").strip()
            if tag in payload and str(payload[tag]).strip():
                attrib.dxf.text = str(payload[tag]).strip()
                continue
            kind = stamp_tag_kind(tag)
            mapped = {
                "name": "图名",
                "number": "图号",
                "revision": "版本",
                "date": "日期",
                "scale": "比例",
                "customer": "客户名称",
                "project": "项目名称",
                "subitem": "子项名称",
            }.get(kind)
            if mapped and mapped in payload and str(payload[mapped]).strip():
                attrib.dxf.text = str(payload[mapped]).strip()


def _place_catalog_frame(doc: ezdxf.document.Drawing, template: CadFrameTemplate) -> bool:
    dxf_path = catalog_frame_dxf_path(template)
    if dxf_path is None:
        return False
    source = ezdxf.readfile(str(dxf_path))
    rect = TempFrameRect(0.0, 0.0, float(template.width), float(template.height))
    matrix = cad_frame_place_matrix(rect, template, rotated_cw90=False)
    copied = _import_exploded_frame(doc, source, matrix=matrix)
    return copied > 0


def _draw_fallback_table(
    msp: Any,
    rows: list[Any],
    *,
    origin_x: float,
    origin_y: float,
    width: float,
    height: float,
) -> None:
    columns = FALLBACK_CATALOG_COLUMNS
    total_w = sum(item[2] for item in columns)
    scale = min(1.0, max(width, 1.0) / total_w) if total_w else 1.0
    row_h = 7.0
    header_h = 8.0
    x0 = origin_x
    y_top = origin_y + height
    # header bar
    msp.add_lwpolyline(
        [
            (x0, y_top),
            (x0 + total_w * scale, y_top),
            (x0 + total_w * scale, y_top - header_h),
            (x0, y_top - header_h),
        ],
        close=True,
        dxfattribs={"layer": "0"},
    )
    cursor = x0
    for _key, title, col_w in columns:
        _add_text(msp, title, cursor + 1.0, y_top - 6.0, 3.0)
        cursor += col_w * scale
    max_rows = max(int((height - header_h) / row_h), 1)
    for index, row in enumerate(rows[:max_rows], start=1):
        y = y_top - header_h - index * row_h
        msp.add_line((x0, y), (x0 + total_w * scale, y))
        cursor = x0
        for key, _title, col_w in columns:
            _add_text(msp, catalog_field_value(row, key, index), cursor + 1.0, y + 2.0, 2.2)
            cursor += col_w * scale
    msp.add_lwpolyline(
        [
            (x0, y_top),
            (x0 + total_w * scale, y_top),
            (x0 + total_w * scale, y_top - header_h - min(len(rows), max_rows) * row_h),
            (x0, y_top - header_h - min(len(rows), max_rows) * row_h),
        ],
        close=True,
    )


def _slot_pitch(table: CatalogTable) -> float:
    ys = sorted({round(slot.y, 3) for slot in table.slots}, reverse=True)
    if len(ys) >= 2:
        return abs(ys[0] - ys[1]) or 7.0
    return 7.0


def _add_total_row(
    msp: Any,
    table: CatalogTable,
    last_slot: CatalogSlot,
    *,
    pages: int,
    a1_total: float,
    style: str,
) -> None:
    pitch = _slot_pitch(table)
    last_y = last_slot.text_y if last_slot.text_y is not None else last_slot.y
    y = last_y - 2.0 * pitch
    for column in table.columns:
        x = column.text_x if column.text_x is not None else column.x
        if column.key == "number":
            _add_text(msp, TOTAL_LABEL, x, y, 5.0, style=style)
        elif column.key == "pages":
            _add_text(msp, str(pages), x, y, column_text_height("pages"), style=style)
        elif column.key == "a1":
            _add_text(
                msp,
                format_catalog_a1(a1_total),
                x,
                y,
                column_text_height("a1"),
                style=style,
            )


def write_catalog_drawing_dxf(
    path: Path,
    rows: list[Any],
    *,
    templates: list[CadFrameTemplate] | None = None,
    text_settings: Any = None,
    logger: LogCallback | None = None,
) -> CatalogLayout | None:
    """Write a catalog DXF: catalog frame + aligned cells, or screenshot columns."""
    doc = ezdxf.new(dxfversion="AC1024")
    msp = doc.modelspace()
    _ensure_data_layer(doc)
    catalog_template = pick_catalog_template(templates)
    sheet_rows = prepend_catalog_sheet_row(rows, catalog_template or pick_fallback_frame_template(templates))
    stamp = catalog_stamp_values(rows, catalog_template)
    placed = False
    layout: CatalogLayout | None = None
    if catalog_template is not None:
        placed = _place_catalog_frame(doc, catalog_template)
        if placed:
            _ensure_data_layer(doc)
            _fill_stamp_attribs(doc, stamp)
            layout = detect_catalog_table(collect_dxf_catalog_texts(doc))
            if layout is not None:
                layout = refine_catalog_layout(doc, layout)
                _log(
                    logger,
                    f"图纸目录按 {catalog_template.source_path.name} 表格填写，"
                    f"共 {layout.slot_count} 行。",
                )
            else:
                _log(logger, f"已套入 {catalog_template.source_path.name}，但未识别到图纸目录表格，改用界面列。")
    style = _style_name(doc)
    if layout is not None:
        overflow = 0
        last_filled: tuple[CatalogTable, CatalogSlot] | None = None
        a1_total = 0.0
        for index, row in enumerate(sheet_rows, start=1):
            located = False
            for table, slot in layout.iter_slots():
                if slot.number != index:
                    continue
                located = True
                last_filled = (table, slot)
                a1_total += a1_equivalent(
                    float(getattr(row, "width", 0) or 0),
                    float(getattr(row, "height", 0) or 0),
                )
                y = slot.text_y if slot.text_y is not None else slot.y
                for column in table.columns:
                    if column.key == "index":
                        continue
                    x = column.text_x if column.text_x is not None else column.x
                    height = column.text_height or column_text_height(column.key)
                    _add_text(
                        msp,
                        catalog_field_value(row, column.key, index),
                        x,
                        y,
                        height,
                        style=style,
                    )
                break
            if not located:
                overflow += 1
        if last_filled is not None:
            _add_total_row(
                msp,
                last_filled[0],
                last_filled[1],
                pages=len(sheet_rows) - overflow,
                a1_total=a1_total,
                style=style,
            )
        if overflow:
            _log(logger, f"图纸目录表格只有 {layout.slot_count} 行，另有 {overflow} 张未写入。")
    else:
        frame = catalog_template or pick_fallback_frame_template(templates)
        if frame is not None and not placed:
            placed = _place_catalog_frame(doc, frame)
            if placed:
                _ensure_data_layer(doc)
                _fill_stamp_attribs(doc, stamp)
                _log(logger, f"外部图框没有图纸目录表，已套 {frame.source_path.name}，目录列与图纸属性表一致。")
        width = float(frame.width) if frame is not None else 420.0
        height = float(frame.height) if frame is not None else 297.0
        margin_x = 12.0
        margin_top = 12.0
        stamp_h = 72.0 if placed else 10.0
        table_h = max(height - margin_top - stamp_h, 40.0)
        _draw_fallback_table(
            msp,
            sheet_rows,
            origin_x=margin_x,
            origin_y=stamp_h,
            width=max(width - margin_x * 2.0, 80.0),
            height=table_h,
        )
        if not placed:
            _add_text(msp, CATALOG_NAME_MARK, margin_x, height - 8.0, 6.0, style=style)
    path.parent.mkdir(parents=True, exist_ok=True)
    finalize_and_save_dxf(doc, path, text_settings)
    return layout
