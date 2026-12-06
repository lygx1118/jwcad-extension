import tempfile
import unittest
from pathlib import Path

import ezdxf
from ezdxf import setup_linetypes

from jww_to_dwg.dwg_split_settings import companion_dxf_path_for_dwg
from jww_to_dwg.dxf_writer import JWW_MODEL_LTSCALE, prepare_dxf_linetype_scale_for_pdf
from jww_to_dwg.pdf_fonts import PdfRenderContext
from jww_to_dwg.pdf_printer import (
    _resolve_program_render_dxf_path,
    normalize_dxf_lineweights_for_pdf,
    render_dxf_to_pdf,
)
from jww_to_dwg.pdf_print_settings import PdfPrintSettings


class PdfLinetypeScaleTests(unittest.TestCase):
    def test_companion_dxf_path_for_split_dwg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dwg_dir = root / "Dwg"
            dxf_dir = root / "Dxf"
            dwg_dir.mkdir()
            dxf_dir.mkdir()
            dwg_path = dwg_dir / "A-01.dwg"
            dxf_path = dxf_dir / "A-01.dxf"
            dwg_path.write_bytes(b"")
            dxf_path.write_text("0\n", encoding="ascii")
            self.assertEqual(companion_dxf_path_for_dwg(dwg_path), dxf_path)

    def test_prepare_dxf_linetype_scale_for_pdf_copies_reference(self) -> None:
        reference = ezdxf.new()
        reference.header["$LTSCALE"] = JWW_MODEL_LTSCALE
        reference.header["$CELTSCALE"] = 1.0
        reference.header["$PSLTSCALE"] = 0

        target = ezdxf.new()
        target.header["$LTSCALE"] = 1.0
        target.header["$PSLTSCALE"] = 1

        prepare_dxf_linetype_scale_for_pdf(target, reference=reference)
        self.assertAlmostEqual(float(target.header.get("$LTSCALE", 0)), JWW_MODEL_LTSCALE)
        self.assertAlmostEqual(float(target.header.get("$CELTSCALE", 0)), 1.0)
        self.assertEqual(int(target.header.get("$PSLTSCALE", -1)), 0)

    def test_pdf_render_context_uses_ltscale_from_header(self) -> None:
        doc = ezdxf.new()
        setup_linetypes(doc)
        doc.header["$LTSCALE"] = JWW_MODEL_LTSCALE
        layer = doc.layers.add("DASH", dxfattribs={"linetype": "DASHED"})
        line = doc.modelspace().add_line((0, 0), (100, 0), dxfattribs={"layer": layer.dxf.name})
        ctx = PdfRenderContext(doc)
        self.assertAlmostEqual(ctx.linetype_scale, JWW_MODEL_LTSCALE)
        properties = ctx.resolve_all(line)
        self.assertAlmostEqual(properties.linetype_scale, JWW_MODEL_LTSCALE)

    def test_resolve_program_render_dxf_path_prefers_companion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dwg_dir = root / "Dwg"
            dxf_dir = root / "Dxf"
            staging = root / "staging"
            dwg_dir.mkdir()
            dxf_dir.mkdir()
            staging.mkdir()

            dwg_path = dwg_dir / "A-01.dwg"
            companion = dxf_dir / "A-01.dxf"
            dwg_path.write_bytes(b"dwg")

            doc = ezdxf.new()
            doc.header["$LTSCALE"] = JWW_MODEL_LTSCALE
            setup_linetypes(doc)
            doc.modelspace().add_line((0, 0), (10, 0))
            doc.saveas(companion)

            resolved_path, reference_doc = _resolve_program_render_dxf_path(
                dwg_path,
                source_dxf=None,
                oda_exe=Path("missing.exe"),
                oda_version="AC1024",
                staging=staging,
                hide_oda_ui=True,
            )
            self.assertEqual(resolved_path, companion)
            self.assertIsNotNone(reference_doc)
            assert reference_doc is not None
            self.assertAlmostEqual(
                float(reference_doc.header.get("$LTSCALE", 0)),
                JWW_MODEL_LTSCALE,
            )

    def test_normalize_flattens_dashed_lwpolyline_width(self) -> None:
        doc = ezdxf.new()
        setup_linetypes(doc)
        doc.header["$LTSCALE"] = JWW_MODEL_LTSCALE
        layer = doc.layers.add("DASH", dxfattribs={"linetype": "DASHED"})
        polyline = doc.modelspace().add_lwpolyline(
            [(0, 0), (100, 0)],
            dxfattribs={"layer": layer.dxf.name, "linetype": "DASHED", "const_width": 0.35},
        )
        self.assertTrue(polyline.has_width)
        normalize_dxf_lineweights_for_pdf(doc)
        self.assertFalse(polyline.has_width)
        self.assertEqual(int(polyline.dxf.lineweight), 35)
        ctx = PdfRenderContext(doc)
        properties = ctx.resolve_all(polyline)
        self.assertEqual(properties.linetype_name, "DASHED")
        self.assertGreaterEqual(len(properties.linetype_pattern), 2)
        self.assertAlmostEqual(properties.linetype_scale, JWW_MODEL_LTSCALE)
        self.assertAlmostEqual(properties.lineweight, 0.35)

    def test_program_render_keeps_dash_gaps_for_wide_polyline(self) -> None:
        try:
            from ezdxf.addons.drawing.pymupdf import is_pymupdf_installed
        except ImportError:
            self.skipTest("pymupdf not available")
        if not is_pymupdf_installed:
            self.skipTest("pymupdf not available")
        import pymupdf

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dxf_path = root / "dash.dxf"
            pdf_path = root / "dash.pdf"
            doc = ezdxf.new()
            setup_linetypes(doc)
            doc.header["$MEASUREMENT"] = 1
            doc.header["$LTSCALE"] = JWW_MODEL_LTSCALE
            layer = doc.layers.add("DASH", dxfattribs={"linetype": "DASHED"})
            doc.modelspace().add_lwpolyline(
                [(0, 0), (200, 0)],
                dxfattribs={"layer": layer.dxf.name, "linetype": "DASHED", "const_width": 0.35},
            )
            doc.saveas(dxf_path)
            render_dxf_to_pdf(
                dxf_path,
                pdf_path,
                print_settings=PdfPrintSettings(paper_size="A4", orientation="landscape"),
            )
            pdf_doc = pymupdf.open(pdf_path)
            try:
                page = pdf_doc[0]
                drawings = [item for item in page.get_drawings() if item.get("type") == "s"]
                self.assertTrue(drawings)
                items = drawings[0].get("items") or []
                line_items = [item for item in items if item and item[0] == "l"]
                self.assertGreaterEqual(len(line_items), 8)
                first = line_items[0]
                second = line_items[1]
                gap = abs(float(second[1].x) - float(first[2].x))
                dash = abs(float(first[2].x) - float(first[1].x))
                self.assertGreater(gap, 0.4)
                self.assertGreater(dash, gap)
            finally:
                pdf_doc.close()


if __name__ == "__main__":
    unittest.main()
