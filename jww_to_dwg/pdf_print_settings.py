from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jww_to_dwg.dwg_split_settings import sanitize_filename_part
from jww_to_dwg.lineweight_utils import (
    DEFAULT_PDF_TEXT_STROKE_LEVEL,
    normalize_pdf_text_stroke_level,
)

PDF_MODE_SINGLE = "single"
PDF_MODE_COMBINED = "combined"
PDF_MODE_LABELS = {
    PDF_MODE_SINGLE: "单张 PDF 文件",
    PDF_MODE_COMBINED: "合成一个 PDF 文件",
}

PAPER_A0 = "A0"
PAPER_A1 = "A1"
PAPER_A2 = "A2"
PAPER_A3 = "A3"
PAPER_A4 = "A4"
PAPER_SIZE_OPTIONS = [PAPER_A0, PAPER_A1, PAPER_A2, PAPER_A3, PAPER_A4]
PAPER_SIZE_MM: dict[str, tuple[float, float]] = {
    PAPER_A0: (841.0, 1189.0),
    PAPER_A1: (594.0, 841.0),
    PAPER_A2: (420.0, 594.0),
    PAPER_A3: (297.0, 420.0),
    PAPER_A4: (210.0, 297.0),
}

ORIENTATION_PORTRAIT = "portrait"
ORIENTATION_LANDSCAPE = "landscape"
ORIENTATION_ADAPTIVE = "adaptive"
ORIENTATION_LABELS = {
    ORIENTATION_PORTRAIT: "纵向",
    ORIENTATION_LANDSCAPE: "横向",
    ORIENTATION_ADAPTIVE: "自适应",
}

PRINT_STYLE_COLOR = "color"
PRINT_STYLE_MONOCHROME = "monochrome"
PRINT_STYLE_LABELS = {
    PRINT_STYLE_COLOR: "彩色",
    PRINT_STYLE_MONOCHROME: "黑白",
}

PDF_RENDERER_PROGRAM = "program"
PDF_RENDERER_CAD = "cad"
PDF_RENDERER_LABELS = {
    PDF_RENDERER_PROGRAM: "程序渲染（SHX 描边）",
    PDF_RENDERER_CAD: "CAD 后台打印（AutoCAD/浩辰）",
}

CAD_APPLICATION_AUTOCAD = "AutoCAD"
CAD_APPLICATION_GSTARCAD = "浩辰 CAD"
DEFAULT_CAD_PLOT_DEVICE = "DWG To PDF.pc3"
DEFAULT_CAD_PLOT_STYLE = "monochrome.ctb"
PDF_COMBINED_NAME_FIXED = "fixed"
PDF_COMBINED_NAME_TAGS = "tags"
PDF_COMBINED_NAME_LABELS = {
    PDF_COMBINED_NAME_FIXED: "固定文件名",
    PDF_COMBINED_NAME_TAGS: "按图签命名（整套图号）",
}
DEFAULT_COMBINED_PDF_NAME = "合成.pdf"


def normalize_combined_pdf_name_mode(value: str | None) -> str:
    text = str(value or "").strip().casefold()
    if text in {PDF_COMBINED_NAME_FIXED, "fix", "fixed", "固定"}:
        return PDF_COMBINED_NAME_FIXED
    return PDF_COMBINED_NAME_TAGS


def normalize_combined_pdf_output_name(value: str | None) -> str:
    text = sanitize_filename_part(str(value or "").strip())
    if not text:
        text = Path(DEFAULT_COMBINED_PDF_NAME).stem
    stem = Path(text).stem or Path(DEFAULT_COMBINED_PDF_NAME).stem
    return f"{stem}.pdf"


