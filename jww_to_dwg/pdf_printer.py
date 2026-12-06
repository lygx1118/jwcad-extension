from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import ezdxf
from pypdf import PdfReader, PdfWriter

from jww_to_dwg.lineweight_utils import (
    HAIRLINE_DXF_LINEWEIGHT,
    HAIRLINE_MAX_MM,
    PDF_TEXT_STROKE_MM,
    _TEXT_DXF_TYPES,
    is_default_dxf_lineweight,
    mm_width_to_dxf_lineweight,
)
from jww_to_dwg.dwg_split_settings import (
    DEFAULT_NAMING_SEPARATOR,
    DWG_SPLIT_OUTPUT_DIRNAME,
    PDF_SPLIT_OUTPUT_DIRNAME,
    DwgSplitSettings,
    build_split_filename,
    companion_dxf_path_for_dwg,
)
from jww_to_dwg.output_naming import drawing_number_from_named_stem, numbered_copy_name
from jww_to_dwg.dxf_writer import prepare_dxf_linetype_scale_for_pdf
from jww_to_dwg.dwg_splitter import (
    _convert_single_dxf_to_dwg,
    _convert_single_dwg_to_dxf,
    detect_frame_units,
    load_cad_frame_templates,
    maybe_unrotate_dxf_drawing,
    read_frame_unit_naming_values,
)
from jww_to_dwg.pdf_fonts import (
    PdfFontFallbackReporter,
    PdfRenderContext,
    PdfTextFrontend,
    apply_cad_text_width_factors_for_pdf,
    attach_cad_text_engine,
    prepare_dxf_text_for_pdf,
    use_cad_dual_shx_text_renderer,
)
from jww_to_dwg.text_settings import TextSettings
from jww_to_dwg.cad_pdf_printer import CadPdfSession, is_cad_pdf_available, print_dwg_to_pdf_via_cad
from jww_to_dwg.pdf_print_settings import (
    ORIENTATION_ADAPTIVE,
    ORIENTATION_LANDSCAPE,
    PDF_MODE_COMBINED,
    PDF_MODE_SINGLE,
    PRINT_STYLE_COLOR,
    PdfPrintSettings,
    orientation_from_frame_size,
    paper_page_size_mm,
)
from jww_to_dwg.job_control import JobCancelled, checkpoint
from jww_to_dwg.titleblock_settings import TitleblockSettings, parse_match_tolerance
from jww_to_dwg.stage_progress import StageProgressTracker

LogCallback = Callable[[str], None]
ProgressCallback = Callable[[int, int, str], None]
StageProgressCallback = ProgressCallback


@dataclass
class PdfPrintFileResult:
    source_dwg: Path
    success: bool = False
    output_files: list[Path] = field(default_factory=list)
    message: str = ""


@dataclass
class PdfPrintBatchResult:
    success_count: int = 0
    failure_count: int = 0
    pdf_file_count: int = 0
    file_results: list[PdfPrintFileResult] = field(default_factory=list)


def _log(logger: LogCallback | None, message: str) -> None:
    if logger:
        logger(message)


def pdf_output_dir_for_dwg(dwg_path: Path) -> Path:
    parent = dwg_path.parent
    if parent.name.casefold() == DWG_SPLIT_OUTPUT_DIRNAME.casefold():
        return parent.parent / PDF_SPLIT_OUTPUT_DIRNAME
    return parent / PDF_SPLIT_OUTPUT_DIRNAME


def group_dwgs_for_combined_pdf(paths: list[Path]) -> dict[Path, list[Path]]:
    groups: dict[Path, list[Path]] = {}
    for path in paths:
        parent = path.parent
        if parent.name.casefold() == DWG_SPLIT_OUTPUT_DIRNAME.casefold():
            key = parent.parent
        else:
            key = parent
        groups.setdefault(key, []).append(path)
    for key in groups:
        groups[key].sort(key=lambda item: item.name.casefold())
    return groups


def _output_path_taken(path: Path, *, reserved: set[str]) -> bool:
    key = str(path.resolve()).casefold()
    if key in reserved:
        return True
    return path.is_file()


def _allocate_output_path(
    output_dir: Path,
    desired_name: str,
    *,
    overwrite: bool,
    reserved: set[str],
) -> Path:
    candidate = output_dir / desired_name
    key = str(candidate.resolve()).casefold()
    taken = _output_path_taken(candidate, reserved=reserved)
    if not taken or (overwrite and key not in reserved):
        reserved.add(key)
        return candidate
    suffix = Path(desired_name).suffix or ".pdf"
    index = 1
    while True:
        name = numbered_copy_name(desired_name, index, default_suffix=suffix)
        candidate = output_dir / name
        if not _output_path_taken(candidate, reserved=reserved):
            reserved.add(str(candidate.resolve()).casefold())
            return candidate
        index += 1


def _fit_axes_to_page(ax, page_width_mm: float, page_height_mm: float, *, margin: float = 0.02) -> None:
    xmin, xmax = ax.get_xlim()
    ymin, ymax = ax.get_ylim()
    content_w = max(float(xmax - xmin), 1e-6)
    content_h = max(float(ymax - ymin), 1e-6)
    cx = (xmin + xmax) / 2.0
    cy = (ymin + ymax) / 2.0
    page_aspect = page_width_mm / page_height_mm
    content_aspect = content_w / content_h
    if content_aspect > page_aspect:
        half_w = content_w / 2.0 / max(1.0 - 2.0 * margin, 0.1)
        half_h = half_w / page_aspect
    else:
        half_h = content_h / 2.0 / max(1.0 - 2.0 * margin, 0.1)
        half_w = half_h * page_aspect
    ax.set_xlim(cx - half_w, cx + half_w)
    ax.set_ylim(cy - half_h, cy + half_h)
    ax.set_aspect("equal", adjustable="box")
    ax.set_axis_off()


