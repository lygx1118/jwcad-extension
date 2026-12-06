import tempfile
import unittest
from pathlib import Path

import ezdxf

from jww_to_dwg.sheet_select import match_sheet_properties
from jww_to_dwg.titleblock import (
    ATTRIB_CELL_PADDING_MM,
    ATTRIB_FIT_WIDTH_SAFETY,
    CadFrameTemplate,
    TempFrameRect,
    collect_stamp_preview_primitives,
    measure_dxf_extents,
    remap_stamp_local_point,
    _copy_matched_text_at_anchor,
    _entity_width_factor,
    _force_middle_center,
    _text_advance_for_match,
    _text_has_cjk,
    insert_cad_frames_into_dxf,
    stamp_anchor_world_point,
    stamp_canvas_to_local,
    stamp_canvas_transform,
    stamp_wheel_zoom_factor,
    stamp_local_to_canvas,
    stamp_preview_covers_size,
    stamp_zoom_to_window,
    stamp_zoom_toward,
    _tk_event_number,
    titleblock_anchor_frame_local_points,
    titleblock_search_rect,
)
from jww_to_dwg.titleblock_settings import (
    FRAME_PLACE_MODE_ANCHOR,
    FRAME_PLACE_MODE_ATTRIB,
    FRAME_PLACE_MODE_WIRE,
    TagAnchor,
    TitleblockSettings,
    parse_frame_place_mode,
    resolved_anchor_tags,
    resolved_tag_anchors,
    validate_titleblock_settings,
)


