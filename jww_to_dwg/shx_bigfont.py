from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from ezdxf.fonts.font_measurements import FontMeasurements
from ezdxf.fonts.fonts import AbstractFont, FontRenderType
from ezdxf.fonts.glyphs import GlyphPath, Glyphs
from ezdxf.fonts.shapefile import (
    DataReader,
    FontMode,
    ShapeRenderer,
    StackUnderflow,
    UnsupportedShapeFile,
    parse_shape_codes,
    readfile,
)
from ezdxf.math import BoundingBox2d, Matrix44, Vec2


@dataclass(frozen=True)
class BigFontFile:
    path: Path
    name: bytes
    above: int
    below: int
    mode: FontMode
    escape_ranges: tuple[tuple[int, int], ...]
    code_to_record: dict[int, tuple[int, int]]
    data: bytes

    @property
    def cap_height(self) -> float:
        return float(self.above)


FileStatSignature = tuple[str, int, int]
_bigfont_cache: dict[FileStatSignature, BigFontFile] = {}


def _cad_bigfont_advance(glyph: GlyphPath, font: BigFontFile) -> float:
    """Chinese SHX cell matches CAD text height (font 'above'), not pen-end x.

    Fonts such as hztxt store the next-char pen at 10 while above=9. Using 10
    makes mixed Chinese strings about 11% wider than AutoCAD, so the last
    glyph can cross a tight title-block grid.
    """
    try:
        end_x = float(glyph.end.x)
    except (IndexError, TypeError, ValueError):
        end_x = 0.0
    cell = float(font.above or 0.0)
    if cell <= 0:
        return end_x if end_x > 0 else 1.0
    if end_x <= 0:
        return cell
    ratio = end_x / cell
    if 0.75 <= ratio <= 1.35:
        return cell
    return end_x


def font_file_stat_signature(path: str | Path | None) -> FileStatSignature | None:
    if path is None:
        return None
    font_path = Path(path)
    if not font_path.is_file():
        return None
    stat = font_path.stat()
    return (str(font_path.resolve()), stat.st_mtime_ns, stat.st_size)


def clear_bigfont_cache() -> None:
    _bigfont_cache.clear()


def _parse_bigfont_shx(path: Path, data: bytes) -> BigFontFile:
    if not data.startswith(b"AutoCAD-86 bigfont 1.0"):
        raise UnsupportedShapeFile(f"unsupported bigfont file: {path}")

    signature = data.find(b"\x1a")
    if signature < 0:
        raise UnsupportedShapeFile(f"missing bigfont signature in: {path}")

    base = signature + 1
    nchars = struct.unpack_from("<H", data, base + 2)[0]
    nranges = struct.unpack_from("<H", data, base + 4)[0]
    pos = base + 6
    escape_ranges: list[tuple[int, int]] = []
    for _ in range(nranges):
        start, end = struct.unpack_from("<HH", data, pos)
        escape_ranges.append((start, end))
        pos += 4

    code_to_record: dict[int, tuple[int, int]] = {}
    font_def: tuple[int, int] | None = None
    for index in range(nchars):
        code, length, offset = struct.unpack_from("<HHI", data, pos + index * 8)
        if length <= 0:
            continue
        if code == 0 and font_def is None:
            font_def = (offset, length)
        if code not in code_to_record:
            code_to_record[code] = (offset, length)

    above = 0
    below = 0
    mode = FontMode.HORIZONTAL
    name = path.stem.encode("ascii", errors="ignore")
    if font_def is not None:
        offset, length = font_def
        record = data[offset : offset + length]
        reader = DataReader(record)
        name = reader.read_str()
        if reader.has_data:
            above = reader.u8()
        if reader.has_data:
            below = reader.u8()
        if reader.has_data:
            mode = FontMode(reader.u8())

    return BigFontFile(
        path=path,
        name=name,
        above=above,
        below=below,
        mode=mode,
        escape_ranges=tuple(escape_ranges),
        code_to_record=code_to_record,
        data=data,
    )


def load_bigfont_shx(path: str | Path) -> BigFontFile:
    font_path = Path(path)
    signature = font_file_stat_signature(font_path)
    if signature is not None:
        cached = _bigfont_cache.get(signature)
        if cached is not None:
            return cached
    data = font_path.read_bytes()
    parsed = _parse_bigfont_shx(font_path, data)
    if signature is not None:
        _bigfont_cache[signature] = parsed
    return parsed


def _in_escape_range(byte: int, escape_ranges: Sequence[tuple[int, int]]) -> bool:
    for start, end in escape_ranges:
        if start <= byte <= end:
            return True
    return False