def detect_dxf_page_orientation(
    doc: ezdxf.document.Drawing,
    print_settings: PdfPrintSettings,
    *,
    templates=None,
    match_tolerance: float = 1.0,
    titleblock_settings: TitleblockSettings | None = None,
) -> str:
    orientation = print_settings.normalized_orientation()
    if orientation != ORIENTATION_ADAPTIVE:
        return orientation

    frames = detect_frame_units(
        doc,
        list(templates or []),
        match_tolerance,
        titleblock_settings=titleblock_settings,
    )
    if frames:
        rect = frames[0].rect
        if titleblock_settings is not None and bool(
            getattr(titleblock_settings, "unrotate_cw90_frames", False)
        ) and bool(getattr(rect, "stamp_rotated", False)):
            return orientation_from_frame_size(rect.height, rect.width)
        return orientation_from_frame_size(rect.width, rect.height)

    from ezdxf import bbox

    extents = bbox.extents(doc.modelspace(), fast=True)
    if extents is not None and extents.has_data:
        width_mm = float(extents.extmax.x) - float(extents.extmin.x)
        height_mm = float(extents.extmax.y) - float(extents.extmin.y)
        if width_mm > 0 and height_mm > 0:
            return orientation_from_frame_size(width_mm, height_mm)

    return ORIENTATION_LANDSCAPE


def _drawing_config_for_print_style(print_settings: PdfPrintSettings):
    from ezdxf.addons.drawing import config

    style_kwargs: dict = {}
    if print_settings.normalized_print_style() != PRINT_STYLE_COLOR:
        style_kwargs = {
            "background_policy": config.BackgroundPolicy.WHITE,
            "color_policy": config.ColorPolicy.BLACK,
        }
    return config.Configuration(
        lineweight_policy=config.LineweightPolicy.ABSOLUTE,
        lineweight_scaling=1.0,
        **style_kwargs,
    )


def _fix_dxf_text_for_pdf(entity) -> None:
    try:
        entity.dxf.linetype = "Continuous"
    except Exception:
        pass


def _positive_width(value: object) -> float:
    try:
        width = abs(float(value or 0.0))
    except (TypeError, ValueError):
        return 0.0
    return width if width > 1e-9 else 0.0


def _lwpolyline_geometric_width(entity) -> float:
    width = 0.0
    try:
        if entity.dxf.hasattr("const_width"):
            width = max(width, _positive_width(entity.dxf.const_width))
    except Exception:
        pass
    if width > 0:
        return width
    try:
        for _x, _y, start_width, end_width, _bulge in entity.lwpoints:
            width = max(width, _positive_width(start_width), _positive_width(end_width))
    except Exception:
        pass
    return width


def _polyline_geometric_width(entity) -> float:
    width = 0.0
    try:
        if not bool(getattr(entity, "is_2d_polyline", False)):
            return 0.0
    except Exception:
        return 0.0
    for attr in ("default_start_width", "default_end_width"):
        try:
            if entity.dxf.hasattr(attr):
                width = max(width, _positive_width(getattr(entity.dxf, attr)))
        except Exception:
            pass
    try:
        for vertex in entity.vertices:
            width = max(
                width,
                _positive_width(getattr(vertex.dxf, "start_width", 0.0)),
                _positive_width(getattr(vertex.dxf, "end_width", 0.0)),
            )
    except Exception:
        pass
    return width


def _flatten_polyline_width_for_pdf(entity) -> None:
    """Stroke polylines with DXF lineweight so CAD linetypes keep visible gaps."""
    dxftype = entity.dxftype()
    width = 0.0
    if dxftype == "LWPOLYLINE":
        width = _lwpolyline_geometric_width(entity)
    elif dxftype == "POLYLINE":
        width = _polyline_geometric_width(entity)
    else:
        return
    if width > 0:
        entity.dxf.lineweight = mm_width_to_dxf_lineweight(width)
    if dxftype == "LWPOLYLINE":
        try:
            if entity.dxf.hasattr("const_width"):
                entity.dxf.const_width = 0.0
        except Exception:
            pass
        try:
            points = [
                (x, y, 0.0, 0.0, bulge)
                for x, y, _start, _end, bulge in entity.lwpoints
            ]
            if points:
                entity.set_points(points, format="xyseb")
        except Exception:
            pass
        return
    try:
        if entity.dxf.hasattr("default_start_width"):
            entity.dxf.default_start_width = 0.0
        if entity.dxf.hasattr("default_end_width"):
            entity.dxf.default_end_width = 0.0
    except Exception:
        pass
    try:
        for vertex in entity.vertices:
            try:
                if vertex.dxf.hasattr("start_width"):
                    vertex.dxf.start_width = 0.0
                if vertex.dxf.hasattr("end_width"):
                    vertex.dxf.end_width = 0.0
            except Exception:
                pass
    except Exception:
        pass


def _fix_dxf_lineweight(entity) -> None:
    dxftype = entity.dxftype()
    if dxftype in _TEXT_DXF_TYPES:
        _fix_dxf_text_for_pdf(entity)
        return
    if dxftype in {"LWPOLYLINE", "POLYLINE"}:
        _flatten_polyline_width_for_pdf(entity)
        return
    if dxftype in {"LINE", "ARC", "CIRCLE"}:
        if is_default_dxf_lineweight(int(entity.dxf.lineweight)):
            entity.dxf.lineweight = HAIRLINE_DXF_LINEWEIGHT


def normalize_dxf_lineweights_for_pdf(doc: ezdxf.document.Drawing) -> None:
    """Ensure ODA round-tripped DXF keeps distinguishable stroke widths in PDF."""
    for layout in doc.layouts:
        for entity in layout:
            _fix_dxf_lineweight(entity)
    for block in doc.blocks:
        if block.name.startswith("*"):
            continue
        for entity in block:
            _fix_dxf_lineweight(entity)


def _resolve_program_render_dxf_path(
    source_dwg: Path,
    *,
    source_dxf: Path | None,
    oda_exe: Path,
    oda_version: str,
    staging: Path,
    hide_oda_ui: bool,
    logger: LogCallback | None = None,
) -> tuple[Path, ezdxf.document.Drawing | None]:
    """Prefer companion DXF so LTSCALE matches the conversion/split output."""
    candidates: list[Path] = []
    if source_dxf is not None and source_dxf.is_file():
        candidates.append(source_dxf)
    companion = companion_dxf_path_for_dwg(source_dwg)
    if companion is not None:
        candidates.append(companion)
    for path in candidates:
        _log(logger, f"使用已有中间 DXF 渲染：{path.name}")
        return path, ezdxf.readfile(str(path))
    _log(logger, f"正在 ODA 读取 {source_dwg.name} ...")
    dxf_path = _convert_single_dwg_to_dxf(
        source_dwg,
        oda_exe=oda_exe,
        oda_version=oda_version,
        staging=staging,
        hide_oda_ui=hide_oda_ui,
    )
    return dxf_path, None