class TitleblockAnchorFillTests(unittest.TestCase):
    def test_stamp_preview_covers_size_ignores_same_crop(self) -> None:
        data = {"stamp_width": 250.0, "stamp_height": 180.0, "primitives": [{"type": "line"}]}
        self.assertTrue(stamp_preview_covers_size(data, 250.0, 180.0))
        self.assertFalse(stamp_preview_covers_size(None, 250.0, 180.0))
        self.assertFalse(stamp_preview_covers_size(data, 190.0, 180.0))
        self.assertFalse(stamp_preview_covers_size({}, 250.0, 180.0))

    def test_parse_frame_place_mode(self) -> None:
        self.assertEqual(parse_frame_place_mode("attrib"), FRAME_PLACE_MODE_WIRE)
        self.assertEqual(parse_frame_place_mode("anchor_text"), FRAME_PLACE_MODE_WIRE)
        self.assertEqual(parse_frame_place_mode("fixed_text"), FRAME_PLACE_MODE_WIRE)
        self.assertEqual(parse_frame_place_mode("wire_attrib"), FRAME_PLACE_MODE_WIRE)
        self.assertEqual(parse_frame_place_mode(""), FRAME_PLACE_MODE_WIRE)

    def test_settings_roundtrip_keeps_anchors(self) -> None:
        settings = TitleblockSettings(
            enabled=True,
            frame_files=["D:/frames/a1.dwg"],
            selected_attrib_tags=["图号", "图名"],
            frame_place_mode=FRAME_PLACE_MODE_ANCHOR,
            stamp_width="250",
            stamp_height="180",
            tag_anchors={"图号": TagAnchor(x="120.5", y="35")},
            anchor_tags=["图号", "图名", "自定义项"],
            preview_frame_file="D:/frames/a1.dwg",
            stamp_origin_x="100.125",
            stamp_origin_y="200.250",
            stamp_origin_file="D:/frames/a1.dwg",
        )
        restored = TitleblockSettings.from_dict(settings.to_dict())
        self.assertEqual(restored.frame_place_mode, FRAME_PLACE_MODE_WIRE)
        self.assertEqual(restored.stamp_width, "250")
        self.assertEqual(restored.stamp_height, "180")
        self.assertEqual(restored.tag_anchors["图号"].x, "120.5")
        self.assertEqual(restored.anchor_tags, ["图号", "图名", "自定义项"])
        self.assertEqual(restored.preview_frame_file, "D:/frames/a1.dwg")
        self.assertEqual(restored.stamp_origin_x, "100.125")
        self.assertEqual(restored.stamp_origin_y, "200.250")
        self.assertEqual(restored.stamp_origin_file, "D:/frames/a1.dwg")
        self.assertEqual(resolved_tag_anchors(restored)["图号"], (120.5, 35.0))
        self.assertEqual(resolved_anchor_tags(restored), ["图号", "图名", "自定义项"])

    def test_anchor_tags_fallback_and_empty_list(self) -> None:
        fallback = TitleblockSettings(
            selected_attrib_tags=["图号", "比例"],
            tag_anchors={"图号": TagAnchor(x="10", y="20")},
        )
        self.assertEqual(resolved_anchor_tags(fallback), ["图号", "比例"])
        self.assertEqual(list(resolved_tag_anchors(fallback)), ["图号"])
        custom = TitleblockSettings(
            selected_attrib_tags=["图号", "比例"],
            anchor_tags=["工程名称", "图号"],
            tag_anchors={
                "工程名称": TagAnchor(x="1", y="2"),
                "图号": TagAnchor(x="3", y="4"),
                "比例": TagAnchor(x="5", y="6"),
            },
        )
        self.assertEqual(resolved_anchor_tags(custom), ["工程名称", "图号"])
        self.assertEqual(
            resolved_tag_anchors(custom),
            {"工程名称": (1.0, 2.0), "图号": (3.0, 4.0)},
        )
        emptied = TitleblockSettings.from_dict(
            {
                "selected_attrib_tags": ["图号"],
                "anchor_tags": [],
                "tag_anchors": {"图号": {"x": "10", "y": "20"}},
            }
        )
        self.assertEqual(resolved_anchor_tags(emptied), [])
        self.assertEqual(resolved_tag_anchors(emptied), {})

    def test_validate_anchor_mode_skips_manual_styles(self) -> None:
        settings = TitleblockSettings(
            enabled=True,
            frame_files=["D:/frames/a1.dwg"],
            selected_attrib_tags=["图号"],
            attrib_fill_mode="manual",
            frame_place_mode=FRAME_PLACE_MODE_ANCHOR,
            stamp_width="250",
            stamp_height="180",
        )
        validate_titleblock_settings(settings)

    def test_stamp_anchor_world_point_uses_bottom_right(self) -> None:
        frame = TempFrameRect(100.0, 200.0, 941.0, 794.0)
        point = stamp_anchor_world_point(frame, 250.0, 180.0, 40.0, 20.0)
        stamp = titleblock_search_rect(frame, 250.0, 180.0)
        self.assertAlmostEqual(stamp.max_x, frame.max_x)
        self.assertAlmostEqual(stamp.min_y, frame.min_y)
        self.assertAlmostEqual(point[0], stamp.min_x + 40.0)
        self.assertAlmostEqual(point[1], stamp.min_y + 20.0)

    def test_anchor_frame_local_points_for_sheet_match(self) -> None:
        frame = TempFrameRect(0.0, 0.0, 841.0, 594.0)
        settings = TitleblockSettings(
            selected_attrib_tags=["图号", "图名"],
            stamp_width="250",
            stamp_height="180",
            tag_anchors={
                "图号": TagAnchor(x="20", y="15"),
                "图名": TagAnchor(x="80", y="60"),
            },
        )
        local = titleblock_anchor_frame_local_points(settings, frame)
        self.assertAlmostEqual(local["图号"][0], 841.0 - 250.0 + 20.0)
        self.assertAlmostEqual(local["图号"][1], 15.0)
        values = match_sheet_properties(
            [
                {"type": "TEXT", "content": "S-01", "x": local["图号"][0], "y": local["图号"][1]},
                {"type": "TEXT", "content": "平面图", "x": local["图名"][0], "y": local["图名"][1]},
            ],
            rect=frame,
            local_points=local,
            tolerance=8.0,
        )
        self.assertEqual(values["图号"], "S-01")
        self.assertEqual(values["图名"], "平面图")

    def _removed_insert_writes_text_at_anchor_and_deletes_original(self) -> None:
        with tempfile.TemporaryDirectory() as raw_dir:
            folder = Path(raw_dir)
            template_path = folder / "frame.dxf"
            target_path = folder / "target.dxf"
            template = ezdxf.new("R2010")
            template.modelspace().add_line((0, 0), (200, 0))
            template.modelspace().add_line((200, 0), (200, 100))
            template.modelspace().add_line((200, 100), (0, 100))
            template.modelspace().add_line((0, 100), (0, 0))
            template.saveas(str(template_path))

            target = ezdxf.new("R2010")
            msp = target.modelspace()
            msp.add_text("S-01", dxfattribs={"height": 3.5, "insert": (160.0, 20.0)})
            msp.add_text("keep-me", dxfattribs={"height": 2.5, "insert": (10.0, 80.0)})
            target.saveas(str(target_path))

            rect = TempFrameRect(0.0, 0.0, 200.0, 100.0)
            logs: list[str] = []
            stats = insert_cad_frames_into_dxf(
                target_path,
                [rect],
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
                attrib_text_tolerance=8.0,
                selected_attrib_tags=["图号"],
                frame_place_mode=FRAME_PLACE_MODE_ANCHOR,
                stamp_width=80.0,
                stamp_height=50.0,
                tag_anchors={"图号": (40.0, 20.0)},
                logger=logs.append,
            )
            joined = chr(10).join(logs)
            self.assertIn("忽略图框标签属性", joined)
            self.assertIn("图签锚点写字汇总", joined)
            self.assertNotIn("图块标签属性值位置容差", joined)
            self.assertNotIn("未写满", joined)
            self.assertNotIn("不填写 ATTRIB", joined)
            self.assertNotIn("勾选", joined)
            self.assertEqual(stats["place_mode"], FRAME_PLACE_MODE_ANCHOR)
            self.assertEqual(stats["frames_inserted"], 1)
            self.assertEqual(stats["texts_written"], 1)
            self.assertEqual(stats["attribs_filled"], 1)
            self.assertEqual(stats["texts_removed"], 1)

            result = ezdxf.readfile(str(target_path))
            texts = [str(entity.dxf.text) for entity in result.modelspace().query("TEXT")]
            self.assertIn("S-01", texts)
            self.assertIn("keep-me", texts)
            written = [entity for entity in result.modelspace().query("TEXT") if str(entity.dxf.text) == "S-01"]
            self.assertEqual(len(written), 1)
            written_entity = written[0]
            insert = written_entity.dxf.insert
            align = written_entity.dxf.align_point
            # group 11 is the cell center; group 10 is the left baseline for Jw_cad TEXT.
            self.assertAlmostEqual(float(align.x), 160.0, places=4)
            self.assertAlmostEqual(float(align.y), 20.0, places=4)
            self.assertAlmostEqual(float(insert.y), 20.0 - 3.5 / 2.0, places=4)
            self.assertAlmostEqual(
                float(insert.x),
                160.0 - _text_advance_for_match(written_entity) / 2.0,
                places=4,
            )
            self.assertEqual(int(written_entity.dxf.halign), 1)
            self.assertEqual(int(written_entity.dxf.valign), 2)


    def test_copy_at_anchor_centers_glyph_box_on_anchor(self) -> None:
        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        source = msp.add_text("图号", dxfattribs={"height": 4.0, "insert": (10.0, 10.0)})
        entity = _copy_matched_text_at_anchor(msp, source, (100.0, 50.0))
        insert = entity.dxf.insert
        align = entity.dxf.align_point
        advance = _text_advance_for_match(entity)
        self.assertAlmostEqual(float(align.x), 100.0, places=6)
        self.assertAlmostEqual(float(align.y), 50.0, places=6)
        self.assertAlmostEqual(float(insert.y), 50.0 - 4.0 / 2.0, places=5)
        self.assertGreater(advance, 0.0)
        self.assertAlmostEqual(float(insert.x), 100.0 - advance / 2.0, places=5)
        self.assertEqual(int(entity.dxf.halign), 1)
        self.assertEqual(int(entity.dxf.valign), 2)
        _force_middle_center(entity, (200.0, 80.0), source=source)
        self.assertAlmostEqual(float(entity.dxf.align_point.x), 200.0, places=6)
        self.assertAlmostEqual(float(entity.dxf.align_point.y), 80.0, places=6)
        self.assertAlmostEqual(float(entity.dxf.insert.y), 80.0 - 2.0, places=5)

    def test_copy_at_anchor_keeps_width_when_text_fits(self) -> None:
        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        source = msp.add_text(
            "AB",
            dxfattribs={"height": 3.5, "insert": (0.0, 0.0), "width": 0.7},
        )
        verticals = [(40.0, 0.0, 20.0), (70.0, 0.0, 20.0)]
        entity = _copy_matched_text_at_anchor(
            msp,
            source,
            (55.0, 10.0),
            verticals=verticals,
        )
        inner = ((70.0 - 40.0) - 2.0 * ATTRIB_CELL_PADDING_MM) * ATTRIB_FIT_WIDTH_SAFETY
        advance = _text_advance_for_match(entity)
        self.assertGreater(advance, 0.0)
        self.assertLessEqual(advance, inner + 0.15)
        self.assertAlmostEqual(_entity_width_factor(entity), 0.7, places=3)
        align = entity.dxf.align_point
        insert = entity.dxf.insert
        self.assertAlmostEqual(float(align.x), 55.0, places=4)
        self.assertAlmostEqual(float(insert.x), 55.0 - advance / 2.0, places=3)

    def test_latin_cell_fit_uses_wider_advance_than_shx_measure(self) -> None:
        from jww_to_dwg.titleblock import (
            ATTRIB_LATIN_ADVANCE_SAFETY,
            _attrib_fit_text_advance,
            _measure_attrib_text_advance,
        )

        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        entity = msp.add_text(
            "ABCDEF",
            dxfattribs={"height": 4.0, "insert": (0.0, 0.0), "width": 0.7},
        )
        measured = _measure_attrib_text_advance(entity)
        fitted = _attrib_fit_text_advance(entity)
        self.assertGreater(fitted, 0.0)
        if measured is not None and measured > 0:
            self.assertGreaterEqual(fitted, measured * ATTRIB_LATIN_ADVANCE_SAFETY - 1e-6)

    def test_copy_at_anchor_shrinks_width_when_text_overflows(self) -> None:
        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        source = msp.add_text(
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
            dxfattribs={"height": 3.5, "insert": (0.0, 0.0), "width": 0.7},
        )
        verticals = [(40.0, 0.0, 20.0), (70.0, 0.0, 20.0)]
        entity = _copy_matched_text_at_anchor(
            msp,
            source,
            (55.0, 10.0),
            verticals=verticals,
        )
        inner = ((70.0 - 40.0) - 2.0 * ATTRIB_CELL_PADDING_MM) * ATTRIB_FIT_WIDTH_SAFETY
        advance = _text_advance_for_match(entity)
        self.assertGreater(advance, 0.0)
        self.assertLessEqual(advance, inner + 0.15)
        self.assertLess(_entity_width_factor(entity), 0.7 - 1e-6)
        align = entity.dxf.align_point
        insert = entity.dxf.insert
        self.assertAlmostEqual(float(align.x), 55.0, places=4)
        self.assertAlmostEqual(float(insert.x), 55.0 - advance / 2.0, places=3)

    def test_stamp_view_zoom_keeps_point_under_cursor(self) -> None:
        stamp_w, stamp_h = 250.0, 180.0
        canvas_w, canvas_h = 520.0, 360.0
        _sw, _sh, scale, offx, offy = stamp_canvas_transform(stamp_w, stamp_h, canvas_w, canvas_h)
        local = (80.0, 45.0)
        canvas_x = offx + local[0] * scale
        canvas_y = offy + (stamp_h - local[1]) * scale
        zoom, pan_x, pan_y = stamp_zoom_toward(
            stamp_width=stamp_w,
            stamp_height=stamp_h,
            canvas_width=canvas_w,
            canvas_height=canvas_h,
            zoom=1.0,
            pan_x=0.0,
            pan_y=0.0,
            canvas_x=canvas_x,
            canvas_y=canvas_y,
            factor=1.5,
        )
        self.assertAlmostEqual(zoom, 1.5)
        _sw, _sh, scale2, offx2, offy2 = stamp_canvas_transform(
            stamp_w, stamp_h, canvas_w, canvas_h, zoom=zoom, pan_x=pan_x, pan_y=pan_y
        )
        restored = stamp_canvas_to_local(
            canvas_x,
            canvas_y,
            stamp_width=stamp_w,
            stamp_height=stamp_h,
            scale=scale2,
            offset_x=offx2,
            offset_y=offy2,
            clamp=False,
        )
        self.assertIsNotNone(restored)
        self.assertAlmostEqual(restored[0], local[0], places=6)
        self.assertAlmostEqual(restored[1], local[1], places=6)



    def test_stamp_zoom_to_window_fits_selection(self) -> None:
        stamp_w, stamp_h = 250.0, 180.0
        canvas_w, canvas_h = 520.0, 360.0
        _sw, _sh, scale, offx, offy = stamp_canvas_transform(stamp_w, stamp_h, canvas_w, canvas_h)
        p0 = stamp_local_to_canvas(
            50.0, 40.0, stamp_width=stamp_w, stamp_height=stamp_h, scale=scale, offset_x=offx, offset_y=offy
        )
        p1 = stamp_local_to_canvas(
            100.0, 80.0, stamp_width=stamp_w, stamp_height=stamp_h, scale=scale, offset_x=offx, offset_y=offy
        )
        result = stamp_zoom_to_window(
            stamp_width=stamp_w,
            stamp_height=stamp_h,
            canvas_width=canvas_w,
            canvas_height=canvas_h,
            zoom=1.0,
            pan_x=0.0,
            pan_y=0.0,
            x0=p0[0],
            y0=p0[1],
            x1=p1[0],
            y1=p1[1],
        )
        self.assertIsNotNone(result)
        zoom, pan_x, pan_y = result
        self.assertGreater(zoom, 1.5)
        _sw, _sh, scale2, offx2, offy2 = stamp_canvas_transform(
            stamp_w, stamp_h, canvas_w, canvas_h, zoom=zoom, pan_x=pan_x, pan_y=pan_y
        )
        center = stamp_local_to_canvas(
            75.0, 60.0, stamp_width=stamp_w, stamp_height=stamp_h, scale=scale2, offset_x=offx2, offset_y=offy2
        )
        self.assertAlmostEqual(center[0], canvas_w / 2.0, delta=1.0)
        self.assertAlmostEqual(center[1], canvas_h / 2.0, delta=1.0)

    def test_stamp_zoom_to_window_ignores_tiny_box(self) -> None:
        result = stamp_zoom_to_window(
            stamp_width=250.0,
            stamp_height=180.0,
            canvas_width=520.0,
            canvas_height=360.0,
            zoom=1.0,
            pan_x=0.0,
            pan_y=0.0,
            x0=120.0,
            y0=80.0,
            x1=124.0,
            y1=83.0,
        )
        self.assertIsNone(result)

    def test_stamp_wheel_factor_ignores_tk_placeholders(self) -> None:
        self.assertEqual(_tk_event_number("??"), 0.0)
        self.assertAlmostEqual(stamp_wheel_zoom_factor(120, "??"), 1.12)
        self.assertAlmostEqual(stamp_wheel_zoom_factor(-120, "??"), 1.0 / 1.12)
        self.assertAlmostEqual(stamp_wheel_zoom_factor("??", 4), 1.12)
        self.assertAlmostEqual(stamp_wheel_zoom_factor("??", 5), 1.0 / 1.12)
        self.assertIsNone(stamp_wheel_zoom_factor("??", "??"))


    def test_cjk_detection(self) -> None:
        self.assertTrue(_text_has_cjk("客户图号"))
        self.assertFalse(_text_has_cjk("DWG No."))

    def test_cjk_shx_preview_uses_real_glyphs(self) -> None:
        with tempfile.TemporaryDirectory() as raw_dir:
            folder = Path(raw_dir)
            path = folder / "stamp.dxf"
            doc = ezdxf.new("R2010")
            if "HZ" not in doc.styles:
                doc.styles.new("HZ", dxfattribs={"font": "simplex.shx"})
            msp = doc.modelspace()
            msp.add_lwpolyline([(0, 0), (200, 0), (200, 100), (0, 100)], close=True)
            msp.add_text(
                "客户图号",
                dxfattribs={"height": 3.0, "insert": (150.0, 20.0), "style": "HZ"},
            )
            doc.saveas(str(path))
            data = collect_stamp_preview_primitives(path, 80.0, 50.0)
            polys = [item for item in data["primitives"] if item.get("type") == "poly"]
            self.assertGreaterEqual(len(polys), 4)
            longest = max(len(item.get("points") or []) for item in polys)
            self.assertGreater(longest, 8)

    def test_stamp_preview_uses_glyph_strokes_for_cad_text(self) -> None:
        dxf_path = Path(r"D:\Soft\Code\Ai_Test\TakeTK\图框文件-国内\dxf\a1.dxf")
        if not dxf_path.is_file():
            self.skipTest("sample frame DXF is not present")
        data = collect_stamp_preview_primitives(dxf_path, 190.0, 80.0)
        kinds = {item.get("type") for item in data["primitives"]}
        self.assertIn("line", kinds)
        self.assertIn("poly", kinds)
        fallback_texts = [item for item in data["primitives"] if item.get("type") == "text"]
        self.assertLessEqual(len(fallback_texts), 3)

    def test_remap_stamp_local_keeps_world_point(self) -> None:
        remapped = remap_stamp_local_point(
            40.0,
            20.0,
            from_min_x=100.0,
            from_min_y=200.0,
            to_min_x=100.0,
            to_min_y=204.0,
        )
        self.assertAlmostEqual(remapped[0], 40.0)
        self.assertAlmostEqual(remapped[1], 16.0)

    def test_measure_extents_uses_largest_outer_edge_not_inner_closed_rect(self) -> None:
        with tempfile.TemporaryDirectory() as raw_dir:
            path = Path(raw_dir) / "frame_lines.dxf"
            doc = ezdxf.new("R2010")
            msp = doc.modelspace()
            msp.add_line((0, 0), (841, 0))
            msp.add_line((841, 0), (841, 594))
            msp.add_line((841, 594), (0, 594))
            msp.add_line((0, 594), (0, 0))
            msp.add_lwpolyline(
                [(20, 20), (820, 20), (820, 574), (20, 574)],
                close=True,
            )
            msp.add_lwpolyline(
                [(560.40, 59.36), (560.781, 59.36), (560.781, 61.646), (560.40, 61.646)],
                close=True,
            )
            msp.add_circle((420, 297), 50)
            doc.saveas(str(path))
            min_x, min_y, width, height = measure_dxf_extents(path)
            self.assertAlmostEqual(min_x, 0.0, places=4)
            self.assertAlmostEqual(min_y, 0.0, places=4)
            self.assertAlmostEqual(width, 841.0, places=4)
            self.assertAlmostEqual(height, 594.0, places=4)

    def test_measure_extents_uses_outer_rectangle_not_text_or_lineweight(self) -> None:
        with tempfile.TemporaryDirectory() as raw_dir:
            path = Path(raw_dir) / "frame.dxf"
            doc = ezdxf.new("R2010")
            msp = doc.modelspace()
            msp.add_lwpolyline(
                [(0, 0), (841, 0), (841, 594), (0, 594)],
                close=True,
                dxfattribs={"const_width": 0.25},
            )
            msp.add_line((651, 0), (841, 0))
            msp.add_line((651, 0), (651, 80))
            msp.add_line((651, 80), (841, 80))
            msp.add_text("图号ABCDEFGHIJKLMN", dxfattribs={"height": 20.0, "insert": (700.0, -15.0)})
            doc.saveas(str(path))
            min_x, min_y, width, height = measure_dxf_extents(path)
            self.assertAlmostEqual(min_x, 0.0, places=4)
            self.assertAlmostEqual(min_y, 0.0, places=4)
            self.assertAlmostEqual(width, 841.0, places=4)
            self.assertAlmostEqual(height, 594.0, places=4)
            data = collect_stamp_preview_primitives(path, 190.0, 80.0)
            self.assertAlmostEqual(data["stamp_min_x"], 651.0, places=4)
            self.assertAlmostEqual(data["stamp_min_y"], 0.0, places=4)
            horizontals = [
                round(item["y1"], 3)
                for item in data["primitives"]
                if item.get("type") == "line" and abs(item["y1"] - item["y2"]) < 0.01
            ]
            self.assertIn(0.0, horizontals)
            self.assertIn(80.0, horizontals)
            world = stamp_anchor_world_point(
                TempFrameRect(min_x, min_y, min_x + width, min_y + height),
                190.0,
                80.0,
                95.0,
                40.0,
            )
            self.assertAlmostEqual(world[0], 746.0, places=4)
            self.assertAlmostEqual(world[1], 40.0, places=4)

    def test_stamp_click_local_roundtrip_matches_saved_anchor(self) -> None:
        stamp_w, stamp_h = 190.0, 80.0
        canvas_w, canvas_h = 520.0, 360.0
        _sw, _sh, scale, offx, offy = stamp_canvas_transform(stamp_w, stamp_h, canvas_w, canvas_h)
        local = (166.73, 43.40)
        canvas = stamp_local_to_canvas(
            local[0],
            local[1],
            stamp_width=stamp_w,
            stamp_height=stamp_h,
            scale=scale,
            offset_x=offx,
            offset_y=offy,
        )
        restored = stamp_canvas_to_local(
            canvas[0],
            canvas[1],
            stamp_width=stamp_w,
            stamp_height=stamp_h,
            scale=scale,
            offset_x=offx,
            offset_y=offy,
            clamp=True,
        )
        self.assertIsNotNone(restored)
        saved = TagAnchor(x=f"{restored[0]:.2f}", y=f"{restored[1]:.2f}")
        self.assertEqual(saved.x, "166.73")
        self.assertEqual(saved.y, "43.40")


if __name__ == "__main__":
    unittest.main()
