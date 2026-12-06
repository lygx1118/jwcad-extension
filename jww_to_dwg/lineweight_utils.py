from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ezdxf.lldxf.const import (
    LINEWEIGHT_BYBLOCK,
    LINEWEIGHT_BYLAYER,
    LINEWEIGHT_DEFAULT,
    VALID_DXF_LINEWEIGHTS,
)

# ezdxf resolves lineweight 0 to 0.01 mm for PDF stroke.
HAIRLINE_DXF_LINEWEIGHT = 0
# Treat resolved widths at or below this as device hairlines (do not scale with fit).
HAIRLINE_MAX_MM = 0.012

# SHX/bigfont text is rendered as stroked glyph paths in PDF.
# Linetype is forced to CONTINUOUS separately; stroke width is user-configurable.
PDF_TEXT_STROKE_THINNEST = "最细"
PDF_TEXT_STROKE_THIN = "细"
PDF_TEXT_STROKE_MEDIUM = "中"
PDF_TEXT_STROKE_THICK = "粗"
PDF_TEXT_STROKE_LEVELS = (
    PDF_TEXT_STROKE_THINNEST,
    PDF_TEXT_STROKE_THIN,
    PDF_TEXT_STROKE_MEDIUM,
    PDF_TEXT_STROKE_THICK,
)
DEFAULT_PDF_TEXT_STROKE_LEVEL = PDF_TEXT_STROKE_THIN

# Backward-compatible aliases for the default "细" profile.
PDF_TEXT_STROKE_MM = 0.06
PDF_TEXT_STROKE_RATIO = 0.02


@dataclass(frozen=True)
class PdfTextStrokeProfile:
    min_mm: float
    height_ratio: float


_PDF_TEXT_STROKE_PROFILES: dict[str, PdfTextStrokeProfile] = {
    # 最细：固定发丝线宽，不随字高放大，接近 CAD SHX 在任意缩放下仍显细线的效果。
    PDF_TEXT_STROKE_THINNEST: PdfTextStrokeProfile(0.01, 0.0),
    PDF_TEXT_STROKE_THIN: PdfTextStrokeProfile(0.06, 0.020),
    PDF_TEXT_STROKE_MEDIUM: PdfTextStrokeProfile(0.10, 0.030),
    PDF_TEXT_STROKE_THICK: PdfTextStrokeProfile(0.16, 0.045),
}


def normalize_pdf_text_stroke_level(level: str | None) -> str:
    text = str(level or "").strip()
    if text in _PDF_TEXT_STROKE_PROFILES:
        return text
    return DEFAULT_PDF_TEXT_STROKE_LEVEL


def pdf_text_stroke_profile(level: str | None = None) -> PdfTextStrokeProfile:
    return _PDF_TEXT_STROKE_PROFILES[normalize_pdf_text_stroke_level(level)]

_TEXT_DXF_TYPES = frozenset({"TEXT", "MTEXT", "ATTRIB", "ATTDEF"})

_DEFAULT_LINEWEIGHTS = frozenset(
    {
        LINEWEIGHT_BYLAYER,
        LINEWEIGHT_BYBLOCK,
        LINEWEIGHT_DEFAULT,
        0,
        25,
    }
)


def text_cap_height_mm(entity: Any) -> float:
    dxftype = str(getattr(entity, "dxftype", lambda: "")() or "").upper()
    try:
        if dxftype == "MTEXT":
            value = float(entity.dxf.char_height)
        elif dxftype in _TEXT_DXF_TYPES:
            value = float(entity.dxf.height)
        else:
            value = 0.0
    except (TypeError, ValueError, AttributeError):
        value = 0.0
    if value <= 0:
        return 2.5
    return value


def pdf_text_stroke_mm_from_height(
    cap_height: float,
    profile: PdfTextStrokeProfile | None = None,
) -> float:
    stroke = profile or pdf_text_stroke_profile()
    height = max(float(cap_height), 0.0)
    scaled = height * stroke.height_ratio if height > 0 else 0.0
    return max(stroke.min_mm, scaled)


def pdf_text_stroke_mm(
    entity: Any,
    profile: PdfTextStrokeProfile | None = None,
) -> float:
    return pdf_text_stroke_mm_from_height(text_cap_height_mm(entity), profile)


def entity_width_mm(entity: dict) -> float:
    try:
        width = float(entity.get("constant_width", 0.0) or 0.0)
    except (TypeError, ValueError):
        width = 0.0
    if width > 0:
        return width
    try:
        return float(entity.get("line_width_mm", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def mm_width_to_dxf_lineweight(width_mm: float) -> int:
    if width_mm <= 0:
        return HAIRLINE_DXF_LINEWEIGHT
    target = int(round(width_mm * 100))
    positive = [value for value in VALID_DXF_LINEWEIGHTS if value > 0]
    return min(positive, key=lambda value: abs(value - target))


def is_default_dxf_lineweight(lineweight: int) -> bool:
    return lineweight in _DEFAULT_LINEWEIGHTS
