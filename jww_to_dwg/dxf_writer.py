from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf import setup_linetypes, units
from ezdxf.lldxf.const import LWPOLYLINE_PLINEGEN

from jww_to_dwg.lineweight_utils import entity_width_mm, mm_width_to_dxf_lineweight
from jww_to_dwg.cad_dimensions import CAD_DIMENSION_TYPE, add_cad_dimension_to_layout
from jww_to_dwg.text_encoding import repair_jww_simplified_chinese
from jww_to_dwg.text_settings import (
    DEFAULT_CAD_STYLE_NAME,
    DEFAULT_SHX_FONT,
    TextSettings,
    cad_style_font_filename,
)

# AutoCAD SHX + 大字体按代码页取汉字。简体中文用 ANSI_936 / GBK。
CHINESE_SIMPLIFIED_CODEPAGE = "ANSI_936"
CHINESE_SIMPLIFIED_ENCODING = "gbk"
JWW_TEXT_APPID = "JWWEXCHANGE"

# Ying 常用五种线型：lt1 实线 / lt4 虚线 / lt6 点划线 / lt5 点划线（疏）/ lt8 双点划线。
JWW_PEN_STYLE_TO_CAD_LINETYPE: dict[int, str] = {
    0: "CONTINUOUS",
    1: "CONTINUOUS",
    4: "DASHED",
    5: "CENTER2",
    6: "CENTER",
    8: "PHANTOM",
    9: "DOT2",
}


def cad_linetype_for_jww_pen_style(pen_style: Any) -> str | None:
    try:
        style = int(pen_style)
    except (TypeError, ValueError):
        return None
    return JWW_PEN_STYLE_TO_CAD_LINETYPE.get(style)


def _entity_cad_linetype(entity: dict[str, Any]) -> str:
    mapped = cad_linetype_for_jww_pen_style(entity.get("pen_style"))
    if mapped:
        return mapped
    return str(entity.get("line_type", "") or "").upper()


def _aci_color(color: Any) -> int:
    try:
        value = int(color)
    except (TypeError, ValueError):
        return 256
    if value < 0 or value > 256:
        return 256
    return value


def _entity_attribs(entity: dict[str, Any]) -> dict[str, Any]:
    attribs: dict[str, Any] = {
        "layer": str(entity.get("layer", "0") or "0"),
    }
    color = _aci_color(entity.get("color", 256))
    if color != 256:
        attribs["color"] = color

    line_type = _entity_cad_linetype(entity)
    if line_type and line_type not in {"", "BYLAYER", "BYBLOCK"}:
        attribs["linetype"] = line_type
    return attribs


def _apply_lineweight_attribs(attribs: dict[str, Any], entity: dict[str, Any]) -> dict[str, Any]:
    attribs["lineweight"] = mm_width_to_dxf_lineweight(entity_width_mm(entity))
    return attribs


def _ensure_layers(doc: ezdxf.document.Drawing, layers: list[dict[str, Any]]) -> None:
    for layer in layers:
        name = str(layer.get("name", "")).strip()
        if not name or name in doc.layers:
            continue
        attribs: dict[str, Any] = {}
        try:
            attribs["color"] = int(layer.get("color", 7))
        except (TypeError, ValueError):
            attribs["color"] = 7
        line_type = str(layer.get("line_type", "CONTINUOUS") or "CONTINUOUS").upper()
        if line_type and line_type in doc.linetypes:
            attribs["linetype"] = line_type
        doc.layers.add(name, dxfattribs=attribs)


