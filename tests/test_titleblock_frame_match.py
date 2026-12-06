import unittest
from pathlib import Path

from jww_to_dwg.sheet_select import collect_stamp_text_items
from ezdxf.math import Vec3

from jww_to_dwg.titleblock import (
    STAMP_SOURCE_CORNER_POINTS,
    STAMP_SOURCE_STAMP_TEXTS,
    CadFrameTemplate,
    TempFrameRect,
    cad_frame_place_matrix,
    collect_jww_point_xy,
    match_cad_frame,
    resolve_stamp_placement,
    stamp_pair_local_xy,
    titleblock_search_rect,
    unrotate_stamp_rotated_frames,
)


class TitleblockFrameMatchTests(unittest.TestCase):
    def _templates(self) -> list[CadFrameTemplate]:
        base = Path("D:/frames")
        return [
            CadFrameTemplate(base / "a1.dwg", base / "a1.dwg", 0, 0, 841, 594),
            CadFrameTemplate(base / "a1L.dwg", base / "a1L.dwg", 0, 0, 594, 841),
        ]

    def test_portrait_frame_prefers_portrait_template(self) -> None:
        rect = TempFrameRect(0, 0, 594, 841)
        matched = match_cad_frame(rect, self._templates(), tolerance=1.0)
        self.assertIsNotNone(matched)
        self.assertEqual(matched.source_path.name, "a1L.dwg")

    def test_landscape_frame_prefers_landscape_template(self) -> None:
        rect = TempFrameRect(0, 0, 841, 594)
        matched = match_cad_frame(rect, self._templates(), tolerance=1.0)
        self.assertIsNotNone(matched)
        self.assertEqual(matched.source_path.name, "a1.dwg")

    def test_rotated_sheet_prefers_correct_landscape_template(self) -> None:
        rect = TempFrameRect(0, 0, 594, 841, stamp_rotated=True, stamp_orient_source="corner_points")
        matched = match_cad_frame(rect, self._templates(), tolerance=1.0)
        self.assertIsNotNone(matched)
        self.assertEqual(matched.source_path.name, "a1.dwg")

    def test_place_matrix_maps_landscape_br_to_rotated_bl(self) -> None:
        rect = TempFrameRect(10, 20, 10 + 594, 20 + 841, stamp_rotated=True)
        template = CadFrameTemplate(Path("a1.dwg"), Path("a1.dwg"), 0, 0, 841, 594)
        matrix = cad_frame_place_matrix(rect, template, rotated_cw90=True)
        mapped = matrix.transform(Vec3(841, 0, 0))
        self.assertAlmostEqual(mapped.x, rect.min_x)
        self.assertAlmostEqual(mapped.y, rect.min_y)

    def test_swapped_match_only_when_no_direct_candidate(self) -> None:
        rect = TempFrameRect(0, 0, 594, 841)
        templates = [
            CadFrameTemplate(Path("a1.dwg"), Path("a1.dwg"), 0, 0, 841, 594),
        ]
        matched = match_cad_frame(rect, templates, tolerance=1.0)
        self.assertIsNotNone(matched)
        self.assertEqual(matched.source_path.name, "a1.dwg")

    def test_titleblock_search_rect_anchors_bottom_right(self) -> None:
        frame = TempFrameRect(100, 200, 694, 1041)
        search = titleblock_search_rect(frame, range_x=190, range_y=80)
        self.assertAlmostEqual(search.max_x, frame.max_x)
        self.assertAlmostEqual(search.min_y, frame.min_y)
        self.assertAlmostEqual(search.min_x, frame.max_x - 190)
        self.assertAlmostEqual(search.max_y, frame.min_y + 80)

    def test_rotated_search_rect_anchors_bottom_left_swapped(self) -> None:
        frame = TempFrameRect(0, 0, 594, 841)
        search = titleblock_search_rect(frame, range_x=190, range_y=70, rotated=True)
        self.assertAlmostEqual(search.min_x, frame.min_x)
        self.assertAlmostEqual(search.min_y, frame.min_y)
        self.assertAlmostEqual(search.max_x, frame.min_x + 70)
        self.assertAlmostEqual(search.max_y, frame.min_y + 190)

    def test_corner_points_bl_tr_keep_unrotated(self) -> None:
        frame = TempFrameRect(0, 0, 594, 841)
        placement = resolve_stamp_placement(
            frame,
            190,
            70,
            points=[(0, 0), (594, 841)],
            texts=[
                {"type": "TEXT", "content": "干扰", "x": 10.0, "y": 20.0, "rotation": 90.0},
            ],
        )
        self.assertFalse(placement.rotated)
        self.assertEqual(placement.source, STAMP_SOURCE_CORNER_POINTS)
        self.assertAlmostEqual(placement.search.max_x, 594)

    def test_corner_points_tl_br_select_rotated(self) -> None:
        frame = TempFrameRect(0, 0, 594, 841)
        placement = resolve_stamp_placement(
            frame,
            190,
            70,
            points=[(0, 841), (594, 0)],
        )
        self.assertTrue(placement.rotated)
        self.assertEqual(placement.source, STAMP_SOURCE_CORNER_POINTS)
        self.assertAlmostEqual(placement.search.max_x, 70)
        self.assertAlmostEqual(placement.search.max_y, 190)

    def test_text_fallback_picks_rotated_when_no_corner_points(self) -> None:
        frame = TempFrameRect(0, 0, 594, 841)
        texts = [
            {
                "type": "TEXT",
                "content": f"t{index}",
                "x": 20.0,
                "y": 20.0 + index * 20.0,
                "end_x": 25.0,
                "end_y": 20.0 + index * 20.0,
                "rotation": 90.0,
            }
            for index in range(6)
        ]
        placement = resolve_stamp_placement(frame, 190, 70, points=[], texts=texts)
        self.assertTrue(placement.rotated)
        self.assertEqual(placement.source, STAMP_SOURCE_STAMP_TEXTS)

    def test_stamp_pair_local_unrotates_cw90_stamp(self) -> None:
        frame = TempFrameRect(0, 0, 594, 841)
        placement = resolve_stamp_placement(
            frame, 190, 70, points=[(0, 841), (594, 0)]
        )
        # Old stamp BR lands on the new stamp BL (0, 0).
        self.assertAlmostEqual(stamp_pair_local_xy(0.0, 0.0, placement)[0], 190.0)
        self.assertAlmostEqual(stamp_pair_local_xy(0.0, 0.0, placement)[1], 0.0)
        # Old stamp BL lands on the new stamp TL (0, 190).
        self.assertAlmostEqual(stamp_pair_local_xy(0.0, 190.0, placement)[0], 0.0)
        self.assertAlmostEqual(stamp_pair_local_xy(0.0, 190.0, placement)[1], 0.0)

    def test_collect_stamp_texts_uses_corner_points_over_wrong_corner(self) -> None:
        frame = TempFrameRect(0, 0, 594, 841)
        texts = [
            {
                "type": "TEXT",
                "content": "图号A",
                "x": 15.0,
                "y": 40.0,
                "end_x": 40.0,
                "end_y": 40.0,
                "rotation": 90.0,
            },
            {
                "type": "TEXT",
                "content": "误读",
                "x": 500.0,
                "y": 20.0,
                "end_x": 540.0,
                "end_y": 20.0,
            },
        ]
        items = collect_stamp_text_items(
            texts,
            rect=frame,
            range_x=190.0,
            range_y=70.0,
            points=[(0.0, 841.0), (594.0, 0.0)],
        )
        self.assertEqual([item["content"] for item in items], ["图号A"])

    def test_collect_jww_point_xy_keeps_solid_pt_only(self) -> None:
        entities = [
            {"type": "POINT", "x": 0.0, "y": 0.0, "pen_color": 2},
            {"type": "POINT", "x": 10.0, "y": 10.0, "pen_color": 5},
            {"type": "LINE", "x1": 0.0, "y1": 0.0, "x2": 1.0, "y2": 1.0, "pen_color": 2},
            {"type": "POINT", "x": 20.0, "y": 20.0},
        ]
        any_pt = collect_jww_point_xy(entities)
        self.assertEqual(any_pt, [(0.0, 0.0), (10.0, 10.0)])
        only_pn5 = collect_jww_point_xy(entities, pn=5)
        self.assertEqual(only_pn5, [(10.0, 10.0)])
        from jww_to_dwg.titleblock_settings import parse_optional_jww_pn

        self.assertEqual(parse_optional_jww_pn("1,5"), frozenset({1, 5}))
        mixed = collect_jww_point_xy(
            entities + [{"type": "POINT", "x": 3.0, "y": 4.0, "pen_color": 1}],
            pn=parse_optional_jww_pn("1,5"),
        )
        self.assertEqual(set(mixed), {(10.0, 10.0), (3.0, 4.0)})

    def test_unrotate_makes_landscape_and_avoids_neighbor(self) -> None:
        staying = TempFrameRect(0, 0, 841, 594)
        rotated = TempFrameRect(
            841, 0, 841 + 594, 841, stamp_rotated=True, stamp_orient_source="corner_points"
        )
        entities = [
            {
                "type": "TEXT",
                "content": "图号",
                "x": 860.0,
                "y": 40.0,
                "end_x": 900.0,
                "end_y": 40.0,
                "rotation": 270.0,
            }
        ]
        _kept, new_rects, moved = unrotate_stamp_rotated_frames(
            entities, [staying, rotated], gap=10.0
        )
        self.assertEqual(moved, 1)
        self.assertEqual(new_rects[0], staying)
        placed = new_rects[1]
        self.assertFalse(placed.stamp_rotated)
        self.assertGreater(placed.width, placed.height)
        self.assertGreaterEqual(placed.min_x, staying.max_x + 10.0 - 1e-6)
        self.assertAlmostEqual(entities[0]["rotation"] % 360.0, 0.0)
        self.assertTrue(
            placed.min_x - 2 <= entities[0]["x"] <= placed.max_x + 2
            and placed.min_y - 2 <= entities[0]["y"] <= placed.max_y + 2
        )

    def test_unrotate_dxf_split_sheet_becomes_landscape(self) -> None:
        import ezdxf

        from jww_to_dwg.dwg_splitter import FrameUnit, unrotate_dxf_frame_units

        doc = ezdxf.new()
        msp = doc.modelspace()
        msp.add_lwpolyline([(0, 0), (594, 0), (594, 841), (0, 841)], close=True)
        msp.add_text("图号", dxfattribs={"insert": (20.0, 40.0), "height": 3.0, "rotation": 90.0})
        rect = TempFrameRect(
            0, 0, 594, 841, stamp_rotated=True, stamp_orient_source=STAMP_SOURCE_CORNER_POINTS
        )
        template = CadFrameTemplate(Path("a1.dwg"), Path("a1.dwg"), 0, 0, 841, 594)
        units = unrotate_dxf_frame_units(doc, [FrameUnit(rect=rect, template=template)])
        self.assertEqual(len(units), 1)
        self.assertFalse(units[0].rect.stamp_rotated)
        self.assertGreater(units[0].rect.width, units[0].rect.height)
        self.assertAlmostEqual(units[0].rect.width, 841.0, places=4)
        self.assertAlmostEqual(units[0].rect.height, 594.0, places=4)

    def test_pdf_adaptive_uses_unrotated_landscape(self) -> None:
        import ezdxf

        from jww_to_dwg.pdf_print_settings import (
            ORIENTATION_ADAPTIVE,
            ORIENTATION_LANDSCAPE,
            ORIENTATION_PORTRAIT,
            PdfPrintSettings,
        )
        from jww_to_dwg.pdf_printer import detect_dxf_page_orientation
        from jww_to_dwg.titleblock_settings import TitleblockSettings

        doc = ezdxf.new()
        msp = doc.modelspace()
        msp.add_lwpolyline([(0, 0), (594, 0), (594, 841), (0, 841)], close=True)
        for index, y in enumerate((30.0, 80.0, 130.0)):
            msp.add_text(
                f"T{index}",
                dxfattribs={"insert": (20.0, y), "height": 3.0, "rotation": 90.0},
            )
        templates = self._templates()
        settings = TitleblockSettings(unrotate_cw90_frames=True, range_x="190", range_y="70")
        print_settings = PdfPrintSettings(orientation=ORIENTATION_ADAPTIVE)
        orientation = detect_dxf_page_orientation(
            doc,
            print_settings,
            templates=templates,
            match_tolerance=1.0,
            titleblock_settings=settings,
        )
        self.assertEqual(orientation, ORIENTATION_LANDSCAPE)

        portrait = TitleblockSettings(unrotate_cw90_frames=True, range_x="190", range_y="70")
        true_portrait = ezdxf.new()
        pmsp = true_portrait.modelspace()
        pmsp.add_lwpolyline([(0, 0), (594, 0), (594, 841), (0, 841)], close=True)
        for index, x in enumerate((430.0, 500.0, 560.0)):
            pmsp.add_text(
                f"P{index}",
                dxfattribs={"insert": (x, 20.0), "height": 3.0, "rotation": 0.0},
            )
        orientation = detect_dxf_page_orientation(
            true_portrait,
            print_settings,
            templates=templates,
            match_tolerance=1.0,
            titleblock_settings=portrait,
        )
        self.assertEqual(orientation, ORIENTATION_PORTRAIT)


if __name__ == "__main__":
    unittest.main()
