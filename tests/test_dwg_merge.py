from __future__ import annotations

import unittest
from pathlib import Path

import ezdxf

from jww_to_dwg.dwg_merge_settings import (
    MERGE_LAYOUT_COLUMN,
    MERGE_LAYOUT_ROW,
    MERGE_NAME_TAGS,
    DwgMergeSettings,
    aggregate_merge_naming_values,
    build_merge_filename,
    normalize_merge_layout,
    parse_frames_per_line,
    resolve_merge_output_filename,
    strip_drawing_number_page,
    validate_dwg_merge_settings,
)
from jww_to_dwg.dwg_split_settings import DwgSplitSettings
from jww_to_dwg.dwg_merger import (
    CollectedMergeFrame,
    extract_drawing_number,
    import_entities_translated,
    layout_frame_origins,
    sort_collected_frames,
)
from jww_to_dwg.dwg_splitter import FrameUnit
from jww_to_dwg.titleblock import CadFrameTemplate, TempFrameRect


def _frame(number: str, source: str, index: int) -> CollectedMergeFrame:
    path = Path(source)
    rect = TempFrameRect(0, 0, 10, 10)
    template = CadFrameTemplate(
        source_path=path,
        dxf_path=path.with_suffix(".dxf"),
        min_x=0.0,
        min_y=0.0,
        width=10.0,
        height=10.0,
    )
    return CollectedMergeFrame(
        source=path,
        source_index=index,
        frame=FrameUnit(rect=rect, template=template),
        drawing_number=number,
        entities=[],
        doc=None,  # type: ignore[arg-type]
    )


class DwgMergeSettingsTests(unittest.TestCase):
    def test_layout_aliases(self) -> None:
        self.assertEqual(normalize_merge_layout("按列排列"), MERGE_LAYOUT_COLUMN)
        self.assertEqual(normalize_merge_layout("row"), MERGE_LAYOUT_ROW)

    def test_frames_per_line_rejects_zero(self) -> None:
        with self.assertRaises(ValueError):
            parse_frames_per_line("0")

    def test_validate_accepts_defaults(self) -> None:
        validate_dwg_merge_settings(DwgMergeSettings())

    def test_merge_after_jww_roundtrip(self) -> None:
        settings = DwgMergeSettings.from_dict({"merge_after_jww_convert": True, "layout_mode": "column"})
        self.assertTrue(settings.merge_after_jww_convert)
        self.assertEqual(settings.normalized_layout(), MERGE_LAYOUT_COLUMN)
        self.assertTrue(settings.to_dict()["merge_after_jww_convert"])

    def test_name_mode_roundtrip(self) -> None:
        settings = DwgMergeSettings.from_dict({"name_mode": "tags"})
        self.assertTrue(settings.uses_tag_naming())
        self.assertEqual(settings.to_dict()["name_mode"], MERGE_NAME_TAGS)


class MergeFilenameTests(unittest.TestCase):
    def test_strip_page_from_drawing_number(self) -> None:
        self.assertEqual(strip_drawing_number_page("258C2-H2-34-54"), "258C2-H2-34")
        self.assertEqual(strip_drawing_number_page("231MH10-H2-5-1"), "231MH10-H2-5")
        self.assertEqual(strip_drawing_number_page("231MH10-H2-5-12"), "231MH10-H2-5")
        self.assertEqual(strip_drawing_number_page("231MH10-H2-5"), "231MH10-H2")
        self.assertEqual(strip_drawing_number_page("A_10"), "A")
        self.assertEqual(strip_drawing_number_page("平面"), "平面")

    def test_build_merge_filename_drops_page(self) -> None:
        name = build_merge_filename(
            ["图号", "版本号"],
            {"图号": "231MH10-H2-5-3", "版本号": "B"},
            "-",
        )
        self.assertEqual(name, "231MH10-H2-5-B.dwg")

    def test_aggregate_uses_common_number_prefix(self) -> None:
        values = aggregate_merge_naming_values(
            [
                {"图号": "231MH10-H2-5-1", "项目名称": "甲工程"},
                {"图号": "231MH10-H2-5-2", "项目名称": "甲工程"},
                {"图号": "231MH10-H2-5-3", "项目名称": "乙工程"},
            ],
            ["项目名称", "图号"],
        )
        self.assertEqual(values["图号"], "231MH10-H2-5")
        self.assertEqual(values["项目名称"], "甲工程")

    def test_resolve_merge_output_filename_from_tags(self) -> None:
        merge = DwgMergeSettings(name_mode=MERGE_NAME_TAGS)
        split = DwgSplitSettings(
            all_naming_tags=["图号", "项目名称"],
            selected_naming_tags=["图号", "项目名称"],
            naming_separator="-",
        )
        name = resolve_merge_output_filename(
            merge,
            split_settings=split,
            frame_values=[
                {"图号": "231MH10-H2-5-1", "项目名称": "甲工程"},
                {"图号": "231MH10-H2-5-2", "项目名称": "甲工程"},
            ],
        )
        self.assertEqual(name, "231MH10-H2-5-甲工程.dwg")