def _layout_page_for_print(page_width_mm: float, page_height_mm: float, *, margin: float = 0.02):
    from ezdxf.addons.drawing import layout

    margin_x = page_width_mm * margin
    margin_y = page_height_mm * margin
    return layout.Page(
        page_width_mm,
        page_height_mm,
        units=layout.Units.mm,
        margins=layout.Margins(
            top=margin_y,
            right=margin_x,
            bottom=margin_y,
            left=margin_x,
        ),
    )


def layout_fit_scale_for_modelspace(
    msp,
    page_width_mm: float,
    page_height_mm: float,
    *,
    margin: float = 0.02,
) -> float:
    """Map DXF mm object widths onto paper the same way CAD scale-to-fit does."""
    from ezdxf import bbox
    from ezdxf.addons.drawing import layout
    from ezdxf.math import BoundingBox2d

    extents = bbox.extents(msp, fast=True)
    if extents is None or not extents.has_data:
        return 1.0
    render_box = BoundingBox2d([extents.extmin, extents.extmax])
    if not render_box.has_data:
        return 1.0
    page = _layout_page_for_print(page_width_mm, page_height_mm, margin=margin)
    settings = layout.Settings(fit_page=True)
    output_layout = layout.Layout(render_box, flip_y=True)
    final_page = output_layout.get_final_page(page, settings)
    content_size = output_layout.get_content_size(output_layout.get_rotation(settings))
    if content_size.x <= 1e-9:
        return 1.0
    content_size_mm = content_size * settings.scale
    fit = layout.fit_to_page(content_size_mm, final_page)
    if fit <= 0:
        return 1.0
    return float(content_size_mm.x * fit / content_size.x)


def _render_dxf_to_pdf_pymupdf(
    doc: ezdxf.document.Drawing,
    msp,
    pdf_path: Path,
    *,
    print_settings: PdfPrintSettings,
    page_width_mm: float,
    page_height_mm: float,
    draw_config,
    text_settings: TextSettings | None = None,
    font_reporter: PdfFontFallbackReporter | None = None,
    pdf_text_stroke: str | None = None,
    object_lineweight_scale: float = 1.0,
) -> None:
    from ezdxf.addons.drawing import layout
    from ezdxf.addons.drawing.pymupdf import PyMuPdfBackend, PyMuPdfRenderBackend

    class PdfPyMuPdfRenderBackend(PyMuPdfRenderBackend):
        _HAIRLINE_MAX_MM = HAIRLINE_MAX_MM

        def __init__(self, page, settings) -> None:
            super().__init__(page, settings)
            self.abs_min_stroke_width = 0.01

        def resolve_stroke_width(self, width: float) -> float:
            if width <= self._HAIRLINE_MAX_MM:
                return self.abs_min_stroke_width
            return super().resolve_stroke_width(width)

        def finish_line(self, shape, properties, close: bool) -> None:
            color = self.resolve_color(properties.color)
            width = self.resolve_stroke_width(properties.lineweight)
            shape.finish(
                width=width,
                color=color,
                fill=None,
                lineJoin=0,
                lineCap=0,
                stroke_opacity=self._stroke_opacity(properties),
                closePath=close,
                oc=self.get_optional_content_group(properties.layer),
            )

        def _stroke_opacity(self, properties) -> float:
            from ezdxf.addons.drawing.pymupdf import alpha_to_opacity
            return alpha_to_opacity(properties.color[7:9])

    class PdfPyMuPdfBackend(PyMuPdfBackend):
        @staticmethod
        def make_backend(page, settings):
            return PdfPyMuPdfRenderBackend(page, settings)

    backend = PdfPyMuPdfBackend()
    ctx = PdfRenderContext(
        doc,
        text_settings=text_settings,
        reporter=font_reporter,
        pdf_text_stroke=pdf_text_stroke,
        object_lineweight_scale=object_lineweight_scale,
    )
    with use_cad_dual_shx_text_renderer(
        reporter=font_reporter,
        default_shx=ctx._pdf_shx_path,
        default_big=ctx._pdf_big_path,
    ) as engine:
        frontend = PdfTextFrontend(ctx, backend, config=draw_config)
        attach_cad_text_engine(frontend, engine, ctx)
        frontend.draw_layout(msp, finalize=True)
    page = _layout_page_for_print(page_width_mm, page_height_mm)
    settings = layout.Settings(fit_page=True)
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_path.write_bytes(backend.get_pdf_bytes(page, settings=settings))


class _FixedLineweightMatplotlibBackend:
    """Matplotlib fallback: convert DXF mm lineweight to matplotlib points."""

    def __new__(cls, ax):
        from ezdxf.addons.drawing.matplotlib import MatplotlibBackend, POINTS

        class Backend(MatplotlibBackend):
            _HAIRLINE_MAX_MM = 0.012

            def get_lineweight(self, properties):
                assert self.config.min_lineweight is not None
                width_mm = properties.lineweight * self.config.lineweight_scaling
                if width_mm <= self._HAIRLINE_MAX_MM:
                    return 0.01
                width_pt = width_mm * POINTS
                return max(width_pt, 0.01)

        return Backend(ax)


