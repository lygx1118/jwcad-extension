import tempfile
import unittest
from pathlib import Path

import ezdxf

from jww_to_dwg.sheet_select import (
    TempFrameRect,
    collect_jww_stamp_primitives,
    collect_stamp_text_items,
    match_sheet_properties_by_wire,
)
from jww_to_dwg.dwg_splitter import detect_frame_units, read_frame_unit_naming_values
from jww_to_dwg.titleblock import (
    CadFrameTemplate,
    insert_cad_frames_into_dxf,
    load_all_frame_attribute_tags,
)
from jww_to_dwg.titleblock_settings import (
    FRAME_PLACE_MODE_PLAIN,
    FRAME_PLACE_MODE_WIRE,
    PlaceModeWireState,
    TitleblockSettings,
    WireLink,
    WireTarget,
    compare_jww_stamp_sheets,
    stamp_grid_slots,
    diff_attribute_tag_lists,
    majority_attribute_tag_list,
    parse_frame_place_mode,
    seed_place_mode_wire_states,
    pick_stamp_item_for_wire_target,
    resolved_wire_links,
    resolved_wire_targets,
    rename_tag_in_list,
    retarget_tag_key,
    reuse_tag_name_order,
    stamp_serial_prefix,
    stamp_text_count_mismatch_logs,
    looks_like_drawing_number_text,
    looks_like_date_text,
    looks_like_revision_text,
    looks_like_scale_text,
    guess_stamp_field_label,
    assign_stamp_field_roles,
    detect_stamp_text_layout,
    assign_stamp_indexes_for_file_sheets,
    assign_stamp_indexes_for_wire_targets,
    build_file_stamp_hints,
    flag_file_stamp_suspects,
    classify_frame_attribute_tag_diffs,
    writeback_attrib_tags,
    STAMP_SOURCE_DWG,
    dwg_mode_is_read_only,
    jww_fills_attribs,
    remap_wire_links_to_stamp_items,
)


