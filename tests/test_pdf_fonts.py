import unittest
from pathlib import Path

from ezdxf.fonts import fonts

from jww_to_dwg.log_style import log_tag_for_message
from jww_to_dwg.pdf_fonts import (
    CadDualShxTextRenderer,
    PdfFontFallbackReporter,
    clear_pdf_font_caches,
    contains_cjk,
    ensure_pdf_fonts_reloaded,
    find_shx_font,
    looks_like_sfnt_font,
    make_dual_font_face,
    normalize_shx_filename,
    parse_dual_font_face,
    reset_pdf_font_reload_state,
)
from jww_to_dwg.shx_bigfont import (
    DualShxFont,
    _bigfont_cache,
    iter_dual_font_tokens,
    load_bigfont_shx,
    measure_cad_text_advance,
)
from jww_to_dwg.text_settings import TextSettings


class PdfFontTests(unittest.TestCase):
    def test_contains_cjk(self) -> None:
        self.assertTrue(contains_cjk("NK6-07 柱"))
        self.assertFalse(contains_cjk("NK6-07"))

    def test_normalize_shx_filename(self) -> None:
        self.assertEqual(normalize_shx_filename("@~!hztxt.shx"), "@~!hztxt.shx")
        self.assertEqual(normalize_shx_filename("romans"), "romans.shx")

    def test_looks_like_sfnt_font_rejects_fake_ttf(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as temp_dir:
            fake = Path(temp_dir) / "BGOTHM.TTF"
            fake.write_bytes(b"NOT-A-FONT")
            self.assertFalse(looks_like_sfnt_font(fake))
            real_header = Path(temp_dir) / "dummy.ttf"
            real_header.write_bytes(b"\x00\x01\x00\x00XXXX")
            self.assertTrue(looks_like_sfnt_font(real_header))

    def test_font_manager_skips_invalid_cad_ttf_without_warning(self) -> None:
        import io
        import logging
        import tempfile
        from ezdxf.fonts import fonts as ez_fonts

        from jww_to_dwg.pdf_fonts import _install_invalid_ttf_scan_skip

        _install_invalid_ttf_scan_skip()
        logger = logging.getLogger("ezdxf")
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger.addHandler(handler)
        previous_level = logger.level
        logger.setLevel(logging.WARNING)
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                fake = Path(temp_dir) / "BGOTHM.TTF"
                fake.write_bytes(b"NOT-A-FONT")
                ez_fonts.font_manager.scan_folder(Path(temp_dir))
        finally:
            logger.removeHandler(handler)
            logger.setLevel(previous_level)
        self.assertNotIn("cannot open font", stream.getvalue())
        self.assertNotIn("sfntVersion", stream.getvalue())

    def test_find_shx_font_accepts_full_path(self) -> None:
        font = find_shx_font("@~!hztxt.shx")
        if font is None:
            self.skipTest("@~!HZTXT.SHX not available")
        by_path = find_shx_font(str(font))
        self.assertIsNotNone(by_path)
        assert by_path is not None
        self.assertEqual(by_path.resolve(), font.resolve())

    def test_find_at_hztxt_bigfont(self) -> None:
        font = find_shx_font("@~!hztxt.shx")
        if font is not None:
            self.assertTrue(font.is_file())
            self.assertEqual(font.name.casefold(), "@~!hztxt.shx")

    def test_find_romans_font(self) -> None:
        font = find_shx_font("romans.shx")
        if font is not None:
            self.assertTrue(font.is_file())

    def test_dual_font_face_roundtrip(self) -> None:
        shx = find_shx_font("romans.shx")
        big = find_shx_font("@~!hztxt.shx")
        if shx is None or big is None:
            self.skipTest("CAD/JWW SHX fonts not available on this machine")
        face = make_dual_font_face(shx, big)
        parsed = parse_dual_font_face(face)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed[0].resolve(), shx.resolve())
        self.assertEqual(parsed[1].resolve(), big.resolve())


class BigFontTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bigfont_path = find_shx_font("@~!hztxt.shx")
        cls.romans_path = find_shx_font("romans.shx")

    def test_load_bigfont_header(self) -> None:
        if self.bigfont_path is None:
            self.skipTest("@~!HZTXT.SHX not available")
        font = load_bigfont_shx(self.bigfont_path)
        self.assertGreater(font.above, 0)
        self.assertGreater(len(font.escape_ranges), 0)
        self.assertIn(0xC1AA, font.code_to_record)

    def test_gbk_token_for_lian(self) -> None:
        if self.bigfont_path is None:
            self.skipTest("HZTXT.SHX not available")
        font = load_bigfont_shx(self.bigfont_path)
        tokens = iter_dual_font_tokens("联", font.escape_ranges)
        self.assertEqual(tokens, [("big", 0xC1AA)])

    def test_render_mixed_text(self) -> None:
        if self.bigfont_path is None or self.romans_path is None:
            self.skipTest("SHX fonts not available")
        dual = DualShxFont(self.romans_path, self.bigfont_path, cap_height=3.5)
        paths = dual.text_glyph_paths("A联", cap_height=3.5)
        self.assertGreaterEqual(len(paths), 2)
        width = dual.text_width_ex("A联", cap_height=3.5)
        self.assertGreater(width, 0.0)

    def test_cjk_advance_matches_cad_text_height_cell(self) -> None:
        if self.bigfont_path is None or self.romans_path is None:
            self.skipTest("SHX fonts not available")
        dual = DualShxFont(self.romans_path, self.bigfont_path, cap_height=1.0)
        self.assertAlmostEqual(dual.text_width_ex("人", cap_height=1.0), 1.0, places=2)
        self.assertAlmostEqual(dual.text_width_ex("总", cap_height=2.5) / 2.5, 1.0, places=2)

    def test_measure_cad_text_advance_matches_dual_font(self) -> None:
        if self.bigfont_path is None or self.romans_path is None:
            self.skipTest("SHX fonts not available")
        dual = DualShxFont(self.romans_path, self.bigfont_path, cap_height=3.0)
        expected = dual.text_width_ex("联峰钢铁", cap_height=3.0, width_factor=0.7)
        measured = measure_cad_text_advance(
            "联峰钢铁",
            cap_height=3.0,
            width_factor=0.7,
            shx_path=self.romans_path,
            bigfont_path=self.bigfont_path,
            dual_font=dual,
        )
        self.assertIsNotNone(measured)
        assert measured is not None
        self.assertAlmostEqual(measured, expected, places=4)


class PdfFontFallbackReporterTests(unittest.TestCase):
    def test_missing_bigfont_logs_bold_red_marker(self) -> None:
        messages: list[str] = []
        reporter = PdfFontFallbackReporter(logger=messages.append)
        reporter.report_cjk_ttf_fallback("未找到用户指定的大字体文件 @~!hztxt.shx")
        self.assertEqual(len(messages), 1)
        self.assertIn("!!", messages[0])
        self.assertIn("TTF", messages[0])
        self.assertEqual(log_tag_for_message(messages[0]), "log_error")

    def test_runtime_warning_is_deduplicated(self) -> None:
        messages: list[str] = []
        reporter = PdfFontFallbackReporter(logger=messages.append)
        renderer = CadDualShxTextRenderer(reporter=reporter)
        face = fonts.FontFace(filename="simfang.ttf")
        renderer.get_text_glyph_paths("柱", face, 3.5)
        renderer.get_text_glyph_paths("梁", face, 3.5)
        self.assertEqual(len(messages), 1)

    def test_named_ttf_face_is_not_replaced_by_user_bigfont(self) -> None:
        shx = find_shx_font("romans.shx")
        big = find_shx_font("@~!hztxt.shx")
        if shx is None or big is None:
            self.skipTest("CAD/JWW SHX fonts not available on this machine")
        renderer = CadDualShxTextRenderer(default_shx=shx, default_big=big)
        face = fonts.FontFace(filename="simfang.ttf")
        font = renderer.get_font(face)
        self.assertNotIsInstance(font, DualShxFont)


