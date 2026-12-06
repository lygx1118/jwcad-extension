from __future__ import annotations

import math
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, Sequence

import ezdxf
from ezdxf import options
from ezdxf.addons.drawing.frontend import Frontend
from ezdxf.addons.drawing.properties import Properties, RenderContext
from ezdxf.addons.drawing.text import simplified_text_chunks
from ezdxf.addons.drawing.unified_text_renderer import UnifiedTextRenderer
from ezdxf.enums import TextEntityAlignment
from ezdxf.entities import MText, Text
from ezdxf.entities import DXFGraphic, Textstyle
from ezdxf.entities.ltype import CONTINUOUS_PATTERN
from ezdxf.fonts import fonts
from ezdxf.lldxf.validator import make_table_key as table_key
from ezdxf.math import Matrix44

from jww_to_dwg.shx_bigfont import DualShxFont, clear_bigfont_cache, font_file_stat_signature
from jww_to_dwg.lineweight_utils import (
    HAIRLINE_MAX_MM,
    PdfTextStrokeProfile,
    _TEXT_DXF_TYPES,
    normalize_pdf_text_stroke_level,
    pdf_text_stroke_mm,
    pdf_text_stroke_mm_from_height,
    pdf_text_stroke_profile,
)

from jww_to_dwg.text_settings import DEFAULT_BIG_FONT, DEFAULT_SHX_FONT, TextSettings

LogCallback = Callable[[str], None]

_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
DUAL_FONT_MARKER = "@cad-dual:"
JWW_FONT_DIRS = (
    Path(r"D:\Soft\jww\Font"),
    Path(r"C:\jww\Font"),
)


class PdfFontFallbackReporter:
    """Log when PDF Chinese text cannot use CAD SHX+bigfont stroke rendering."""

    def __init__(self, logger: LogCallback | None = None) -> None:
        self._logger = logger
        self._reported: set[str] = set()

    def report_cjk_ttf_fallback(self, reason: str, font_label: str = "系统 TTF") -> None:
        key = f"{reason}|{font_label}"
        if key in self._reported:
            return
        self._reported.add(key)
        if not self._logger:
            return
        self._logger(
            "!! PDF 汉字未使用 SHX 大字体描边渲染（"
            f"{reason}），已不得已改用 {font_label}，与 CAD 显示不一致；"
            "请检查「文字设置」中的字体文件路径。"
        )

    def report_runtime_cjk_ttf_fallback(self, font_face: fonts.FontFace) -> None:
        label = str(font_face.filename or font_face.family or "系统 TTF").strip() or "系统 TTF"
        self.report_cjk_ttf_fallback("当前文字样式未加载双 SHX 字体", label)


@dataclass(frozen=True)
class PdfShxFontSetup:
    shx_font: Path | None = None
    big_font: Path | None = None
    autocad_font_dir: Path | None = None
    jww_font_dir: Path | None = None
    reporter: PdfFontFallbackReporter | None = None


@dataclass(frozen=True)
class PdfFontRenderSignature:
    shx_name: str
    bigfont_name: str
    use_big_font: bool
    shx_file: FileStatSignature | None
    bigfont_file: FileStatSignature | None


FileStatSignature = tuple[str, int, int]
_last_font_render_signature: PdfFontRenderSignature | None = None
_dual_shx_font_cache: dict[str, DualShxFont] = {}


def resolve_text_font_paths(settings: TextSettings) -> tuple[Path | None, Path | None]:
    shx_path = find_shx_font(str(settings.shx_font or "").strip() or DEFAULT_SHX_FONT)
    big_path = None
    if settings.use_big_font and str(settings.big_font or "").strip():
        big_path = find_shx_font(str(settings.big_font).strip())
    return shx_path, big_path