def _add_entity(
    msp: Any,
    entity: dict[str, Any],
    *,
    known_linetypes: set[str],
) -> bool:
    entity_type = str(entity.get("type", "")).upper()
    attribs = _apply_lineweight_attribs(_entity_attribs(entity), entity)
    line_type = str(attribs.get("linetype", "")).upper()
    if line_type and line_type not in known_linetypes:
        attribs.pop("linetype", None)

    if entity_type == "LINE":
        msp.add_line(
            (float(entity["x1"]), float(entity["y1"])),
            (float(entity["x2"]), float(entity["y2"])),
            dxfattribs=attribs,
        )
        return True

    if entity_type == "LWPOLYLINE":
        points = []
        has_bulge = False
        for point in entity.get("points", []):
            if not isinstance(point, dict) or "x" not in point or "y" not in point:
                continue
            bulge = float(point.get("bulge", 0.0) or 0.0)
            if abs(bulge) > 1e-12:
                has_bulge = True
            points.append((float(point["x"]), float(point["y"]), bulge))
        if len(points) < 2:
            return False
        closed = bool(entity.get("closed", False))
        if has_bulge:
            polyline = msp.add_lwpolyline(points, format="xyb", close=closed, dxfattribs=attribs)
        else:
            polyline = msp.add_lwpolyline(
                [(x, y) for x, y, _bulge in points],
                close=closed,
                dxfattribs=attribs,
            )
        try:
            width = float(entity.get("constant_width", 0.0))
        except (TypeError, ValueError):
            width = 0.0
        if width > 0:
            polyline.dxf.const_width = width
        polyline.dxf.flags = int(polyline.dxf.flags) | LWPOLYLINE_PLINEGEN
        return True

    if entity_type == "POINT":
        msp.add_point((float(entity["x"]), float(entity["y"])), dxfattribs=attribs)
        return True

    if entity_type == "CIRCLE":
        msp.add_circle(
            (float(entity["center_x"]), float(entity["center_y"])),
            abs(float(entity["radius"])),
            dxfattribs=attribs,
        )
        return True

    if entity_type == "ARC":
        msp.add_arc(
            (float(entity["center_x"]), float(entity["center_y"])),
            abs(float(entity["radius"])),
            float(entity["start_angle"]),
            float(entity["end_angle"]),
            dxfattribs=attribs,
        )
        return True

    if entity_type == "ELLIPSE":
        major_axis = (
            float(entity["major_axis_x"]),
            float(entity["major_axis_y"]),
            0.0,
        )
        msp.add_ellipse(
            (float(entity["center_x"]), float(entity["center_y"])),
            major_axis,
            float(entity.get("minor_ratio", 1.0)),
            float(entity.get("start_param", 0.0)),
            float(entity.get("end_param", math.tau)),
            dxfattribs=attribs,
        )
        return True

    if entity_type == "TEXT":
        # JWW pen_style maps to CAD linetype for geometry only. Single-line text
        # should stay solid like CAD/图签 attributes, not inherit dashed strokes.
        attribs.pop("linetype", None)
        attribs = {
            **attribs,
            "height": float(entity.get("height", 2.5)),
            "rotation": float(entity.get("rotation", 0.0)),
            "style": str(entity.get("style", "Standard") or "Standard"),
        }
        try:
            width_factor = float(entity.get("width_factor", 1.0) or 1.0)
        except (TypeError, ValueError):
            width_factor = 1.0
        if width_factor > 0:
            attribs["width"] = width_factor
        content = repair_jww_simplified_chinese(str(entity.get("content", "")))
        text = msp.add_text(content, dxfattribs=attribs)
        _place_jww_text(text, entity)
        return True

    if entity_type == "SOLID":
        points = [
            (float(entity["x1"]), float(entity["y1"])),
            (float(entity["x2"]), float(entity["y2"])),
            (float(entity["x3"]), float(entity["y3"])),
            (float(entity["x4"]), float(entity["y4"])),
        ]
        msp.add_solid(points, dxfattribs=attribs)
        return True

    if entity_type == "FILLED_POLYGON":
        points = [
            (float(point["x"]), float(point["y"]))
            for point in entity.get("points", [])
            if isinstance(point, dict) and "x" in point and "y" in point
        ]
        if len(points) < 3:
            return False
        # Keep the polygon as a boundary until the source JWW CircleSolid
        # parameters are available.  Review clouds are linework, not fills;
        # reconstructing them as HATCH entities produces solid blobs.
        msp.add_lwpolyline(points, close=True, dxfattribs=attribs)
        return True

    if entity_type == "SOLID_DISK":
        try:
            diameter = float(entity.get("diameter", 0.0))
        except (TypeError, ValueError):
            return False
        radius = abs(diameter) / 2.0
        if radius <= 0:
            return False
        center_x = float(entity["x"])
        center_y = float(entity["y"])
        hatch_attribs = {key: value for key, value in attribs.items() if key != "linetype"}
        hatch = msp.add_hatch(dxfattribs=hatch_attribs)
        color = int(attribs.get("color", 7))
        hatch.set_solid_fill(color=color)
        edge = hatch.paths.add_edge_path()
        edge.add_arc(
            center=(center_x, center_y),
            radius=radius,
            start_angle=0.0,
            end_angle=360.0,
        )
        return True

    if entity_type == CAD_DIMENSION_TYPE:
        doc = getattr(msp, "doc", None)
        style_name = DEFAULT_CAD_STYLE_NAME
        if doc is not None:
            try:
                style_name = str(doc.header.get("$TEXTSTYLE", style_name) or style_name)
            except Exception:
                pass
        return add_cad_dimension_to_layout(msp, entity, text_style=style_name)

    return False