@dataclass
class PdfPrintSettings:
    mode: str = PDF_MODE_SINGLE
    paper_size: str = PAPER_A3
    orientation: str = ORIENTATION_LANDSCAPE
    print_style: str = PRINT_STYLE_MONOCHROME
    print_after_jww_convert: bool = False
    overwrite: bool = False
    split_first: bool = False
    pdf_text_stroke: str = DEFAULT_PDF_TEXT_STROKE_LEVEL
    renderer: str = PDF_RENDERER_PROGRAM
    cad_application: str = CAD_APPLICATION_AUTOCAD
    cad_plot_device: str = DEFAULT_CAD_PLOT_DEVICE
    cad_plot_style: str = DEFAULT_CAD_PLOT_STYLE
    combined_name_mode: str = PDF_COMBINED_NAME_TAGS
    combined_output_name: str = DEFAULT_COMBINED_PDF_NAME

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.normalized_mode(),
            "paper_size": self.normalized_paper_size(),
            "orientation": self.normalized_orientation(),
            "print_style": self.normalized_print_style(),
            "print_after_jww_convert": bool(self.print_after_jww_convert),
            "overwrite": bool(self.overwrite),
            "split_first": bool(self.split_first),
            "pdf_text_stroke": self.normalized_pdf_text_stroke(),
            "renderer": self.normalized_renderer(),
            "cad_application": self.normalized_cad_application(),
            "cad_plot_device": self.normalized_cad_plot_device(),
            "cad_plot_style": self.normalized_cad_plot_style(),
            "combined_name_mode": self.normalized_combined_name_mode(),
            "combined_output_name": self.normalized_combined_output_name(),
        }

    def normalized_mode(self) -> str:
        mode = str(self.mode or "").strip().lower()
        if mode == PDF_MODE_COMBINED:
            return PDF_MODE_COMBINED
        return PDF_MODE_SINGLE

    def normalized_paper_size(self) -> str:
        paper = str(self.paper_size or "").strip().upper()
        if paper in PAPER_SIZE_MM:
            return paper
        return PAPER_A3

    def normalized_orientation(self) -> str:
        orientation = str(self.orientation or "").strip().lower()
        if orientation == ORIENTATION_LANDSCAPE:
            return ORIENTATION_LANDSCAPE
        if orientation == ORIENTATION_ADAPTIVE:
            return ORIENTATION_ADAPTIVE
        return ORIENTATION_PORTRAIT

    def normalized_print_style(self) -> str:
        style = str(self.print_style or "").strip().lower()
        if style == PRINT_STYLE_COLOR:
            return PRINT_STYLE_COLOR
        return PRINT_STYLE_MONOCHROME

    def normalized_pdf_text_stroke(self) -> str:
        return normalize_pdf_text_stroke_level(self.pdf_text_stroke)

    def normalized_renderer(self) -> str:
        renderer = str(self.renderer or "").strip().lower()
        if renderer == PDF_RENDERER_CAD:
            return PDF_RENDERER_CAD
        return PDF_RENDERER_PROGRAM

    def normalized_cad_application(self) -> str:
        application = str(self.cad_application or "").strip()
        if application in {CAD_APPLICATION_AUTOCAD, CAD_APPLICATION_GSTARCAD}:
            return application
        return CAD_APPLICATION_AUTOCAD

    def normalized_cad_plot_device(self) -> str:
        text = str(self.cad_plot_device or "").strip() or DEFAULT_CAD_PLOT_DEVICE
        if not text.lower().endswith(".pc3"):
            return f"{text}.pc3"
        return text

    def normalized_cad_plot_style(self) -> str:
        text = str(self.cad_plot_style or "").strip()
        if text in {DEFAULT_CAD_PLOT_STYLE, "grayscale.ctb", "无"}:
            return text
        return DEFAULT_CAD_PLOT_STYLE

    def uses_cad_renderer(self) -> bool:
        return self.normalized_renderer() == PDF_RENDERER_CAD

    def normalized_combined_name_mode(self) -> str:
        return normalize_combined_pdf_name_mode(self.combined_name_mode)

    def uses_fixed_combined_name(self) -> bool:
        return self.normalized_combined_name_mode() == PDF_COMBINED_NAME_FIXED

    def normalized_combined_output_name(self) -> str:
        return normalize_combined_pdf_output_name(self.combined_output_name)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "PdfPrintSettings":
        if not isinstance(data, dict):
            return cls()
        mode = str(data.get("mode", PDF_MODE_SINGLE) or PDF_MODE_SINGLE).strip().lower()
        if mode not in {PDF_MODE_SINGLE, PDF_MODE_COMBINED}:
            mode = PDF_MODE_SINGLE
        paper = str(data.get("paper_size", PAPER_A3) or PAPER_A3).strip().upper()
        if paper not in PAPER_SIZE_MM:
            paper = PAPER_A3
        orientation = str(data.get("orientation", ORIENTATION_LANDSCAPE) or ORIENTATION_LANDSCAPE).strip().lower()
        if orientation not in {ORIENTATION_PORTRAIT, ORIENTATION_LANDSCAPE, ORIENTATION_ADAPTIVE}:
            orientation = ORIENTATION_LANDSCAPE
        print_style = str(data.get("print_style", PRINT_STYLE_MONOCHROME) or PRINT_STYLE_MONOCHROME).strip().lower()
        if print_style not in {PRINT_STYLE_COLOR, PRINT_STYLE_MONOCHROME}:
            print_style = PRINT_STYLE_MONOCHROME
        renderer = str(data.get("renderer", PDF_RENDERER_PROGRAM) or PDF_RENDERER_PROGRAM).strip().lower()
        if renderer not in {PDF_RENDERER_PROGRAM, PDF_RENDERER_CAD}:
            renderer = PDF_RENDERER_PROGRAM
        cad_application = str(data.get("cad_application", CAD_APPLICATION_AUTOCAD) or CAD_APPLICATION_AUTOCAD).strip()
        if cad_application not in {CAD_APPLICATION_AUTOCAD, CAD_APPLICATION_GSTARCAD}:
            cad_application = CAD_APPLICATION_AUTOCAD
        cad_plot_device = str(
            data.get("cad_plot_device", DEFAULT_CAD_PLOT_DEVICE) or DEFAULT_CAD_PLOT_DEVICE
        ).strip()
        cad_plot_style = str(
            data.get("cad_plot_style", DEFAULT_CAD_PLOT_STYLE) or DEFAULT_CAD_PLOT_STYLE
        ).strip()
        return cls(
            mode=mode,
            paper_size=paper,
            orientation=orientation,
            print_style=print_style,
            print_after_jww_convert=bool(data.get("print_after_jww_convert", False)),
            overwrite=bool(data.get("overwrite", False)),
            split_first=bool(data.get("split_first", False)),
            pdf_text_stroke=normalize_pdf_text_stroke_level(
                str(data.get("pdf_text_stroke", "") or DEFAULT_PDF_TEXT_STROKE_LEVEL)
            ),
            renderer=renderer,
            cad_application=cad_application,
            cad_plot_device=cad_plot_device,
            cad_plot_style=cad_plot_style,
            combined_name_mode=normalize_combined_pdf_name_mode(
                str(data.get("combined_name_mode", PDF_COMBINED_NAME_TAGS) or PDF_COMBINED_NAME_TAGS)
            ),
            combined_output_name=normalize_combined_pdf_output_name(
                str(data.get("combined_output_name", DEFAULT_COMBINED_PDF_NAME) or DEFAULT_COMBINED_PDF_NAME)
            ),
        )


