import unittest

import ezdxf

from jww_to_dwg.lineweight_utils import (
    PDF_TEXT_STROKE_THICK,
    PDF_TEXT_STROKE_THIN,
    PDF_TEXT_STROKE_THINNEST,
    pdf_text_stroke_mm_from_height,
    pdf_text_stroke_profile,
)
from jww_to_dwg.pdf_fonts import PdfRenderContext


class PdfTextStrokeLevelTests(unittest.TestCase):
    def test_thinnest_stroke_is_fixed_hairline(self) -> None:
        profile = pdf_text_stroke_profile(PDF_TEXT_STROKE_THINNEST)
        self.assertAlmostEqual(pdf_text_stroke_mm_from_height(2.5, profile), 0.01)
        self.assertAlmostEqual(pdf_text_stroke_mm_from_height(10.0, profile), 0.01)

    def test_stroke_levels_increase_monotonically(self) -> None:
        height = 3.5
        thinnest = pdf_text_stroke_mm_from_height(height, pdf_text_stroke_profile(PDF_TEXT_STROKE_THINNEST))
        thin = pdf_text_stroke_mm_from_height(height, pdf_text_stroke_profile(PDF_TEXT_STROKE_THIN))
        medium = pdf_text_stroke_mm_from_height(height, pdf_text_stroke_profile("中"))
        thick = pdf_text_stroke_mm_from_height(height, pdf_text_stroke_profile(PDF_TEXT_STROKE_THICK))
        self.assertLess(thinnest, thin)
        self.assertLess(thin, medium)
        self.assertLess(medium, thick)

    def test_render_context_uses_pdf_text_stroke_level(self) -> None:
        doc = ezdxf.new("AC1015")
        msp = doc.modelspace()
        text = msp.add_text("A", dxfattribs={"height": 3.5, "lineweight": 0})
        thin_ctx = PdfRenderContext(doc, pdf_text_stroke=PDF_TEXT_STROKE_THIN)
        thick_ctx = PdfRenderContext(doc, pdf_text_stroke=PDF_TEXT_STROKE_THICK)
        thin_weight = thin_ctx.resolve_lineweight(text)
        thick_weight = thick_ctx.resolve_lineweight(text)
        self.assertGreater(thick_weight, thin_weight)


if __name__ == "__main__":
    unittest.main()
