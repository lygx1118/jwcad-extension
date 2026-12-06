from __future__ import annotations

import math
import unittest
from pathlib import Path

from ezjww import readfile

from jww_to_dwg.geometry_settings import _should_keep_resolved_arc
from jww_to_dwg.jww_reader import (
    _arc_dxf_span_degrees_from_raw,
    jww_raw_arc_to_dxf_span_degrees,
    load_jww_document,
)


def _arc_at(path: Path, center_x: float, center_y: float, radius: float) -> dict:
    for entity in readfile(path).jww_document.get("entities", []):
        if str(entity.get("type", "")).upper() != "ARC":
            continue
        if (
            abs(float(entity["center_x"]) - center_x) < 1.0
            and abs(float(entity["center_y"]) - center_y) < 1.0
            and abs(float(entity["radius"]) - radius) < 0.1
        ):
            return entity
    raise AssertionError(f"arc not found at ({center_x}, {center_y}) r={radius}")


def _span_for(entity: dict) -> tuple[float, float]:
    return jww_raw_arc_to_dxf_span_degrees(
        float(entity["start_angle"]),
        float(entity["arc_angle"]),
        tilt_rad=float(entity.get("tilt_angle", 0.0) or 0.0),
        center_x=float(entity["center_x"]),
        center_y=float(entity["center_y"]),
    )


def _quads(start_deg: float, end_deg: float) -> str:
    start = float(start_deg) % 360.0
    end = float(end_deg) % 360.0
    if end < start:
        end += 360.0
    occupied: set[str] = set()
    for fraction in (0.05, 0.25, 0.5, 0.75, 0.95):
        angle = (start + (end - start) * fraction) % 360.0
        if angle < 90.0:
            occupied.add("Q1")
        elif angle < 180.0:
            occupied.add("Q2")
        elif angle < 270.0:
            occupied.add("Q3")
        else:
            occupied.add("Q4")
    return "".join(sorted(occupied))


class ArcAngleConversionTests(unittest.TestCase):
    def test_01_jww_applies_90_deg_tilt(self) -> None:
        start_rad = math.radians(107.18944806868778)
        arc_rad = math.radians(55.7075141531101)
        tilt_rad = math.radians(90.0)
        ez_span = _arc_dxf_span_degrees_from_raw(start_rad, arc_rad)
        dxf_span = jww_raw_arc_to_dxf_span_degrees(start_rad, arc_rad, tilt_rad=tilt_rad)
        self.assertAlmostEqual(ez_span[0], 107.18944806868778)
        self.assertAlmostEqual(ez_span[1], 162.89696222179788)
        self.assertAlmostEqual(dxf_span[0], 197.18944806868778)
        self.assertAlmostEqual(dxf_span[1], 252.89696222179788)
        self.assertEqual(_quads(*dxf_span), "Q3")

    def test_row1_col2_zero_tilt_keeps_ezjww_span(self) -> None:
        path = Path(__file__).resolve().parents[1] / "00.jww"
        entity = _arc_at(path, 490.0, -160.6, 45.83942050119291)
        ez_span = _arc_dxf_span_degrees_from_raw(
            float(entity["start_angle"]),
            float(entity["arc_angle"]),
        )
        self.assertAlmostEqual(float(entity.get("tilt_angle", 0.0) or 0.0), 0.0)
        self.assertEqual(_span_for(entity), ez_span)
        self.assertEqual(_quads(*ez_span), "Q2")

    def test_row1_col3_bottom_arcs_keep_ezjww_span(self) -> None:
        path = Path(__file__).resolve().parents[1] / "00.jww"
        inner = _arc_at(path, 659.0, -160.6, 26.27958915319291)
        outer = _arc_at(path, 659.0, -160.6, 36.05950482719291)
        self.assertIn("Q3", _quads(*_span_for(inner)))
        self.assertIn("Q4", _quads(*_span_for(inner)))
        self.assertEqual(_quads(*_span_for(outer)), "Q3")

    def test_row2_col2_tilt_puts_arcs_on_bottom(self) -> None:
        path = Path(__file__).resolve().parents[1] / "00.jww"
        inner = _arc_at(path, 497.5, -367.7, 26.27958915319291)
        outer = _arc_at(path, 497.5, -367.7, 36.05950482719291)
        self.assertAlmostEqual(math.degrees(float(inner["tilt_angle"])), 90.0)
        inner_span = _span_for(inner)
        outer_span = _span_for(outer)
        self.assertEqual(_quads(*inner_span), "Q3Q4")
        self.assertEqual(_quads(*outer_span), "Q4")

    def test_row2_col3_tilt_puts_arcs_on_right(self) -> None:
        path = Path(__file__).resolve().parents[1] / "00.jww"
        inner = _arc_at(path, 667.0, -367.7, 26.27958915319291)
        self.assertAlmostEqual(math.degrees(float(inner["tilt_angle"])), 90.0)
        occupied = _quads(*_span_for(inner))
        self.assertIn("Q4", occupied)
        self.assertIn("Q1", occupied)

    def test_row3_col4_zero_tilt_stays_in_q1(self) -> None:
        path = Path(__file__).resolve().parents[1] / "00.jww"
        entity = _arc_at(path, 832.0, -588.6, 26.27958915319291)
        self.assertAlmostEqual(float(entity.get("tilt_angle", 0.0) or 0.0), 0.0)
        self.assertEqual(_quads(*_span_for(entity)), "Q1")

    def test_row3_col2_zero_tilt_keeps_ezjww_span(self) -> None:
        path = Path(__file__).resolve().parents[1] / "00.jww"
        entity = _arc_at(path, 490.0, -588.6, 36.05950482719291)
        ez_span = _arc_dxf_span_degrees_from_raw(
            float(entity["start_angle"]),
            float(entity["arc_angle"]),
        )
        self.assertEqual(_span_for(entity), ez_span)

    def test_00_jww_keeps_all_arcs(self) -> None:
        path = Path(__file__).resolve().parents[1] / "00.jww"
        if not path.is_file():
            self.skipTest("00.jww fixture is not available")
        document = load_jww_document(path)
        arc_entities = [
            entity
            for entity in document.entities
            if str(entity.get("type", "")).upper() == "ARC"
        ]
        raw_arcs = [
            entity
            for entity in readfile(path).jww_document.get("entities", [])
            if str(entity.get("type", "")).upper() == "ARC"
        ]
        self.assertEqual(len(arc_entities), len(raw_arcs))
        dedup_best: dict[tuple[float, float, float, float, float], float] = {}
        kept = 0
        for entity in arc_entities:
            start_deg = float(entity["start_angle"])
            end_deg = float(entity["end_angle"])
            if _should_keep_resolved_arc(entity, start_deg, end_deg, dedup_best):
                kept += 1
        self.assertEqual(kept, len(raw_arcs))

        loaded = {
            (
                round(float(entity["center_x"]), 1),
                round(float(entity["center_y"]), 1),
                round(float(entity["radius"]), 1),
            ): entity
            for entity in arc_entities
        }
        for raw in raw_arcs:
            key = (
                round(float(raw["center_x"]), 1),
                round(float(raw["center_y"]), 1),
                round(float(raw["radius"]), 1),
            )
            converted = loaded[key]
            expected = _span_for(raw)
            self.assertAlmostEqual(float(converted["start_angle"]), expected[0], places=5)
            self.assertAlmostEqual(float(converted["end_angle"]), expected[1], places=5)


if __name__ == "__main__":
    unittest.main()