def orientation_from_frame_size(width_mm: float, height_mm: float) -> str:
    if width_mm >= height_mm:
        return ORIENTATION_LANDSCAPE
    return ORIENTATION_PORTRAIT


def resolve_page_orientation(
    settings: PdfPrintSettings,
    *,
    frame_width_mm: float | None = None,
    frame_height_mm: float | None = None,
) -> str:
    orientation = settings.normalized_orientation()
    if orientation != ORIENTATION_ADAPTIVE:
        return orientation
    if frame_width_mm is not None and frame_height_mm is not None:
        return orientation_from_frame_size(frame_width_mm, frame_height_mm)
    return ORIENTATION_LANDSCAPE


def paper_page_size_mm(paper_size: str, orientation: str) -> tuple[float, float]:
    short_side, long_side = PAPER_SIZE_MM[paper_size]
    if orientation == ORIENTATION_LANDSCAPE:
        return long_side, short_side
    return short_side, long_side


def validate_pdf_print_settings(settings: PdfPrintSettings) -> None:
    if settings.normalized_mode() not in {PDF_MODE_SINGLE, PDF_MODE_COMBINED}:
        raise ValueError("请选择 PDF 输出方式：单张 PDF 或合成一个 PDF。")
    if settings.normalized_paper_size() not in PAPER_SIZE_MM:
        raise ValueError("请选择纸张：A0、A1、A2、A3 或 A4。")
    if settings.normalized_orientation() not in {
        ORIENTATION_PORTRAIT,
        ORIENTATION_LANDSCAPE,
        ORIENTATION_ADAPTIVE,
    }:
        raise ValueError("请选择打印方向：横向、纵向或自适应。")
    if settings.normalized_print_style() not in {PRINT_STYLE_COLOR, PRINT_STYLE_MONOCHROME}:
        raise ValueError("请选择打印样式：彩色或黑白。")
    if settings.normalized_renderer() not in {PDF_RENDERER_PROGRAM, PDF_RENDERER_CAD}:
        raise ValueError("请选择 PDF 打印方式：程序渲染或 CAD 后台打印。")
    if settings.uses_cad_renderer():
        from jww_to_dwg.cad_pdf_printer import is_cad_pdf_available

        if not is_cad_pdf_available():
            raise ValueError("CAD 后台打印需要安装 pywin32，当前环境不可用。")
