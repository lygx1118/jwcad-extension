from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

import ezdxf

from jww_to_dwg.cad_dimensions import (
    CAD_ARROW_ARROW,
    CAD_ARROW_BLOCK,
    CAD_DIMSTYLE_ARROW,
    CAD_DIMSTYLE_TICK,
    CAD_DIMSTYLE_DOT,
    CAD_DOT_ARROW,
    CAD_DOT_BLOCK,
    CAD_TICK45_ARROW,
    CAD_TICK45_BLOCK,
    DIM_DECIMAL_SEPARATOR,
    EXTENSION_BEYOND_MM,
    _readable_dim_angle_deg,
    rebuild_cad_dimensions,
)
from jww_to_dwg.dimension_settings import (
    DEFAULT_TICK_LENGTH,
    DEFAULT_TICK_WIDTH,
    MODE_ARROW,
    MODE_DOT,
    MODE_TICK45,
    DimensionSettings,
)
from jww_to_dwg.text_settings import TextMapping, TextSettings
from jww_to_dwg.dxf_writer import write_entities_to_dxf
from jww_to_dwg.entity_processor import process_document


def _settings(**kwargs) -> DimensionSettings:
    data = {
        "mode": MODE_TICK45,
        "line_lc": "1",
        "line_lt": "1",
        "point_pt": "5",
        "rebuild_as_cad": True,
    }
    data.update(kwargs)
    return DimensionSettings.from_dict(data)


def _line(x1: float, y1: float, x2: float, y2: float, **extra) -> dict:
    entity = {
        "type": "LINE",
        "x1": x1,
        "y1": y1,
        "x2": x2,
        "y2": y2,
        "pen_color": 1,
        "pen_style": 1,
        "jww_layer": 1,
        "layer": "0",
        "color": 4,
    }
    entity.update(extra)
    return entity


def _point(x: float, y: float) -> dict:
    return {"type": "POINT", "x": x, "y": y, "pen_color": 5, "layer": "0", "color": 6}


def _text(content: str, x: float, y: float, height: float = 3.0, **extra) -> dict:
    entity = {
        "type": "TEXT",
        "content": content,
        "x": x,
        "y": y,
        "height": height,
        "text_type": 3,
        "layer": "0",
        "color": 4,
    }
    entity.update(extra)
    return entity


def _linear_sample() -> list[dict]:
    return [
        _point(0.0, 20.0),
        _point(100.0, 20.0),
        _line(0.0, 20.0, 100.0, 20.0),
        _line(0.0, 0.0, 0.0, 22.5),
        _line(100.0, 0.0, 100.0, 22.5),
        _text("100", 48.0, 24.0),
        _line(0.0, 0.0, 100.0, 0.0, pen_color=3, color=3),
    ]


