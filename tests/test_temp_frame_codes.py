from __future__ import annotations

import unittest

from jww_to_dwg.titleblock import detect_temp_frame_rects
from jww_to_dwg.titleblock_settings import (
    TitleblockSettings,
    describe_temp_frame_filter,
    parse_jww_index_set,
    parse_jww_pen_set,
    validate_titleblock_settings,
)


def _raw_line(*, lg: int, ly: int, lc: int, lt: int, x1: float, y1: float, x2: float, y2: float) -> dict:
    return {
        "type": "LINE",
        "base": {
            "layer_group": lg,
            "layer": ly,
            "pen_color": lc,
            "pen_style": lt,
        },
        "line": {
            "start_x": x1,
            "start_y": y1,
            "end_x": x2,
            "end_y": y2,
        },
    }


def _rect_lines(*, lg: int, ly: int, width: float = 841.0, height: float = 594.0) -> list[dict]:
    return [
        _raw_line(lg=lg, ly=ly, lc=2, lt=9, x1=0, y1=0, x2=width, y2=0),
        _raw_line(lg=lg, ly=ly, lc=2, lt=9, x1=0, y1=height, x2=width, y2=height),
        _raw_line(lg=lg, ly=ly, lc=2, lt=9, x1=0, y1=0, x2=0, y2=height),
        _raw_line(lg=lg, ly=ly, lc=2, lt=9, x1=width, y1=0, x2=width, y2=height),
    ]


class TempFrameCodeTests(unittest.TestCase):
    def test_ly_comma_means_either_layer(self) -> None:
        values = parse_jww_index_set("0,2", label="ly", maximum=15)
        self.assertEqual(values, frozenset({0, 2}))
        values = parse_jww_index_set("0，2", label="ly", maximum=15)
        self.assertEqual(values, frozenset({0, 2}))

    def test_lg_hex_and_pen_list(self) -> None:
        self.assertEqual(parse_jww_index_set("f", label="lg", maximum=15), frozenset({15}))
        self.assertEqual(parse_jww_pen_set("2,3", label="lc"), frozenset({2, 3}))

    def test_detects_f0_when_ly_is_0_and_2(self) -> None:
        settings = TitleblockSettings(enabled=True, lg="f", ly="0,2", lc="2", lt="9")
        entities = _rect_lines(lg=15, ly=0)
        rects, count = detect_temp_frame_rects([], settings, raw_entities=entities)
        self.assertEqual(count, 4)
        self.assertEqual(len(rects), 1)
        self.assertAlmostEqual(rects[0].width, 841.0)
        self.assertAlmostEqual(rects[0].height, 594.0)

    def test_single_ly_2_skips_f0_rect(self) -> None:
        settings = TitleblockSettings(enabled=True, lg="f", ly="2", lc="2", lt="9")
        entities = _rect_lines(lg=15, ly=0)
        rects, count = detect_temp_frame_rects([], settings, raw_entities=entities)
        self.assertEqual(count, 0)
        self.assertEqual(rects, [])

    def test_describe_lists_both_layers(self) -> None:
        settings = TitleblockSettings(lg="f", ly="0,2", lc="2", lt="9")
        text = describe_temp_frame_filter(settings)
        self.assertIn("15-0", text)
        self.assertIn("15-2", text)
        self.assertIn("ly=0,2", text)

    def test_split_top_bottom_still_forms_a3(self) -> None:
        settings = TitleblockSettings(enabled=True, lg="f", ly="0,2", lc="2", lt="9")
        entities = [
            _raw_line(lg=15, ly=0, lc=2, lt=9, x1=0, y1=0, x2=210, y2=0),
            _raw_line(lg=15, ly=0, lc=2, lt=9, x1=210, y1=0, x2=420, y2=0),
            _raw_line(lg=15, ly=0, lc=2, lt=9, x1=0, y1=297, x2=210, y2=297),
            _raw_line(lg=15, ly=0, lc=2, lt=9, x1=210, y1=297, x2=420, y2=297),
            _raw_line(lg=15, ly=0, lc=2, lt=9, x1=0, y1=0, x2=0, y2=297),
            _raw_line(lg=15, ly=0, lc=2, lt=9, x1=420, y1=0, x2=420, y2=297),
        ]
        rects, count = detect_temp_frame_rects([], settings, raw_entities=entities)
        self.assertEqual(count, 6)
        self.assertEqual(len(rects), 1)
        self.assertAlmostEqual(rects[0].width, 420.0)
        self.assertAlmostEqual(rects[0].height, 297.0)

    def test_two_a4_with_middle_keep_two_sheets(self) -> None:
        settings = TitleblockSettings(enabled=True, lg="f", ly="0", lc="2", lt="9")
        entities = _rect_lines(lg=15, ly=0, width=210.0, height=297.0)
        entities.extend(
            [
                _raw_line(lg=15, ly=0, lc=2, lt=9, x1=210, y1=0, x2=420, y2=0),
                _raw_line(lg=15, ly=0, lc=2, lt=9, x1=210, y1=297, x2=420, y2=297),
                _raw_line(lg=15, ly=0, lc=2, lt=9, x1=210, y1=0, x2=210, y2=297),
                _raw_line(lg=15, ly=0, lc=2, lt=9, x1=420, y1=0, x2=420, y2=297),
            ]
        )
        rects, count = detect_temp_frame_rects([], settings, raw_entities=entities)
        self.assertEqual(count, 8)
        self.assertEqual(len(rects), 2)
        sizes = sorted((round(rect.width), round(rect.height)) for rect in rects)
        self.assertEqual(sizes, [(210, 297), (210, 297)])

    def test_validate_accepts_comma_ly(self) -> None:
        settings = TitleblockSettings(
            enabled=True,
            lg="f",
            ly="0,2",
            lc="2",
            lt="9",
            frame_files=["a1.dwg"],
        )
        validate_titleblock_settings(settings)


if __name__ == "__main__":
    unittest.main()
