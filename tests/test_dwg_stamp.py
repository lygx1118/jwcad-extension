import unittest

import ezdxf

from jww_to_dwg.titleblock import (
    TempFrameRect,
    cad_text_tk_anchor,
    stamp_preview_width_factor,
    collect_modelspace_stamp_primitives,
    collect_modelspace_stamp_texts,
)
from jww_to_dwg.dwg_stamp import (
    DwgStampSheet,
    STAMP_MODE_ATTRIB,
    STAMP_MODE_EMPTY,
    STAMP_MODE_TEXT,
    _doc_extent_rect,
    canonical_stamp_tag,
    check_dwg_wired_stamp_fields,
    compare_dwg_stamp_sheets,
    map_attrib_values_to_tags,
    locate_layout_stamp_rect,
    pick_representative_dwg_stamp_texts,
    stamp_text_signature,
)
from jww_to_dwg.titleblock_settings import TitleblockSettings


class DwgStampTests(unittest.TestCase):
    def test_cad_text_tk_anchor_matches_alignment(self) -> None:
        self.assertEqual(cad_text_tk_anchor(1, 2), "center")
        self.assertEqual(cad_text_tk_anchor(0, 0), "sw")
        self.assertEqual(cad_text_tk_anchor(2, 3), "ne")
        self.assertEqual(cad_text_tk_anchor(1, 0), "s")

    def test_stamp_preview_width_factor_stays_condensed(self) -> None:
        self.assertEqual(stamp_preview_width_factor(1.0), 0.7)
        self.assertEqual(stamp_preview_width_factor(None), 0.7)
        self.assertAlmostEqual(stamp_preview_width_factor(0.45), 0.45)
        self.assertEqual(stamp_preview_width_factor(0.0), 0.7)

    def test_alias_maps_drawing_number_to_requested_tag(self) -> None:
        mapped = map_attrib_values_to_tags(
            {"图纸编号": "125C-2H-10-5", "版本": "A"},
            ["图号", "版本号", "图名"],
        )
        self.assertEqual(mapped["图号"], "125C-2H-10-5")
        self.assertEqual(mapped["版本号"], "A")
        self.assertEqual(mapped["图名"], "")

    def test_canonical_stamp_tag(self) -> None:
        self.assertEqual(canonical_stamp_tag("图纸编号"), "图号")
        self.assertEqual(canonical_stamp_tag("版本"), "版本号")
        self.assertEqual(canonical_stamp_tag("自定义栏"), "自定义栏")

    def test_text_signature_ignores_translation(self) -> None:
        first = [
            {"local_x": 10.0, "local_y": 40.0},
            {"local_x": 10.0, "local_y": 20.0},
            {"local_x": 80.0, "local_y": 40.0},
        ]
        shifted = [
            {"local_x": item["local_x"] + 120.0, "local_y": item["local_y"] + 50.0}
            for item in first
        ]
        self.assertEqual(stamp_text_signature(first), stamp_text_signature(shifted))

    def test_check_warns_when_one_sheet_differs(self) -> None:
        sig = stamp_text_signature(
            [
                {"local_x": 10.0, "local_y": 40.0},
                {"local_x": 10.0, "local_y": 20.0},
                {"local_x": 80.0, "local_y": 40.0},
            ]
        )
        sheets = [
            DwgStampSheet("a.dwg", 1, STAMP_MODE_TEXT, text_count=sig[0], text_signature=sig[1]),
            DwgStampSheet("a.dwg", 2, STAMP_MODE_TEXT, text_count=sig[0], text_signature=sig[1]),
            DwgStampSheet("b.dwg", 1, STAMP_MODE_TEXT, text_count=2, text_signature=((0, 0), (20, 20))),
        ]
        result = compare_dwg_stamp_sheets(sheets)
        self.assertEqual(result.majority_mode, STAMP_MODE_TEXT)
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("b.dwg 第 1 张", result.warnings[0])

    def test_check_warns_attrib_versus_text(self) -> None:
        sheets = [
            DwgStampSheet("a.dwg", 1, STAMP_MODE_ATTRIB, attrib_tags=("图号", "图名")),
            DwgStampSheet("a.dwg", 2, STAMP_MODE_ATTRIB, attrib_tags=("图号", "图名")),
            DwgStampSheet("a.dwg", 3, STAMP_MODE_TEXT, text_count=8, text_signature=((0, 0),)),
        ]
        result = compare_dwg_stamp_sheets(sheets)
        self.assertTrue(any("单行文字" in line and "块属性" in line for line in result.warnings))

    def test_empty_set_reports_problem(self) -> None:
        result = compare_dwg_stamp_sheets(
            [DwgStampSheet("a.dwg", 1, STAMP_MODE_EMPTY)]
        )
        self.assertTrue(result.warnings)

    def test_dwg_stamp_crop_explodes_frame_block_lines(self) -> None:
        doc = ezdxf.new("R2010")
        block = doc.blocks.new("TK")
        block.add_lwpolyline(
            [(250.0, 0.0), (410.0, 0.0), (410.0, 60.0), (250.0, 60.0)],
            close=True,
        )
        block.add_text("A-1", dxfattribs={"height": 3.0, "insert": (300.0, 20.0)})
        doc.modelspace().add_blockref("TK", insert=(0.0, 0.0))
        primitives = collect_modelspace_stamp_primitives(
            doc,
            TempFrameRect(0.0, 0.0, 420.0, 297.0),
            range_x=180.0,
            range_y=70.0,
        )
        kinds = {item.get("type") for item in primitives}
        self.assertIn("line", kinds)
        self.assertTrue(kinds.intersection({"poly", "text"}))

    def test_dwg_stamp_reads_attrib_and_stamp_only_drawing(self) -> None:
        doc = ezdxf.new("R2010")
        block = doc.blocks.new("TK")
        block.add_lwpolyline(
            [(0.0, 0.0), (180.0, 0.0), (180.0, 70.0), (0.0, 70.0)],
            close=True,
        )
        attdef = block.add_attdef("图号", (120.0, 50.0), dxfattribs={"height": 3.0})
        try:
            from ezdxf.enums import TextEntityAlignment

            attdef.set_align_enum(TextEntityAlignment.MIDDLE_CENTER)
        except Exception:
            attdef.dxf.halign = 1
            attdef.dxf.valign = 2
        ref = doc.modelspace().add_blockref("TK", insert=(0.0, 0.0))
        ref.add_auto_attribs({"图号": "199M11-H2-13-1"})
        for attrib in ref.attribs:
            try:
                attrib.set_align_enum(TextEntityAlignment.MIDDLE_CENTER)
            except Exception:
                attrib.dxf.halign = 1
                attrib.dxf.valign = 2
        texts = collect_modelspace_stamp_texts(
            doc,
            TempFrameRect(0.0, 0.0, 180.0, 70.0),
            range_x=180.0,
            range_y=70.0,
        )
        self.assertTrue(any("199M11-H2-13-1" in str(item.get("content", "")) for item in texts))
        numbered = next(item for item in texts if "199M11-H2-13-1" in str(item.get("content", "")))
        self.assertEqual(numbered.get("anchor"), "center")
        primitives = collect_modelspace_stamp_primitives(
            doc,
            TempFrameRect(0.0, 0.0, 180.0, 70.0),
            range_x=180.0,
            range_y=70.0,
        )
        texts = [item for item in primitives if item.get("type") == "text"]
        numbered_prim = next(
            item for item in texts if "199M11-H2-13-1" in str(item.get("content", "") or item.get("text", ""))
        )
        self.assertEqual(numbered_prim.get("anchor"), "center")
        self.assertTrue(any(item.get("type") == "line" for item in primitives))
        self.assertTrue(
            any(
                item.get("type") == "text" and "199M11-H2-13-1" in str(item.get("content", "") or item.get("text", ""))
                for item in primitives
            ),
            primitives[:8],
        )
        extent = _doc_extent_rect(doc)
        self.assertIsNotNone(extent)

    def test_stamp_preview_skips_offstamp_blocks(self) -> None:
        doc = ezdxf.new("R2010")
        clutter = doc.blocks.new("BEAM")
        clutter.add_lwpolyline([(0.0, 0.0), (80.0, 0.0), (80.0, 12.0), (0.0, 12.0)], close=True)
        clutter.add_text("BEAM-MARK", dxfattribs={"height": 3.0, "insert": (5.0, 2.0)})
        for index in range(60):
            doc.modelspace().add_blockref("BEAM", insert=(float(index) * 90.0, 400.0))
        block = doc.blocks.new("TK")
        block.add_lwpolyline(
            [(0.0, 0.0), (180.0, 0.0), (180.0, 70.0), (0.0, 70.0)],
            close=True,
        )
        attdef = block.add_attdef("图号", (90.0, 35.0), dxfattribs={"height": 3.0})
        try:
            from ezdxf.enums import TextEntityAlignment

            attdef.set_align_enum(TextEntityAlignment.MIDDLE_CENTER)
        except Exception:
            attdef.dxf.halign = 1
            attdef.dxf.valign = 2
        ref = doc.modelspace().add_blockref("TK", insert=(0.0, 0.0))
        ref.add_auto_attribs({"图号": "199M11-H2-13-1"})
        for attrib in ref.attribs:
            try:
                attrib.set_align_enum(TextEntityAlignment.MIDDLE_CENTER)
            except Exception:
                attrib.dxf.halign = 1
                attrib.dxf.valign = 2
        texts = collect_modelspace_stamp_texts(
            doc,
            TempFrameRect(0.0, 0.0, 180.0, 70.0),
            range_x=180.0,
            range_y=70.0,
        )
        self.assertTrue(any("199M11-H2-13-1" in str(item.get("content", "")) for item in texts))
        self.assertFalse(any("BEAM-MARK" in str(item.get("content", "")) for item in texts))
        primitives = collect_modelspace_stamp_primitives(
            doc,
            TempFrameRect(0.0, 0.0, 180.0, 70.0),
            range_x=180.0,
            range_y=70.0,
        )
        blob = " ".join(str(item.get("content", "") or item.get("text", "")) for item in primitives)
        self.assertIn("199M11-H2-13-1", blob)
        self.assertNotIn("BEAM-MARK", blob)

    def test_pick_representative_opens_dxf_without_oda(self) -> None:
        import tempfile
        from pathlib import Path

        doc = ezdxf.new("R2010")
        block = doc.blocks.new("TK")
        block.add_lwpolyline(
            [(0.0, 0.0), (180.0, 0.0), (180.0, 70.0), (0.0, 70.0)],
            close=True,
        )
        block.add_text("199M11-H2-13-1", dxfattribs={"height": 3.0, "insert": (120.0, 50.0)})
        doc.modelspace().add_blockref("TK", insert=(0.0, 0.0))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "frame.dxf"
            doc.saveas(str(path))
            sample = pick_representative_dwg_stamp_texts(
                [path],
                TitleblockSettings(range_x="180", range_y="70"),
                oda_exe=None,
            )
        self.assertIsNotNone(sample)
        assert sample is not None
        self.assertTrue(sample["primitives"])
        self.assertTrue(any(item.get("type") == "line" for item in sample["primitives"]))
        self.assertGreater(float(sample["stamp_width"]), 100.0)
        self.assertGreater(float(sample["stamp_height"]), 40.0)

    def test_locate_prefers_attrib_block_over_sheet_corner(self) -> None:
        doc = ezdxf.new("R2010")
        sheet = doc.blocks.new("A1")
        sheet.add_lwpolyline(
            [(0.0, 0.0), (841.0, 0.0), (841.0, 594.0), (0.0, 594.0)],
            close=True,
        )
        stamp = doc.blocks.new("TK")
        stamp.add_lwpolyline(
            [(0.0, 0.0), (180.0, 0.0), (180.0, 70.0), (0.0, 70.0)],
            close=True,
        )
        stamp.add_attdef("图号", (20.0, 20.0), dxfattribs={"height": 3.0})
        doc.modelspace().add_blockref("A1", insert=(0.0, 0.0))
        ref = doc.modelspace().add_blockref("TK", insert=(661.0, 0.0))
        ref.add_auto_attribs({"图号": "199M11-H2-13-1"})
        located = locate_layout_stamp_rect(
            doc.modelspace(),
            TitleblockSettings(range_x="180", range_y="70"),
            180.0,
            70.0,
        )
        self.assertIsNotNone(located)
        assert located is not None
        rect, crop_br = located
        self.assertFalse(crop_br)
        self.assertAlmostEqual(rect.min_x, 661.0, delta=2.0)
        self.assertAlmostEqual(rect.width, 180.0, delta=2.0)

    def test_locate_crops_a3_frame_to_stamp_corner(self) -> None:
        doc = ezdxf.new("R2010")
        frame = doc.blocks.new("A3TK")
        frame.add_lwpolyline(
            [(0.0, 0.0), (420.0, 0.0), (420.0, 297.0), (0.0, 297.0)],
            close=True,
        )
        frame.add_attdef("图号", (320.0, 20.0), dxfattribs={"height": 3.0})
        ref = doc.modelspace().add_blockref("A3TK", insert=(0.0, 0.0))
        ref.add_auto_attribs({"图号": "199M11-H2-13-1"})
        located = locate_layout_stamp_rect(
            doc.modelspace(),
            TitleblockSettings(range_x="180", range_y="70"),
            180.0,
            70.0,
        )
        self.assertIsNotNone(located)
        assert located is not None
        rect, crop_br = located
        self.assertTrue(crop_br)
        self.assertGreater(rect.width, 300.0)

    def test_wired_check_ignores_unwired_text_and_attribs(self) -> None:
        ok = DwgStampSheet(
            "a.dwg",
            1,
            STAMP_MODE_TEXT,
            attrib_tags=("TITLE", "DWGNO"),
            text_count=8,
            drawing_number="199M11-H2-13-1",
            wired_values=(("图号", "199M11-H2-13-1"), ("图名", "柱网图")),
        )
        extra_text = DwgStampSheet(
            "a.dwg",
            2,
            STAMP_MODE_TEXT,
            text_count=20,
            drawing_number="199M11-H2-13-2",
            wired_values=(("图号", "199M11-H2-13-2"), ("图名", "剖面图")),
        )
        result = check_dwg_wired_stamp_fields([ok, extra_text], ["图号", "图名"])
        self.assertFalse(result.warnings)

    def test_wired_check_reports_missing_drawing_number(self) -> None:
        sheets = [
            DwgStampSheet(
                "a.dwg",
                1,
                STAMP_MODE_TEXT,
                drawing_number="199M11-H2-13-1",
                wired_values=(("图号", "199M11-H2-13-1"), ("图名", "柱网图")),
            ),
            DwgStampSheet(
                "a.dwg",
                2,
                STAMP_MODE_TEXT,
                drawing_number="",
                wired_values=(("图名", "剖面图"),),
                missing_wired=("图号",),
            ),
        ]
        result = check_dwg_wired_stamp_fields(sheets, ["图号", "图名"])
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("图号", result.warnings[0])
        self.assertNotIn("图名", result.warnings[0])

    def test_wired_check_requires_links(self) -> None:
        result = check_dwg_wired_stamp_fields(
            [DwgStampSheet("a.dwg", 1, STAMP_MODE_TEXT)],
            [],
        )
        self.assertTrue(any("连线" in line for line in result.warnings))


if __name__ == "__main__":
    unittest.main()