class CadDimensionRebuildTests(unittest.TestCase):
    def test_default_off_keeps_exploded_geometry(self) -> None:
        settings = _settings(rebuild_as_cad=False)
        output, stats = rebuild_cad_dimensions(_linear_sample(), settings)
        self.assertEqual(stats["cad_dimensions"], 0)
        self.assertEqual(sum(1 for item in output if item.get("type") == "CAD_DIMENSION"), 0)
        self.assertEqual(sum(1 for item in output if item.get("type") == "LINE"), 4)

    def test_malformed_line_without_x1_does_not_abort(self) -> None:
        entities = _linear_sample()
        entities.append({"type": "LINE", "layer": "0", "color": 4, "pen_color": 1, "pen_style": 1})
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        self.assertEqual(sum(1 for item in output if item.get("type") == "CAD_DIMENSION"), 1)

    def test_rebuilds_linear_dimension_and_deletes_primitives(self) -> None:
        output, stats = rebuild_cad_dimensions(_linear_sample(), _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        self.assertEqual(stats["cad_linear_detected"], 1)
        self.assertEqual(stats["cad_linear_failed"], 0)
        dims = [item for item in output if item.get("type") == "CAD_DIMENSION"]
        self.assertEqual(len(dims), 1)
        self.assertEqual(dims[0]["text"], "<>")
        self.assertEqual(dims[0]["dimtad"], 1)
        self.assertIsNone(dims[0].get("user_location"))
        self.assertAlmostEqual(float(dims[0].get("dimlfac", 1.0)), 1.0)
        self.assertAlmostEqual(dims[0]["angle"], 0.0)
        self.assertAlmostEqual(dims[0]["text_rotation"], 0.0)
        self.assertAlmostEqual(dims[0]["dimexe"], 2.5)
        self.assertAlmostEqual(dims[0]["tick_length"], 2.0)
        self.assertAlmostEqual(dims[0]["tick_width"], 0.5)
        self.assertAlmostEqual(dims[0]["text_width_factor"], 0.7)
        self.assertEqual(dims[0]["dimblk"], CAD_TICK45_ARROW)
        self.assertFalse(any(item.get("type") == "POINT" for item in output))
        self.assertFalse(any(item.get("type") == "TEXT" for item in output))
        self.assertEqual(sum(1 for item in output if item.get("type") == "LINE"), 1)

    def test_horizontal_text_follows_jww_side(self) -> None:
        entities = _linear_sample()
        entities[5] = _text("100", 48.0, 16.0)
        output, _stats = rebuild_cad_dimensions(entities, _settings())
        dims = [item for item in output if item.get("type") == "CAD_DIMENSION"]
        self.assertEqual(len(dims), 1)
        self.assertEqual(dims[0]["dimtad"], 4)
        self.assertIsNone(dims[0].get("user_location"))
        self.assertAlmostEqual(dims[0]["angle"], 0.0)

    def test_elevation_marks_do_not_hide_midpoint_dimension(self) -> None:
        # Two inverted-triangle elevation marks sit on the same horizontals
        # as a short vertical dimension. They must not veto the midpoint text.
        entities = [
            _line(-18.0, 0.0, -15.0, 3.0, pen_color=3, color=3),
            _line(-15.0, 3.0, -35.0, 3.0, pen_color=3, color=3),
            _line(-21.0, 3.0, -18.0, 0.0, pen_color=3, color=3),
            _text("18.480", -34.0, 4.0),
            _line(-18.0, 60.0, -15.0, 63.0, pen_color=3, color=3),
            _line(-15.0, 63.0, -35.0, 63.0, pen_color=3, color=3),
            _line(-21.0, 63.0, -18.0, 60.0, pen_color=3, color=3),
            _text("23.000", -34.0, 64.0),
            _line(-22.0, 0.0, 16.0, 0.0),
            _line(-22.0, 12.2666667, 16.0, 12.2666667),
            _point(0.0, 0.0),
            _point(0.0, 12.2666667),
            _line(0.0, 0.0, 0.0, 12.2666667),
            _text("920", -1.0, 2.8583333, height=3.5, rotation=90.0, end_x=-1.0, end_y=9.4083334),
            _point(-10.7, 0.0),
            _point(-10.7, 60.0),
            _line(-10.7, 0.0, -10.7, 60.0),
            _text("4520", -11.7, 26.5, height=3.5, rotation=90.0, end_x=-11.7, end_y=33.05),
            _point(-10.7, 96.0),
            _line(-10.7, 60.0, -10.7, 96.0),
            _line(16.0, 96.0, -13.2, 96.0),
            _text("7200", -11.7, 74.5, height=3.5, rotation=90.0, end_x=-11.7, end_y=81.05),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_detected"], 3)
        self.assertEqual(stats["cad_linear_dimensions"], 3)
        self.assertEqual(stats["cad_linear_failed"], 0)
        leftover = [item.get("content") for item in output if item.get("type") == "TEXT"]
        self.assertEqual(sorted(str(item) for item in leftover), ["18.480", "23.000"])
        displayed = sorted(
            round(abs(item["p1"][1] - item["p2"][1]) * float(item.get("dimlfac", 1.0)), 3)
            for item in output
            if item.get("type") == "CAD_DIMENSION"
        )
        self.assertEqual(displayed, [920.0, 4520.0, 7200.0])

    def test_skips_leader_style_annotation(self) -> None:
        entities = [
            _point(0.0, 20.0),
            _point(80.0, 20.0),
            _line(0.0, 20.0, 80.0, 20.0),
            _line(10.0, 0.0, 30.0, 20.0),
            _line(40.0, 0.0, 55.0, 20.0),
            _text("PL10", 50.0, 22.0),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_dimensions"], 0)
        self.assertEqual(sum(1 for item in output if item.get("type") == "TEXT"), 1)
        self.assertEqual(sum(1 for item in output if item.get("type") == "LINE"), 3)

    def test_rebuilds_diameter_through_center(self) -> None:
        entities = [
            {
                "type": "CIRCLE",
                "center_x": 0.0,
                "center_y": 0.0,
                "radius": 25.0,
                "layer": "0",
                "color": 3,
            },
            _point(-25.0, 0.0),
            _point(25.0, 0.0),
            _line(-25.0, 0.0, 25.0, 0.0),
            _text("φ50", 0.0, 6.0),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_diameter_dimensions"], 1)
        dims = [item for item in output if item.get("type") == "CAD_DIMENSION"]
        self.assertEqual(dims[0]["kind"], "diameter")
        self.assertEqual(dims[0]["text"], "<>")
        self.assertTrue(any(item.get("type") == "CIRCLE" for item in output))

    def test_rebuilds_radius_from_center(self) -> None:
        entities = [
            {
                "type": "CIRCLE",
                "center_x": 0.0,
                "center_y": 0.0,
                "radius": 40.0,
                "layer": "0",
                "color": 3,
            },
            _point(40.0, 0.0),
            _line(0.0, 0.0, 40.0, 0.0),
            _text("R40", 22.0, 4.0),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_radius_dimensions"], 1)
        dims = [item for item in output if item.get("type") == "CAD_DIMENSION"]
        self.assertEqual(dims[0]["kind"], "radius")
        self.assertEqual(dims[0]["dimpost"], "R<>")

    def test_rebuilds_angular_dimension(self) -> None:
        entities = [
            _point(10.0, 0.0),
            _point(0.0, 10.0),
            {
                "type": "ARC",
                "center_x": 0.0,
                "center_y": 0.0,
                "radius": 10.0,
                "start_angle": 0.0,
                "end_angle": 90.0,
                "pen_color": 1,
                "pen_style": 1,
                "jww_layer": 1,
                "layer": "0",
                "color": 4,
            },
            _line(0.0, 0.0, 12.0, 0.0),
            _line(0.0, 0.0, 0.0, 12.0),
            _text("90", 8.0, 8.0),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_angular_dimensions"], 1)
        dims = [item for item in output if item.get("type") == "CAD_DIMENSION"]
        self.assertEqual(dims[0]["kind"], "angular")
        self.assertEqual(dims[0]["text"], "<>")

    def test_angular_question_mark_is_replaced_before_dimension_copy(self) -> None:
        entities = [
            _point(10.0, 0.0),
            _point(0.0, 10.0),
            {
                "type": "ARC",
                "center_x": 0.0,
                "center_y": 0.0,
                "radius": 10.0,
                "start_angle": 0.0,
                "end_angle": 90.0,
                "pen_color": 1,
                "pen_style": 1,
                "jww_layer": 1,
                "layer": "0",
                "color": 4,
            },
            _line(0.0, 0.0, 12.0, 0.0),
            _line(0.0, 0.0, 0.0, 12.0),
            _text("90?", 8.0, 8.0),
        ]
        text_settings = TextSettings.from_dict(
            {
                "text_replacements": [
                    {"enabled": True, "find": "?", "replace": "%%d"},
                ]
            }
        )
        _layers, output, stats = process_document(
            [],
            entities,
            {},
            dimension_settings=_settings(),
            text_settings=text_settings,
        )
        dims = [item for item in output if item.get("type") == "CAD_DIMENSION"]
        self.assertEqual(len(dims), 1)
        self.assertEqual(dims[0]["text"], "90%%d")
        self.assertEqual(stats["text_replaced"], 1)
        self.assertFalse(any(str(item.get("content", "")) == "90?" for item in output))

    def test_incomplete_linear_is_not_deleted(self) -> None:
        entities = [
            _point(0.0, 20.0),
            _point(100.0, 20.0),
            _line(0.0, 20.0, 100.0, 20.0),
            _line(0.0, 0.0, 0.0, 22.5),
            _line(100.0, 0.0, 100.0, 22.5),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_dimensions"], 0)
        self.assertEqual(len(output), 5)

    def test_dim_text_uses_mapped_cn3_width_ratio(self) -> None:
        settings = TextSettings(
            text_mappings=[
                TextMapping(font_id="F3", jww_height="3.5", cad_height="3.5", width_ratio="0.7")
            ]
        )
        output, _stats = rebuild_cad_dimensions(
            _linear_sample(),
            _settings(),
            text_settings=settings,
        )
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertAlmostEqual(dim["text_width_factor"], 0.7)

    def test_dim_text_follows_user_cn3_width_ratio(self) -> None:
        settings = TextSettings(
            text_mappings=[
                TextMapping(font_id="F3", jww_height="3.5", cad_height="3.5", width_ratio="0.8")
            ]
        )
        output, _stats = rebuild_cad_dimensions(
            _linear_sample(),
            _settings(),
            text_settings=settings,
        )
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertAlmostEqual(dim["text_width_factor"], 0.8)

    def test_tick_defaults_are_two_by_half(self) -> None:
        self.assertEqual(DEFAULT_TICK_LENGTH, "2")
        self.assertEqual(DEFAULT_TICK_WIDTH, "0.5")
        settings = DimensionSettings()
        self.assertEqual(settings.tick_length, "2")
        self.assertEqual(settings.tick_width, "0.5")

    def test_readable_text_angle_follows_drawing_direction(self) -> None:
        self.assertAlmostEqual(_readable_dim_angle_deg(1.0, 0.0), 0.0)
        self.assertAlmostEqual(_readable_dim_angle_deg(-1.0, 0.0), 0.0)
        self.assertAlmostEqual(_readable_dim_angle_deg(0.0, 1.0), 90.0)
        self.assertAlmostEqual(_readable_dim_angle_deg(0.0, -1.0), 90.0)
        self.assertAlmostEqual(_readable_dim_angle_deg(1.0, 1.0), 45.0)
        self.assertAlmostEqual(_readable_dim_angle_deg(-1.0, -1.0), 45.0)
        self.assertAlmostEqual(_readable_dim_angle_deg(1.0, -1.0), -45.0)
        self.assertAlmostEqual(_readable_dim_angle_deg(-1.0, 1.0), -45.0)

    def test_reversed_horizontal_line_keeps_left_to_right_text(self) -> None:
        entities = _linear_sample()
        entities[2] = _line(100.0, 20.0, 0.0, 20.0)
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertAlmostEqual(dim["angle"], 0.0)
        self.assertAlmostEqual(dim["text_rotation"], 0.0)
        self.assertEqual(dim["dimtad"], 1)

    def test_vertical_text_stays_left_of_dimension_line(self) -> None:
        entities = [
            _point(20.0, 0.0),
            _point(20.0, 50.0),
            _line(20.0, 0.0, 20.0, 50.0),
            _line(0.0, 0.0, 22.5, 0.0),
            _line(0.0, 50.0, 22.5, 50.0),
            _text("500", 20.2, 22.0, height=3.5, rotation=90.0, end_x=20.2, end_y=28.55),
            _line(0.0, 0.0, 0.0, 50.0, pen_color=3, color=3),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertAlmostEqual(dim["angle"], 90.0)
        self.assertEqual(dim["dimtad"], 1)
        layers = [{"name": "0", "color": 7, "line_type": "CONTINUOUS"}]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "vert_dim.dxf"
            write_entities_to_dxf(path, layers, output)
            doc = ezdxf.readfile(str(path))
            cad_dim = list(doc.modelspace().query("DIMENSION"))[0]
            self.assertLess(float(cad_dim.dxf.text_midpoint.x), 20.0)
            mtexts = [
                item
                for item in doc.blocks.get(cad_dim.dxf.geometry)
                if item.dxftype() == "MTEXT"
            ]
            self.assertTrue(mtexts)
            self.assertLess(float(mtexts[0].dxf.insert.x), 20.0)
            self.assertAlmostEqual(float(mtexts[0].dxf.rotation), 90.0, places=1)

    def test_vertical_dimension_text_is_bottom_to_top(self) -> None:
        entities = [
            _point(20.0, 0.0),
            _point(20.0, 100.0),
            _line(20.0, 100.0, 20.0, 0.0),
            _line(0.0, 0.0, 22.5, 0.0),
            _line(0.0, 100.0, 22.5, 100.0),
            _text("100", 16.0, 48.0),
            _line(0.0, 0.0, 0.0, 100.0, pen_color=3, color=3),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertAlmostEqual(dim["angle"], 90.0)
        self.assertAlmostEqual(dim["text_rotation"], 90.0)
        self.assertEqual(dim["dimtad"], 1)

    def test_oblique_text_stays_on_upper_side(self) -> None:
        entities = [
            _point(0.0, 20.0),
            _point(80.0, 100.0),
            _line(0.0, 20.0, 80.0, 100.0),
            _line(20.0, 0.0, -2.5, 22.5),
            _line(100.0, 80.0, 77.5, 102.5),
            _text("113", 36.0, 64.0),
            _line(20.0, 0.0, 100.0, 80.0, pen_color=3, color=3),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertAlmostEqual(dim["angle"], 45.0)
        self.assertEqual(dim["dimtad"], 1)

    def test_extension_beyond_dimension_line_is_fixed(self) -> None:
        entities = _linear_sample()
        entities[3] = _line(0.0, 0.0, 0.0, 30.0)
        entities[4] = _line(100.0, 0.0, 100.0, 30.0)
        output, _stats = rebuild_cad_dimensions(entities, _settings())
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertAlmostEqual(dim["dimexe"], EXTENSION_BEYOND_MM)

    def test_oblique_tick_uses_ui_length_and_width(self) -> None:
        output, _stats = rebuild_cad_dimensions(
            _linear_sample(),
            _settings(tick_length="2", tick_width="0.5"),
        )
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertAlmostEqual(dim["tick_length"], 2.0)
        self.assertAlmostEqual(dim["tick_width"], 0.5)
        self.assertEqual(dim["mode"], MODE_TICK45)
        self.assertEqual(dim["dimblk"], CAD_TICK45_ARROW)
        self.assertAlmostEqual(float(dim["dimtsz"]), 0.0)
        self.assertEqual(int(dim["tick_color"]), 4)

    def test_non_cn3_text_is_not_treated_as_dimension_value(self) -> None:
        entities = _linear_sample()
        entities[5] = _text("100", 48.0, 24.0, text_type=5)
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_dimensions"], 0)
        self.assertEqual(sum(1 for item in output if item.get("type") == "TEXT"), 1)

    def test_empty_cn_filter_accepts_other_sizes(self) -> None:
        entities = _linear_sample()
        entities[5] = _text("100", 48.0, 24.0, text_type=5)
        output, stats = rebuild_cad_dimensions(entities, _settings(text_cn=""))
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        self.assertFalse(any(item.get("type") == "TEXT" for item in output))

    def test_prefers_cn3_over_nearby_other_size(self) -> None:
        entities = _linear_sample()
        entities.append(_text("100", 50.0, 21.0, text_type=5))
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        self.assertEqual(sum(1 for item in output if item.get("type") == "TEXT"), 1)
        remaining = next(item for item in output if item.get("type") == "TEXT")
        self.assertEqual(remaining.get("text_type"), 5)

    def test_process_document_writes_dxf_dimension(self) -> None:
        layers = [{"name": "0", "color": 7, "line_type": "CONTINUOUS"}]
        _layers, entities, stats = process_document(
            layers,
            _linear_sample(),
            {},
            dimension_settings=_settings(),
        )
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "dim.dxf"
            write_entities_to_dxf(path, layers, entities)
            doc = ezdxf.readfile(str(path))
            dims = list(doc.modelspace().query("DIMENSION"))
            self.assertEqual(len(dims), 1)
            self.assertEqual(str(dims[0].dxf.text), "<>")
            self.assertEqual(str(dims[0].dxf.dimstyle).upper(), CAD_DIMSTYLE_TICK)
            self.assertEqual(int(doc.dimstyles.get(CAD_DIMSTYLE_TICK).dxf.dimtad), 1)
            self.assertEqual(int(doc.dimstyles.get(CAD_DIMSTYLE_TICK).dxf.dimdsep), DIM_DECIMAL_SEPARATOR)
            self.assertEqual(int(doc.header.get("$DIMDSEP")), DIM_DECIMAL_SEPARATOR)
            measurement = float(dims[0].get_measurement())
            self.assertAlmostEqual(measurement, 100.0, places=3)
            self.assertAlmostEqual(float(dims[0].dxf.defpoint2.x), 0.0, places=3)
            self.assertAlmostEqual(float(dims[0].dxf.defpoint2.y), 0.0, places=3)
            self.assertAlmostEqual(float(dims[0].dxf.defpoint3.x), 100.0, places=3)
            self.assertEqual(int(dims[0].dxf.dimtype) & 128, 0)
            self.assertAlmostEqual(float(dims[0].dxf.text_midpoint.x), 50.0, places=3)
            self.assertGreater(float(dims[0].dxf.text_midpoint.y), 20.0)
            self.assertEqual(int(doc.dimstyles.get(CAD_DIMSTYLE_TICK).dxf.dimtmove), 0)
            self.assertEqual(int(dims[0].override().get("dimtmove")), 0)
            self.assertAlmostEqual(float(doc.dimstyles.get(CAD_DIMSTYLE_TICK).dxf.dimtsz), 0.0)
            dimblk = str(doc.dimstyles.get(CAD_DIMSTYLE_TICK).dxf.dimblk).upper().lstrip("_")
            self.assertEqual(dimblk, CAD_TICK45_ARROW)
            geometry = dims[0].dxf.geometry
            inserts = [
                item
                for item in doc.blocks.get(geometry)
                if item.dxftype() == "INSERT" and CAD_TICK45_BLOCK in str(item.dxf.name).upper()
            ]
            self.assertEqual(len(inserts), 2)
            expected_scale = 2.0 / (2.0 ** 0.5)
            for insert in inserts:
                self.assertAlmostEqual(float(insert.dxf.xscale), expected_scale, places=3)
            self.assertIn(CAD_TICK45_BLOCK, doc.blocks)
            tick_polys = [
                item for item in doc.blocks.get(CAD_TICK45_BLOCK) if item.dxftype() == "LWPOLYLINE"
            ]
            self.assertTrue(tick_polys)
            points = list(tick_polys[0].get_points("xy"))
            unit_len = (
                (points[1][0] - points[0][0]) ** 2 + (points[1][1] - points[0][1]) ** 2
            ) ** 0.5
            drawn_len = unit_len * expected_scale
            drawn_width = float(tick_polys[0].dxf.const_width) * expected_scale
            self.assertAlmostEqual(drawn_len, 2.0, places=3)
            self.assertAlmostEqual(drawn_width, 0.5, places=3)
            self.assertEqual(int(tick_polys[0].dxf.color), 4)
            mtexts = [item for item in doc.blocks.get(geometry) if item.dxftype() == "MTEXT"]
            self.assertTrue(mtexts)
            self.assertTrue(str(mtexts[0].text).upper().startswith("\\W0.7;"))
            style_name = str(mtexts[0].dxf.style)
            self.assertAlmostEqual(float(doc.styles.get(style_name).dxf.width), 0.7, places=3)
            inserts = [item.dxf.name.upper() for item in doc.blocks.get(geometry) if item.dxftype() == "INSERT"]
            self.assertFalse(any("CLOSEDFILLED" in name for name in inserts))

    def test_two_linear_ticks_keep_archtick(self) -> None:
        layers = [{"name": "0", "color": 7, "line_type": "CONTINUOUS"}]
        entities = [
            _point(0.0, 20.0),
            _point(50.0, 20.0),
            _point(100.0, 20.0),
            _line(0.0, 20.0, 50.0, 20.0),
            _line(50.0, 20.0, 100.0, 20.0),
            _line(0.0, 0.0, 0.0, 22.5),
            _line(50.0, 0.0, 50.0, 22.5),
            _line(100.0, 0.0, 100.0, 22.5),
            _text("50", 20.0, 24.0),
            _text("50", 70.0, 24.0),
            _line(0.0, 0.0, 100.0, 0.0, pen_color=3, color=3),
        ]
        _layers, output, stats = process_document(
            layers,
            entities,
            {},
            dimension_settings=_settings(tick_length="2", tick_width="0.5"),
        )
        self.assertEqual(stats["cad_linear_dimensions"], 2)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "two_ticks.dxf"
            write_entities_to_dxf(path, layers, output)
            doc = ezdxf.readfile(str(path))
            dims = list(doc.modelspace().query("DIMENSION"))
            self.assertEqual(len(dims), 2)
            for dim in dims:
                geometry = dim.dxf.geometry
                names = [
                    str(item.dxf.name).upper()
                    for item in doc.blocks.get(geometry)
                    if item.dxftype() == "INSERT"
                ]
                self.assertTrue(any(CAD_TICK45_BLOCK in name for name in names))
                self.assertFalse(any("CLOSEDFILLED" in name for name in names))
                self.assertFalse(any("ARROWHEAD" in name for name in names))

    def test_arrow_mode_writes_closed_filled_arrows(self) -> None:
        layers = [{"name": "0", "color": 7, "line_type": "CONTINUOUS"}]
        _layers, entities, stats = process_document(
            layers,
            _linear_sample(),
            {},
            dimension_settings=_settings(mode=MODE_ARROW, arrow_length="3"),
        )
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        dim = next(item for item in entities if item.get("type") == "CAD_DIMENSION")
        self.assertEqual(dim["mode"], MODE_ARROW)
        self.assertEqual(dim["dimblk"], CAD_ARROW_ARROW)
        self.assertEqual(dim["text"], "<>")
        self.assertAlmostEqual(float(dim["dimtsz"]), 0.0)
        self.assertAlmostEqual(float(dim["dimasz"]), 3.0)
        self.assertAlmostEqual(float(dim["arrow_angle"]), 5.0)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "arrow.dxf"
            write_entities_to_dxf(path, layers, entities)
            doc = ezdxf.readfile(str(path))
            dims = list(doc.modelspace().query("DIMENSION"))
            self.assertEqual(len(dims), 1)
            geometry = dims[0].dxf.geometry
            tick_polylines = []
            arrows = []
            for item in doc.blocks.get(geometry):
                if item.dxftype() == "LWPOLYLINE":
                    points = list(item.get_points("xy"))
                    if len(points) < 2:
                        continue
                    length = (
                        (points[1][0] - points[0][0]) ** 2
                        + (points[1][1] - points[0][1]) ** 2
                    ) ** 0.5
                    if 1.5 <= length <= 2.5:
                        tick_polylines.append(length)
                elif item.dxftype() == "INSERT" and CAD_ARROW_BLOCK in str(item.dxf.name).upper():
                    arrows.append(float(item.dxf.xscale))
            self.assertEqual(len(tick_polylines), 0)
            self.assertEqual(len(arrows), 2)
            for scale in arrows:
                self.assertAlmostEqual(scale, 3.0, places=3)
            self.assertIn(CAD_ARROW_BLOCK, doc.blocks)
            solids = [
                item for item in doc.blocks.get(CAD_ARROW_BLOCK) if item.dxftype() == "SOLID"
            ]
            self.assertTrue(solids)
            tip = solids[0].dxf.vtx0
            a = solids[0].dxf.vtx1
            b = solids[0].dxf.vtx2
            self.assertAlmostEqual(float(tip.x), 0.0, places=3)
            self.assertAlmostEqual(float(tip.y), 0.0, places=3)
            half = max(abs(float(a.y)), abs(float(b.y)))
            angle = math.degrees(math.atan(half / abs(float(a.x) or float(b.x) or 1.0)))
            self.assertAlmostEqual(angle, 5.0, places=3)
            self.assertEqual(int(solids[0].dxf.color), 4)
            self.assertEqual(str(dims[0].dxf.text), "<>")
            self.assertEqual(str(dims[0].dxf.dimstyle).upper(), CAD_DIMSTYLE_ARROW)
            self.assertFalse(any("CLOSEDFILLED" in str(item.dxf.name).upper() for item in doc.blocks.get(geometry) if item.dxftype() == "INSERT"))

    def test_dot_mode_writes_colored_disk_block(self) -> None:
        layers = [{"name": "0", "color": 7, "line_type": "CONTINUOUS"}]
        _layers, entities, stats = process_document(
            layers,
            _linear_sample(),
            {},
            dimension_settings=_settings(
                mode=MODE_DOT,
                dot_diameter="2",
                dot_color="1",
            ),
        )
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        dim = next(item for item in entities if item.get("type") == "CAD_DIMENSION")
        self.assertEqual(dim["mode"], MODE_DOT)
        self.assertEqual(dim["dimblk"], CAD_DOT_ARROW)
        self.assertAlmostEqual(float(dim["dimasz"]), 2.0)
        self.assertAlmostEqual(float(dim["dot_diameter"]), 2.0)
        self.assertEqual(int(dim["dot_color"]), 1)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "dot.dxf"
            write_entities_to_dxf(path, layers, entities)
            doc = ezdxf.readfile(str(path))
            dims = list(doc.modelspace().query("DIMENSION"))
            self.assertEqual(len(dims), 1)
            self.assertEqual(str(dims[0].dxf.dimstyle).upper(), CAD_DIMSTYLE_DOT)
            geometry = dims[0].dxf.geometry
            inserts = [
                float(item.dxf.xscale)
                for item in doc.blocks.get(geometry)
                if item.dxftype() == "INSERT" and CAD_DOT_BLOCK in str(item.dxf.name).upper()
            ]
            self.assertEqual(len(inserts), 2)
            for scale in inserts:
                self.assertAlmostEqual(scale, 2.0, places=3)
            self.assertIn(CAD_DOT_BLOCK, doc.blocks)
            polylines = [
                item
                for item in doc.blocks.get(CAD_DOT_BLOCK)
                if item.dxftype() == "LWPOLYLINE"
            ]
            self.assertTrue(polylines)
            self.assertEqual(int(polylines[0].dxf.color), 1)
            self.assertAlmostEqual(float(polylines[0].dxf.const_width), 0.5, places=3)

    def test_numeric_text_stays_associative_when_scale_differs(self) -> None:
        entities = _linear_sample()
        entities[5] = _text("1000", 48.0, 24.0)
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertEqual(dim["text"], "<>")
        self.assertAlmostEqual(float(dim["dimlfac"]), 10.0)

    def test_linear_without_extension_lines_still_rebuilds(self) -> None:
        entities = [
            _point(0.0, 20.0),
            _point(100.0, 20.0),
            _line(0.0, 20.0, 100.0, 20.0),
            _text("100", 48.0, 24.0),
            _line(0.0, 0.0, 100.0, 0.0, pen_color=3, color=3),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_detected"], 1)
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        self.assertEqual(stats["cad_linear_failed"], 0)
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertAlmostEqual(dim["p1"][0], 0.0)
        self.assertAlmostEqual(dim["p2"][0], 100.0)

    def test_linear_with_only_one_extension_rebuilds(self) -> None:
        entities = [
            _point(0.0, 20.0),
            _point(100.0, 20.0),
            _line(0.0, 20.0, 100.0, 20.0),
            _line(0.0, 0.0, 0.0, 22.5),
            _text("100", 48.0, 24.0),
            _line(0.0, 0.0, 100.0, 0.0, pen_color=3, color=3),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_detected"], 1)
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        self.assertEqual(stats["cad_linear_failed"], 0)

    def test_offset_linear_dims_ignore_foreign_extension(self) -> None:
        # 3000 and 200 sit on different dim lines. 200's right point lies on
        # 3000's long extension, which must not veto 200.
        entities = [
            _point(0.0, 0.0),
            _point(40.0, 0.0),
            _line(0.0, 0.0, 40.0, 0.0),
            _line(40.0, -2.5, 40.0, 37.5),
            _text("3000", 18.0, 1.0),
            _point(40.0, 23.0),
            _point(37.3333333333, 23.0),
            _line(40.0, 23.0, 37.3333333333, 23.0),
            _line(37.3333333333, 20.5, 37.3333333333, 37.5),
            _text("200", 36.0, 24.0),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_detected"], 2)
        self.assertEqual(stats["cad_linear_dimensions"], 2)
        self.assertEqual(stats["cad_linear_failed"], 0)
        dims = [item for item in output if item.get("type") == "CAD_DIMENSION"]
        self.assertEqual(len(dims), 2)
        displayed = sorted(
            round(abs(item["p1"][0] - item["p2"][0]) * float(item.get("dimlfac", 1.0)), 3)
            for item in dims
        )
        self.assertEqual(displayed, [200.0, 3000.0])
        for item in dims:
            self.assertLess(item["p1"][0], item["p2"][0])
            self.assertEqual(item["dimtad"], 1)


    def test_left_side_extension_keeps_horizontal_text_above(self) -> None:
        entities = [
            _point(0.0, 20.0),
            _point(40.0, 20.0),
            _line(0.0, 20.0, 40.0, 20.0),
            _line(0.0, 17.5, 0.0, 40.0),
            _text("3000", 18.0, 21.0),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertEqual(dim["dimtad"], 1)
        self.assertLess(dim["p1"][0], dim["p2"][0])
        layers = [{"name": "0", "color": 7, "line_type": "CONTINUOUS"}]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "dim_side.dxf"
            write_entities_to_dxf(path, layers, output)
            doc = ezdxf.readfile(str(path))
            cad_dim = list(doc.modelspace().query("DIMENSION"))[0]
            mtexts = [
                item
                for item in doc.blocks.get(cad_dim.dxf.geometry)
                if item.dxftype() == "MTEXT"
            ]
            self.assertTrue(mtexts)
            self.assertGreater(float(mtexts[0].dxf.insert.y), 20.0)

    def test_linear_text_below_dim_line_still_rebuilds(self) -> None:
        entities = [
            _point(0.0, 20.0),
            _point(100.0, 20.0),
            _line(0.0, 20.0, 100.0, 20.0),
            _text("100", 48.0, 16.0),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        self.assertEqual(stats["cad_linear_failed"], 0)
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertEqual(dim["dimtad"], 4)
        self.assertIsNone(dim.get("user_location"))

    def test_shifted_horizontal_text_keeps_jww_location(self) -> None:
        entities = _linear_sample()
        entities[5] = _text("100", 18.0, 24.0)
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        loc = dim.get("user_location")
        self.assertIsNotNone(loc)
        self.assertLess(float(loc[0]), 40.0)
        self.assertGreater(float(loc[1]), 20.0)
        layers = [{"name": "0", "color": 7, "line_type": "CONTINUOUS"}]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "shifted_h.dxf"
            write_entities_to_dxf(path, layers, output)
            doc = ezdxf.readfile(str(path))
            cad_dim = list(doc.modelspace().query("DIMENSION"))[0]
            self.assertEqual(int(cad_dim.dxf.dimtype) & 128, 128)
            self.assertEqual(int(cad_dim.override().get("dimtmove")), 2)
            self.assertAlmostEqual(float(cad_dim.dxf.text_midpoint.x), float(loc[0]), places=3)
            self.assertAlmostEqual(float(cad_dim.dxf.text_midpoint.y), float(loc[1]), places=3)
            mtexts = [
                item
                for item in doc.blocks.get(cad_dim.dxf.geometry)
                if item.dxftype() == "MTEXT"
            ]
            self.assertTrue(mtexts)
            self.assertAlmostEqual(float(mtexts[0].dxf.insert.x), float(loc[0]), places=1)
            self.assertGreater(float(mtexts[0].dxf.insert.y), 20.0)

    def test_shifted_vertical_text_keeps_jww_location(self) -> None:
        entities = [
            _point(20.0, 0.0),
            _point(20.0, 50.0),
            _line(20.0, 0.0, 20.0, 50.0),
            _line(0.0, 0.0, 22.5, 0.0),
            _line(0.0, 50.0, 22.5, 50.0),
            _text("500", 16.0, 8.0, height=3.5, rotation=90.0),
            _line(0.0, 0.0, 0.0, 50.0, pen_color=3, color=3),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        dim = next(item for item in output if item.get("type") == "CAD_DIMENSION")
        self.assertEqual(dim["dimtad"], 1)
        loc = dim.get("user_location")
        self.assertIsNotNone(loc)
        self.assertLess(float(loc[0]), 20.0)
        self.assertLess(float(loc[1]), 20.0)
        layers = [{"name": "0", "color": 7, "line_type": "CONTINUOUS"}]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "shifted_v.dxf"
            write_entities_to_dxf(path, layers, output)
            doc = ezdxf.readfile(str(path))
            cad_dim = list(doc.modelspace().query("DIMENSION"))[0]
            self.assertEqual(int(cad_dim.dxf.dimtype) & 128, 128)
            self.assertEqual(int(cad_dim.override().get("dimtmove")), 2)
            self.assertAlmostEqual(float(cad_dim.dxf.text_midpoint.y), float(loc[1]), places=3)
            self.assertLess(float(cad_dim.dxf.text_midpoint.x), 20.0)

    def test_nearby_dims_keep_midpoint_text_pairing(self) -> None:
        # The 100-long line must keep the "1000" sitting on its midpoint,
        # even though a neighbor "100" equals the line length.
        entities = [
            _point(0.0, 20.0),
            _point(100.0, 20.0),
            _point(200.0, 20.0),
            _line(0.0, 20.0, 100.0, 20.0),
            _line(100.0, 20.0, 200.0, 20.0),
            _line(0.0, 0.0, 0.0, 22.5),
            _line(100.0, 0.0, 100.0, 22.5),
            _line(200.0, 0.0, 200.0, 22.5),
            _text("1000", 48.0, 24.0),
            _text("100", 148.0, 24.0),
            _line(0.0, 0.0, 200.0, 0.0, pen_color=3, color=3),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_detected"], 2)
        self.assertEqual(stats["cad_linear_dimensions"], 2)
        self.assertEqual(stats["cad_linear_failed"], 0)
        dims = [item for item in output if item.get("type") == "CAD_DIMENSION"]
        self.assertEqual(len(dims), 2)
        left = next(item for item in dims if min(item["p1"][0], item["p2"][0]) < 50.0)
        right = next(item for item in dims if min(item["p1"][0], item["p2"][0]) >= 50.0)
        self.assertAlmostEqual(float(left.get("dimlfac", 1.0)), 10.0)
        self.assertAlmostEqual(float(right.get("dimlfac", 1.0)), 1.0)
        self.assertIsNone(left.get("user_location"))
        self.assertIsNone(right.get("user_location"))

    def test_offset_dim_does_not_steal_other_midpoint_text(self) -> None:
        entities = [
            _point(0.0, 0.0),
            _point(40.0, 0.0),
            _line(0.0, 0.0, 40.0, 0.0),
            _text("3000", 18.0, 1.0),
            _point(40.0, 23.0),
            _point(37.3333333333, 23.0),
            _line(40.0, 23.0, 37.3333333333, 23.0),
            _text("200", 36.0, 24.0),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_dimensions"], 2)
        dims = [item for item in output if item.get("type") == "CAD_DIMENSION"]
        displayed = sorted(
            round(abs(item["p1"][0] - item["p2"][0]) * float(item.get("dimlfac", 1.0)), 3)
            for item in dims
        )
        self.assertEqual(displayed, [200.0, 3000.0])

    def test_collinear_linear_dims_share_point_and_extension(self) -> None:
        entities = [
            _point(0.0, 20.0),
            _point(50.0, 20.0),
            _point(100.0, 20.0),
            _line(0.0, 20.0, 50.0, 20.0),
            _line(50.0, 20.0, 100.0, 20.0),
            _line(0.0, 0.0, 0.0, 22.5),
            _line(50.0, 0.0, 50.0, 22.5),
            _line(100.0, 0.0, 100.0, 22.5),
            _text("50", 20.0, 24.0),
            _text("50", 70.0, 24.0),
            _line(0.0, 0.0, 100.0, 0.0, pen_color=3, color=3),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_detected"], 2)
        self.assertEqual(stats["cad_linear_dimensions"], 2)
        self.assertEqual(stats["cad_linear_failed"], 0)
        self.assertEqual(sum(1 for item in output if item.get("type") == "CAD_DIMENSION"), 2)

    def test_incomplete_linear_without_text_is_not_detected(self) -> None:
        entities = [
            _point(0.0, 20.0),
            _point(100.0, 20.0),
            _line(0.0, 20.0, 100.0, 20.0),
        ]
        output, stats = rebuild_cad_dimensions(entities, _settings())
        self.assertEqual(stats["cad_linear_detected"], 0)
        self.assertEqual(stats["cad_linear_failed"], 0)
        self.assertEqual(stats["cad_linear_dimensions"], 0)
        self.assertEqual(len(output), 3)

    def test_decimal_dimension_uses_point_separator(self) -> None:
        entities = [
            _point(0.0, 20.0),
            _point(12.5, 20.0),
            _line(0.0, 20.0, 12.5, 20.0),
            _line(0.0, 0.0, 0.0, 22.5),
            _line(12.5, 0.0, 12.5, 22.5),
            _text("12.5", 4.0, 24.0),
            _line(0.0, 0.0, 12.5, 0.0, pen_color=3, color=3),
        ]
        layers = [{"name": "0", "color": 7, "line_type": "CONTINUOUS"}]
        _layers, output, stats = process_document(
            layers,
            entities,
            {},
            dimension_settings=_settings(),
        )
        self.assertEqual(stats["cad_linear_dimensions"], 1)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "decimal.dxf"
            write_entities_to_dxf(path, layers, output)
            doc = ezdxf.readfile(str(path))
            dim = list(doc.modelspace().query("DIMENSION"))[0]
            self.assertEqual(int(dim.override().get("dimdsep")), DIM_DECIMAL_SEPARATOR)
            geometry = dim.dxf.geometry
            texts = []
            for item in doc.blocks.get(geometry):
                if item.dxftype() == "MTEXT":
                    texts.append(str(item.text))
            joined = "\n".join(texts)
            self.assertIn("12.5", joined)
            self.assertNotIn("12,5", joined)


if __name__ == "__main__":
    unittest.main()