def build_font_render_signature(settings: TextSettings) -> PdfFontRenderSignature:
    shx_path, big_path = resolve_text_font_paths(settings)
    shx_name = shx_path.name if shx_path is not None else normalize_shx_filename(
        settings.shx_font or DEFAULT_SHX_FONT
    )
    bigfont_name = (
        big_path.name
        if big_path is not None
        else (
            normalize_shx_filename(settings.big_font)
            if settings.use_big_font and str(settings.big_font or "").strip()
            else ""
        )
    )
    return PdfFontRenderSignature(
        shx_name=shx_name,
        bigfont_name=bigfont_name,
        use_big_font=bool(settings.use_big_font),
        shx_file=font_file_stat_signature(shx_path),
        bigfont_file=font_file_stat_signature(big_path),
    )


def clear_pdf_font_caches() -> None:
    _dual_shx_font_cache.clear()
    clear_bigfont_cache()
    try:
        from ezdxf.fonts.fonts import _CachedFont

        _CachedFont._glyph_caches.clear()
    except Exception:
        pass
    try:
        fonts.font_manager._loaded_shape_file_glyph_caches.clear()
    except Exception:
        pass


def ensure_pdf_fonts_reloaded(
    settings: TextSettings,
    *,
    logger: LogCallback | None = None,
) -> PdfFontRenderSignature:
    global _last_font_render_signature
    ensure_pdf_font_dirs_loaded()
    signature = build_font_render_signature(settings)
    if signature != _last_font_render_signature:
        clear_pdf_font_caches()
        _last_font_render_signature = signature
        if logger:
            big_label = settings.big_font if settings.use_big_font else "（未使用）"
            logger(
                "字体设置或字体文件已变化，正在重新解析 SHX 字体："
                f"{settings.shx_font} + {big_label}"
            )
    return signature


def reset_pdf_font_reload_state() -> None:
    """Test helper: forget last loaded font signature."""
    global _last_font_render_signature
    clear_pdf_font_caches()
    _last_font_render_signature = None


def get_dual_shx_font(shx_path: Path, bigfont_path: Path) -> DualShxFont:
    shx_sig = font_file_stat_signature(shx_path)
    big_sig = font_file_stat_signature(bigfont_path)
    cache_key = f"{shx_sig}|{big_sig}".lower()
    cached = _dual_shx_font_cache.get(cache_key)
    if cached is not None:
        return cached
    font = DualShxFont(shx_path, bigfont_path, 1.0)
    _dual_shx_font_cache[cache_key] = font
    return font


def contains_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text or ""))


def entity_plain_text(entity: DXFGraphic) -> str:
    dxftype = entity.dxftype()
    if dxftype == "TEXT":
        return str(entity.dxf.get("text", "") or "")
    if dxftype == "MTEXT":
        try:
            return entity.plain_text()  # type: ignore[attr-defined]
        except Exception:
            return str(entity.dxf.get("text", "") or "")
    if dxftype == "ATTRIB":
        return str(entity.dxf.get("text", "") or "")
    return ""


def normalize_shx_filename(name: str) -> str:
    text = str(name or "").strip()
    if not text:
        return ""
    # @~! is part of the real SHX filename (CAD font-list sort prefix), keep it.
    if not text.lower().endswith((".shx", ".shp")):
        text = f"{text}.shx"
    return text


def _gstar_cad_font_dirs() -> list[Path]:
    roots = [
        Path(r"D:\program files\浩辰软件"),
        Path(r"C:\program files\浩辰软件"),
        Path(r"D:\Program Files\浩辰软件"),
        Path(r"C:\Program Files\浩辰软件"),
    ]
    dirs: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for fonts_dir in root.glob("浩辰CAD*/Fonts"):
            if fonts_dir.is_dir():
                dirs.append(fonts_dir)
        for fonts_dir in root.glob("GstarCAD*/Fonts"):
            if fonts_dir.is_dir():
                dirs.append(fonts_dir)
    return dirs


def _autocad_font_dirs() -> list[Path]:
    roots = [
        Path(r"C:\Program Files\Autodesk"),
        Path(r"C:\Program Files (x86)\Autodesk"),
    ]
    dirs: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for fonts_dir in root.glob("AutoCAD */Fonts"):
            if fonts_dir.is_dir():
                dirs.append(fonts_dir)
        for fonts_dir in root.glob("AutoCAD LT */Fonts"):
            if fonts_dir.is_dir():
                dirs.append(fonts_dir)
    return dirs


