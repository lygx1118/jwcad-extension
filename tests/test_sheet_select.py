import unittest
from datetime import date
from pathlib import Path

from jww_to_dwg.jww_reader import JwwDocument
from jww_to_dwg.sheet_select import (
    DrawingSheet,
    NoSheetsSelected,
    SheetFileState,
    a1_equivalent,
    parse_sheet_tree_height,
    filter_entities_by_selected_sheets,
    format_a1,
    apply_file_stamp_suspects,
    format_sheet_total_summary,
    format_year_month,
    update_drawing_catalog_dates,
    attach_source_signature,
    extra_sheet_columns,
    sheet_cache_matches_sources,
    sheet_table_display_tags,
    sheet_table_extra_tags,
    sheet_table_needs_reset,
    resolve_sheet_table_dwg_page,
    match_sheet_properties,
    parse_drawing_sheets_from_document,
    restore_checked_state,
    selected_rects_for_source,
    sort_drawing_sheets,
    sort_frame_rects,
)
from jww_to_dwg.titleblock import TempFrameRect
from jww_to_dwg.titleblock_settings import (
    FRAME_PLACE_MODE_WIRE,
    TitleblockSettings,
    WireLink,
)


def _raw_line(x1, y1, x2, y2, *, lg=0, ly=0, lc=1, lt=1):
    return {
        "type": "LINE",
        "base": {"layer_group": lg, "layer": ly, "pen_color": lc, "pen_style": lt},
        "start_x": x1,
        "start_y": y1,
        "end_x": x2,
        "end_y": y2,
    }


def _rect_lines(min_x, min_y, max_x, max_y, **kwargs):
    return [
        _raw_line(min_x, min_y, max_x, min_y, **kwargs),
        _raw_line(min_x, max_y, max_x, max_y, **kwargs),
        _raw_line(min_x, min_y, min_x, max_y, **kwargs),
        _raw_line(max_x, min_y, max_x, max_y, **kwargs),
    ]