def _positive_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def _jww_text_box_height(entity: dict[str, Any]) -> float:
    for key in ("jww_height", "size_y", "height"):
        box_height = _positive_float(entity.get(key))
        if box_height is not None:
            return box_height
    return 2.5


def _jww_text_baseline_advance(entity: dict[str, Any]) -> float | None:
    """Baseline span of the JWW single-line text box in millimeters."""
    try:
        x = float(entity["x"])
        y = float(entity["y"])
        end_x = float(entity["end_x"])
        end_y = float(entity["end_y"])
    except (KeyError, TypeError, ValueError):
        return None
    length = math.hypot(end_x - x, end_y - y)
    if length <= 1e-12:
        return None
    return length


def _jww_text_box_middle_center(entity: dict[str, Any]) -> tuple[float, float] | None:
    """JWW single-line text is a baseline box; CAD 中中 is the box center."""
    try:
        x = float(entity["x"])
        y = float(entity["y"])
        end_x = float(entity["end_x"])
        end_y = float(entity["end_y"])
    except (KeyError, TypeError, ValueError):
        return None
    dx = end_x - x
    dy = end_y - y
    length = math.hypot(dx, dy)
    box_height = _jww_text_box_height(entity)
    if length <= 1e-12:
        try:
            angle = math.radians(float(entity.get("rotation", 0.0) or 0.0))
        except (TypeError, ValueError):
            angle = 0.0
        unit_x = math.cos(angle)
        unit_y = math.sin(angle)
    else:
        unit_x = dx / length
        unit_y = dy / length
    normal_x = -unit_y
    normal_y = unit_x
    return (
        (x + end_x) * 0.5 + normal_x * box_height * 0.5,
        (y + end_y) * 0.5 + normal_y * box_height * 0.5,
    )


def _ensure_appid(doc: ezdxf.document.Drawing, name: str) -> None:
    if name in doc.appids:
        return
    try:
        doc.appids.new(name)
    except Exception:
        pass


def _place_jww_text(text: Any, entity: dict[str, Any]) -> None:
    """Keep left-baseline insert for ODA/SHX Chinese; store JWW box metrics in XDATA."""
    text.set_placement((float(entity["x"]), float(entity["y"])))
    center = _jww_text_box_middle_center(entity)
    if center is None:
        return
    advance = _jww_text_baseline_advance(entity)
    box_height = _jww_text_box_height(entity)
    doc = getattr(text, "doc", None)
    if doc is None:
        return
    _ensure_appid(doc, JWW_TEXT_APPID)
    xdata: list[tuple[int, Any]] = [
        (1000, "BOX_CENTER"),
        (1010, (float(center[0]), float(center[1]), 0.0)),
    ]
    if advance is not None:
        xdata.extend(
            [
                (1000, "BOX_ADVANCE"),
                (1040, float(advance)),
                (1000, "BOX_HEIGHT"),
                (1040, float(box_height)),
            ]
        )
    try:
        text.set_xdata(JWW_TEXT_APPID, xdata)
    except Exception:
        pass


def _apply_cad_text_style(doc: ezdxf.document.Drawing, settings: TextSettings | None) -> None:
    cfg = settings or TextSettings()
    style_name = str(cfg.style_name or "").strip() or DEFAULT_CAD_STYLE_NAME
    shx_font = cad_style_font_filename(cfg.shx_font, default=DEFAULT_SHX_FONT)
    big_font = (
        cad_style_font_filename(cfg.big_font)
        if cfg.use_big_font and str(cfg.big_font or "").strip()
        else ""
    )
    if style_name in doc.styles:
        style = doc.styles.get(style_name)
    else:
        style = doc.styles.add(style_name, font=shx_font)
    style.dxf.font = shx_font
    style.dxf.bigfont = big_font
    style.discard_extended_font_data()
    doc.header["$TEXTSTYLE"] = style_name