def _existing_jww_font_dirs() -> list[Path]:
    return [path for path in JWW_FONT_DIRS if path.is_dir()]


# TrueType/OpenType/TTC file signatures. AutoCAD ships some *.TTF that are not SFNT
# (e.g. BGOTHL.TTF / BGOTHM.TTF); fontTools then prints "bad sfntVersion".
_SFNT_HEADERS = {
    b"\x00\x01\x00\x00",
    b"OTTO",
    b"true",
    b"typ1",
    b"ttcf",
}
_invalid_ttf_scan_patched = False


def looks_like_sfnt_font(path: str | Path) -> bool:
    """Return True if the file starts with a TrueType/OpenType/TTC header."""
    font_path = Path(path)
    try:
        with font_path.open("rb") as handle:
            header = handle.read(4)
    except OSError:
        return False
    return header in _SFNT_HEADERS


def _install_invalid_ttf_scan_skip() -> None:
    """Skip fake *.TTF in CAD Fonts folders so ezdxf does not warn on stderr."""
    global _invalid_ttf_scan_patched
    if _invalid_ttf_scan_patched:
        return
    from ezdxf.fonts.font_manager import (
        FontManager,
        SUPPORTED_SHAPE_FILES,
        SUPPORTED_TTF_TYPES,
        get_shape_file_font_face,
        get_ttf_font_face,
    )

    def scan_folder(self: FontManager, folder: Path) -> None:
        if not folder.exists():
            return
        for file in folder.iterdir():
            if file.is_dir():
                self.scan_folder(file)
                continue
            ext = file.suffix.lower()
            if ext in SUPPORTED_TTF_TYPES:
                if not looks_like_sfnt_font(file):
                    continue
                try:
                    font_face = get_ttf_font_face(file)
                except Exception:
                    continue
                self._font_cache.add_entry(file, font_face)
            elif ext in SUPPORTED_SHAPE_FILES:
                font_face = get_shape_file_font_face(file)
                self._font_cache.add_entry(file, font_face)

    FontManager.scan_folder = scan_folder  # type: ignore[method-assign]
    _invalid_ttf_scan_patched = True


_install_invalid_ttf_scan_skip()


def _register_font_support_dirs() -> tuple[list[Path], list[Path], list[Path]]:
    _install_invalid_ttf_scan_skip()
    autocad_dirs = _autocad_font_dirs()
    gstar_dirs = _gstar_cad_font_dirs()
    jww_dirs = _existing_jww_font_dirs()
    for path in autocad_dirs + gstar_dirs + jww_dirs:
        text = str(path)
        if text not in options.support_dirs:
            options.support_dirs.append(text)
    return autocad_dirs, gstar_dirs, jww_dirs


def ensure_pdf_font_dirs_loaded() -> tuple[list[Path], list[Path], list[Path]]:
    autocad_dirs, gstar_dirs, jww_dirs = _register_font_support_dirs()
    folders = [str(path) for path in autocad_dirs + gstar_dirs + jww_dirs]
    if folders:
        # CAD Fonts dirs are already listed; do not scan options.support_dirs again
        # (that would reopen the same folders and reprint TTF warnings).
        fonts.font_manager.build(folders, support_dirs=False)
    return autocad_dirs, gstar_dirs, jww_dirs


def _find_filename_in_dirs(filename: str, directories: list[Path]) -> Path | None:
    text = str(filename or "").strip()
    if not text:
        return None
    target = Path(text).name.casefold()
    if not target:
        return None
    for directory in directories:
        if not directory.is_dir():
            continue
        direct = directory / Path(text).name
        if direct.is_file():
            return direct.resolve()
        try:
            entries = directory.iterdir()
        except OSError:
            continue
        for candidate in entries:
            if candidate.is_file() and candidate.name.casefold() == target:
                return candidate.resolve()
    return None