def iter_dual_font_tokens(
    text: str,
    escape_ranges: Sequence[tuple[int, int]],
) -> list[tuple[str, int]]:
    tokens: list[tuple[str, int]] = []
    raw = text.encode("gbk", errors="replace")
    index = 0
    while index < len(raw):
        byte0 = raw[index]
        if _in_escape_range(byte0, escape_ranges) and index + 1 < len(raw):
            byte1 = raw[index + 1]
            tokens.append(("big", (byte0 << 8) | byte1))
            index += 2
            continue
        tokens.append(("shx", byte0))
        index += 1
    return tokens


class _BigFontGlyphs:
    def __init__(self, font: BigFontFile) -> None:
        self.font = font
        self._glyph_cache: dict[int, GlyphPath] = {}
        self._advance_width_cache: dict[int, float] = {}
        self.font_measurements = self._measure_font()
        self.space_width = self._detect_space_width()

    def _detect_space_width(self) -> float:
        for code in (0xA1A1, 0x2020):
            if code in self.font.code_to_record:
                return self.get_advance_width(code)
        return float(self.font.cap_height)

    def _measure_font(self) -> FontMeasurements:
        sample_code = next(
            (code for code in self.font.code_to_record if code > 0x100),
            0,
        )
        if sample_code:
            glyph = self.get_shape(sample_code)
            bbox = BoundingBox2d(glyph.control_vertices()[:-1])
            baseline = bbox.extmin.y
            cap_height = float(self.font.above or (bbox.extmax.y - baseline))
            descender = float(self.font.below or max(0.0, baseline - bbox.extmin.y))
            return FontMeasurements(
                baseline=baseline,
                cap_height=cap_height,
                x_height=cap_height * 0.66,
                descender_height=descender,
            )
        cap_height = float(self.font.above or 1.0)
        return FontMeasurements(
            baseline=0.0,
            cap_height=cap_height,
            x_height=cap_height * 0.66,
            descender_height=float(self.font.below),
        )

    def _shape_codes(self, code: int) -> Sequence[int]:
        offset, length = self.font.code_to_record[code]
        record = self.font.data[offset : offset + length]
        reader = DataReader(record)
        reader.read_str()
        return parse_shape_codes(reader)

    def _render_shape(self, code: int) -> GlyphPath:
        from ezdxf import path

        ctx = ShapeRenderer(
            path.Path(),
            pen_down=True,
            stacked=False,
            get_codes=self._shape_codes,
        )
        try:
            ctx.render(code, reset_to_baseline=False)
        except StackUnderflow:
            pass
        return GlyphPath(ctx.p)

    def get_shape(self, code: int) -> GlyphPath:
        try:
            return self._glyph_cache[code].clone()
        except KeyError:
            pass
        if code not in self.font.code_to_record:
            glyph = self._empty_box()
        else:
            try:
                glyph = self._render_shape(code)
            except Exception:
                glyph = self._empty_box()
        self._glyph_cache[code] = glyph
        self._advance_width_cache[code] = _cad_bigfont_advance(glyph, self.font)
        return glyph.clone()

    def _empty_box(self) -> GlyphPath:
        from ezdxf import path

        height = float(self.font.above or self.font_measurements.cap_height)
        width = self.space_width
        start = Vec2(0, 0)
        end = Vec2(width, 0)
        p = path.Path(start)
        p.line_to(start + Vec2(width, 0))
        p.line_to(start + Vec2(width, height))
        p.line_to(start + Vec2(0, height))
        p.close()
        p.move_to(end)
        return GlyphPath(p)

    def get_advance_width(self, code: int) -> float:
        try:
            return self._advance_width_cache[code]
        except KeyError:
            pass
        self.get_shape(code)
        return self._advance_width_cache[code]

    def get_scaling_factor(self, cap_height: float) -> float:
        native = self.font_measurements.cap_height
        if native <= 0:
            return cap_height
        return cap_height / native

    def get_text_length(
        self,
        text: str,
        cap_height: float,
        width_factor: float = 1.0,
    ) -> float:
        del text
        del cap_height
        del width_factor
        return 0.0