def _apply_chinese_simplified_codepage(doc: ezdxf.document.Drawing) -> None:
    doc.encoding = CHINESE_SIMPLIFIED_ENCODING
    doc.header["$DWGCODEPAGE"] = CHINESE_SIMPLIFIED_CODEPAGE


def _dxf_output_encoding(doc: ezdxf.document.Drawing) -> str:
    return "utf-8" if doc.dxfversion >= "AC1021" else CHINESE_SIMPLIFIED_ENCODING


def apply_zoom_extents(doc: ezdxf.document.Drawing) -> None:
    from ezdxf import bbox, zoom

    msp = doc.modelspace()
    try:
        zoom.extents(msp)
        return
    except AttributeError:
        pass
    extents = bbox.extents(msp.query("*"), fast=True)
    if extents is not None and extents.has_data:
        zoom.center(msp, extents.center, extents.size)


JWW_MODEL_LTSCALE = 3.0

_LINETYPE_HEADER_KEYS = (
    "$LTSCALE",
    "$CELTSCALE",
    "$PSLTSCALE",
    "$PLINEGEN",
    "$FILLMODE",
    "$MEASUREMENT",
)


def copy_linetype_header_settings(
    source: ezdxf.document.Drawing,
    target: ezdxf.document.Drawing,
) -> None:
    """Keep global linetype scale when cloning/splitting drawings."""
    for key in _LINETYPE_HEADER_KEYS:
        try:
            if key in source.header:
                target.header[key] = source.header.get(key)
        except Exception:
            pass


def prepare_dxf_linetype_scale_for_pdf(
    doc: ezdxf.document.Drawing,
    *,
    reference: ezdxf.document.Drawing | None = None,
) -> None:
    """Align program-render PDF linetype spacing with model-space DWG display."""
    if reference is not None:
        copy_linetype_header_settings(reference, doc)
    try:
        doc.header["$PSLTSCALE"] = 0
    except Exception:
        pass


def finalize_and_save_dxf(
    doc: ezdxf.document.Drawing,
    output_path: str | Path,
    text_settings: TextSettings | None = None,
) -> None:
    _apply_chinese_simplified_codepage(doc)
    _apply_cad_text_style(doc, text_settings)
    apply_zoom_extents(doc)
    doc.saveas(output_path, encoding=_dxf_output_encoding(doc))


def finalize_split_drawing_for_save(
    doc: ezdxf.document.Drawing,
    output_path: str | Path,
    text_settings: TextSettings | None = None,
) -> None:
    finalize_and_save_dxf(doc, output_path, text_settings)


def write_entities_to_dxf(
    output_path: str | Path,
    layers: list[dict[str, Any]],
    entities: list[dict[str, Any]],
    *,
    dxf_version: str = "AC1024",
    text_settings: TextSettings | None = None,
) -> dict[str, int]:
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    doc = ezdxf.new(dxfversion=dxf_version)
    doc.units = units.MM
    doc.header["$MEASUREMENT"] = 1
    try:
        doc.header["$DIMDSEP"] = 46
    except Exception:
        pass
    _apply_chinese_simplified_codepage(doc)
    setup_linetypes(doc)
    doc.header["$LTSCALE"] = 3.0
    doc.header["$CELTSCALE"] = 1.0
    doc.header["$PSLTSCALE"] = 0
    doc.header["$PLINEGEN"] = 1
    doc.header["$FILLMODE"] = 1
    _ensure_layers(doc, layers)
    if "0" not in doc.layers:
        doc.layers.add("0")
    _apply_cad_text_style(doc, text_settings)

    msp = doc.modelspace()
    known_linetypes = {str(item.dxf.name).upper() for item in doc.linetypes}
    stats = {"written": 0, "skipped": 0}
    for entity in entities:
        if _add_entity(msp, entity, known_linetypes=known_linetypes):
            stats["written"] += 1
        else:
            stats["skipped"] += 1

    finalize_and_save_dxf(doc, target, text_settings)
    return stats
