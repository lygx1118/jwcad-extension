import unittest

import ezdxf
from ezdxf.entities.ltype import CONTINUOUS_PATTERN

from jww_to_dwg.pdf_fonts import PdfRenderContext
from jww_to_dwg.pdf_printer import normalize_dxf_lineweights_for_pdf
from jww_to_dwg.lineweight_utils import (
    PDF_TEXT_STROKE_MM,
    PDF_TEXT_STROKE_THINNEST,
    pdf_text_stroke_mm,
    pdf_text_stroke_mm_from_height,
)


class PdfTextLineweightTests(unittest.TestCase):
    def test_normalize_keeps_text_object_lineweight(self) -> None:
        doc = ezdxf.new("AC1015")
        msp = doc.modelspace()
        text = msp.add_text("测试", dxfattribs={"height": 3.5})
        text.dxf.lineweight = 25
        mtext = msp.add_mtext("标题", dxfattribs={"char_height": 3.5})
        mtext.dxf.lineweight = 25
        normalize_dxf_lineweights_for_pdf(doc)
        self.assertEqual(int(text.dxf.lineweight), 25)
        self.assertEqual(int(mtext.dxf.lineweight), 25)

    def test_render_context_text_lineweight_uses_profile_not_cad(self) -> None:
        doc = ezdxf.new("AC1015")
        msp = doc.modelspace()
        text = msp.add_text("A", dxfattribs={"height": 3.5})
        text.dxf.lineweight = 25
        ctx = PdfRenderContext(doc)
        self.assertEqual(ctx.resolve_lineweight(text), pdf_text_stroke_mm(text))
        thin_ctx = PdfRenderContext(doc, pdf_text_stroke=PDF_TEXT_STROKE_THINNEST)
        self.assertAlmostEqual(thin_ctx.resolve_lineweight(text), 0.01)
        self.assertGreater(PDF_TEXT_STROKE_MM, 0.0)
        self.assertGreater(
            pdf_text_stroke_mm_from_height(5.0),
            pdf_text_stroke_mm_from_height(2.5),
        )

    def test_normalize_sets_text_linetype_to_continuous(self) -> None:
        doc = ezdxf.new("AC1015")
        msp = doc.modelspace()
        text = msp.add_text("踏步板", dxfattribs={"height": 3.5})
        text.dxf.linetype = "DASHED"
        normalize_dxf_lineweights_for_pdf(doc)
        self.assertEqual(str(text.dxf.linetype).upper(), "CONTINUOUS")

    def test_render_context_text_linetype_is_continuous(self) -> None:
        doc = ezdxf.new("AC1015")
        layer = doc.layers.add("DASH", dxfattribs={"linetype": "DASHED"})
        msp = doc.modelspace()
        text = msp.add_text("α3-800", dxfattribs={"height": 3.5, "layer": layer.dxf.name})
        ctx = PdfRenderContext(doc)
        name, pattern = ctx.resolve_linetype(text)
        self.assertEqual(name, "CONTINUOUS")
        self.assertEqual(pattern, CONTINUOUS_PATTERN)

    def test_render_context_resolve_all_forces_solid_text(self) -> None:
        doc = ezdxf.new("AC1015")
        layer = doc.layers.add("DASH", dxfattribs={"linetype": "DASHED"})
        msp = doc.modelspace()
        text = msp.add_text("踏步板", dxfattribs={"height": 3.5, "layer": layer.dxf.name})
        text.dxf.linetype = "DASHED"
        ctx = PdfRenderContext(doc)
        properties = ctx.resolve_all(text)
        self.assertEqual(properties.linetype_name, "CONTINUOUS")
        self.assertEqual(properties.linetype_pattern, CONTINUOUS_PATTERN)
        self.assertEqual(properties.lineweight, pdf_text_stroke_mm(text))


if __name__ == "__main__":
    unittest.main()