def _render_dxf_to_pdf_matplotlib(
    doc: ezdxf.document.Drawing,
    msp,
    pdf_path: Path,
    *,
    page_width_mm: float,
    page_height_mm: float,
    draw_config,
    on_step: Callable[[str], None] | None = None,
    text_settings: TextSettings | None = None,
    font_reporter: PdfFontFallbackReporter | None = None,
    pdf_text_stroke: str | None = None,
    object_lineweight_scale: float = 1.0,
) -> None:
    import matplotlib.pyplot as plt
    if on_step:
        on_step("未安装 PyMuPDF，使用 matplotlib 渲染（线宽精度较低）...")

    width_in = page_width_mm / 25.4
    height_in = page_height_mm / 25.4
    fig = plt.figure(figsize=(width_in, height_in))
    ax = fig.add_axes([0, 0, 1, 1])
    ctx = PdfRenderContext(
        doc,
        text_settings=text_settings,
        reporter=font_reporter,
        pdf_text_stroke=pdf_text_stroke,
        object_lineweight_scale=object_lineweight_scale,
    )
    backend = _FixedLineweightMatplotlibBackend(ax)
    with use_cad_dual_shx_text_renderer(
        reporter=font_reporter,
        default_shx=ctx._pdf_shx_path,
        default_big=ctx._pdf_big_path,
    ) as engine:
        frontend = PdfTextFrontend(ctx, backend, config=draw_config)
        attach_cad_text_engine(frontend, engine, ctx)
        frontend.draw_layout(msp, finalize=True)
    _fit_axes_to_page(ax, page_width_mm, page_height_mm)
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(pdf_path), format="pdf", bbox_inches=None, pad_inches=0)
    plt.close(fig)


def render_dxf_to_pdf(
    dxf_path: Path,
    pdf_path: Path,
    *,
    print_settings: PdfPrintSettings,
    page_orientation: str | None = None,
    text_settings: TextSettings | None = None,
    linetype_reference: ezdxf.document.Drawing | None = None,
    on_step: Callable[[str], None] | None = None,
) -> None:
    draw_config = _drawing_config_for_print_style(print_settings)

    def _step(message: str) -> None:
        if on_step:
            on_step(message)

    paper_size = print_settings.normalized_paper_size()
    orientation = page_orientation or print_settings.normalized_orientation()
    if orientation == ORIENTATION_ADAPTIVE:
        orientation = ORIENTATION_LANDSCAPE
    page_width_mm, page_height_mm = paper_page_size_mm(paper_size, orientation)

    _step("正在读取 DXF 准备渲染 ...")
    doc = ezdxf.readfile(str(dxf_path))
    cfg = text_settings or TextSettings()
    prepare_dxf_linetype_scale_for_pdf(doc, reference=linetype_reference)
    try:
        ltscale = float(doc.header.get("$LTSCALE", 1.0) or 1.0)
    except (TypeError, ValueError):
        ltscale = 1.0
    _step(f"PDF 线型比例按 DWG 模型空间 LTSCALE={ltscale:g} 渲染。")
    normalize_dxf_lineweights_for_pdf(doc)
    apply_cad_text_width_factors_for_pdf(doc)
    stroke_level = print_settings.normalized_pdf_text_stroke()
    object_lineweight_scale = layout_fit_scale_for_modelspace(
        doc.modelspace(),
        page_width_mm,
        page_height_mm,
    )
    _step(
        f"PDF 对象粗线按布满图纸比例 {object_lineweight_scale:.3f} 与 CAD 打印对齐。"
    )
    font_setup = prepare_dxf_text_for_pdf(
        doc,
        text_settings=cfg,
        logger=_step,
        pdf_text_stroke=stroke_level,
    )
    msp = doc.modelspace()
    _step("正在绘制图元到页面 ...")

    try:
        from ezdxf.addons.drawing.pymupdf import is_pymupdf_installed

        use_pymupdf = is_pymupdf_installed
    except ImportError:
        use_pymupdf = False

    if use_pymupdf:
        _render_dxf_to_pdf_pymupdf(
            doc,
            msp,
            pdf_path,
            print_settings=print_settings,
            page_width_mm=page_width_mm,
            page_height_mm=page_height_mm,
            draw_config=draw_config,
            text_settings=cfg,
            font_reporter=font_setup.reporter,
            pdf_text_stroke=stroke_level,
            object_lineweight_scale=object_lineweight_scale,
        )
    else:
        _render_dxf_to_pdf_matplotlib(
            doc,
            msp,
            pdf_path,
            page_width_mm=page_width_mm,
            page_height_mm=page_height_mm,
            draw_config=draw_config,
            on_step=_step,
            text_settings=cfg,
            font_reporter=font_setup.reporter,
            pdf_text_stroke=stroke_level,
            object_lineweight_scale=object_lineweight_scale,
        )

    _step(f"正在保存 PDF：{pdf_path.name} ...")