def _cad_font_search_dirs() -> list[Path]:
    autocad_dirs, gstar_dirs, jww_dirs = _register_font_support_dirs()
    windows_fonts = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts"
    extra: list[Path] = []
    if windows_fonts.is_dir():
        extra.append(windows_fonts)
    return gstar_dirs + jww_dirs + autocad_dirs + extra


def find_cad_font_file(name: str) -> Path | None:
    """Find a CAD style font file (.shx/.shp/.ttf/.otf/.ttc) by name or path."""
    text = str(name or "").strip()
    if not text:
        return None
    direct = Path(text)
    if direct.is_file():
        return direct.resolve()
    expanded = direct.expanduser()
    if expanded.is_file():
        return expanded.resolve()

    directories = _cad_font_search_dirs()
    given = Path(text).name
    found = _find_filename_in_dirs(given, directories)
    if found is not None:
        return found
    suffix = Path(given).suffix.lower()
    if suffix not in {".shx", ".shp", ".ttf", ".ttc", ".otf", ".lff"}:
        for extra in (".shx", ".ttf"):
            found = _find_filename_in_dirs(f"{given}{extra}", directories)
            if found is not None:
                return found
    if suffix in {"", ".shx", ".shp"}:
        return find_shx_font(text)
    return None


def find_shx_font(name: str) -> Path | None:
    text = str(name or "").strip()
    if not text:
        return None
    direct = Path(text)
    if direct.is_file():
        return direct.resolve()
    expanded = direct.expanduser()
    if expanded.is_file():
        return expanded.resolve()

    normalized = normalize_shx_filename(text)
    if not normalized:
        return None
    autocad_dirs, gstar_dirs, jww_dirs = _register_font_support_dirs()
    found = _find_filename_in_dirs(normalized, gstar_dirs + jww_dirs + autocad_dirs)
    if found is not None:
        return found
    from ezdxf.filemanagement import find_support_file

    support = find_support_file(normalized, options.support_dirs)
    if support:
        candidate = Path(support)
        if candidate.is_file():
            return candidate.resolve()
    return None


def make_dual_font_face(shx_path: Path, bigfont_path: Path) -> fonts.FontFace:
    payload = f"{shx_path.resolve()}|{bigfont_path.resolve()}"
    return fonts.FontFace(filename=f"{DUAL_FONT_MARKER}{payload}")


def parse_dual_font_face(font_face: fonts.FontFace) -> tuple[Path, Path] | None:
    filename = str(font_face.filename or "")
    if not filename.startswith(DUAL_FONT_MARKER):
        return None
    payload = filename[len(DUAL_FONT_MARKER) :]
    shx_text, big_text = payload.split("|", 1)
    shx_path = Path(shx_text)
    big_path = Path(big_text)
    if shx_path.is_file() and big_path.is_file():
        return shx_path, big_path
    return None