class TitleblockWireFillTests(unittest.TestCase):
    def test_reuse_tag_name_order_when_same_set(self) -> None:
        previous = ["客户名称", "图号", "日期"]
        incoming = ["图号", "客户名称", "日期"]
        self.assertEqual(reuse_tag_name_order(previous, incoming), previous)
        self.assertEqual(
            reuse_tag_name_order(previous, ["图号", "日期", "版本"]),
            ["图号", "日期", "版本"],
        )
        self.assertEqual(reuse_tag_name_order([], incoming), incoming)

    def test_rename_tag_in_list_keeps_order(self) -> None:
        names = ["图号", "版本号", "日期"]
        self.assertEqual(rename_tag_in_list(names, "版本号", "版次"), ["图号", "版次", "日期"])
        self.assertEqual(rename_tag_in_list(names, "版本号", "图号"), names)
        mapping = {"图号": "A-1", "版本号": "B"}
        retarget_tag_key(mapping, "版本号", "版次")
        self.assertEqual(mapping, {"图号": "A-1", "版次": "B"})

    def test_stamp_field_format_guesses(self) -> None:
        self.assertTrue(looks_like_drawing_number_text("199M11-H2-13-1"))
        self.assertTrue(looks_like_drawing_number_text("199M10-H2-4-14"))
        self.assertFalse(looks_like_drawing_number_text("2026.05"))
        self.assertFalse(looks_like_drawing_number_text("A"))
        self.assertFalse(looks_like_drawing_number_text("1:1"))
        self.assertFalse(looks_like_drawing_number_text("节点详图-13"))
        self.assertTrue(looks_like_date_text("2026.05"))
        self.assertTrue(looks_like_date_text("2026.5"))
        self.assertTrue(looks_like_date_text("2026.10.22"))
        self.assertFalse(looks_like_date_text("199M11-H2-13-1"))
        self.assertFalse(looks_like_date_text("13.5"))
        self.assertTrue(looks_like_revision_text("A"))
        self.assertTrue(looks_like_revision_text("b"))
        self.assertTrue(looks_like_revision_text("3"))
        self.assertFalse(looks_like_revision_text("199M11-H2-13-1"))
        self.assertFalse(looks_like_revision_text("1:1"))
        self.assertTrue(looks_like_scale_text("1:1"))
        self.assertTrue(looks_like_scale_text("1:100"))
        self.assertTrue(looks_like_scale_text("1：50"))
        self.assertFalse(looks_like_scale_text("比例"))
        self.assertFalse(looks_like_scale_text("A:1"))
        self.assertFalse(looks_like_scale_text("10:30说明"))
        self.assertEqual(guess_stamp_field_label("199M11-H2-13-1"), "图号")
        self.assertEqual(guess_stamp_field_label("2026.05"), "日期")
        self.assertEqual(guess_stamp_field_label("B"), "版本")
        self.assertEqual(guess_stamp_field_label("1:50"), "比例")
        items = [
            {"content": "客户", "local_left": 20.0, "local_bottom": 60.0, "local_x": 20.0, "local_y": 60.0},
            {"content": "项目", "local_left": 20.0, "local_bottom": 40.0, "local_x": 20.0, "local_y": 40.0},
            {"content": "子项", "local_left": 20.0, "local_bottom": 20.0, "local_x": 20.0, "local_y": 20.0},
            {"content": "图名", "local_left": 20.0, "local_bottom": 5.0, "local_x": 20.0, "local_y": 5.0},
            {"content": "199M11-H2-13-1", "local_left": 120.0, "local_bottom": 60.0, "local_x": 120.0, "local_y": 60.0},
            {"content": "1:1", "local_left": 120.0, "local_bottom": 40.0, "local_x": 120.0, "local_y": 40.0},
            {"content": "2026.05", "local_left": 120.0, "local_bottom": 20.0, "local_x": 120.0, "local_y": 20.0},
            {"content": "A", "local_left": 120.0, "local_bottom": 5.0, "local_x": 120.0, "local_y": 5.0},
        ]
        roles = assign_stamp_field_roles(items)
        self.assertEqual(items[roles["图号"]]["content"], "199M11-H2-13-1")
        self.assertEqual(items[roles["日期"]]["content"], "2026.05")
        self.assertEqual(items[roles["版本"]]["content"], "A")
        self.assertEqual(items[roles["比例"]]["content"], "1:1")

    def test_parse_wire_place_mode(self) -> None:
        self.assertEqual(parse_frame_place_mode("wire_attrib"), FRAME_PLACE_MODE_WIRE)
        self.assertEqual(parse_frame_place_mode("manual_wire"), FRAME_PLACE_MODE_WIRE)
        self.assertEqual(parse_frame_place_mode("attrib"), FRAME_PLACE_MODE_WIRE)
        self.assertEqual(parse_frame_place_mode("anchor_text"), FRAME_PLACE_MODE_WIRE)
        self.assertEqual(parse_frame_place_mode(""), FRAME_PLACE_MODE_WIRE)
        self.assertEqual(parse_frame_place_mode("plain_text"), FRAME_PLACE_MODE_PLAIN)
        self.assertEqual(parse_frame_place_mode("ignore_attrib"), FRAME_PLACE_MODE_PLAIN)

    def test_stamp_source_and_dwg_wire_state(self) -> None:
        from jww_to_dwg.titleblock_settings import (
            STAMP_SOURCE_DWG,
            STAMP_SOURCE_JWW,
            parse_stamp_source_mode,
            wire_state_key,
        )

        self.assertEqual(parse_stamp_source_mode("dwg"), STAMP_SOURCE_DWG)
        self.assertEqual(parse_stamp_source_mode(""), STAMP_SOURCE_JWW)
        self.assertEqual(
            wire_state_key(stamp_source=STAMP_SOURCE_DWG, place_mode=FRAME_PLACE_MODE_WIRE),
            STAMP_SOURCE_DWG,
        )
        settings = TitleblockSettings(
            stamp_source_mode=STAMP_SOURCE_JWW,
            frame_place_mode=FRAME_PLACE_MODE_WIRE,
            place_mode_wire_states={
                STAMP_SOURCE_DWG: PlaceModeWireState(
                    tag_order=["图号"],
                    wire_links={"图号": WireLink(index="0", text="A-1", x="1", y="1")},
                )
            },
        )
        dwg_targets = resolved_wire_targets(settings, job=STAMP_SOURCE_DWG)
        self.assertIn("图号", dwg_targets)
        settings.stamp_source_mode = STAMP_SOURCE_DWG
        settings.place_mode_wire_states[FRAME_PLACE_MODE_WIRE] = PlaceModeWireState(
            tag_order=["图名"],
            wire_links={"图名": WireLink(index="1", text="平面", x="2", y="2")},
        )
        jww_targets = resolved_wire_targets(settings)
        self.assertIn("图名", jww_targets)
        self.assertNotIn("图号", jww_targets)

    def test_settings_roundtrip_keeps_wire_index(self) -> None:
        settings = TitleblockSettings(
            frame_place_mode=FRAME_PLACE_MODE_WIRE,
            wire_links={"图号": WireLink(index="2", text="199M10-1", x="140.5", y="38")},
            wire_text_count="8",
            wire_stamp_items=[{"content": "199M10-1", "local_x": 140.5, "local_y": 38}],
            wire_show_only_selected=True,
        )
        restored = TitleblockSettings.from_dict(settings.to_dict())
        self.assertEqual(restored.frame_place_mode, FRAME_PLACE_MODE_WIRE)
        self.assertEqual(restored.wire_links["图号"].index, "2")
        self.assertEqual(restored.wire_links["图号"].x, "140.5")
        self.assertEqual(restored.wire_links["图号"].y, "38")
        self.assertEqual(restored.wire_text_count, "8")
        self.assertEqual(restored.wire_stamp_items[0]["content"], "199M10-1")
        self.assertTrue(restored.wire_show_only_selected)
        self.assertEqual(resolved_wire_links(restored), {"图号": 2})
        target = resolved_wire_targets(restored)["图号"]
        self.assertAlmostEqual(target.x or 0.0, 140.5)
        self.assertAlmostEqual(target.y or 0.0, 38.0)

    def test_remap_wire_links_updates_sample_text(self) -> None:
        old_items = [
            {"content": "联峰钢铁（张家港）有限公司", "local_x": 40.0, "local_y": 62.0},
            {"content": "199M11-H2-13-1", "local_x": 150.0, "local_y": 58.0},
            {"content": "B", "local_x": 170.0, "local_y": 8.0},
            {"content": "2026.09", "local_x": 150.0, "local_y": 8.0},
        ]
        new_items = [
            {"content": "联峰钢铁（张家港）有限公司", "local_x": 41.0, "local_y": 61.0},
            {"content": "199M11-H2-15-1", "local_x": 151.0, "local_y": 57.0},
            {"content": "B", "local_x": 171.0, "local_y": 9.0},
            {"content": "2026.10", "local_x": 151.0, "local_y": 9.0},
        ]
        links = {
            "客户名称": WireLink(index="0", text="联峰钢铁（张家港）有限公司", x="40", y="62"),
            "图号": WireLink(index="1", text="199M11-H2-13-1", x="150", y="58"),
            "日期": WireLink(index="3", text="2026.09", x="150", y="8"),
        }
        remapped = remap_wire_links_to_stamp_items(links, new_items, sample_items=old_items)
        self.assertEqual(remapped["图号"].text, "199M11-H2-15-1")
        self.assertEqual(remapped["图号"].index, "1")
        self.assertEqual(remapped["日期"].text, "2026.10")
        self.assertEqual(remapped["客户名称"].text, "联峰钢铁（张家港）有限公司")

    def test_diff_attribute_tag_lists(self) -> None:
        named = [
            ("a1.dwg", ["图号", "客户名称", "日期"]),
            ("a2.dwg", ["图号", "日期"]),
            ("a3.dwg", ["图号", "客户名称", "日期", "目录页码"]),
        ]
        majority = majority_attribute_tag_list(named)
        self.assertIsNotNone(majority)
        self.assertEqual(majority[0], "a1.dwg")
        self.assertEqual(majority[1], ["图号", "客户名称", "日期"])
        lines = diff_attribute_tag_lists(named)
        self.assertEqual(len(lines), 2)
        self.assertIn("a2.dwg", lines[0])
        self.assertIn("个数 2，基准 3", lines[0])
        self.assertIn("缺少「客户名称」", lines[0])
        self.assertIn("a3.dwg", lines[1])
        self.assertIn("个数 4，基准 3", lines[1])
        self.assertIn("多出「目录页码」", lines[1])
        self.assertEqual(
            diff_attribute_tag_lists(
                [
                    ("a1.dwg", ["图号", "日期"]),
                    ("a2.dwg", ["日期", "图号"]),
                ]
            ),
            [],
        )
        content_lines = diff_attribute_tag_lists(
            [
                ("a1.dwg", ["图号", "客户名称", "日期"]),
                ("b.dwg", ["图号", "客户名称", "比例"]),
            ]
        )
        self.assertEqual(len(content_lines), 1)
        self.assertIn("缺少「日期」", content_lines[0])
        self.assertIn("多出「比例」", content_lines[0])
        self.assertNotIn("个数", content_lines[0])

    def test_classify_frame_tag_diffs_ignores_non_writeback(self) -> None:
        named = [
            ("a0.dwg", ["图号", "图名", "日期"]),
            ("a3-图纸目录.dwg", ["图号", "图名", "日期", "项目总负责人1签名"]),
        ]
        all_lines, blocking = classify_frame_attribute_tag_diffs(
            named, {"图号", "图名", "日期"}
        )
        self.assertEqual(len(all_lines), 1)
        self.assertIn("项目总负责人1签名", all_lines[0])
        self.assertEqual(blocking, [])
        _all_lines, blocking = classify_frame_attribute_tag_diffs(
            named, {"图号", "项目总负责人1签名"}
        )
        self.assertEqual(len(blocking), 1)
        self.assertIn("影响回写「项目总负责人1签名」", blocking[0])
        settings = TitleblockSettings(
            selected_attrib_tags=["图号", "图名"],
            wire_links={"图号": WireLink(index="0", text="S-01", x="1", y="1")},
        )
        self.assertEqual(writeback_attrib_tags(settings), {"图号"})
        settings.stamp_source_mode = STAMP_SOURCE_DWG
        self.assertEqual(writeback_attrib_tags(settings), set())
        self.assertTrue(dwg_mode_is_read_only(settings))
        self.assertFalse(jww_fills_attribs(settings))

    def test_load_all_frame_attribute_tags(self) -> None:
        def write_frame(path: Path, tags: list[str]) -> None:
            doc = ezdxf.new("R2010")
            block = doc.blocks.new("TB")
            for index, tag in enumerate(tags):
                block.add_attdef(tag=tag, insert=(20.0, 10.0 + index * 8.0), height=3.0)
            doc.modelspace().add_lwpolyline(
                [(0, 0), (200, 0), (200, 100), (0, 100)],
                close=True,
            )
            values = {tag: "" for tag in tags}
            ref = doc.modelspace().add_blockref("TB", insert=(0, 0))
            ref.add_auto_attribs(values)
            doc.saveas(str(path))

        with tempfile.TemporaryDirectory() as raw_dir:
            folder = Path(raw_dir)
            a_path = folder / "a1.dxf"
            b_path = folder / "a2.dxf"
            write_frame(a_path, ["图号", "客户名称", "日期"])
            write_frame(b_path, ["图号", "日期"])
            named = load_all_frame_attribute_tags(
                TitleblockSettings(frame_files=[str(a_path), str(b_path)]),
                oda_exe=None,
                oda_version="ACAD2018",
            )
            self.assertEqual([name for name, _tags in named], ["a1.dxf", "a2.dxf"])
            self.assertEqual(named[0][1], ["图号", "客户名称", "日期"])
            self.assertEqual(named[1][1], ["图号", "日期"])
            lines = diff_attribute_tag_lists(named)
            self.assertEqual(len(lines), 1)
            self.assertIn("a2.dxf", lines[0])
            self.assertIn("缺少「客户名称」", lines[0])

    def test_stamp_text_count_mismatch_logs(self) -> None:
        lines = stamp_text_count_mismatch_logs(
            [("第1张图", 8), ("第14张图", 7)],
            reference=8,
        )
        self.assertEqual(len(lines), 1)
        self.assertIn("第14张图", lines[0])
        self.assertIn("7 条", lines[0])
        self.assertIn("基准 8 条", lines[0])

    def test_compare_jww_stamp_sheets_count_and_layout(self) -> None:
        def _item(x: float, y: float, text: str) -> dict:
            return {
                "content": text,
                "local_x": x,
                "local_y": y,
                "local_left": x,
                "local_bottom": y,
            }

        left_right = [
            _item(20.0, 60.0, "客户"),
            _item(20.0, 40.0, "项目"),
            _item(20.0, 20.0, "子项"),
            _item(20.0, 5.0, "图名"),
            _item(120.0, 60.0, "图号"),
            _item(120.0, 40.0, "比例"),
            _item(120.0, 20.0, "日期"),
            _item(120.0, 5.0, "版本"),
        ]
        same = [{"label": "a.jww 第1张图", "count": 8, "items": left_right}]
        shifted = [
            {**item, "local_x": item["local_x"] + 400.0, "local_y": item["local_y"] + 80.0}
            for item in left_right
        ]
        same.append({"label": "a.jww 第2张图", "count": 8, "items": shifted})
        ok = compare_jww_stamp_sheets(same)
        self.assertEqual(ok.warnings, [])
        self.assertEqual(ok.majority_count, 8)
        fewer = list(same)
        fewer.append(
            {
                "label": "b.jww 第1张图",
                "count": 7,
                "items": left_right[:-1],
            }
        )
        count_result = compare_jww_stamp_sheets(fewer)
        count_line = next(line for line in count_result.warnings if "b.jww" in line)
        self.assertIn("数量不同", count_line)
        self.assertIn("7 个", count_line)
        self.assertIn("缺少", count_line)
        stacked = [
            _item(20.0, 70.0 - 8.0 * index, f"t{index}") for index in range(8)
        ]
        layout_rows = list(same)
        layout_rows.append({"label": "c.jww 第1张图", "count": 8, "items": stacked})
        layout_result = compare_jww_stamp_sheets(layout_rows)
        layout_line = next(line for line in layout_result.warnings if "c.jww" in line)
        self.assertTrue("数量不同" in layout_line or "行列不同" in layout_line or "位置不同" in layout_line)
        nudged_rows = [
            {
                "label": "d.jww 第1张图",
                "count": 8,
                "items": [
                    _item(20.0, 60.0, "客户"),
                    _item(20.0, 40.0, "项目"),
                    _item(20.0, 20.0, "子项"),
                    _item(13.0, 5.0, "节点详图-13"),
                    _item(120.0, 60.0, "199M11-H2-13-1"),
                    _item(120.0, 40.0, "1:1"),
                    _item(127.0, 20.0, "2026.08"),
                    _item(120.0, 5.0, "A"),
                ],
            },
            {
                "label": "d.jww 第2张图",
                "count": 8,
                "items": [
                    _item(20.0, 60.0, "客户"),
                    _item(20.0, 40.0, "项目"),
                    _item(20.0, 20.0, "子项"),
                    _item(20.0, 5.0, "平面布置"),
                    _item(120.0, 60.0, "199M11-H2-13-2"),
                    _item(120.0, 40.0, "1:1"),
                    _item(120.0, 20.0, "2026.08"),
                    _item(120.0, 5.0, "A"),
                ],
            },
            {
                "label": "d.jww 第3张图",
                "count": 8,
                "items": [
                    _item(20.0, 60.0, "客户"),
                    _item(20.0, 40.0, "项目"),
                    _item(20.0, 20.0, "子项"),
                    _item(20.0, 5.0, "立面"),
                    _item(120.0, 60.0, "199M11-H2-13-3"),
                    _item(120.0, 40.0, "1:1"),
                    _item(120.0, 20.0, "2026.08"),
                    _item(120.0, 5.0, "A"),
                ],
            },
        ]
        self.assertEqual(compare_jww_stamp_sheets(nudged_rows).warnings, [])
        jumped_rows = [
            nudged_rows[1],
            nudged_rows[2],
            {
                "label": "d.jww 第4张图",
                "count": 8,
                "items": [
                    _item(20.0, 60.0, "客户"),
                    _item(20.0, 40.0, "项目"),
                    _item(20.0, 20.0, "子项"),
                    _item(120.0, 5.0, "节点详图-13"),
                    _item(120.0, 60.0, "199M11-H2-13-1"),
                    _item(120.0, 40.0, "1:1"),
                    _item(120.0, 20.0, "2026.08"),
                    _item(120.0, -12.0, "A"),
                ],
            },
        ]
        jumped_result = compare_jww_stamp_sheets(jumped_rows)
        jumped_line = next(line for line in jumped_result.warnings if "199M11-H2-13-1" in line)
        self.assertTrue(
            "相对位置" in jumped_line or "右侧" in jumped_line or "图名" in jumped_line,
            jumped_line,
        )
        shifted_rows = [
            {
                "label": "e.jww 第1张图",
                "count": 8,
                "items": [
                    _item(20.0, 60.0, "客户"),
                    _item(20.0, 40.0, "项目"),
                    _item(20.0, 20.0, "子项"),
                    _item(20.0, 5.0, "图纸目录"),
                    _item(120.0, 60.0, "199M11-H2-13-1"),
                    _item(120.0, 40.0, "1:1"),
                    _item(120.0, 20.0, "2026.08"),
                    _item(120.0, 5.0, "A"),
                    _item(20.0, 180.0, "框外说明"),
                ],
            },
            {
                "label": "e.jww 第2张图",
                "count": 8,
                "items": [
                    _item(50.0, 75.0, "客户"),
                    _item(50.0, 55.0, "项目"),
                    _item(50.0, 35.0, "子项"),
                    _item(50.0, 20.0, "平面布置"),
                    _item(150.0, 75.0, "199M11-H2-13-2"),
                    _item(150.0, 55.0, "1:1"),
                    _item(150.0, 35.0, "2026.08"),
                    _item(150.0, 20.0, "A"),
                ],
            },
            {
                "label": "e.jww 第3张图",
                "count": 8,
                "items": [
                    _item(50.0, 75.0, "客户"),
                    _item(50.0, 55.0, "项目"),
                    _item(50.0, 35.0, "子项"),
                    _item(50.0, 20.0, "立面"),
                    _item(150.0, 75.0, "199M11-H2-13-3"),
                    _item(150.0, 55.0, "1:1"),
                    _item(150.0, 35.0, "2026.08"),
                    _item(150.0, 20.0, "A"),
                ],
            },
        ]
        shifted_result = compare_jww_stamp_sheets(shifted_rows)
        self.assertEqual(shifted_result.warnings, [])
        wide_left = [
            {**_item(22.0, 60.0, "客户"), "local_left": 10.0},
            {
                **_item(95.0, 40.0, "联峰钢铁（张家港）有限公司炼铁厂块矿槽二期外送流项目"),
                "local_left": 18.0,
            },
            {**_item(22.0, 20.0, "子项"), "local_left": 12.0},
            {**_item(88.0, 5.0, "NK5转运站钢结构施工图"), "local_left": 30.0},
            _item(160.0, 60.0, "199M11-H2-13-1"),
            _item(160.0, 40.0, "1:1"),
            _item(160.0, 20.0, "2026.10"),
            _item(160.0, 5.0, "B"),
        ]
        wide_rows = [
            {"label": "f.jww 第1张图", "count": 8, "items": wide_left},
            {
                "label": "f.jww 第2张图",
                "count": 8,
                "items": [
                    _item(20.0, 60.0, "客户"),
                    _item(20.0, 40.0, "项目名称甲"),
                    _item(20.0, 20.0, "子项"),
                    _item(20.0, 5.0, "平面布置"),
                    _item(160.0, 60.0, "199M11-H2-13-2"),
                    _item(160.0, 40.0, "1:1"),
                    _item(160.0, 20.0, "2026.10"),
                    _item(160.0, 5.0, "B"),
                ],
            },
            {
                "label": "f.jww 第3张图",
                "count": 8,
                "items": [
                    _item(20.0, 60.0, "客户"),
                    _item(20.0, 40.0, "项目名称甲"),
                    _item(20.0, 20.0, "子项"),
                    _item(20.0, 5.0, "立面"),
                    _item(160.0, 60.0, "199M11-H2-13-3"),
                    _item(160.0, 40.0, "1:1"),
                    _item(160.0, 20.0, "2026.10"),
                    _item(160.0, 5.0, "B"),
                ],
            },
        ]
        self.assertEqual(compare_jww_stamp_sheets(wide_rows).warnings, [])
        catalog_sheet = {
            "label": "f.jww 第4张图",
            "count": 9,
            "items": wide_left
            + [{**_item(88.0, -6.0, "图纸目录"), "local_left": 40.0}],
        }
        catalog_rows = [catalog_sheet, wide_rows[1], wide_rows[2]]
        self.assertEqual(compare_jww_stamp_sheets(catalog_rows).warnings, [])
        close_rows = [
            {**_item(18.0, 58.0, "联峰钢铁（张家港）有限公司"), "local_left": 18.0, "local_bottom": 58.0},
            {
                **_item(18.0, 50.0, "联峰钢铁（张家港）有限公司炼铁厂块矿槽二期外送流项目"),
                "local_left": 18.0,
                "local_bottom": 50.0,
            },
            {**_item(18.0, 20.0, "NK5转运站钢结构施工图"), "local_left": 18.0, "local_bottom": 20.0},
            _item(160.0, 58.0, "199M11-H2-13-1"),
            _item(160.0, 40.0, "1:1"),
            _item(160.0, 20.0, "2026.10"),
            _item(160.0, 5.0, "B"),
        ]
        slots = stamp_grid_slots(close_rows)
        self.assertEqual(slots[0], (0, 0))
        self.assertEqual(slots[1], (0, 1))
        self.assertEqual(slots[2], (0, 2))
        wide_slots = stamp_grid_slots(wide_left)
        self.assertEqual(wide_slots[1], (0, 1), "项目应是第1列第2行，不能因字长判到第2列")
        same_slot_rows = [
            {
                "label": "g.jww 第1张图",
                "count": 8,
                "items": [
                    _item(20.0, 60.0, "联峰钢铁（张家港）有限公司"),
                    _item(20.0, 40.0, "联峰钢铁（张家港）有限公司炼铁厂块矿槽二期外送流项目"),
                    _item(20.0, 20.0, "子项"),
                    _item(20.0, 5.0, "%s%0.000柱间及檩条布置图"),
                    _item(160.0, 60.0, "199M11-H2-13-2"),
                    _item(160.0, 40.0, "1:1"),
                    _item(160.0, 20.0, "2026.10"),
                    _item(160.0, 5.0, "B"),
                ],
            },
            {
                "label": "g.jww 第2张图",
                "count": 8,
                "items": [
                    _item(22.0, 61.0, "联峰钢铁（张家港）有限公司"),
                    _item(22.0, 39.0, "联峰钢铁（张家港）有限公司炼铁厂块矿槽二期外送流项目"),
                    _item(22.0, 21.0, "子项"),
                    _item(22.0, 6.0, "平面布置"),
                    _item(158.0, 59.0, "199M11-H2-13-3"),
                    _item(158.0, 41.0, "1:1"),
                    _item(158.0, 19.0, "2026.10"),
                    _item(158.0, 4.0, "B"),
                ],
            },
        ]
        self.assertEqual(compare_jww_stamp_sheets(same_slot_rows).warnings, [])

    def test_collect_and_match_stamp_texts_by_index(self) -> None:
        rect = TempFrameRect(0.0, 0.0, 200.0, 100.0)
        texts = [
            {"type": "TEXT", "content": "keep", "x": 10.0, "y": 90.0},
            {"type": "TEXT", "content": "图名A", "x": 80.0, "y": 20.0, "end_x": 100.0, "end_y": 20.0},
            {"type": "TEXT", "content": "S-01", "x": 160.0, "y": 40.0, "end_x": 180.0, "end_y": 40.0},
            {"type": "TEXT", "content": "客户甲", "x": 70.0, "y": 50.0, "end_x": 110.0, "end_y": 50.0},
        ]
        items = collect_stamp_text_items(texts, rect=rect, range_x=140.0, range_y=70.0)
        self.assertEqual([item["content"] for item in items], ["客户甲", "S-01", "图名A"])
        values = match_sheet_properties_by_wire(items, {"客户名称": 0, "图号": 1, "图名": 2})
        self.assertEqual(values["客户名称"], "客户甲")
        self.assertEqual(values["图号"], "S-01")
        self.assertEqual(values["图名"], "图名A")

    def test_collect_jww_stamp_primitives_keeps_cell_lines(self) -> None:
        rect = TempFrameRect(0.0, 0.0, 420.0, 297.0)
        entities = [
            {"type": "LINE", "x1": 250.0, "y1": 10.0, "x2": 400.0, "y2": 10.0},
            {"type": "LINE", "x1": 250.0, "y1": 10.0, "x2": 250.0, "y2": 60.0},
            {"type": "LINE", "x1": 10.0, "y1": 200.0, "x2": 40.0, "y2": 200.0},
            {
                "type": "TEXT",
                "content": "图号",
                "x": 300.0,
                "y": 20.0,
                "end_x": 330.0,
                "end_y": 20.0,
            },
        ]
        primitives = collect_jww_stamp_primitives(
            entities, rect=rect, range_x=180.0, range_y=70.0
        )
        lines = [item for item in primitives if item.get("type") == "line"]
        self.assertEqual(len(lines), 2)
        xs = sorted(round(item["x1"], 1) for item in lines)
        self.assertEqual(xs, [10.0, 10.0])
        texts = [item for item in primitives if item.get("type") == "text"]
        self.assertEqual(len(texts), 1)
        self.assertEqual(texts[0]["content"], "图号")
        self.assertGreater(float(texts[0]["height"]), 0.0)
        self.assertEqual(texts[0].get("anchor"), "sw")
        self.assertAlmostEqual(float(texts[0]["x"]), 60.0, places=1)

    def test_match_stamp_texts_by_position_and_serial(self) -> None:
        self.assertEqual(stamp_serial_prefix("199M10-H2-4-8"), ("199M10", "H2", "4"))
        rect = TempFrameRect(0.0, 0.0, 200.0, 100.0)
        sample = collect_stamp_text_items(
            [
                {"type": "TEXT", "content": "199M10-H2-4-8", "x": 160.0, "y": 40.0, "end_x": 180.0, "end_y": 40.0},
                {"type": "TEXT", "content": "2026.07", "x": 160.0, "y": 20.0, "end_x": 180.0, "end_y": 20.0},
            ],
            rect=rect,
            range_x=180.0,
            range_y=70.0,
        )
        number = next(item for item in sample if item["content"].startswith("199M10"))
        other = collect_stamp_text_items(
            [
                {"type": "TEXT", "content": "临时注记", "x": 90.0, "y": 55.0},
                {"type": "TEXT", "content": "2026.10", "x": 161.0, "y": 21.0, "end_x": 181.0, "end_y": 21.0},
                {"type": "TEXT", "content": "199M10-H2-4-14", "x": 162.0, "y": 38.0, "end_x": 184.0, "end_y": 38.0},
            ],
            rect=rect,
            range_x=180.0,
            range_y=70.0,
        )
        values = match_sheet_properties_by_wire(
            other,
            {},
            targets={
                "图号": WireTarget(
                    index=0,
                    text="199M10-H2-4-8",
                    x=float(number["local_x"]),
                    y=float(number["local_y"]),
                )
            },
        )
        self.assertEqual(values["图号"], "199M10-H2-4-14")
        picked = pick_stamp_item_for_wire_target(
            other,
            WireTarget(index=None, text="2026.07", x=float(sample[1]["local_x"]), y=float(sample[1]["local_y"])),
        )
        self.assertIsNotNone(picked)
        self.assertEqual(other[int(picked)]["content"], "2026.10")

    def test_match_prefers_nearest_relative_position_without_tolerance(self) -> None:
        rect = TempFrameRect(0.0, 0.0, 200.0, 100.0)
        left = collect_stamp_text_items(
            [
                {"type": "TEXT", "content": "甲公司", "x": 40.0, "y": 60.0, "end_x": 70.0, "end_y": 60.0},
                {"type": "TEXT", "content": "199M10-H2-4-8", "x": 160.0, "y": 40.0, "end_x": 180.0, "end_y": 40.0},
            ],
            rect=rect,
            range_x=180.0,
            range_y=70.0,
        )
        customer = next(item for item in left if item["content"] == "甲公司")
        number = next(item for item in left if "199M10" in item["content"])
        other = collect_stamp_text_items(
            [
                {"type": "TEXT", "content": "乙公司", "x": 55.0, "y": 58.0, "end_x": 85.0, "end_y": 58.0},
                {"type": "TEXT", "content": "199M10-H2-4-14", "x": 175.0, "y": 36.0, "end_x": 195.0, "end_y": 36.0},
                {"type": "TEXT", "content": "角落注记", "x": 20.0, "y": 20.0, "end_x": 40.0, "end_y": 20.0},
            ],
            rect=rect,
            range_x=180.0,
            range_y=70.0,
        )
        values = match_sheet_properties_by_wire(
            other,
            {},
            targets={
                "客户名称": WireTarget(
                    index=0,
                    text="甲公司",
                    x=float(customer["local_x"]),
                    y=float(customer["local_y"]),
                ),
                "图号": WireTarget(
                    index=1,
                    text="199M10-H2-4-8",
                    x=float(number["local_x"]),
                    y=float(number["local_y"]),
                ),
            },
        )
        self.assertEqual(values["客户名称"], "乙公司")
        self.assertEqual(values["图号"], "199M10-H2-4-14")

    def test_match_uses_field_format_not_only_nearest(self) -> None:
        rect = TempFrameRect(0.0, 0.0, 200.0, 100.0)
        items = collect_stamp_text_items(
            [
                {"type": "TEXT", "content": "块矿烘干室（钢结构）", "x": 78.0, "y": 22.0, "end_x": 130.0, "end_y": 22.0},
                {"type": "TEXT", "content": "钢结构平面图", "x": 82.0, "y": 48.0, "end_x": 130.0, "end_y": 48.0},
                {"type": "TEXT", "content": "1:1", "x": 158.0, "y": 18.0, "end_x": 170.0, "end_y": 18.0},
                {"type": "TEXT", "content": "A", "x": 162.0, "y": 48.0, "end_x": 170.0, "end_y": 48.0},
                {"type": "TEXT", "content": "2026.07", "x": 160.0, "y": 9.0, "end_x": 180.0, "end_y": 9.0},
                {"type": "TEXT", "content": "199M10-H2-4-14", "x": 40.0, "y": 20.0, "end_x": 90.0, "end_y": 20.0},
            ],
            rect=rect,
            range_x=180.0,
            range_y=70.0,
        )
        values = match_sheet_properties_by_wire(
            items,
            {},
            targets={
                "图纸名称": WireTarget(index=0, text="图纸目录", x=60.0, y=20.0),
                "子项名称": WireTarget(index=1, text="块矿烘干室（钢结构）", x=60.0, y=50.0),
                "版本号": WireTarget(index=2, text="C", x=140.0, y=20.0),
                "比例": WireTarget(index=3, text="1:1", x=140.0, y=50.0),
                "日期": WireTarget(index=4, text="2026.10", x=140.0, y=10.0),
                "图号": WireTarget(index=5, text="199M10-H2-4-1", x=20.0, y=20.0),
            },
        )
        self.assertEqual(values["图纸名称"], "钢结构平面图")
        self.assertEqual(values["子项名称"], "块矿烘干室（钢结构）")
        self.assertEqual(values["版本号"], "A")
        self.assertEqual(values["比例"], "1:1")
        self.assertEqual(values["日期"], "2026.07")
        self.assertEqual(values["图号"], "199M10-H2-4-14")

    def test_two_column_layout_matches_same_slots(self) -> None:
        sample = [
            {"content": "鞍钢客户", "local_x": 30.0, "local_y": 68.0},
            {"content": "技改项目", "local_x": 32.0, "local_y": 52.0},
            {"content": "块矿烘干室（钢结构）", "local_x": 29.0, "local_y": 36.0},
            {"content": "图纸目录", "local_x": 31.0, "local_y": 20.0},
            {"content": "199M10-H2-4-1", "local_x": 130.0, "local_y": 67.0},
            {"content": "1:1", "local_x": 128.0, "local_y": 51.0},
            {"content": "2026.10", "local_x": 131.0, "local_y": 35.0},
            {"content": "C", "local_x": 129.0, "local_y": 19.0},
        ]
        layout = detect_stamp_text_layout(sample)
        self.assertIsNotNone(layout)
        self.assertEqual(layout.axis, "x")
        self.assertEqual(layout.groups, 2)
        targets = {
            "客户名称": WireTarget(index=None, text="鞍钢客户", x=30.0, y=68.0),
            "项目名称": WireTarget(index=None, text="技改项目", x=32.0, y=52.0),
            "子项名称": WireTarget(index=None, text="块矿烘干室（钢结构）", x=29.0, y=36.0),
            "图名": WireTarget(index=None, text="图纸目录", x=31.0, y=20.0),
            "图号": WireTarget(index=None, text="199M10-H2-4-1", x=130.0, y=67.0),
            "比例": WireTarget(index=None, text="1:1", x=128.0, y=51.0),
            "日期": WireTarget(index=None, text="2026.10", x=131.0, y=35.0),
            "版本号": WireTarget(index=None, text="C", x=129.0, y=19.0),
        }
        other = [
            {"content": "1:100", "local_x": 126.0, "local_y": 22.0},
            {"content": "钢结构平面图", "local_x": 34.0, "local_y": 18.0},
            {"content": "块矿烘干室（钢结构）", "local_x": 27.0, "local_y": 38.0},
            {"content": "199M10-H2-4-14", "local_x": 133.0, "local_y": 69.0},
            {"content": "技改项目", "local_x": 36.0, "local_y": 50.0},
            {"content": "鞍钢客户", "local_x": 28.0, "local_y": 70.0},
            {"content": "A", "local_x": 124.0, "local_y": 51.0},
            {"content": "2026.07", "local_x": 132.0, "local_y": 33.0},
        ]
        assigned = assign_stamp_indexes_for_wire_targets(other, targets, sample_items=sample)
        values = {tag: other[index]["content"] for tag, index in assigned.items()}
        self.assertEqual(values["客户名称"], "鞍钢客户")
        self.assertEqual(values["项目名称"], "技改项目")
        self.assertEqual(values["子项名称"], "块矿烘干室（钢结构）")
        self.assertEqual(values["图名"], "钢结构平面图")
        self.assertEqual(values["图号"], "199M10-H2-4-14")
        self.assertEqual(values["比例"], "1:100")
        self.assertEqual(values["日期"], "2026.07")
        self.assertEqual(values["版本号"], "A")

    def test_short_drawing_name_stays_in_left_column(self) -> None:
        sample = [
            {"content": "联峰钢铁（张家港）有限公司", "local_x": 80.9, "local_y": 47.8},
            {"content": "联峰钢铁（张家港）有限公司原料车间块矿烘干提产改造项目", "local_x": 96.1, "local_y": 33.5},
            {"content": "块矿烘干室（钢结构)", "local_x": 97.5, "local_y": 16.8},
            {"content": "图纸目录", "local_x": 96.8, "local_y": 8.1},
            {"content": "199M10-H2-4-1", "local_x": 167.4, "local_y": 41.4},
            {"content": "1:1", "local_x": 166.7, "local_y": 20.5},
            {"content": "2026.10", "local_x": 167.2, "local_y": 13.2},
            {"content": "C", "local_x": 167.9, "local_y": 6.6},
        ]
        layout = detect_stamp_text_layout(sample)
        self.assertIsNotNone(layout)
        self.assertEqual(layout.axis, "x")
        self.assertEqual(layout.groups, 2)
        other = [
            {"content": "联峰钢铁（张家港）有限公司", "local_x": 77.7, "local_y": 53.0},
            {"content": "199M11-H2-13-11", "local_x": 163.9, "local_y": 46.7},
            {"content": "联峰钢铁（张家港）有限公司炼铁厂块矿槽二期外送流程项目", "local_x": 91.9, "local_y": 38.4},
            {"content": "1:1", "local_x": 162.5, "local_y": 25.4},
            {"content": "NK5转运站钢结构施工图", "local_x": 93.1, "local_y": 22.0},
            {"content": "2026.08", "local_x": 162.1, "local_y": 18.3},
            {"content": "节点图之三", "local_x": 86.0, "local_y": 13.1},
            {"content": "B", "local_x": 162.8, "local_y": 11.6},
        ]
        targets = {
            "客户名称": WireTarget(index=None, text=sample[0]["content"], x=80.9, y=47.8),
            "项目名称": WireTarget(index=None, text=sample[1]["content"], x=96.1, y=33.5),
            "子项名称": WireTarget(index=None, text=sample[2]["content"], x=97.5, y=16.8),
            "图名": WireTarget(index=None, text=sample[3]["content"], x=96.8, y=8.1),
            "图号": WireTarget(index=None, text=sample[4]["content"], x=167.4, y=41.4),
            "比例": WireTarget(index=None, text=sample[5]["content"], x=166.7, y=20.5),
            "日期": WireTarget(index=None, text=sample[6]["content"], x=167.2, y=13.2),
            "版本": WireTarget(index=None, text=sample[7]["content"], x=167.9, y=6.6),
        }
        assigned = assign_stamp_indexes_for_wire_targets(other, targets, sample_items=sample)
        values = {tag: other[index]["content"] for tag, index in assigned.items()}
        self.assertEqual(values["图名"], "节点图之三")
        self.assertEqual(values["子项名称"], "NK5转运站钢结构施工图")
        self.assertEqual(values["项目名称"], "联峰钢铁（张家港）有限公司炼铁厂块矿槽二期外送流程项目")
        self.assertEqual(values["图号"], "199M11-H2-13-11")

    def test_same_file_majority_repairs_swapped_identity(self) -> None:
        sample = [
            {"content": "联峰客户", "local_x": 80.9, "local_y": 47.8},
            {"content": "联峰项目名称很长", "local_x": 96.1, "local_y": 33.5},
            {"content": "NK5转运站钢结构施工图", "local_x": 97.5, "local_y": 16.8},
            {"content": "图纸目录", "local_x": 96.8, "local_y": 8.1},
            {"content": "199M11-H2-13-1", "local_x": 167.4, "local_y": 41.4},
            {"content": "1:1", "local_x": 166.7, "local_y": 20.5},
            {"content": "2026.10", "local_x": 167.2, "local_y": 13.2},
            {"content": "C", "local_x": 167.9, "local_y": 6.6},
        ]
        targets = {
            "客户名称": WireTarget(index=None, text=sample[0]["content"], x=80.9, y=47.8),
            "项目名称": WireTarget(index=None, text=sample[1]["content"], x=96.1, y=33.5),
            "子项名称": WireTarget(index=None, text=sample[2]["content"], x=97.5, y=16.8),
            "图名": WireTarget(index=None, text=sample[3]["content"], x=96.8, y=8.1),
            "图号": WireTarget(index=None, text=sample[4]["content"], x=167.4, y=41.4),
            "比例": WireTarget(index=None, text=sample[5]["content"], x=166.7, y=20.5),
            "日期": WireTarget(index=None, text=sample[6]["content"], x=167.2, y=13.2),
            "版本": WireTarget(index=None, text=sample[7]["content"], x=167.9, y=6.6),
        }
        good = [
            {"content": "联峰客户", "local_x": 77.7, "local_y": 53.0},
            {"content": "199M11-H2-13-2", "local_x": 162.7, "local_y": 46.7},
            {"content": "联峰项目名称很长", "local_x": 91.9, "local_y": 38.4},
            {"content": "1:1", "local_x": 162.5, "local_y": 25.4},
            {"content": "NK5转运站钢结构施工图", "local_x": 93.1, "local_y": 22.0},
            {"content": "2026.08", "local_x": 162.1, "local_y": 18.3},
            {"content": "柱网布置图", "local_x": 93.2, "local_y": 13.1},
            {"content": "A", "local_x": 162.8, "local_y": 11.6},
        ]
        swapped = [
            {"content": "联峰客户", "local_x": 77.7, "local_y": 53.0},
            {"content": "199M11-H2-13-11", "local_x": 163.9, "local_y": 46.7},
            {"content": "节点图之三", "local_x": 91.9, "local_y": 38.4},
            {"content": "1:1", "local_x": 162.5, "local_y": 25.4},
            {"content": "NK5转运站钢结构施工图", "local_x": 93.1, "local_y": 22.0},
            {"content": "2026.08", "local_x": 162.1, "local_y": 18.3},
            {"content": "联峰项目名称很长", "local_x": 86.0, "local_y": 13.1},
            {"content": "B", "local_x": 162.8, "local_y": 11.6},
        ]
        assigned_rows, logs = assign_stamp_indexes_for_file_sheets(
            [good, list(good), swapped],
            targets,
            sample_items=sample,
        )
        swapped_values = {
            tag: swapped[index]["content"] for tag, index in assigned_rows[2].items()
        }
        self.assertEqual(swapped_values["项目名称"], "联峰项目名称很长")
        self.assertEqual(swapped_values["图名"], "节点图之三")
        self.assertEqual(swapped_values["子项名称"], "NK5转运站钢结构施工图")
        self.assertEqual(swapped_values["图号"], "199M11-H2-13-11")
        self.assertTrue(any("项目名称" in line for line in logs))

    def test_same_file_number_prefix_ignores_other_serial(self) -> None:
        hints = build_file_stamp_hints(
            [
                {"图号": "199M11-H2-13-2", "客户名称": "甲"},
                {"图号": "199M11-H2-13-5", "客户名称": "甲"},
                {"图号": "199M11-H2-13-8", "客户名称": "甲"},
            ]
        )
        self.assertIsNotNone(hints)
        self.assertEqual(hints.number_prefix, ("199M11", "H2", "13"))
        self.assertEqual(hints.by_kind["customer"], "甲")
        items = [
            {"content": "甲", "local_x": 80.0, "local_y": 50.0},
            {"content": "S-99", "local_x": 100.0, "local_y": 40.0},
            {"content": "199M11-H2-13-11", "local_x": 165.0, "local_y": 42.0},
        ]
        assigned = assign_stamp_indexes_for_wire_targets(
            items,
            {
                "客户名称": WireTarget(index=None, text="甲", x=80.0, y=50.0),
                "图号": WireTarget(index=None, text="199M11-H2-13-1", x=167.0, y=41.0),
            },
            file_hints=hints,
        )
        self.assertEqual(items[assigned["图号"]]["content"], "199M11-H2-13-11")

    def test_flag_file_stamp_suspects_marks_outliers(self) -> None:
        flagged = flag_file_stamp_suspects(
            [
                {"客户名称": "甲", "项目名称": "项目A", "子项名称": "子项", "图号": "199M11-H2-13-2"},
                {"客户名称": "甲", "项目名称": "项目A", "子项名称": "子项", "图号": "199M11-H2-13-5"},
                {"客户名称": "乙", "项目名称": "节点图之三", "子项名称": "子项", "图号": "S-99"},
            ]
        )
        self.assertEqual(flagged[0], [])
        self.assertEqual(flagged[1], [])
        self.assertIn("客户名称", flagged[2])
        self.assertIn("项目名称", flagged[2])
        self.assertIn("图号", flagged[2])
        self.assertNotIn("子项名称", flagged[2])

    def test_insert_fills_attrib_by_wire_index(self) -> None:
        with tempfile.TemporaryDirectory() as raw_dir:
            folder = Path(raw_dir)
            template_path = folder / "frame.dxf"
            target_path = folder / "target.dxf"
            template = ezdxf.new("R2010")
            block = template.blocks.new("TB")
            block.add_attdef(
                tag="图号",
                insert=(150.0, 20.0),
                height=3.0,
                dxfattribs={"halign": 1, "valign": 2},
            )
            template.modelspace().add_lwpolyline(
                [(0, 0), (200, 0), (200, 100), (0, 100)],
                close=True,
            )
            ref = template.modelspace().add_blockref("TB", insert=(0, 0))
            ref.add_auto_attribs({"图号": ""})
            template.saveas(str(template_path))

            target = ezdxf.new("R2010")
            msp = target.modelspace()
            msp.add_text("客户甲", dxfattribs={"height": 5.0, "insert": (80.0, 50.0)})
            msp.add_text("S-99", dxfattribs={"height": 3.5, "insert": (160.0, 40.0)})
            target.saveas(str(target_path))

            logs: list[str] = []
            stats = insert_cad_frames_into_dxf(
                target_path,
                [TempFrameRect(0.0, 0.0, 200.0, 100.0)],
                [
                    CadFrameTemplate(
                        source_path=template_path,
                        dxf_path=template_path,
                        min_x=0.0,
                        min_y=0.0,
                        width=200.0,
                        height=100.0,
                    )
                ],
                tolerance=1.0,
                range_x=180.0,
                range_y=70.0,
                selected_attrib_tags=["图号"],
                frame_place_mode=FRAME_PLACE_MODE_WIRE,
                wire_links={"图号": 1},
                wire_text_count=2,
                logger=logs.append,
            )
            self.assertEqual(stats["frames_inserted"], 1)
            self.assertEqual(stats["attribs_filled"], 1)
            self.assertEqual(stats["texts_removed"], 1)
            joined = "\n".join(logs)
            self.assertIn("代表图连线", joined)
            result = ezdxf.readfile(str(target_path))
            values = [
                str(attrib.dxf.text)
                for insert in result.modelspace().query("INSERT")
                for attrib in insert.attribs
                if str(attrib.dxf.tag) == "图号"
            ]
            self.assertIn("S-99", values)

    def test_insert_skips_checked_tags_without_wire(self) -> None:
        with tempfile.TemporaryDirectory() as raw_dir:
            folder = Path(raw_dir)
            template_path = folder / "frame.dxf"
            target_path = folder / "target.dxf"
            template = ezdxf.new("R2010")
            block = template.blocks.new("TB")
            block.add_attdef(tag="图号", insert=(150.0, 20.0), height=3.0)
            block.add_attdef(tag="客户名称", insert=(80.0, 50.0), height=3.0)
            template.modelspace().add_lwpolyline(
                [(0, 0), (200, 0), (200, 100), (0, 100)],
                close=True,
            )
            ref = template.modelspace().add_blockref("TB", insert=(0, 0))
            ref.add_auto_attribs({"图号": "KEEP-NO", "客户名称": "KEEP-NAME"})
            template.saveas(str(template_path))

            target = ezdxf.new("R2010")
            target.modelspace().add_text("客户甲", dxfattribs={"height": 5.0, "insert": (80.0, 50.0)})
            target.modelspace().add_text("S-99", dxfattribs={"height": 3.5, "insert": (160.0, 40.0)})
            target.saveas(str(target_path))

            stats = insert_cad_frames_into_dxf(
                target_path,
                [TempFrameRect(0.0, 0.0, 200.0, 100.0)],
                [
                    CadFrameTemplate(
                        source_path=template_path,
                        dxf_path=template_path,
                        min_x=0.0,
                        min_y=0.0,
                        width=200.0,
                        height=100.0,
                    )
                ],
                tolerance=1.0,
                range_x=180.0,
                range_y=70.0,
                selected_attrib_tags=["图号", "客户名称"],
                frame_place_mode=FRAME_PLACE_MODE_WIRE,
                wire_links={"图号": 1},
            )
            self.assertEqual(stats["attribs_filled"], 1)
            self.assertEqual(stats["attribs_missing"], 0)
            result = ezdxf.readfile(str(target_path))
            values = {
                str(attrib.dxf.tag): str(attrib.dxf.text)
                for insert in result.modelspace().query("INSERT")
                for attrib in insert.attribs
            }
            self.assertEqual(values.get("图号"), "S-99")
            self.assertEqual(values.get("客户名称"), "KEEP-NAME")

    def test_wire_auto_keeps_attdef_height(self) -> None:
        with tempfile.TemporaryDirectory() as raw_dir:
            folder = Path(raw_dir)
            template_path = folder / "frame.dxf"
            target_path = folder / "target.dxf"
            template = ezdxf.new("R2010")
            block = template.blocks.new("TB")
            block.add_attdef(tag="图号", insert=(150.0, 20.0), height=3.0)
            template.modelspace().add_lwpolyline(
                [(0, 0), (200, 0), (200, 100), (0, 100)],
                close=True,
            )
            ref = template.modelspace().add_blockref("TB", insert=(0, 0))
            ref.add_auto_attribs({"图号": ""})
            template.saveas(str(template_path))
            target = ezdxf.new("R2010")
            target.modelspace().add_text("S-99", dxfattribs={"height": 3.5, "insert": (160.0, 40.0)})
            target.saveas(str(target_path))
            insert_cad_frames_into_dxf(
                target_path,
                [TempFrameRect(0.0, 0.0, 200.0, 100.0)],
                [
                    CadFrameTemplate(
                        source_path=template_path,
                        dxf_path=template_path,
                        min_x=0.0,
                        min_y=0.0,
                        width=200.0,
                        height=100.0,
                    )
                ],
                tolerance=1.0,
                range_x=180.0,
                range_y=70.0,
                selected_attrib_tags=["图号"],
                frame_place_mode=FRAME_PLACE_MODE_WIRE,
                wire_links={"图号": 0},
                attrib_fill_mode="auto",
                manual_tag_styles={"图号": (8.0, 0.4)},
            )
            result = ezdxf.readfile(str(target_path))
            heights = [
                float(attrib.dxf.height)
                for insert in result.modelspace().query("INSERT")
                for attrib in insert.attribs
                if str(attrib.dxf.tag) == "图号"
            ]
            self.assertTrue(heights)
            self.assertAlmostEqual(heights[0], 3.0, places=3)

    def test_wire_manual_uses_table_height(self) -> None:
        with tempfile.TemporaryDirectory() as raw_dir:
            folder = Path(raw_dir)
            template_path = folder / "frame.dxf"
            target_path = folder / "target.dxf"
            template = ezdxf.new("R2010")
            block = template.blocks.new("TB")
            block.add_attdef(tag="图号", insert=(150.0, 20.0), height=3.0)
            template.modelspace().add_lwpolyline(
                [(0, 0), (200, 0), (200, 100), (0, 100)],
                close=True,
            )
            ref = template.modelspace().add_blockref("TB", insert=(0, 0))
            ref.add_auto_attribs({"图号": ""})
            template.saveas(str(template_path))
            target = ezdxf.new("R2010")
            target.modelspace().add_text("S-99", dxfattribs={"height": 3.5, "insert": (160.0, 40.0)})
            target.saveas(str(target_path))
            insert_cad_frames_into_dxf(
                target_path,
                [TempFrameRect(0.0, 0.0, 200.0, 100.0)],
                [
                    CadFrameTemplate(
                        source_path=template_path,
                        dxf_path=template_path,
                        min_x=0.0,
                        min_y=0.0,
                        width=200.0,
                        height=100.0,
                    )
                ],
                tolerance=1.0,
                range_x=180.0,
                range_y=70.0,
                selected_attrib_tags=["图号"],
                frame_place_mode=FRAME_PLACE_MODE_WIRE,
                wire_links={"图号": 0},
                attrib_fill_mode="manual",
                manual_tag_styles={"图号": (8.0, 0.4)},
            )
            result = ezdxf.readfile(str(target_path))
            attribs = [
                attrib
                for insert in result.modelspace().query("INSERT")
                for attrib in insert.attribs
                if str(attrib.dxf.tag) == "图号"
            ]
            self.assertTrue(attribs)
            self.assertAlmostEqual(float(attribs[0].dxf.height), 8.0, places=3)
            self.assertAlmostEqual(float(attribs[0].dxf.width), 0.4, places=3)

    def test_insert_logs_stamp_text_count_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as raw_dir:
            folder = Path(raw_dir)
            template_path = folder / "frame.dxf"
            target_path = folder / "target.dxf"
            template = ezdxf.new("R2010")
            template.modelspace().add_lwpolyline(
                [(0, 0), (200, 0), (200, 100), (0, 100)],
                close=True,
            )
            template.saveas(str(template_path))
            target = ezdxf.new("R2010")
            target.modelspace().add_text("only", dxfattribs={"height": 3.0, "insert": (160.0, 20.0)})
            target.saveas(str(target_path))
            logs: list[str] = []
            insert_cad_frames_into_dxf(
                target_path,
                [TempFrameRect(0.0, 0.0, 200.0, 100.0)],
                [
                    CadFrameTemplate(
                        source_path=template_path,
                        dxf_path=template_path,
                        min_x=0.0,
                        min_y=0.0,
                        width=200.0,
                        height=100.0,
                    )
                ],
                tolerance=1.0,
                range_x=180.0,
                range_y=70.0,
                selected_attrib_tags=["图号"],
                frame_place_mode=FRAME_PLACE_MODE_WIRE,
                wire_links={"图号": 0},
                wire_text_count=8,
                logger=logs.append,
            )
            joined = "\n".join(logs)
            self.assertIn("与基准 8 条不一致", joined)

    def test_place_mode_wire_states_are_independent(self) -> None:
        settings = TitleblockSettings(
            frame_place_mode=FRAME_PLACE_MODE_WIRE,
            wire_tag_order=["图号", "版本号"],
            selected_attrib_tags=["图号", "版本号"],
            wire_links={"图号": WireLink(index="0", text="A-1")},
            place_mode_wire_states={
                FRAME_PLACE_MODE_WIRE: PlaceModeWireState(
                    tag_order=["客户名称", "图号", "版本号", "日期"],
                    selected_tags=["客户名称", "图号", "版本号", "日期"],
                    wire_links={
                        "客户名称": WireLink(index="0", text="甲"),
                        "图号": WireLink(index="1", text="A-1"),
                    },
                ),
                FRAME_PLACE_MODE_PLAIN: PlaceModeWireState(
                    tag_order=["图号", "版本号"],
                    selected_tags=["图号", "版本号"],
                    wire_links={
                        "图号": WireLink(index="1", text="A-1"),
                        "版本号": WireLink(index="3", text="B"),
                    },
                ),
            },
        )
        restored = TitleblockSettings.from_dict(settings.to_dict())
        self.assertEqual(
            restored.place_mode_wire_states[FRAME_PLACE_MODE_WIRE].tag_order,
            ["客户名称", "图号", "版本号", "日期"],
        )
        self.assertEqual(
            restored.place_mode_wire_states[FRAME_PLACE_MODE_PLAIN].tag_order,
            ["图号", "版本号"],
        )
        self.assertEqual(restored.wire_tag_order, ["客户名称", "图号", "版本号", "日期"])
        self.assertIn("客户名称", restored.wire_links)
        as_plain = TitleblockSettings.from_dict(
            {**restored.to_dict(), "frame_place_mode": FRAME_PLACE_MODE_PLAIN}
        )
        self.assertEqual(as_plain.wire_tag_order, ["图号", "版本号"])
        self.assertEqual(set(as_plain.wire_links), {"图号", "版本号"})
        self.assertEqual(as_plain.wire_links["版本号"].text, "B")

    def test_seed_does_not_copy_filled_mode_onto_empty_mode(self) -> None:
        states = seed_place_mode_wire_states(
            {
                FRAME_PLACE_MODE_WIRE: PlaceModeWireState(tag_order=["客户名称", "图号"]),
                FRAME_PLACE_MODE_PLAIN: PlaceModeWireState(),
            },
            PlaceModeWireState(tag_order=["图号", "版本号"]),
        )
        self.assertEqual(states[FRAME_PLACE_MODE_WIRE].tag_order, ["客户名称", "图号"])
        self.assertEqual(states[FRAME_PLACE_MODE_PLAIN].tag_order, [])

    def test_old_config_seeds_both_place_mode_lists(self) -> None:
        restored = TitleblockSettings.from_dict(
            {
                "frame_place_mode": "wire_attrib",
                "wire_tag_order": ["图号", "版本号"],
                "selected_attrib_tags": ["图号"],
                "wire_links": {"图号": {"index": "0", "text": "A-1"}},
            }
        )
        self.assertEqual(
            restored.place_mode_wire_states[FRAME_PLACE_MODE_WIRE].tag_order,
            ["图号", "版本号"],
        )
        self.assertEqual(
            restored.place_mode_wire_states[FRAME_PLACE_MODE_PLAIN].tag_order,
            ["图号", "版本号"],
        )

    def test_settings_roundtrip_keeps_plain_mode(self) -> None:
        settings = TitleblockSettings(
            frame_place_mode=FRAME_PLACE_MODE_PLAIN,
            selected_attrib_tags=["图号", "版本号"],
            wire_links={"图号": WireLink(index="0", text="A-1", x="140", y="40")},
        )
        restored = TitleblockSettings.from_dict(settings.to_dict())
        self.assertEqual(restored.frame_place_mode, FRAME_PLACE_MODE_PLAIN)

    def test_plain_mode_keeps_stamp_text_and_names_from_wires(self) -> None:
        with tempfile.TemporaryDirectory() as raw_dir:
            folder = Path(raw_dir)
            template_path = folder / "frame.dxf"
            target_path = folder / "target.dxf"
            template = ezdxf.new("R2010")
            template.modelspace().add_lwpolyline(
                [(0, 0), (200, 0), (200, 100), (0, 100)],
                close=True,
            )
            template.saveas(str(template_path))

            target = ezdxf.new("R2010")
            msp = target.modelspace()
            msp.add_text("S-99", dxfattribs={"height": 3.5, "insert": (160.0, 40.0)})
            msp.add_text("B", dxfattribs={"height": 3.0, "insert": (160.0, 20.0)})
            target.saveas(str(target_path))

            logs: list[str] = []
            stats = insert_cad_frames_into_dxf(
                target_path,
                [TempFrameRect(0.0, 0.0, 200.0, 100.0)],
                [
                    CadFrameTemplate(
                        source_path=template_path,
                        dxf_path=template_path,
                        min_x=0.0,
                        min_y=0.0,
                        width=200.0,
                        height=100.0,
                    )
                ],
                tolerance=1.0,
                range_x=180.0,
                range_y=70.0,
                selected_attrib_tags=["图号", "版本号"],
                frame_place_mode=FRAME_PLACE_MODE_PLAIN,
                wire_targets={
                    "图号": WireTarget(index=0, text="S-99", x=160.0, y=40.0),
                    "版本号": WireTarget(index=1, text="B", x=160.0, y=20.0),
                },
                logger=logs.append,
            )
            self.assertEqual(stats["place_mode"], FRAME_PLACE_MODE_PLAIN)
            self.assertEqual(stats["frames_inserted"], 1)
            self.assertEqual(stats["attribs_filled"], 0)
            self.assertEqual(stats["texts_removed"], 0)
            self.assertIn("机械套入", "\n".join(logs))

            result = ezdxf.readfile(str(target_path))
            texts = [str(entity.dxf.text) for entity in result.modelspace().query("TEXT")]
            self.assertIn("S-99", texts)
            self.assertIn("B", texts)
            frames = detect_frame_units(
                result,
                [
                    CadFrameTemplate(
                        source_path=template_path,
                        dxf_path=template_path,
                        min_x=0.0,
                        min_y=0.0,
                        width=200.0,
                        height=100.0,
                    )
                ],
                1.0,
            )
            self.assertEqual(len(frames), 1)
            naming = read_frame_unit_naming_values(
                result,
                frames[0],
                ["图号", "版本号"],
                TitleblockSettings(
                    range_x="180",
                    range_y="70",
                    wire_links={
                        "图号": WireLink(index="0", text="S-99", x="160", y="40"),
                        "版本号": WireLink(index="1", text="B", x="160", y="20"),
                    },
                ),
            )
            self.assertEqual(naming["图号"], "S-99")
            self.assertEqual(naming["版本号"], "B")


if __name__ == "__main__":
    unittest.main()