class SheetSelectTests(unittest.TestCase):
    def test_a1_equivalent_standard_and_area(self) -> None:
        self.assertEqual(a1_equivalent(841, 594), 1.0)
        self.assertEqual(a1_equivalent(594, 841), 1.0)
        self.assertEqual(a1_equivalent(1189, 841), 2.0)
        self.assertEqual(a1_equivalent(420, 297), 0.25)
        self.assertAlmostEqual(a1_equivalent(1682, 594), 2.0, places=2)

    def test_format_a1(self) -> None:
        self.assertEqual(format_a1(1.0), "1")
        self.assertEqual(format_a1(0.25), "0.25")
        self.assertEqual(format_a1(1.5), "1.5")
        self.assertEqual(format_a1(0.125), "0.125")
        self.assertEqual(format_a1(1.125), "1.125")

    def test_parse_sheet_tree_height(self) -> None:
        self.assertEqual(parse_sheet_tree_height("12"), 12)
        self.assertEqual(parse_sheet_tree_height(None), 8)
        with self.assertRaises(ValueError):
            parse_sheet_tree_height("2")
        with self.assertRaises(ValueError):
            parse_sheet_tree_height("99")

    def test_format_sheet_total_summary_includes_checked_count(self) -> None:
        state = SheetFileState(
            path="a.jww",
            sheets=[
                DrawingSheet(index=1, a1=1.0, checked=True),
                DrawingSheet(index=2, a1=0.5, checked=True),
                DrawingSheet(index=3, a1=2.0, checked=False),
            ],
        )
        self.assertEqual(
            format_sheet_total_summary(state),
            "总计折合A1：3.5（共勾选了2张图，小计1.5A1）",
        )

    def test_format_sheet_total_summary_none_checked(self) -> None:
        state = SheetFileState(
            path="a.jww",
            sheets=[DrawingSheet(index=1, a1=1.0, checked=False)],
        )
        self.assertEqual(
            format_sheet_total_summary(state),
            "总计折合A1：1（共勾选了0张图，小计0A1）",
        )

    def test_format_sheet_total_summary_keeps_three_decimals(self) -> None:
        state = SheetFileState(
            path="a.jww",
            sheets=[
                DrawingSheet(index=1, a1=0.125, checked=True),
                DrawingSheet(index=2, a1=1.0, checked=True),
            ],
        )
        self.assertEqual(
            format_sheet_total_summary(state),
            "总计折合A1：1.125（共勾选了2张图，小计1.125A1）",
        )

    def test_format_sheet_total_summary_empty_uses_message(self) -> None:
        state = SheetFileState(path="a.jww", message="尚未读取图纸属性。")
        self.assertEqual(format_sheet_total_summary(state), "尚未读取图纸属性。")

    def test_apply_file_stamp_suspects_marks_and_summarizes(self) -> None:
        sheets = [
            DrawingSheet(
                index=1,
                number="199M11-H2-13-2",
                fields={"客户名称": "甲", "项目名称": "项目A", "图号": "199M11-H2-13-2"},
            ),
            DrawingSheet(
                index=2,
                number="199M11-H2-13-5",
                fields={"客户名称": "甲", "项目名称": "项目A", "图号": "199M11-H2-13-5"},
            ),
            DrawingSheet(
                index=3,
                number="S-99",
                fields={"客户名称": "乙", "项目名称": "项目A", "图号": "S-99"},
            ),
        ]
        logs = apply_file_stamp_suspects(sheets)
        self.assertEqual(sheets[0].suspect_tags, [])
        self.assertEqual(sheets[1].suspect_tags, [])
        self.assertIn("客户名称", sheets[2].suspect_tags)
        self.assertIn("图号", sheets[2].suspect_tags)
        self.assertTrue(logs)
        restored = DrawingSheet.from_dict(sheets[2].to_dict())
        self.assertIn("客户名称", restored.suspect_tags)
        state = SheetFileState(path="a.jww", sheets=sheets)
        self.assertIn("标黄加粗", format_sheet_total_summary(state))

    def test_sort_frames_row_first(self) -> None:
        rects = [
            TempFrameRect(900, 0, 1741, 594),
            TempFrameRect(0, 700, 841, 1294),
            TempFrameRect(0, 0, 841, 594),
        ]
        ordered = sort_frame_rects(rects)
        self.assertEqual(ordered[0].min_y, 700)
        self.assertEqual(ordered[1].min_x, 0)
        self.assertEqual(ordered[2].min_x, 900)

    def test_match_sheet_properties_by_tag_points(self) -> None:
        rect = TempFrameRect(0, 0, 841, 594)
        texts = [
            {"type": "TEXT", "x": 730, "y": 12, "end_x": 760, "end_y": 12, "content": "A-101"},
            {"type": "TEXT", "x": 800, "y": 40, "end_x": 830, "end_y": 40, "content": "钢结构布置图"},
            {"type": "TEXT", "x": 800, "y": 8, "end_x": 820, "end_y": 8, "content": "A"},
        ]
        values = match_sheet_properties(
            texts,
            rect=rect,
            local_points={"图号": (745.0, 12.0), "图名": (815.0, 40.0), "版本": (810.0, 8.0)},
            tolerance=8.0,
        )
        self.assertEqual(values["图号"], "A-101")
        self.assertEqual(values["图名"], "钢结构布置图")
        self.assertEqual(values["版本"], "A")

    def test_filter_entities_keeps_selected_sheet_only(self) -> None:
        keep = TempFrameRect(0, 0, 100, 80)
        drop = TempFrameRect(200, 0, 300, 80)
        entities = [
            {"type": "LINE", "x1": 10, "y1": 10, "x2": 20, "y2": 10},
            {"type": "LINE", "x1": 210, "y1": 10, "x2": 220, "y2": 10},
            {"type": "TEXT", "x": 500, "y": 500, "content": "outside"},
        ]
        kept, removed = filter_entities_by_selected_sheets(entities, [keep, drop], [keep])
        self.assertEqual(removed, 1)
        self.assertEqual(len(kept), 2)
        self.assertEqual(kept[0]["x1"], 10)
        self.assertEqual(kept[1]["content"], "outside")

    def test_filter_entities_can_drop_outside_frames(self) -> None:
        keep = TempFrameRect(0, 0, 100, 80)
        entities = [
            {"type": "LINE", "x1": 10, "y1": 10, "x2": 20, "y2": 10},
            {"type": "TEXT", "x": 500, "y": 500, "content": "outside"},
        ]
        kept, removed = filter_entities_by_selected_sheets(
            entities,
            [keep],
            [keep],
            keep_outside=False,
        )
        self.assertEqual(removed, 1)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["x1"], 10)

    def test_filter_keeps_arc_when_center_is_outside_but_arc_is_inside(self) -> None:
        frame = TempFrameRect(137.58, -963.84, 978.58, -369.84)
        arc = {
            "type": "ARC",
            "center_x": 285.02,
            "center_y": -353.12,
            "radius": 120.0,
            "start_angle": 234.0,
            "end_angle": 270.0,
        }
        outside = {
            "type": "ARC",
            "center_x": 2000.0,
            "center_y": 2000.0,
            "radius": 10.0,
            "start_angle": 0.0,
            "end_angle": 90.0,
        }
        kept, removed = filter_entities_by_selected_sheets(
            [arc, outside],
            [frame],
            [frame],
            keep_outside=False,
        )
        self.assertEqual(removed, 1)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["radius"], 120.0)

    def test_restore_checked_state_by_rect_and_number(self) -> None:
        detected = [
            DrawingSheet(index=1, number="A-101", min_x=0, min_y=0, max_x=10, max_y=10),
            DrawingSheet(index=2, number="A-102", min_x=20, min_y=0, max_x=30, max_y=10),
        ]
        saved = [
            DrawingSheet(index=1, number="A-101", checked=False, min_x=0, min_y=0, max_x=10, max_y=10),
            DrawingSheet(index=2, number="A-102", checked=True, min_x=20, min_y=0, max_x=30, max_y=10),
        ]
        restored = restore_checked_state(detected, saved)
        self.assertFalse(restored[0].checked)
        self.assertTrue(restored[1].checked)

    def test_sort_drawing_sheets_toggles_name(self) -> None:
        sheets = [
            DrawingSheet(index=1, name="梁", a1=1.0),
            DrawingSheet(index=2, name="板", a1=0.5),
        ]
        ordered = sort_drawing_sheets(sheets, "name", reverse=False)
        self.assertEqual(ordered[0].name, "板")
        ordered = sort_drawing_sheets(sheets, "a1", reverse=True)
        self.assertEqual(ordered[0].a1, 1.0)

    def test_sort_drawing_number_uses_numeric_order(self) -> None:
        sheets = [
            DrawingSheet(index=1, number="A-10"),
            DrawingSheet(index=2, number="A-9"),
            DrawingSheet(index=3, number="A-2"),
        ]
        ordered = sort_drawing_sheets(sheets, "number")
        self.assertEqual([item.number for item in ordered], ["A-2", "A-9", "A-10"])
        sheets = [
            DrawingSheet(index=1, number="231MH10-H2-5-10"),
            DrawingSheet(index=2, number="231MH10-H2-5-1"),
            DrawingSheet(index=3, number="231MH10-H2-5-2"),
        ]
        ordered = sort_drawing_sheets(sheets, "number")
        self.assertEqual(
            [item.number for item in ordered],
            ["231MH10-H2-5-1", "231MH10-H2-5-2", "231MH10-H2-5-10"],
        )

    def test_parse_two_frames_from_raw_lines(self) -> None:
        raw = []
        raw.extend(_rect_lines(0, 0, 841, 594))
        raw.extend(_rect_lines(900, 0, 1741, 594))
        entities = [
            {"type": "TEXT", "x": 10, "y": 10, "end_x": 40, "end_y": 10, "content": "name-a", "layer": "0-0"},
            {"type": "LINE", "x1": 20, "y1": 20, "x2": 30, "y2": 20, "layer": "0-0", "pen_color": 3, "pen_style": 1},
        ]
        document = JwwDocument(
            source_path=Path("demo.jww"),
            layers=[],
            entities=entities,
            raw_entities=raw,
        )
        settings = TitleblockSettings(lg="0", ly="0", lc="1", lt="1")
        sheets, message = parse_drawing_sheets_from_document(document, settings)
        self.assertEqual(len(sheets), 2)
        self.assertEqual(sheets[0].a1, 1.0)
        self.assertIn("2", message)

    def test_selected_rects_none_without_saved_state(self) -> None:
        settings = TitleblockSettings(select_by_drawing_props=True)
        rects = [TempFrameRect(0, 0, 100, 80)]
        self.assertIsNone(selected_rects_for_source(Path("a.jww"), settings, rects))

    def test_selected_rects_uses_checked_saved_sheets(self) -> None:
        settings = TitleblockSettings(
            select_by_drawing_props=True,
            sheet_files=[
                SheetFileState(
                    path=str(Path("a.jww")),
                    sheets=[
                        DrawingSheet(index=1, checked=True, min_x=0, min_y=0, max_x=100, max_y=80),
                        DrawingSheet(index=2, checked=False, min_x=200, min_y=0, max_x=300, max_y=80),
                    ],
                )
            ],
        )
        detected = [TempFrameRect(0, 0, 100, 80), TempFrameRect(200, 0, 300, 80)]
        selected = selected_rects_for_source(Path("a.jww"), settings, detected)
        self.assertIsNotNone(selected)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0].min_x, 0)

    def test_settings_roundtrip_includes_sheet_selection(self) -> None:
        settings = TitleblockSettings(
            enabled=True,
            select_by_drawing_props=True,
            skip_outside_frames=True,
            frame_files=["D:/a.dwg"],
            sheet_files=[
                SheetFileState(
                    path=str(Path("demo.jww")),
                    sheets=[
                        DrawingSheet(
                            index=1,
                            name="布置图",
                            number="A-1",
                            revision="A",
                            a1=1.0,
                            fields={"比例": "1:100", "日期": "2026.04.01"},
                        )
                    ],
                )
            ],
        )
        restored = TitleblockSettings.from_dict(settings.to_dict())
        self.assertTrue(restored.select_by_drawing_props)
        self.assertTrue(restored.skip_outside_frames)
        self.assertFalse(restored.update_catalog_date)
        self.assertEqual(restored.sheet_files[0].sheets[0].number, "A-1")
        self.assertEqual(restored.sheet_files[0].sheets[0].fields["比例"], "1:100")
        self.assertEqual(restored.sheet_files[0].sheets[0].suspect_tags, [])
        self.assertEqual(restored.sheet_tree_height, "8")

    def test_extra_sheet_columns_skip_core_tags(self) -> None:
        extra = extra_sheet_columns(
            ["图号", "图名", "版本", "比例", "日期", "客户名称", "index"]
        )
        self.assertEqual(extra, ["比例", "日期", "客户名称"])

    def test_sheet_table_columns_follow_current_tags(self) -> None:
        attrib = TitleblockSettings(
            all_attrib_tags=["图号", "图名", "版本", "比例", "日期", "项目名称", "会签人1签名"],
            selected_attrib_tags=["图号", "图名", "版本", "比例", "日期"],
        )
        self.assertEqual(
            sheet_table_display_tags(attrib),
            ["图号", "图名", "版本", "比例", "日期"],
        )
        wired = TitleblockSettings(
            frame_place_mode=FRAME_PLACE_MODE_WIRE,
            selected_attrib_tags=["客户名称", "图名", "图号", "比例", "日期", "版本号"],
            wire_links={"图号": WireLink(index="0"), "项目名称": WireLink(index="1")},
        )
        self.assertEqual(
            sheet_table_extra_tags(wired),
            ["客户名称", "图名", "图号", "比例", "日期", "版本号", "项目名称"],
        )

    def test_sort_drawing_sheets_by_extra_field(self) -> None:
        sheets = [
            DrawingSheet(index=1, fields={"比例": "1:200"}),
            DrawingSheet(index=2, fields={"比例": "1:50"}),
        ]
        ordered = sort_drawing_sheets(sheets, "比例", reverse=False)
        self.assertEqual([item.index for item in ordered], [2, 1])

    def test_no_sheets_selected_exception_message(self) -> None:
        with self.assertRaises(NoSheetsSelected):
            raise NoSheetsSelected("未勾选任何图纸，已跳过该文件。")

    def test_sheet_cache_matches_name_size_mtime(self) -> None:
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "demo.jww"
            path.write_bytes(b"abc")
            state = SheetFileState(
                path=str(path),
                sheets=[DrawingSheet(index=1, number="A-1", checked=False)],
            )
            attach_source_signature(state)
            self.assertTrue(sheet_cache_matches_sources([state], [str(path)]))
            self.assertFalse(state.sheets[0].checked)

            path.write_bytes(b"abcd")
            self.assertFalse(sheet_cache_matches_sources([state], [str(path)]))

            attach_source_signature(state)
            os.utime(path, (1_700_000_000, 1_700_000_000))
            self.assertFalse(sheet_cache_matches_sources([state], [str(path)]))

            other = Path(folder) / "other.jww"
            other.write_bytes(b"abcd")
            attach_source_signature(state)
            self.assertFalse(sheet_cache_matches_sources([state], [str(other)]))

    def test_sheet_table_needs_reset_when_jww_changes(self) -> None:
        import tempfile

        empty = SheetFileState(path=str(Path("a.jww")), message="尚未读取图纸属性。")
        self.assertFalse(sheet_table_needs_reset([empty], [str(Path("a.jww"))]))
        self.assertTrue(sheet_table_needs_reset([empty], [str(Path("b.jww"))]))

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "demo.jww"
            path.write_bytes(b"abc")
            state = SheetFileState(
                path=str(path),
                sheets=[DrawingSheet(index=1, number="A-1")],
            )
            attach_source_signature(state)
            self.assertFalse(sheet_table_needs_reset([state], [str(path)]))
            other = Path(folder) / "other.jww"
            other.write_bytes(b"abc")
            self.assertTrue(sheet_table_needs_reset([state], [str(other)]))
            path.write_bytes(b"changed")
            self.assertTrue(sheet_table_needs_reset([state], [str(path)]))

    def test_resolve_sheet_table_dwg_page(self) -> None:
        self.assertEqual(resolve_sheet_table_dwg_page([], "merge"), "split")
        self.assertEqual(resolve_sheet_table_dwg_page(["print"], "merge"), "print")
        self.assertEqual(
            resolve_sheet_table_dwg_page(["split", "merge", "print"], "merge"),
            "merge",
        )
        self.assertEqual(
            resolve_sheet_table_dwg_page(["merge", "print"], "split"),
            "merge",
        )