class DualShxGlyphs(Glyphs):
    """Render CAD dual-font text: primary SHX for ASCII, bigfont for GBK."""

    def __init__(self, shx_path: str | Path, bigfont_path: str | Path) -> None:
        from ezdxf.fonts.shapefile import GlyphCache

        shape_file = readfile(str(shx_path))
        self._shx_cache = GlyphCache(shape_file)
        self.bigfont = _BigFontGlyphs(load_bigfont_shx(bigfont_path))
        self.font_measurements = self._shx_cache.font_measurements
        self.space_width = self._shx_cache.space_width

    def get_scaling_factor(self, cap_height: float) -> float:
        return self._shx_cache.get_scaling_factor(cap_height)

    def get_text_length(
        self,
        text: str,
        cap_height: float,
        width_factor: float = 1.0,
    ) -> float:
        shx_scale = self._shx_cache.get_scaling_factor(cap_height) * width_factor
        big_scale = self.bigfont.get_scaling_factor(cap_height) * width_factor
        total = 0.0
        for kind, code in iter_dual_font_tokens(text, self.bigfont.font.escape_ranges):
            if kind == "big":
                total += self.bigfont.get_advance_width(code) * big_scale
            elif code > 32:
                total += self._shx_cache.get_advance_width(code) * shx_scale
        return total

    def get_text_glyph_paths(
        self,
        text: str,
        cap_height: float = 1.0,
        width_factor: float = 1.0,
    ) -> list[GlyphPath]:
        glyph_paths: list[GlyphPath] = []
        shx_sy = self._shx_cache.get_scaling_factor(cap_height)
        shx_sx = shx_sy * width_factor
        big_sy = self.bigfont.get_scaling_factor(cap_height)
        big_sx = big_sy * width_factor
        cursor = 0.0
        for kind, code in iter_dual_font_tokens(text, self.bigfont.font.escape_ranges):
            if kind == "big":
                glyph = self.bigfont.get_shape(code)
                matrix = Matrix44.scale(big_sx, big_sy, 1)
                matrix[3, 0] = cursor
                glyph.transform_inplace(matrix)
                glyph_paths.append(glyph)
                cursor += self.bigfont.get_advance_width(code) * big_sx
            elif code > 32:
                glyph = self._shx_cache.get_shape(code)
                matrix = Matrix44.scale(shx_sx, shx_sy, 1)
                matrix[3, 0] = cursor
                glyph.transform_inplace(matrix)
                glyph_paths.append(glyph)
                cursor += self._shx_cache.get_advance_width(code) * shx_sx
            elif code == 32:
                cursor += self._shx_cache.get_advance_width(code) * shx_sx
        return glyph_paths


def measure_cad_text_advance(
    text: str,
    *,
    cap_height: float,
    width_factor: float = 1.0,
    shx_path: str | Path,
    bigfont_path: str | Path | None = None,
    dual_font: DualShxFont | None = None,
) -> float | None:
    """Measure text width with the same dual-SHX engine used for PDF rendering."""
    content = str(text or "")
    if not content.strip():
        return 0.0
    height = float(cap_height)
    factor = float(width_factor) if width_factor > 0 else 1.0
    if height <= 0:
        return None
    try:
        if bigfont_path is not None and Path(bigfont_path).is_file():
            font = dual_font or DualShxFont(shx_path, bigfont_path, height, factor)
            measured = font.text_width_ex(content, height, factor)
            if measured > 0:
                return measured
        from ezdxf.fonts import fonts

        measured = fonts.make_font(str(shx_path), height, factor).text_width(content)
    except Exception:
        return None
    if measured <= 0:
        return None
    return measured


class DualShxFont(AbstractFont):
    font_render_type = FontRenderType.STROKE

    def __init__(
        self,
        shx_path: str | Path,
        bigfont_path: str | Path,
        cap_height: float = 1.0,
        width_factor: float = 1.0,
    ) -> None:
        self.name = f"{Path(shx_path).name}+{Path(bigfont_path).name}"
        self.glyph_cache = DualShxGlyphs(shx_path, bigfont_path)
        self.cap_height = float(cap_height)
        self.width_factor = float(width_factor)
        scale = self.glyph_cache.get_scaling_factor(self.cap_height)
        self.measurements = self.glyph_cache.font_measurements.scale(scale)
        self._space_width = self.glyph_cache.space_width * scale * self.width_factor

    def text_width(self, text: str) -> float:
        return self.text_width_ex(text, self.cap_height, self.width_factor)

    def text_width_ex(
        self,
        text: str,
        cap_height: float,
        width_factor: float = 1.0,
    ) -> float:
        if not text.strip():
            return 0.0
        return self.glyph_cache.get_text_length(text, cap_height, width_factor)

    def space_width(self) -> float:
        return self._space_width

    def text_path(self, text: str) -> GlyphPath:
        return self.text_path_ex(text, self.cap_height, self.width_factor)

    def text_path_ex(
        self,
        text: str,
        cap_height: float,
        width_factor: float = 1.0,
    ) -> GlyphPath:
        return self.glyph_cache.get_text_path(text, cap_height, width_factor)

    def text_glyph_paths(
        self,
        text: str,
        cap_height: float,
        width_factor: float = 1.0,
    ) -> list[GlyphPath]:
        return self.glyph_cache.get_text_glyph_paths(text, cap_height, width_factor)
