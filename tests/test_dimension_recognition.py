import unittest

from jww_to_dwg.dimension_arrows import apply_dimension_marks
from jww_to_dwg.dimension_settings import (
    MODE_DOT,
    MODE_TICK45,
    DimensionSettings,
    validate_dimension_settings,
)


def _sample_linear_dimension_entities() -> list[dict]:
    return [
        {"type": "POINT", "x": 0.0, "y": 0.0, "pen_color": 5},
        {"type": "POINT", "x": 100.0, "y": 0.0, "pen_color": 5},
        {
            "type": "LINE",
            "x1": 0.0,
            "y1": 0.0,
            "x2": 100.0,
            "y2": 0.0,
            "pen_color": 1,
            "pen_style": 1,
            "jww_layer": 1,
            "layer": "0",
            "color": 4,
        },
    ]


class DimensionRecognitionTests(unittest.TestCase):
    def test_endpoint_must_be_point_entity(self) -> None:
        settings = DimensionSettings(
            mode=MODE_TICK45,
            line_lc="1",
            line_lt="1",
            point_pt="5",
        )
        entities = [
            {"type": "CIRCLE", "center_x": 0.0, "center_y": 0.0, "radius": 1.0, "pen_color": 5},
            {"type": "POINT", "x": 100.0, "y": 0.0, "pen_color": 5},
            {
                "type": "LINE",
                "x1": 0.0,
                "y1": 0.0,
                "x2": 100.0,
                "y2": 0.0,
                "pen_color": 1,
                "pen_style": 1,
                "layer": "0",
                "color": 4,
            },
        ]
        _output, stats = apply_dimension_marks(entities, settings)
        self.assertEqual(stats["dimension_lines"], 0)

    def test_filters_match_typical_dimension_style(self) -> None:
        settings = DimensionSettings(
            mode=MODE_TICK45,
            line_ly="1",
            line_lc="1",
            line_lt="1",
            point_pt="5",
        )
        _output, stats = apply_dimension_marks(_sample_linear_dimension_entities(), settings)
        self.assertEqual(stats["dimension_lines"], 1)
        self.assertEqual(stats["ticks_added"], 2)
        self.assertEqual(stats["pink_markers_removed"], 2)

    def test_empty_filters_do_not_restrict_line_attrs(self) -> None:
        settings = DimensionSettings(mode=MODE_TICK45, point_pt="5")
        _output, stats = apply_dimension_marks(_sample_linear_dimension_entities(), settings)
        self.assertEqual(stats["dimension_lines"], 1)

    def test_line_lc_filter_excludes_non_matching_line(self) -> None:
        settings = DimensionSettings(mode=MODE_TICK45, line_lc="3", point_pt="5")
        _output, stats = apply_dimension_marks(_sample_linear_dimension_entities(), settings)
        self.assertEqual(stats["dimension_lines"], 0)

    def test_validate_optional_filters(self) -> None:
        validate_dimension_settings(
            DimensionSettings(line_ly="1", line_lc="1", line_lt="1", point_pt="5")
        )
        with self.assertRaises(ValueError):
            validate_dimension_settings(DimensionSettings(line_lc="10"))
        validate_dimension_settings(DimensionSettings(text_cn="cn3"))
        with self.assertRaises(ValueError):
            validate_dimension_settings(DimensionSettings(text_cn="20"))

    def test_dot_mode_uses_diameter_and_color(self) -> None:
        settings = DimensionSettings(
            mode=MODE_DOT,
            line_lc="1",
            line_lt="1",
            point_pt="5",
            dot_diameter="2.5",
            dot_color="1",
        )
        output, stats = apply_dimension_marks(
            _sample_linear_dimension_entities(), settings
        )
        self.assertEqual(stats["dimension_lines"], 1)
        self.assertEqual(stats["dots_added"], 2)
        disks = [item for item in output if item.get("type") == "SOLID_DISK"]
        self.assertEqual(len(disks), 2)
        for disk in disks:
            self.assertAlmostEqual(float(disk["diameter"]), 2.5)
            self.assertEqual(int(disk["color"]), 1)

    def test_dot_mode_rejects_empty_diameter(self) -> None:
        with self.assertRaises(ValueError):
            validate_dimension_settings(
                DimensionSettings(mode=MODE_DOT, dot_diameter="", dot_color="4")
            )


if __name__ == "__main__":
    unittest.main()