def print_dwg_to_pdf(
    source_dwg: Path,
    target_pdf: Path,
    *,
    print_settings: PdfPrintSettings,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool = False,
    templates=None,
    match_tolerance: float = 1.0,
    text_settings: TextSettings | None = None,
    source_dxf: Path | None = None,
    stage_progress: StageProgressCallback | None = None,
    cad_session: CadPdfSession | None = None,
    logger: LogCallback | None = None,
    titleblock_settings: TitleblockSettings | None = None,
    naming_tags: list[str] | None = None,
) -> dict[str, str]:
    checkpoint()
    from jww_to_dwg.titleblock_settings import dwg_mode_is_read_only

    need_unrotate = bool(
        titleblock_settings is not None
        and bool(getattr(titleblock_settings, "unrotate_cw90_frames", False))
        and not dwg_mode_is_read_only(titleblock_settings)
        and templates
    )
    if print_settings.uses_cad_renderer() and not need_unrotate:
        if not is_cad_pdf_available():
            raise RuntimeError("CAD 后台打印需要安装 pywin32，当前环境不可用。")
        print_dwg_to_pdf_via_cad(
            source_dwg,
            target_pdf,
            print_settings=print_settings,
            oda_exe=oda_exe,
            oda_version=oda_version,
            hide_oda_ui=hide_oda_ui,
            templates=templates,
            match_tolerance=match_tolerance,
            session=cad_session,
            logger=logger,
            stage_progress=stage_progress,
            titleblock_settings=titleblock_settings,
        )
        return {}

    tracker = StageProgressTracker(stage_progress)
    tracker.set_total(6)
    naming_values: dict[str, str] = {}

    staging = Path(tempfile.mkdtemp(prefix="jww_dwg_pdf_"))
    try:
        tracker.indeterminate(f"正在准备 {source_dwg.name} 的 DXF ...")
        dxf_path, reference_doc = _resolve_program_render_dxf_path(
            source_dwg,
            source_dxf=source_dxf,
            oda_exe=oda_exe,
            oda_version=oda_version,
            staging=staging,
            hide_oda_ui=hide_oda_ui,
            logger=logger,
        )
        tracker.step(f"正在打开 {source_dwg.name} 的 DXF ...")
        doc = ezdxf.readfile(str(dxf_path))
        try:
            naming_values = _naming_values_from_dxf_doc(
                doc,
                templates=templates,
                match_tolerance=match_tolerance,
                tags=naming_tags or [],
                titleblock_settings=titleblock_settings,
            )
        except Exception as exc:
            naming_values = {}
            _log(logger, f"  !! 未能从图框读取 PDF 命名值：{exc}")
        plot_dwg = source_dwg
        if need_unrotate:
            frames = detect_frame_units(
                doc,
                list(templates or []),
                match_tolerance,
                titleblock_settings=titleblock_settings,
            )
            _updated, changed = maybe_unrotate_dxf_drawing(
                doc, frames, titleblock_settings
            )
            if changed:
                dxf_path = staging / f"{source_dwg.stem}_unrot.dxf"
                doc.saveas(str(dxf_path))
                if logger:
                    logger(f"  {source_dwg.name}：已按摆正后的横版图框准备 PDF")
                if print_settings.uses_cad_renderer():
                    plot_dwg = _convert_single_dxf_to_dwg(
                        dxf_path,
                        oda_exe=oda_exe,
                        oda_version=oda_version,
                        staging=staging / "unrot_dwg",
                        hide_oda_ui=hide_oda_ui,
                    )
        if print_settings.uses_cad_renderer():
            if not is_cad_pdf_available():
                raise RuntimeError("CAD 后台打印需要安装 pywin32，当前环境不可用。")
            print_dwg_to_pdf_via_cad(
                plot_dwg,
                target_pdf,
                print_settings=print_settings,
                oda_exe=oda_exe,
                oda_version=oda_version,
                hide_oda_ui=hide_oda_ui,
                templates=templates,
                match_tolerance=match_tolerance,
                session=cad_session,
                logger=logger,
                stage_progress=stage_progress,
                titleblock_settings=titleblock_settings,
            )
            return naming_values
        tracker.step("正在判断 PDF 打印方向 ...")
        page_orientation = detect_dxf_page_orientation(
            doc,
            print_settings,
            templates=templates,
            match_tolerance=match_tolerance,
            titleblock_settings=titleblock_settings,
        )
        render_dxf_to_pdf(
            dxf_path,
            target_pdf,
            print_settings=print_settings,
            page_orientation=page_orientation,
            text_settings=text_settings,
            linetype_reference=reference_doc,
            on_step=tracker.step,
        )
        return naming_values
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def pdf_filename_from_split_tags(
    split_settings: DwgSplitSettings,
    attrib_values: dict[str, str],
) -> str:
    """Build a PDF name with the same selected tags and separator as split DWG."""
    return build_split_filename(
        split_settings.selected_naming_tags,
        attrib_values,
        split_settings.naming_separator,
        extension=".pdf",
    )


def _try_pdf_name_from_values(
    split_settings: DwgSplitSettings,
    attrib_values: dict[str, str] | None,
) -> str | None:
    if not attrib_values or not split_settings.selected_naming_tags:
        return None
    try:
        return pdf_filename_from_split_tags(split_settings, attrib_values)
    except ValueError:
        return None


def _pdf_read_tags(
    split_settings: DwgSplitSettings,
    titleblock_settings: TitleblockSettings | None = None,
) -> list[str]:
    from jww_to_dwg.dwg_merger import merge_number_tags

    tags: list[str] = []
    seen: set[str] = set()

    def add(name: str) -> None:
        text = str(name or "").strip()
        if not text or text in seen:
            return
        seen.add(text)
        tags.append(text)

    for tag in merge_number_tags(titleblock_settings):
        add(tag)
    for tag in split_settings.selected_naming_tags or []:
        add(tag)
    return tags


def _combined_pdf_page_bookmark(
    attrib_values: dict[str, str] | None,
    fallback: str,
    *,
    naming_tags: list[str] | None = None,
    separator: str = DEFAULT_NAMING_SEPARATOR,
) -> str:
    """Bookmark for one combined-PDF page: that sheet's drawing number only."""
    from jww_to_dwg.dwg_merger import extract_drawing_number

    number = extract_drawing_number(attrib_values or {})
    if number:
        return number
    from_stem = drawing_number_from_named_stem(fallback, naming_tags, separator)
    return from_stem or fallback


def _try_combined_pdf_name_from_values(
    split_settings: DwgSplitSettings,
    frame_values: list[dict[str, str]],
) -> str | None:
    """Name one combined PDF with the suite drawing number (drop the last segment)."""
    if not frame_values or not split_settings.selected_naming_tags:
        return None
    from jww_to_dwg.dwg_merge_settings import aggregate_merge_naming_values

    aggregated = aggregate_merge_naming_values(
        frame_values,
        split_settings.selected_naming_tags,
    )
    return _try_pdf_name_from_values(split_settings, aggregated)


def _naming_values_from_dxf_doc(
    doc,
    *,
    templates,
    match_tolerance: float,
    tags: list[str],
    titleblock_settings: TitleblockSettings | None,
) -> dict[str, str]:
    if doc is None or not tags:
        return {}
    frames = detect_frame_units(
        doc,
        list(templates or []),
        match_tolerance,
        titleblock_settings=titleblock_settings,
    )
    if not frames:
        return {}
    values_list = [
        read_frame_unit_naming_values(doc, frame, tags, titleblock_settings)
        for frame in frames
    ]
    if len(values_list) == 1:
        return values_list[0]
    from jww_to_dwg.dwg_merge_settings import aggregate_merge_naming_values

    return aggregate_merge_naming_values(values_list, tags)


def _read_naming_values_from_dxf(
    dxf_path: Path,
    *,
    templates,
    match_tolerance: float,
    tags: list[str],
    titleblock_settings: TitleblockSettings | None,
) -> dict[str, str]:
    if not dxf_path.is_file() or not templates or not tags:
        return {}
    doc = ezdxf.readfile(str(dxf_path))
    return _naming_values_from_dxf_doc(
        doc,
        templates=templates,
        match_tolerance=match_tolerance,
        tags=tags,
        titleblock_settings=titleblock_settings,
    )