class CadDualShxTextRenderer(UnifiedTextRenderer):
    """Render CAD SHX + bigfont pairs; warn when CJK must fall back to TTF."""

    def __init__(
        self,
        reporter: PdfFontFallbackReporter | None = None,
        *,
        default_shx: Path | None = None,
        default_big: Path | None = None,
    ) -> None:
        super().__init__()
        self._reporter = reporter
        self._default_shx = default_shx
        self._default_big = default_big
        self._default_dual = (
            make_dual_font_face(default_shx, default_big)
            if default_shx is not None and default_big is not None
            else None
        )

    def _effective_font_face(self, font_face: fonts.FontFace | None) -> fonts.FontFace:
        face = font_face if font_face is not None else fonts.FontFace()
        if parse_dual_font_face(face) is not None:
            return face
        if str(face.filename or "").strip() or str(face.family or "").strip():
            return face
        if self._default_dual is not None:
            return self._default_dual
        return face

    def get_font(self, font_face: fonts.FontFace) -> fonts.AbstractFont:
        font_face = self._effective_font_face(font_face)
        dual = parse_dual_font_face(font_face)
        if dual is not None:
            key = font_face.filename.lower()
            cached = self._font_cache.get(key)
            if cached is not None:
                return cached
            shx_path, big_path = dual
            abstract_font = get_dual_shx_font(shx_path, big_path)
            self._font_cache[key] = abstract_font
            return abstract_font
        return super().get_font(font_face)

    def _warn_cjk_ttf_fallback(self, text: str, font_face: fonts.FontFace) -> None:
        if self._reporter is None or not contains_cjk(text):
            return
        if parse_dual_font_face(font_face) is not None:
            return
        self._reporter.report_runtime_cjk_ttf_fallback(font_face)

    def get_text_path(
        self, text: str, font_face: fonts.FontFace, cap_height: float = 1.0
    ):
        font_face = self._effective_font_face(font_face)
        self._warn_cjk_ttf_fallback(text, font_face)
        return super().get_text_path(text, font_face, cap_height)

    def get_text_glyph_paths(
        self, text: str, font_face: fonts.FontFace, cap_height: float = 1.0
    ):
        font_face = self._effective_font_face(font_face)
        self._warn_cjk_ttf_fallback(text, font_face)
        return super().get_text_glyph_paths(text, font_face, cap_height)


@contextmanager
def use_cad_dual_shx_text_renderer(
    reporter: PdfFontFallbackReporter | None = None,
    *,
    default_shx: Path | None = None,
    default_big: Path | None = None,
) -> Iterator[CadDualShxTextRenderer]:
    from ezdxf.addons.drawing import pipeline as drawing_pipeline

    engine = CadDualShxTextRenderer(
        reporter=reporter,
        default_shx=default_shx,
        default_big=default_big,
    )
    previous = drawing_pipeline.RenderPipeline2d.text_engine
    drawing_pipeline.RenderPipeline2d.text_engine = engine
    try:
        yield engine
    finally:
        drawing_pipeline.RenderPipeline2d.text_engine = previous


def attach_cad_text_engine(
    frontend: Frontend,
    engine: CadDualShxTextRenderer,
    ctx: RenderContext | None = None,
) -> None:
    """Bind the CAD text renderer; default face follows the drawing Standard style."""
    frontend.pipeline.text_engine = engine
    standard = None
    if ctx is not None:
        standard = ctx.fonts.get("standard")
    if standard is not None:
        frontend.pipeline.default_font_face = standard
    elif engine._default_dual is not None:
        frontend.pipeline.default_font_face = engine._default_dual


