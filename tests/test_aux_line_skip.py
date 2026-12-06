from __future__ import annotations

import unittest

from jww_to_dwg.geometry_settings import (
    LineCircleArcSettings,
    LineColorMapping,
    apply_line_circle_arc_settings,
)


def _settings(*, aux: str, solid: str = "0") -> LineCircleArcSettings:
    return LineCircleArcSettings(
        line_color_mappings=[
            LineColorMapping(
                jww_color=str(index),
                cad_color="7",
                line_width=solid,
                aux_line_width=aux,
            )
            for index in range(1, 10)
        ]
    )


class AuxLineSkipTests(unittest.TestCase):
    def test_lt9_with_color_is_skipped(self) -> None:
        entities = [
            {
                "type": "LINE",
                "x1": 0,
                "y1": 0,
                "x2": 10,
                "y2": 0,
                "pen_color": 6,
                "pen_style": 9,
                "line_type": "DOT2",
            }
        ]
        kept, stats = apply_line_circle_arc_settings(entities, _settings(aux="-1"))
        self.assertEqual(kept, [])
        self.assertEqual(stats["line_removed"], 1)

    def test_dot2_without_pen_color_skipped_when_all_aux_are_minus_one(self) -> None:
        entities = [
            {
                "type": "LINE",
                "x1": 0,
                "y1": 0,
                "x2": 10,
                "y2": 0,
                "line_type": "DOT2",
            }
        ]
        kept, stats = apply_line_circle_arc_settings(entities, _settings(aux="-1"))
        self.assertEqual(kept, [])
        self.assertEqual(stats["line_removed"], 1)

    def test_dot2_without_pen_color_kept_when_aux_still_converts(self) -> None:
        entities = [
            {
                "type": "LINE",
                "x1": 0,
                "y1": 0,
                "x2": 10,
                "y2": 0,
                "line_type": "DOT2",
            }
        ]
        kept, stats = apply_line_circle_arc_settings(entities, _settings(aux="0.18"))
        self.assertEqual(len(kept), 1)
        self.assertEqual(stats["line_removed"], 0)

    def test_solid_without_pen_color_still_converts(self) -> None:
        entities = [
            {
                "type": "LINE",
                "x1": 0,
                "y1": 0,
                "x2": 10,
                "y2": 0,
                "line_type": "CONTINUOUS",
            }
        ]
        kept, stats = apply_line_circle_arc_settings(entities, _settings(aux="-1"))
        self.assertEqual(len(kept), 1)
        self.assertEqual(stats["line_removed"], 0)


if __name__ == "__main__":
    unittest.main()