class DrawingNumberSortTests(unittest.TestCase):
    def test_extract_prefers_number_kind(self) -> None:
        self.assertEqual(extract_drawing_number({"图名": "平面", "图号": "A-10"}), "A-10")
        self.assertEqual(extract_drawing_number({"图纸编号": "B-2"}), "B-2")
        self.assertEqual(extract_drawing_number({"图名": "平面"}), "")

    def test_natural_order_and_empty_last(self) -> None:
        frames = [
            _frame("A-10", "b.dwg", 0),
            _frame("A-2", "a.dwg", 1),
            _frame("", "c.dwg", 0),
            _frame("A-2", "a.dwg", 0),
        ]
        ordered = sort_collected_frames(frames)
        self.assertEqual(
            [item.drawing_number for item in ordered],
            ["A-2", "A-2", "A-10", ""],
        )
        self.assertEqual(ordered[0].source_index, 0)
        self.assertEqual(ordered[1].source_index, 1)

    def test_natural_order_keeps_page_10_after_page_2(self) -> None:
        frames = [
            _frame("231MH10-H2-5-10", "c.dwg", 0),
            _frame("231MH10-H2-5-1", "a.dwg", 0),
            _frame("231MH10-H2-5-2", "b.dwg", 0),
        ]
        ordered = sort_collected_frames(frames)
        self.assertEqual(
            [item.drawing_number for item in ordered],
            ["231MH10-H2-5-1", "231MH10-H2-5-2", "231MH10-H2-5-10"],
        )

    def test_empty_number_uses_filename_numeric_order(self) -> None:
        frames = [
            _frame("", "sheet-10.dwg", 0),
            _frame("", "sheet-2.dwg", 0),
            _frame("", "sheet-1.dwg", 0),
        ]
        ordered = sort_collected_frames(frames)
        self.assertEqual(
            [item.source.name for item in ordered],
            ["sheet-1.dwg", "sheet-2.dwg", "sheet-10.dwg"],
        )


class LayoutFrameOriginsTests(unittest.TestCase):
    def test_row_pack_left_to_right_then_down(self) -> None:
        sizes = [(100.0, 50.0)] * 5
        origins = layout_frame_origins(sizes, mode=MERGE_LAYOUT_ROW, count=2, gap=10.0)
        self.assertEqual(origins[0], (0.0, 0.0))
        self.assertEqual(origins[1], (110.0, 0.0))
        self.assertEqual(origins[2], (0.0, -60.0))
        self.assertEqual(origins[3], (110.0, -60.0))
        self.assertEqual(origins[4], (0.0, -120.0))

    def test_row_top_aligns_shorter_frame(self) -> None:
        sizes = [(100.0, 50.0), (80.0, 30.0)]
        origins = layout_frame_origins(sizes, mode=MERGE_LAYOUT_ROW, count=2, gap=10.0)
        self.assertEqual(origins[0], (0.0, 0.0))
        self.assertEqual(origins[1], (110.0, 20.0))

    def test_column_pack_top_to_bottom_then_right(self) -> None:
        sizes = [(100.0, 50.0)] * 5
        origins = layout_frame_origins(sizes, mode=MERGE_LAYOUT_COLUMN, count=2, gap=10.0)
        self.assertEqual(origins[0], (0.0, 0.0))
        self.assertEqual(origins[1], (0.0, -60.0))
        self.assertEqual(origins[2], (110.0, 0.0))
        self.assertEqual(origins[3], (110.0, -60.0))
        self.assertEqual(origins[4], (220.0, 0.0))


class ImportTranslatedTests(unittest.TestCase):
    def test_import_moves_line(self) -> None:
        source = ezdxf.new()
        source.modelspace().add_line((0, 0), (10, 0))
        target = ezdxf.new()
        imported = import_entities_translated(
            source, list(source.modelspace()), target, 100.0, 5.0
        )
        self.assertEqual(imported, 1)
        line = list(target.modelspace())[0]
        self.assertAlmostEqual(float(line.dxf.start.x), 100.0)
        self.assertAlmostEqual(float(line.dxf.start.y), 5.0)
        self.assertAlmostEqual(float(line.dxf.end.x), 110.0)


if __name__ == "__main__":
    unittest.main()