class PdfRenderContext(RenderContext):
    """Render text with CAD SHX + bigfont, matching DXF text styles."""

    def __init__(
        self,
        doc: ezdxf.document.Drawing,
        *,
        text_settings: TextSettings | None = None,
        reporter: PdfFontFallbackReporter | None = None,
        pdf_text_stroke: str | None = None,
        object_lineweight_scale: float = 1.0,
    ) -> None:
        self._text_settings = text_settings or TextSettings()
        self._reporter = reporter
        self.pdf_text_stroke_profile = pdf_text_stroke_profile(pdf_text_stroke)
        try:
            scale = float(object_lineweight_scale)
        except (TypeError, ValueError):
            scale = 1.0
        self.object_lineweight_scale = scale if scale > 0 else 1.0
        self._pdf_shx_path, self._pdf_big_path = resolve_text_font_paths(self._text_settings)
        super().__init__(doc)
        # Follow each DXF STYLE font; do not remap all SHX names to TTF.
        self.shx_resolve_order = "tsl"
        self.fonts.clear()
        if doc is not None:
            self._setup_text_styles(doc)

    def _fallback_user_dual_face(self) -> fonts.FontFace | None:
        if self._pdf_shx_path is not None and self._pdf_big_path is not None:
            return make_dual_font_face(self._pdf_shx_path, self._pdf_big_path)
        return None

    def add_text_style(self, text_style: Textstyle) -> None:
        name = table_key(text_style.dxf.name)
        font_name = str(text_style.dxf.font or "").strip()
        bigfont_name = str(text_style.dxf.bigfont or "").strip()
        font_path = find_cad_font_file(font_name) if font_name else None
        big_path = find_shx_font(bigfont_name) if bigfont_name else None
        font_ext = font_path.suffix.lower() if font_path is not None else ""

        if big_path is not None:
            shx_path = font_path if font_ext in {".shx", ".shp"} else None
            if shx_path is None:
                shx_path = self._pdf_shx_path or find_shx_font(DEFAULT_SHX_FONT)
            if shx_path is not None:
                self.fonts[name] = make_dual_font_face(shx_path, big_path)
                return
        if font_path is not None:
            self.fonts[name] = fonts.FontFace(filename=str(font_path))
            return
        if not font_name:
            family, italic, bold = text_style.get_extended_font_data()
            if family:
                matched = fonts.find_best_match(
                    family=family, weight=700 if bold else 400, italic=italic
                )
                if matched is not None:
                    self.fonts[name] = matched
                    return
        if font_name:
            try:
                order = "s" if font_name.lower().endswith((".shx", ".shp")) else "tsl"
                self.fonts[name] = fonts.resolve_font_face(font_name, order=order)
                return
            except fonts.FontNotFoundError:
                pass
        fallback = self._fallback_user_dual_face()
        if fallback is not None:
            self.fonts[name] = fallback
            if self._reporter is not None and (font_name or bigfont_name):
                self._reporter.report_cjk_ttf_fallback(
                    f"图纸文字样式 {text_style.dxf.name} 未找到字体 "
                    f"{font_name or bigfont_name}，已改用转换页 SHX/大字体"
                )
            return
        self.fonts[name] = fonts.FontFace()

    def resolve_linetype(
        self,
        entity: DXFGraphic,
        *,
        resolved_layer=None,
    ) -> tuple[str, Sequence[float]]:
        """Stroke-font text must stay continuous; layer dash patterns break glyphs."""
        if entity.dxftype() in _TEXT_DXF_TYPES:
            return "CONTINUOUS", CONTINUOUS_PATTERN
        return super().resolve_linetype(entity, resolved_layer=resolved_layer)

    def resolve_lineweight(self, entity: DXFGraphic, *, resolved_layer=None) -> float:
        """SHX text stroke follows the PDF profile, not DXF object/layer lineweight."""
        if entity.dxftype() in _TEXT_DXF_TYPES:
            return pdf_text_stroke_mm(entity, self.pdf_text_stroke_profile)
        weight = super().resolve_lineweight(entity, resolved_layer=resolved_layer)
        if weight <= HAIRLINE_MAX_MM:
            return weight
        return weight * self.object_lineweight_scale

    def resolve_all(self, entity: DXFGraphic) -> Properties:
        properties = super().resolve_all(entity)
        if entity.dxftype() not in _TEXT_DXF_TYPES:
            return properties
        properties.linetype_name = "CONTINUOUS"
        properties.linetype_pattern = CONTINUOUS_PATTERN
        properties.lineweight = self.resolve_lineweight(entity)
        return properties


def _pdf_text_properties(
    properties: Properties,
    cap_height: float,
    stroke_profile: PdfTextStrokeProfile | None = None,
) -> Properties:
    props = Properties()
    for key, value in properties.__dict__.items():
        setattr(props, key, value)
    props.linetype_name = "CONTINUOUS"
    props.linetype_pattern = CONTINUOUS_PATTERN
    props.lineweight = pdf_text_stroke_mm_from_height(cap_height, stroke_profile)
    return props


def _entity_stored_width_factor(entity: DXFGraphic) -> float:
    try:
        return float(entity.dxf.width or 1.0)
    except Exception:
        return 1.0


def _style_width_factor(entity: DXFGraphic) -> float:
    doc = getattr(entity, "doc", None)
    if doc is None:
        return 1.0
    try:
        style_name = str(entity.dxf.get("style", "Standard") or "Standard")
        style = doc.styles.get(style_name)
        return float(style.dxf.width or 1.0)
    except Exception:
        return 1.0