def _read_naming_values_via_cad(
    dwg_path: Path,
    *,
    cad_session: CadPdfSession,
    templates,
    match_tolerance: float,
    tags: list[str],
    titleblock_settings: TitleblockSettings | None,
) -> dict[str, str]:
    if cad_session.cad is None or not tags:
        return {}
    from jww_to_dwg.cad_dwg_ops import (
        CadDwgSession,
        detect_cad_frame_units,
        read_cad_frame_naming_values,
    )

    session = CadDwgSession()
    session.cad = cad_session.cad
    existing = session.find_open_document(dwg_path)
    doc = existing if existing is not None else session.open_document(dwg_path)
    try:
        frames = detect_cad_frame_units(
            doc,
            list(templates or []),
            match_tolerance,
            titleblock_settings=titleblock_settings,
        )
        if not frames:
            return {}
        values_list = [
            read_cad_frame_naming_values(doc, frame, tags, titleblock_settings)
            for frame in frames
        ]
        if len(values_list) == 1:
            return values_list[0]
        from jww_to_dwg.dwg_merge_settings import aggregate_merge_naming_values

        return aggregate_merge_naming_values(values_list, tags)
    finally:
        if existing is None:
            session.close_document(doc)


def _read_naming_values_for_pdf_dwg(
    dwg_path: Path,
    *,
    split_settings: DwgSplitSettings,
    templates,
    match_tolerance: float,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool,
    titleblock_settings: TitleblockSettings | None,
    source_dxf: Path | None = None,
    cad_session: CadPdfSession | None = None,
    allow_slow_read: bool = True,
    tags: list[str] | None = None,
) -> dict[str, str]:
    tags = list(tags if tags is not None else (split_settings.selected_naming_tags or []))
    if not tags:
        return {}
    dxf_candidates: list[Path] = []
    if source_dxf is not None and source_dxf.is_file():
        dxf_candidates.append(source_dxf)
    companion = companion_dxf_path_for_dwg(dwg_path)
    if companion is not None and companion not in dxf_candidates:
        dxf_candidates.append(companion)
    for dxf_path in dxf_candidates:
        try:
            values = _read_naming_values_from_dxf(
                dxf_path,
                templates=templates,
                match_tolerance=match_tolerance,
                tags=tags,
                titleblock_settings=titleblock_settings,
            )
        except Exception:
            continue
        if any(str(values.get(tag, "") or "").strip() for tag in tags):
            return values
    if cad_session is not None and allow_slow_read:
        try:
            values = _read_naming_values_via_cad(
                dwg_path,
                cad_session=cad_session,
                templates=templates,
                match_tolerance=match_tolerance,
                tags=tags,
                titleblock_settings=titleblock_settings,
            )
        except Exception:
            values = {}
        if any(str(values.get(tag, "") or "").strip() for tag in tags):
            return values
    if allow_slow_read and oda_exe is not None and templates:
        staging = Path(tempfile.mkdtemp(prefix="jww_pdf_name_"))
        try:
            dxf_path = _convert_single_dwg_to_dxf(
                dwg_path,
                oda_exe=oda_exe,
                oda_version=oda_version,
                staging=staging,
                hide_oda_ui=hide_oda_ui,
            )
            return _read_naming_values_from_dxf(
                dxf_path,
                templates=templates,
                match_tolerance=match_tolerance,
                tags=tags,
                titleblock_settings=titleblock_settings,
            )
        except Exception:
            return {}
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    return {}


def _pdf_name_for_dwg(
    dwg_path: Path,
    *,
    split_settings: DwgSplitSettings,
    templates,
    match_tolerance: float,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool,
    titleblock_settings: TitleblockSettings | None,
    source_dxf: Path | None = None,
    cad_session: CadPdfSession | None = None,
) -> str:
    values = _read_naming_values_for_pdf_dwg(
        dwg_path,
        split_settings=split_settings,
        templates=templates,
        match_tolerance=match_tolerance,
        oda_exe=oda_exe,
        oda_version=oda_version,
        hide_oda_ui=hide_oda_ui,
        titleblock_settings=titleblock_settings,
        source_dxf=source_dxf,
        cad_session=cad_session,
    )
    named = _try_pdf_name_from_values(split_settings, values)
    if named:
        return named
    return f"{dwg_path.stem}.pdf"


def _combined_pdf_name_for_group(
    group_key: Path,
    dwg_files: list[Path],
    *,
    split_settings: DwgSplitSettings,
    templates,
    match_tolerance: float,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool,
    source_stem: str | None,
    titleblock_settings: TitleblockSettings | None = None,
    source_dxf_by_dwg: dict[str, Path] | None = None,
    cad_session: CadPdfSession | None = None,
    frame_values: list[dict[str, str]] | None = None,
    print_settings: PdfPrintSettings | None = None,
) -> str:
    if print_settings is not None and print_settings.uses_fixed_combined_name():
        return print_settings.normalized_combined_output_name()
    if frame_values:
        named = _try_combined_pdf_name_from_values(split_settings, frame_values)
        if named:
            return named
    if dwg_files and split_settings.selected_naming_tags:
        collected: list[dict[str, str]] = []
        read_tags = _pdf_read_tags(split_settings, titleblock_settings)
        for index, dwg_path in enumerate(dwg_files):
            cached_dxf = None
            if source_dxf_by_dwg:
                cached_dxf = source_dxf_by_dwg.get(str(dwg_path.resolve()).casefold())
            values = _read_naming_values_for_pdf_dwg(
                dwg_path,
                split_settings=split_settings,
                templates=templates,
                match_tolerance=match_tolerance,
                oda_exe=oda_exe,
                oda_version=oda_version,
                hide_oda_ui=hide_oda_ui,
                titleblock_settings=titleblock_settings,
                source_dxf=cached_dxf,
                cad_session=cad_session,
                allow_slow_read=index == 0,
                tags=read_tags,
            )
            if any(
                str(values.get(tag, "") or "").strip()
                for tag in split_settings.selected_naming_tags
            ):
                collected.append(values)
        named = _try_combined_pdf_name_from_values(split_settings, collected)
        if named:
            return named
    if dwg_files:
        return f"{dwg_files[0].stem}.pdf"
    fallback = source_stem or group_key.name or "合并"
    return f"{fallback}.pdf"


