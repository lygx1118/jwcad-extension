import unittest

from jww_to_dwg.pdf_print_settings import (
    CAD_APPLICATION_GSTARCAD,
    DEFAULT_CAD_PLOT_DEVICE,
    DEFAULT_CAD_PLOT_STYLE,
    ORIENTATION_ADAPTIVE,
    ORIENTATION_LANDSCAPE,
    ORIENTATION_PORTRAIT,
    PAPER_A3,
    PAPER_A4,
    PDF_RENDERER_CAD,
    PDF_RENDERER_PROGRAM,
    PRINT_STYLE_COLOR,
    PRINT_STYLE_MONOCHROME,
    PdfPrintSettings,
    orientation_from_frame_size,
    paper_page_size_mm,
    resolve_page_orientation,
    validate_pdf_print_settings,
)

class PdfPrintSettingsTests(unittest.TestCase):
    def test_from_dict_normalizes_paper_and_orientation(self) -> None:
        settings = PdfPrintSettings.from_dict(
            {
                "paper_size": "a4",
                "orientation": "portrait",
            }
        )
        self.assertEqual(settings.normalized_paper_size(), PAPER_A4)
        self.assertEqual(settings.normalized_orientation(), ORIENTATION_PORTRAIT)

    def test_paper_page_size_landscape_swaps_dimensions(self) -> None:
        width, height = paper_page_size_mm(PAPER_A4, ORIENTATION_LANDSCAPE)
        self.assertGreater(width, height)
        self.assertAlmostEqual(width, 297.0)
        self.assertAlmostEqual(height, 210.0)

    def test_paper_page_size_portrait(self) -> None:
        width, height = paper_page_size_mm(PAPER_A3, ORIENTATION_PORTRAIT)
        self.assertLess(width, height)
        self.assertAlmostEqual(width, 297.0)
        self.assertAlmostEqual(height, 420.0)

    def test_unknown_paper_falls_back_to_a3(self) -> None:
        settings = PdfPrintSettings(paper_size="B5")
        self.assertEqual(settings.normalized_paper_size(), PAPER_A3)
        validate_pdf_print_settings(settings)

    def test_orientation_from_frame_size(self) -> None:
        self.assertEqual(orientation_from_frame_size(841.0, 594.0), ORIENTATION_LANDSCAPE)
        self.assertEqual(orientation_from_frame_size(594.0, 841.0), ORIENTATION_PORTRAIT)

    def test_resolve_page_orientation_adaptive(self) -> None:
        settings = PdfPrintSettings(orientation=ORIENTATION_ADAPTIVE)
        self.assertEqual(
            resolve_page_orientation(settings, frame_width_mm=841.0, frame_height_mm=594.0),
            ORIENTATION_LANDSCAPE,
        )
        self.assertEqual(
            resolve_page_orientation(settings, frame_width_mm=594.0, frame_height_mm=841.0),
            ORIENTATION_PORTRAIT,
        )

    def test_adaptive_orientation_is_normalized(self) -> None:
        settings = PdfPrintSettings.from_dict({"orientation": "adaptive"})
        self.assertEqual(settings.normalized_orientation(), ORIENTATION_ADAPTIVE)
        validate_pdf_print_settings(settings)

    def test_default_print_style_is_monochrome(self) -> None:
        settings = PdfPrintSettings()
        self.assertEqual(settings.normalized_print_style(), PRINT_STYLE_MONOCHROME)

    def test_from_dict_normalizes_print_style(self) -> None:
        settings = PdfPrintSettings.from_dict({"print_style": "color"})
        self.assertEqual(settings.normalized_print_style(), PRINT_STYLE_COLOR)
        unknown = PdfPrintSettings.from_dict({"print_style": "sepia"})
        self.assertEqual(unknown.normalized_print_style(), PRINT_STYLE_MONOCHROME)

    def test_split_first_defaults_false(self) -> None:
        settings = PdfPrintSettings()
        self.assertFalse(settings.split_first)
        loaded = PdfPrintSettings.from_dict({})
        self.assertFalse(loaded.split_first)
        self.assertFalse(loaded.to_dict()["split_first"])

    def test_split_first_roundtrip(self) -> None:
        settings = PdfPrintSettings.from_dict({"split_first": True})
        self.assertTrue(settings.split_first)
        self.assertTrue(settings.to_dict()["split_first"])

    def test_cad_renderer_roundtrip(self) -> None:
        settings = PdfPrintSettings.from_dict(
            {
                "renderer": PDF_RENDERER_CAD,
                "cad_application": CAD_APPLICATION_GSTARCAD,
                "cad_plot_device": "浩辰CAD PDF（高质量打印）.pc3",
                "cad_plot_style": "grayscale.ctb",
            }
        )
        self.assertTrue(settings.uses_cad_renderer())
        self.assertEqual(settings.normalized_cad_application(), CAD_APPLICATION_GSTARCAD)
        self.assertEqual(settings.normalized_cad_plot_device(), "浩辰CAD PDF（高质量打印）.pc3")
        self.assertEqual(settings.normalized_cad_plot_style(), "grayscale.ctb")
        payload = settings.to_dict()
        self.assertEqual(payload["renderer"], PDF_RENDERER_CAD)
        self.assertEqual(payload["cad_plot_device"], "浩辰CAD PDF（高质量打印）.pc3")

    def test_unknown_renderer_falls_back_to_program(self) -> None:
        settings = PdfPrintSettings.from_dict({"renderer": "unknown"})
        self.assertEqual(settings.normalized_renderer(), PDF_RENDERER_PROGRAM)
        self.assertFalse(settings.uses_cad_renderer())

    def test_combined_fixed_name_roundtrip(self) -> None:
        settings = PdfPrintSettings.from_dict(
            {"combined_name_mode": "fixed", "combined_output_name": "整套图"}
        )
        self.assertTrue(settings.uses_fixed_combined_name())
        self.assertEqual(settings.normalized_combined_output_name(), "整套图.pdf")
        payload = settings.to_dict()
        self.assertEqual(payload["combined_name_mode"], "fixed")
        self.assertEqual(payload["combined_output_name"], "整套图.pdf")
        tags = PdfPrintSettings.from_dict({})
        self.assertFalse(tags.uses_fixed_combined_name())
        self.assertEqual(tags.normalized_combined_output_name(), "合成.pdf")

    def test_default_cad_plot_options(self) -> None:
        settings = PdfPrintSettings()
        self.assertEqual(settings.normalized_cad_plot_device(), DEFAULT_CAD_PLOT_DEVICE)
        self.assertEqual(settings.normalized_cad_plot_style(), DEFAULT_CAD_PLOT_STYLE)


if __name__ == "__main__":
    unittest.main()
