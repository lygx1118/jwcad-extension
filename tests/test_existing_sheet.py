from __future__ import annotations

import unittest

import ezdxf

from jww_to_dwg.dwg_splitter import (
    collect_existing_sheet_rects,
    detect_existing_frame_units,
    looks_like_sheet_rect,
    standard_sheet_sizes_mm,
)
from jww_to_dwg.titleblock import TempFrameRect
from jww_to_dwg.titleblock_settings import TitleblockSettings


class ExistingSheetTests(unittest.TestCase):
    def test_looks_like_iso_a1(self) -> None:
        self.assertTrue(looks_like_sheet_rect(TempFrameRect(0, 0, 841, 594)))
        self.assertTrue(looks_like_sheet_rect(TempFrameRect(10, 20, 10 + 594, 20 + 841)))
        self.assertTrue(looks_like_sheet_rect(TempFrameRect(0, 0, 1189, 841)))
        self.assertFalse(looks_like_sheet_rect(TempFrameRect(0, 0, 40, 40)))
        self.assertFalse(looks_like_sheet_rect(TempFrameRect(0, 0, 800, 550)))

    def test_collects_outer_a1_and_ignores_inner_titleblock(self) -> None:
        doc = ezdxf.new()
        msp = doc.modelspace()
        msp.add_lwpolyline(
            [(0, 0), (841, 0), (841, 594), (0, 594)],
            close=True,
        )
        msp.add_lwpolyline(
            [(650, 20), (821, 20), (821, 90), (650, 90)],
            close=True,
        )
        rects = collect_existing_sheet_rects(doc)
        self.assertEqual(len(rects), 1)
        self.assertAlmostEqual(rects[0].width, 841.0)
        self.assertAlmostEqual(rects[0].height, 594.0)

    def test_two_standard_sheets_stay_separate(self) -> None:
        doc = ezdxf.new()
        msp = doc.modelspace()
        msp.add_lwpolyline(
            [(0, 0), (420, 0), (420, 297), (0, 297)],
            close=True,
        )
        msp.add_lwpolyline(
            [(500, 0), (920, 0), (920, 297), (500, 297)],
            close=True,
        )
        units = detect_existing_frame_units(doc)
        self.assertEqual(len(units), 2)

    def test_insert_outer_edge_matches_a1(self) -> None:
        doc = ezdxf.new()
        block = doc.blocks.new("A1_FRAME")
        block.add_lwpolyline(
            [(0, 0), (841, 0), (841, 594), (0, 594)],
            close=True,
        )
        doc.modelspace().add_blockref("A1_FRAME", (100.0, 200.0))
        rects = collect_existing_sheet_rects(doc)
        self.assertEqual(len(rects), 1)
        self.assertAlmostEqual(rects[0].width, 841.0, places=1)
        self.assertAlmostEqual(rects[0].height, 594.0, places=1)

    def test_stored_frame_file_size_is_accepted(self) -> None:
        settings = TitleblockSettings(
            frame_file_sizes={"D:/frames/custom.dwg": {"width": "900", "height": "600"}}
        )
        sizes = standard_sheet_sizes_mm(settings)
        self.assertTrue(looks_like_sheet_rect(TempFrameRect(0, 0, 900, 600), sizes=sizes))


if __name__ == "__main__":
    unittest.main()