def _catalog_settings() -> TitleblockSettings:
    return TitleblockSettings(
        range_x="190",
        range_y="80",
        match_tolerance="1",
        wire_links={
            "图名": WireLink(text="结构图纸目录", x="92.41", y="15.33"),
            "日期": WireLink(text="2020.5", x="161.85", y="20.26"),
        },
        update_catalog_date=True,
    )


def _text_at(content: str, x: float, y: float) -> dict:
    return {"type": "TEXT", "content": content, "x": x, "y": y}


class CatalogDateTests(unittest.TestCase):
    def test_year_month_has_no_leading_zero(self) -> None:
        self.assertEqual(format_year_month(date(2026, 10, 22)), "2026.10")
        self.assertEqual(format_year_month(date(2026, 1, 2)), "2026.1")

    def test_rewrites_date_on_quarter_a1_catalog(self) -> None:
        settings = _catalog_settings()
        catalog = TempFrameRect(0, 0, 420, 297)
        plan = TempFrameRect(1000, 0, 1841, 594)
        entities = [
            _text_at("结构图纸目录", 230 + 92.41, 15.33),
            _text_at("2020.5", 230 + 161.85, 20.26),
            _text_at("2020.5", 1000 + (841 - 190) + 161.85, 20.26),
            _text_at("图纸目录", 1000 + (841 - 190) + 92.41, 15.33),
        ]
        changed = update_drawing_catalog_dates(
            entities,
            [catalog, plan],
            settings,
            when=date(2026, 10, 22),
        )
        self.assertEqual(changed, 1)
        self.assertEqual(entities[1]["content"], "2026.10")
        self.assertEqual(entities[2]["content"], "2020.5")

    def test_skips_quarter_a1_sheet_without_catalog_name(self) -> None:
        settings = _catalog_settings()
        entities = [
            _text_at("平面布置图", 230 + 92.41, 15.33),
            _text_at("2020.5", 230 + 161.85, 20.26),
        ]
        changed = update_drawing_catalog_dates(
            entities,
            [TempFrameRect(0, 0, 420, 297)],
            settings,
            when=date(2026, 10, 1),
        )
        self.assertEqual(changed, 0)
        self.assertEqual(entities[1]["content"], "2020.5")

    def test_falls_back_to_bottom_right_date_text(self) -> None:
        settings = _catalog_settings()
        settings.wire_links = {
            "图名": WireLink(text="图纸目录", x="92.41", y="15.33"),
        }
        entities = [
            _text_at("图纸目录", 230 + 92.41, 15.33),
            _text_at("2019.12", 400, 8),
            _text_at("2018.1", 40, 200),
        ]
        changed = update_drawing_catalog_dates(
            entities,
            [TempFrameRect(0, 0, 420, 297)],
            settings,
            when=date(2026, 10, 22),
        )
        self.assertEqual(changed, 1)
        self.assertEqual(entities[1]["content"], "2026.10")
        self.assertEqual(entities[2]["content"], "2018.1")


if __name__ == "__main__":
    unittest.main()