class PdfRenderContextFontTests(unittest.TestCase):
    def test_style_without_bigfont_does_not_use_user_bigfont(self) -> None:
        import ezdxf

        from jww_to_dwg.pdf_fonts import PdfRenderContext, parse_dual_font_face
        from jww_to_dwg.text_settings import TextSettings

        romans = find_shx_font("romans.shx")
        if romans is None or find_shx_font("@~!hztxt.shx") is None:
            self.skipTest("CAD/JWW SHX fonts not available on this machine")
        doc = ezdxf.new("R2010")
        doc.styles.new("LatinOnly", dxfattribs={"font": "romans.shx", "bigfont": ""})
        ctx = PdfRenderContext(
            doc,
            text_settings=TextSettings(use_big_font=True, big_font="@~!hztxt.shx"),
        )
        face = ctx.fonts.get("latinonly")
        self.assertIsNotNone(face)
        self.assertIsNone(parse_dual_font_face(face))
        assert face is not None
        self.assertTrue(str(face.filename).lower().endswith("romans.shx"))

    def test_style_uses_drawing_bigfont_pair(self) -> None:
        import ezdxf

        from jww_to_dwg.pdf_fonts import PdfRenderContext, parse_dual_font_face
        from jww_to_dwg.text_settings import TextSettings

        romans = find_shx_font("romans.shx")
        hztxt = find_shx_font("@~!hztxt.shx")
        if romans is None or hztxt is None:
            self.skipTest("CAD/JWW SHX fonts not available on this machine")
        doc = ezdxf.new("R2010")
        doc.styles.new(
            "CN",
            dxfattribs={"font": "romans.shx", "bigfont": "@~!hztxt.shx"},
        )
        ctx = PdfRenderContext(doc, text_settings=TextSettings())
        parsed = parse_dual_font_face(ctx.fonts["cn"])
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed[0].resolve(), romans.resolve())
        self.assertEqual(parsed[1].resolve(), hztxt.resolve())

    def test_ttf_style_keeps_true_type_file(self) -> None:
        import ezdxf

        from jww_to_dwg.pdf_fonts import PdfRenderContext, parse_dual_font_face
        from jww_to_dwg.text_settings import TextSettings

        arial = Path(r"C:\Windows\Fonts\arial.ttf")
        if not arial.is_file():
            self.skipTest("arial.ttf not available")
        doc = ezdxf.new("R2010")
        doc.styles.new("Title", dxfattribs={"font": "arial.ttf"})
        ctx = PdfRenderContext(doc, text_settings=TextSettings())
        face = ctx.fonts.get("title")
        self.assertIsNotNone(face)
        self.assertIsNone(parse_dual_font_face(face))
        assert face is not None
        self.assertIn("arial", Path(face.filename).name.lower())


class PdfTextWidthFactorTests(unittest.TestCase):
    def test_style_width_is_applied_when_entity_width_is_default(self) -> None:
        import ezdxf

        from jww_to_dwg.pdf_fonts import (
            apply_cad_text_width_factors_for_pdf,
            cad_text_width_factor,
        )

        doc = ezdxf.new("R2010")
        style = doc.styles.new("Narrow", dxfattribs={"font": "romans.shx", "width": 0.7})
        msp = doc.modelspace()
        text = msp.add_text("结构", dxfattribs={"height": 5.0, "style": style.dxf.name})
        self.assertAlmostEqual(cad_text_width_factor(text), 0.7)
        apply_cad_text_width_factors_for_pdf(doc)
        self.assertAlmostEqual(float(text.dxf.width), 0.7)

    def test_attrib_keeps_explicit_width_factor(self) -> None:
        import ezdxf

        from jww_to_dwg.pdf_fonts import cad_text_width_factor

        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        text = msp.add_text("199M11-H2-15-1", dxfattribs={"height": 4.0, "width": 0.5})
        self.assertAlmostEqual(cad_text_width_factor(text), 0.5)

    def test_width_aware_renderer_scales_advance(self) -> None:
        from jww_to_dwg.pdf_fonts import CadDualShxTextRenderer, _WidthAwareTextRenderer

        shx = find_shx_font("romans.shx")
        big = find_shx_font("@~!hztxt.shx")
        if shx is None or big is None:
            self.skipTest("CAD/JWW SHX fonts not available on this machine")
        inner = CadDualShxTextRenderer(default_shx=shx, default_big=big)
        face = make_dual_font_face(shx, big)
        full = _WidthAwareTextRenderer(inner, 1.0).get_text_line_width("结构", face, 5.0)
        half = _WidthAwareTextRenderer(inner, 0.5).get_text_line_width("结构", face, 5.0)
        self.assertGreater(full, 0.0)
        self.assertAlmostEqual(half, full * 0.5, places=3)


class PdfFontReloadTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_pdf_font_reload_state()

    def tearDown(self) -> None:
        reset_pdf_font_reload_state()

    def test_reload_when_settings_change(self) -> None:
        messages: list[str] = []
        first = TextSettings(shx_font="romans.shx", use_big_font=True, big_font="@~!hztxt.shx")
        ensure_pdf_fonts_reloaded(first, logger=messages.append)
        self.assertEqual(len(messages), 1)
        ensure_pdf_fonts_reloaded(first, logger=messages.append)
        self.assertEqual(len(messages), 1)
        second = TextSettings(shx_font="romans.shx", use_big_font=True, big_font="HZTXT.SHX")
        ensure_pdf_fonts_reloaded(second, logger=messages.append)
        self.assertEqual(len(messages), 2)

    def test_bigfont_cache_tracks_file_signature(self) -> None:
        path = find_shx_font("@~!hztxt.shx")
        if path is None:
            self.skipTest("@~!HZTXT.SHX not available")
        clear_pdf_font_caches()
        first = load_bigfont_shx(path)
        self.assertEqual(len(_bigfont_cache), 1)
        second = load_bigfont_shx(path)
        self.assertIs(first, second)
        clear_pdf_font_caches()
        self.assertEqual(len(_bigfont_cache), 0)


if __name__ == "__main__":
    unittest.main()