def merge_pdf_files(items: list[tuple[Path, str]], output_pdf: Path) -> None:
    writer = PdfWriter()
    for pdf_path, bookmark_title in items:
        reader = PdfReader(str(pdf_path))
        start_page = len(writer.pages)
        for page in reader.pages:
            writer.add_page(page)
        writer.add_outline_item(bookmark_title, start_page)
    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    with output_pdf.open("wb") as handle:
        writer.write(handle)


def run_batch_pdf_print(
    input_files: list[Path],
    *,
    print_settings: PdfPrintSettings,
    split_settings: DwgSplitSettings,
    titleblock_settings: TitleblockSettings,
    oda_exe: Path | None,
    oda_version: str,
    hide_oda_ui: bool = False,
    source_stems: dict[Path, str] | None = None,
    source_dxf_by_dwg: dict[str, Path] | None = None,
    text_settings: TextSettings | None = None,
    logger: LogCallback | None = None,
    progress: ProgressCallback | None = None,
    stage_progress: StageProgressCallback | None = None,
) -> PdfPrintBatchResult:
    batch = PdfPrintBatchResult()
    if not input_files:
        _log(logger, "错误：未选择任何 DWG 文件。")
        return batch

    mode = print_settings.normalized_mode()
    reserved: set[str] = set()
    staging_root = Path(tempfile.mkdtemp(prefix="jww_pdf_batch_"))
    need_templates = (
        mode == PDF_MODE_COMBINED
        or print_settings.normalized_orientation() == ORIENTATION_ADAPTIVE
        or bool(split_settings.selected_naming_tags)
    )
    templates = None
    template_staging: Path | None = None
    tolerance = parse_match_tolerance(titleblock_settings.match_tolerance)
    pdf_text_settings = text_settings or TextSettings()
    uses_cad_renderer = print_settings.uses_cad_renderer()
    if logger:
        if uses_cad_renderer:
            _log(
                logger,
                "PDF 将通过后台 CAD 打印（"
                f"{print_settings.normalized_cad_application()}，"
                f"设备 {print_settings.normalized_cad_plot_device()}，"
                f"样式 {print_settings.normalized_cad_plot_style()}）。",
            )
        elif pdf_text_settings.use_big_font:
            _log(
                logger,
                "PDF 文字按 CAD SHX 描边渲染（西文 SHX + 大字体）；"
                f"字体：{pdf_text_settings.shx_font} + {pdf_text_settings.big_font}",
            )
        else:
            _log(
                logger,
                f"PDF 文字按 CAD SHX 描边渲染；字体：{pdf_text_settings.shx_font}",
            )
    if uses_cad_renderer and not is_cad_pdf_available():
        _log(logger, "!! CAD 后台打印需要安装 pywin32，当前环境不可用。")
        return batch
    frame_files = [str(path).strip() for path in titleblock_settings.frame_files if str(path).strip()]
    if need_templates and frame_files:
        if stage_progress:
            stage_progress(0, 0, "正在加载 CAD 图框模板...")
        if uses_cad_renderer:
            from jww_to_dwg.cad_dwg_ops import templates_from_stored_sizes

            templates = templates_from_stored_sizes(titleblock_settings)
            if templates:
                _log(logger, f"使用已缓存的 {len(templates)} 个图框尺寸（不经过 ODA）。")
            else:
                _log(logger, "未缓存图框尺寸，将按 DWG 内已有图框或全图范围确定打印窗口。")
        else:
            if oda_exe is None:
                raise ValueError("程序渲染打印需要指定 ODA File Converter 路径。")
            templates, template_staging = load_cad_frame_templates(
                titleblock_settings,
                oda_exe=oda_exe,
                oda_version=oda_version,
                logger=logger,
                hide_oda_ui=hide_oda_ui,
                progress=progress,
                stage_progress=stage_progress,
            )
    elif need_templates:
        _log(logger, "按 DWG 内已有图框识别打印范围（不套 CAD 图框模板）。")
    cad_session: CadPdfSession | None = None
    try:
        if uses_cad_renderer:
            cad_session = CadPdfSession(
                application=print_settings.normalized_cad_application(),
                logger=logger,
            )
            cad_session.connect()
        if mode == PDF_MODE_SINGLE:
            total = len(input_files)
            for current, source in enumerate(input_files, start=1):
                checkpoint()
                if progress:
                    progress(current - 1, total, f"正在打印 PDF {source.name} ({current}/{total})")
                if stage_progress:
                    stage_progress(0, 0, f"准备打印 {source.name} ({current}/{total}) ...")
                _log(logger, f"[{current}/{total}] {source.name}")
                result = PdfPrintFileResult(source_dwg=source)
                if not source.is_file():
                    result.message = f"找不到 DWG 文件：{source}"
                    batch.file_results.append(result)
                    batch.failure_count += 1
                    _log(logger, f"!! {result.message}")
                    continue
                output_dir = pdf_output_dir_for_dwg(source)
                cached_dxf = None
                if source_dxf_by_dwg:
                    cached_dxf = source_dxf_by_dwg.get(str(source.resolve()).casefold())
                pdf_name = _pdf_name_for_dwg(
                    source,
                    split_settings=split_settings,
                    templates=templates,
                    match_tolerance=tolerance,
                    oda_exe=oda_exe,
                    oda_version=oda_version,
                    hide_oda_ui=hide_oda_ui,
                    titleblock_settings=titleblock_settings,
                    source_dxf=cached_dxf,
                    cad_session=cad_session,
                )
                target = _allocate_output_path(
                    output_dir,
                    pdf_name,
                    overwrite=print_settings.overwrite,
                    reserved=reserved,
                )
                try:
                    print_dwg_to_pdf(
                        source,
                        target,
                        print_settings=print_settings,
                        oda_exe=oda_exe,
                        oda_version=oda_version,
                        hide_oda_ui=hide_oda_ui,
                        templates=templates,
                        match_tolerance=tolerance,
                        text_settings=pdf_text_settings,
                        source_dxf=cached_dxf,
                        stage_progress=stage_progress,
                        cad_session=cad_session,
                        logger=logger,
                        titleblock_settings=titleblock_settings,
                    )
                except JobCancelled:
                    _log(logger, "用户已取消，停止后续打印。")
                    raise
                except Exception as exc:
                    result.message = str(exc)
                    batch.file_results.append(result)
                    batch.failure_count += 1
                    _log(logger, f"!! {source.name} 打印 PDF 失败：{exc}")
                    continue
                result.success = True
                result.output_files.append(target)
                result.message = f"已生成 {target.name}"
                batch.file_results.append(result)
                batch.success_count += 1
                batch.pdf_file_count += 1
                _log(logger, f"  -> PDF 完成：{target}")
                if progress:
                    progress(current, total, f"已完成 {current}/{total}：{source.name}")
            if stage_progress:
                stage_progress(0, 0, "")
            return batch

        groups = group_dwgs_for_combined_pdf(input_files)
        total = len(groups)
        for current, (group_key, dwg_files) in enumerate(groups.items(), start=1):
            checkpoint()
            if progress:
                progress(current - 1, total, f"正在合并 PDF（{current}/{total}）")
            if stage_progress:
                stage_progress(0, 0, f"准备合并第 {current}/{total} 组 PDF ...")
            _log(logger, f"[{current}/{total}] 合并 {len(dwg_files)} 张 DWG")
            result = PdfPrintFileResult(source_dwg=group_key)
            temp_pdfs: list[tuple[Path, str]] = []
            collected_values: list[dict[str, str]] = []
            read_tags = _pdf_read_tags(split_settings, titleblock_settings)
            group_staging = staging_root / f"group_{current}"
            group_staging.mkdir(parents=True, exist_ok=True)
            partial_fail = False
            page_total = len(dwg_files)
            for index, source in enumerate(dwg_files, start=1):
                checkpoint()
                if stage_progress:
                    stage_progress(
                        index - 1,
                        page_total,
                        f"正在打印第 {index}/{page_total} 页：{source.name} ...",
                    )
                if not source.is_file():
                    _log(logger, f"  !! 找不到 DWG：{source.name}")
                    partial_fail = True
                    continue
                temp_pdf = group_staging / f"{index:03d}_{source.stem}.pdf"
                try:
                    cached_dxf = None
                    if source_dxf_by_dwg:
                        cached_dxf = source_dxf_by_dwg.get(str(source.resolve()).casefold())
                    printed_values = print_dwg_to_pdf(
                        source,
                        temp_pdf,
                        print_settings=print_settings,
                        oda_exe=oda_exe,
                        oda_version=oda_version,
                        hide_oda_ui=hide_oda_ui,
                        templates=templates,
                        match_tolerance=tolerance,
                        text_settings=pdf_text_settings,
                        source_dxf=cached_dxf,
                        stage_progress=stage_progress,
                        cad_session=cad_session,
                        logger=logger,
                        titleblock_settings=titleblock_settings,
                        naming_tags=read_tags,
                    )
                except JobCancelled:
                    _log(logger, "用户已取消，停止后续打印。")
                    raise
                except Exception as exc:
                    _log(logger, f"  !! {source.name} 打印 PDF 失败：{exc}")
                    partial_fail = True
                    continue
                values = printed_values or {}
                if not values:
                    values = _read_naming_values_for_pdf_dwg(
                        source,
                        split_settings=split_settings,
                        templates=templates,
                        match_tolerance=tolerance,
                        oda_exe=oda_exe,
                        oda_version=oda_version,
                        hide_oda_ui=hide_oda_ui,
                        titleblock_settings=titleblock_settings,
                        source_dxf=cached_dxf,
                        cad_session=cad_session,
                        allow_slow_read=index == 1 or cad_session is not None,
                        tags=read_tags,
                    )
                if values:
                    collected_values.append(values)
                temp_pdfs.append(
                    (
                        temp_pdf,
                        _combined_pdf_page_bookmark(
                            values,
                            source.stem,
                            naming_tags=read_tags,
                            separator=split_settings.naming_separator,
                        ),
                    )
                )
                if stage_progress:
                    stage_progress(index, page_total, f"已完成第 {index}/{page_total} 页：{source.name}")
            if not temp_pdfs:
                result.message = "未能生成任何单页 PDF，合并失败。"
                batch.file_results.append(result)
                batch.failure_count += 1
                _log(logger, f"!! {result.message}")
                continue
            if stage_progress:
                stage_progress(0, 0, f"正在合并 {len(temp_pdfs)} 页 PDF 文件 ...")
            output_dir = pdf_output_dir_for_dwg(dwg_files[0])
            source_stem = None
            if source_stems:
                for source in dwg_files:
                    stem = source_stems.get(source)
                    if stem:
                        source_stem = stem
                        break
            combined_name = _combined_pdf_name_for_group(
                group_key,
                dwg_files,
                split_settings=split_settings,
                templates=templates,
                match_tolerance=tolerance,
                oda_exe=oda_exe,
                oda_version=oda_version,
                hide_oda_ui=hide_oda_ui,
                source_stem=source_stem,
                titleblock_settings=titleblock_settings,
                source_dxf_by_dwg=source_dxf_by_dwg,
                cad_session=cad_session,
                frame_values=collected_values,
                print_settings=print_settings,
            )
            target = _allocate_output_path(
                output_dir,
                combined_name,
                overwrite=print_settings.overwrite,
                reserved=reserved,
            )
            try:
                merge_pdf_files(temp_pdfs, target)
            except Exception as exc:
                result.message = str(exc)
                batch.file_results.append(result)
                batch.failure_count += 1
                _log(logger, f"!! 合并 PDF 失败：{exc}")
                continue
            result.success = True
            result.output_files.append(target)
            result.message = f"已生成合成 PDF：{target.name}（{len(temp_pdfs)} 页）"
            batch.file_results.append(result)
            batch.success_count += 1
            batch.pdf_file_count += 1
            if partial_fail:
                batch.failure_count += 1
            _log(
                logger,
                f"  -> 合成 PDF 完成：{target.name}（{len(temp_pdfs)} 页，书签为各图图号）",
            )
            if progress:
                progress(current, total, f"已完成合并 PDF（{current}/{total}）")
        if stage_progress:
            stage_progress(0, 0, "")
        return batch
    finally:
        if cad_session is not None:
            cad_session.close()
        if template_staging is not None:
            shutil.rmtree(template_staging, ignore_errors=True)
        shutil.rmtree(staging_root, ignore_errors=True)
