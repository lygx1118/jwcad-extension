import tempfile
import unittest
from pathlib import Path

import ezdxf

from jww_to_dwg.lineweight_utils import HAIRLINE_MAX_MM, pdf_text_stroke_mm
from jww_to_dwg.pdf_fonts import PdfRenderContext
from jww_to_dwg.pdf_printer import layout_fit_scale_for_modelspace, render_dxf_to_pdf
from jww_to_dwg.pdf_print_settings import PdfPrintSettings


MM_TO_POINTS = 72.0 / 25.4


def _add_rect(msp, width: float, height: float, lineweight: int) -> None:
    attribs = {"lineweight": lineweight, "color": 7}
    msp.add_line((0, 0), (width, 0), dxfattribs=attribs)
    msp.add_line((width, 0), (width, height), dxfattribs=attribs)
    msp.add_line((width, height), (0, height), dxfattribs=attribs)
    msp.add_line((0, height), (0, 0), dxfattribs=attribs)


class PdfObjectLineweightTests(unittest.TestCase):
    def test_fit_scale_shrinks_oversized_drawing(self) -> None:
        small = ezdxf.new()
        _add_rect(small.modelspace(), 400.0, 280.0, 40)
        large = ezdxf.new()
        _add_rect(large.modelspace(), 800.0, 560.0, 40)
        small_scale = layout_fit_scale_for_modelspace(small.modelspace(), 420.0, 297.0)
        large_scale = layout_fit_scale_for_modelspace(large.modelspace(), 420.0, 297.0)
        sheet = ezdxf.new()
        _add_rect(sheet.modelspace(), 420.0, 297.0, 40)
        sheet_scale = layout_fit_scale_for_modelspace(sheet.modelspace(), 420.0, 297.0)
        self.assertGreater(small_scale, 1.0)
        self.assertLess(large_scale, 0.6)
        self.assertLess(sheet_scale, 1.0)
        self.assertGreater(sheet_scale, 0.9)
        self.assertAlmostEqual(small_scale / large_scale, 2.0, places=2)

    def test_render_context_scales_object_but_not_hairline_or_text(self) -> None:
        doc = ezdxf.new("AC1015")
        msp = doc.modelspace()
        thick = msp.add_line((0, 0), (100, 0), dxfattribs={"lineweight": 40})
        hair = msp.add_line((0, 10), (100, 10), dxfattribs={"lineweight": 0})
        text = msp.add_text("A", dxfattribs={"height": 3.5, "lineweight": 40})
        ctx = PdfRenderContext(doc, object_lineweight_scale=0.5)
        self.assertAlmostEqual(ctx.resolve_lineweight(thick), 0.20)
        self.assertLessEqual(ctx.resolve_lineweight(hair), HAIRLINE_MAX_MM)
        self.assertEqual(ctx.resolve_lineweight(text), pdf_text_stroke_mm(text))

    def test_program_pdf_stroke_follows_fit_scale(self) -> None:
        try:
            from ezdxf.addons.drawing.pymupdf import is_pymupdf_installed
        except ImportError:
            self.skipTest("pymupdf not available")
        if not is_pymupdf_installed:
            self.skipTest("pymupdf not available")
        import pymupdf

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dxf_path = root / "thick.dxf"
            pdf_path = root / "thick.pdf"
            doc = ezdxf.new()
            _add_rect(doc.modelspace(), 800.0, 560.0, 40)
            hair = doc.modelspace().add_line(
                (10, 10), (100, 10), dxfattribs={"lineweight": 0}
            )
            self.assertIsNotNone(hair)
            doc.saveas(dxf_path)
            render_dxf_to_pdf(
                dxf_path,
                pdf_path,
                print_settings=PdfPrintSettings(paper_size="A3", orientation="landscape"),
            )
            scale = layout_fit_scale_for_modelspace(doc.modelspace(), 420.0, 297.0)
            expected_pt = 0.4 * scale * MM_TO_POINTS
            pdf_doc = pymupdf.open(pdf_path)
            try:
                widths = []
                for drawing in pdf_doc[0].get_drawings():
                    width = drawing.get("width")
                    if width:
                        widths.append(float(width))
                self.assertTrue(widths)
                thick_widths = [width for width in widths if width >= 0.2]
                hair_widths = [width for width in widths if width < 0.2]
                self.assertTrue(thick_widths)
                self.assertTrue(hair_widths)
                self.assertAlmostEqual(max(thick_widths), expected_pt, delta=0.05)
                self.assertLess(min(hair_widths), 0.05)
                self.assertLess(max(thick_widths), 0.4 * MM_TO_POINTS * 0.75)
            finally:
                pdf_doc.close()


if __name__ == "__main__":
    unittest.main()