def cad_text_width_factor(entity: DXFGraphic) -> float:
    """CAD TEXT/ATTRIB width factor (DXF 41), with STYLE/ATTDEF fallback."""
    stored = _entity_stored_width_factor(entity)
    has_width = False
    try:
        has_width = bool(entity.dxf.hasattr("width"))
    except Exception:
        has_width = False
    if has_width and abs(stored - 1.0) > 1e-6:
        return stored
    style_width = _style_width_factor(entity)
    if abs(style_width - 1.0) > 1e-6:
        return style_width
    return stored if stored > 0 else 1.0


def apply_cad_text_width_factors_for_pdf(doc: ezdxf.document.Drawing) -> None:
    """Restore STYLE/ATTDEF width onto TEXT/ATTRIB so PDF spacing matches CAD."""
    attdef_widths: dict[tuple[str, str], float] = {}
    for block in doc.blocks:
        block_key = str(block.name or "").casefold()
        for entity in block:
            if entity.dxftype() != "ATTDEF":
                continue
            try:
                tag = str(entity.dxf.tag or "")
            except Exception:
                continue
            attdef_widths[(block_key, tag)] = cad_text_width_factor(entity)

    def _apply(entity: DXFGraphic, *, insert_name: str = "") -> None:
        if entity.dxftype() not in _TEXT_DXF_TYPES:
            return
        factor = cad_text_width_factor(entity)
        if entity.dxftype() == "ATTRIB" and abs(factor - 1.0) <= 1e-6 and insert_name:
            try:
                tag = str(entity.dxf.tag or "")
            except Exception:
                tag = ""
            fallback = attdef_widths.get((insert_name.casefold(), tag))
            if fallback is not None and fallback > 0:
                factor = fallback
        if factor > 0:
            try:
                entity.dxf.width = factor
            except Exception:
                pass

    for layout in doc.layouts:
        for entity in layout:
            _apply(entity)
            if entity.dxftype() != "INSERT":
                continue
            insert_name = str(entity.dxf.name or "")
            for attrib in entity.attribs:
                _apply(attrib, insert_name=insert_name)
    for block in doc.blocks:
        for entity in block:
            _apply(entity)


class _WidthAwareTextRenderer:
    """Apply CAD width factor to glyph advances (ezdxf otherwise measures at 1.0)."""

    def __init__(self, inner: UnifiedTextRenderer, width_factor: float) -> None:
        self._inner = inner
        self.width_factor = float(width_factor) if width_factor > 0 else 1.0

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    def get_text_line_width(
        self, text: str, font_face: fonts.FontFace, cap_height: float = 1.0
    ) -> float:
        font = self._inner.get_font(font_face)
        return font.text_width_ex(text, cap_height, self.width_factor)

    def get_text_glyph_paths(
        self, text: str, font_face: fonts.FontFace, cap_height: float = 1.0
    ):
        font = self._inner.get_font(font_face)
        return font.text_glyph_paths(text, cap_height, self.width_factor)


class PdfTextFrontend(Frontend):
    """Render drawing text with CAD width factor, oblique, and stroke weight."""

    def _text_stroke_profile(self) -> PdfTextStrokeProfile | None:
        ctx = getattr(self, "ctx", None)
        if isinstance(ctx, PdfRenderContext):
            return ctx.pdf_text_stroke_profile
        return None

    def draw_text_entity_2d(self, entity: DXFGraphic, properties: Properties) -> None:
        if not isinstance(entity, Text):
            super().draw_text_entity_2d(entity, properties)
            return
        font_face = self.get_font_face(properties)
        stroke_profile = self._text_stroke_profile()
        alignment = entity.get_align_enum()
        if alignment in (TextEntityAlignment.FIT, TextEntityAlignment.ALIGNED):
            width_factor = 1.0
        else:
            width_factor = cad_text_width_factor(entity)
        engine = _WidthAwareTextRenderer(self.text_engine, width_factor)
        previous_engine = self.pipeline.text_engine
        stored_width = _entity_stored_width_factor(entity)
        self.pipeline.text_engine = engine
        entity.dxf.width = 1.0
        try:
            try:
                oblique = float(entity.dxf.oblique or 0.0)
            except Exception:
                oblique = 0.0
            shear = (
                Matrix44.shear_xy(angle_x=math.radians(oblique))
                if abs(oblique) > 1e-9
                else None
            )
            for line, transform, cap_height in simplified_text_chunks(
                entity,
                engine,
                font_face=font_face,
            ):
                if shear is not None:
                    transform = shear @ transform
                self.pipeline.draw_text(
                    line,
                    transform,
                    _pdf_text_properties(properties, cap_height, stroke_profile),
                    cap_height,
                    entity.dxftype(),
                )
        finally:
            entity.dxf.width = stored_width
            self.pipeline.text_engine = previous_engine

    def draw_simple_mtext(self, mtext: MText, properties: Properties) -> None:
        font_face = self.get_font_face(properties)
        stroke_profile = self._text_stroke_profile()
        for line, transform, cap_height in simplified_text_chunks(
            mtext,
            self.text_engine,
            font_face=font_face,
        ):
            self.pipeline.draw_text(
                line,
                transform,
                _pdf_text_properties(properties, cap_height, stroke_profile),
                cap_height,
                mtext.dxftype(),
            )


def prepare_dxf_text_for_pdf(
    doc: ezdxf.document.Drawing,
    *,
    text_settings: TextSettings | None = None,
    logger: LogCallback | None = None,
    pdf_text_stroke: str | None = None,
) -> PdfShxFontSetup:
    cfg = text_settings or TextSettings()
    stroke_level = normalize_pdf_text_stroke_level(pdf_text_stroke)
    ensure_pdf_fonts_reloaded(cfg, logger=logger)
    autocad_dirs, gstar_dirs, jww_dirs = _register_font_support_dirs()

    style_name = str(cfg.style_name or "").strip() or "Standard"
    shx_name = str(cfg.shx_font or DEFAULT_SHX_FONT).strip() or DEFAULT_SHX_FONT
    bigfont_name = str(cfg.big_font or "").strip() if cfg.use_big_font else ""
    try:
        style = doc.styles.get(style_name)
        shx_name = str(style.dxf.font or shx_name).strip() or shx_name
        style_bigfont = str(style.dxf.bigfont or "").strip()
        if style_bigfont:
            bigfont_name = style_bigfont
    except Exception:
        pass

    reporter = PdfFontFallbackReporter(logger=logger)

    shx_path, big_path = resolve_text_font_paths(cfg)
    if bigfont_name and big_path is None:
        big_path = find_shx_font(bigfont_name)
    if shx_path is None:
        shx_path = find_shx_font(shx_name)
    setup = PdfShxFontSetup(
        shx_font=shx_path,
        big_font=big_path,
        autocad_font_dir=(gstar_dirs or autocad_dirs)[0] if (gstar_dirs or autocad_dirs) else None,
        jww_font_dir=jww_dirs[0] if jww_dirs else None,
        reporter=reporter,
    )

    if logger:
        big_label = bigfont_name if bigfont_name else "（未使用）"
        logger(
            f"PDF 文字按图纸各文字样式渲染；转换页备用字体：{shx_name} + {big_label}；"
            f"文字线宽：{stroke_level}"
        )
        if shx_path is not None:
            logger(f"  西文字体文件：{shx_path}")
        else:
            reporter.report_cjk_ttf_fallback(
                f"未找到用户指定的 SHX 字体文件 {normalize_shx_filename(shx_name)}"
            )
        if bigfont_name:
            if big_path is not None:
                logger(f"  大字体文件：{big_path}")
            else:
                reporter.report_cjk_ttf_fallback(
                    f"未找到用户指定的大字体文件 {normalize_shx_filename(bigfont_name)}"
                )
    return setup
