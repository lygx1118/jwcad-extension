import math
import unittest
from collections import defaultdict
from pathlib import Path

from ezjww import read_document

from jww_to_dwg.jww_reader import (
    _arc_endpoint,
    _circle_solid_points,
    _circle_solid_sample_span,
    _circle_solid_to_curves,
    _cloud_join_arc,
    _cloud_run_to_curves,
    _restore_circle_solid_curves,
)


TEMPLATE = {"layer": "0", "color": 1}
ROOT = Path(__file__).resolve().parents[1]
TEST_JWW = ROOT / "Test.jww"
SAMPLE_JWW = ROOT / "01.jww"


def _jww_ellipse_point(raw: dict, angle: float) -> tuple[float, float]:
    center_x = float(raw["center_x"])
    center_y = float(raw["center_y"])
    radius = abs(float(raw["radius"]))
    flatness = abs(float(raw.get("flatness", 1.0) or 1.0)) or 1.0
    tilt = float(raw.get("tilt_angle", 0.0) or 0.0)
    local_x = radius * math.cos(angle)
    local_y = radius * flatness * math.sin(angle)
    return (
        center_x + local_x * math.cos(tilt) - local_y * math.sin(tilt),
        center_y + local_x * math.sin(tilt) + local_y * math.cos(tilt),
    )


def _grouped_solids(path: Path) -> dict[tuple[float, float], list[dict]]:
    document = read_document(str(path))
    groups: dict[tuple[float, float], list[dict]] = defaultdict(list)
    for entity in document.get("entities", []):
        if str(entity.get("type", "")).upper() != "CIRCLE_SOLID":
            continue
        key = (round(float(entity["radius"]), 6), round(float(entity["flatness"]), 6))
        groups[key].append(entity)
    return groups


class JwwCloudArcTests(unittest.TestCase):
    def test_circle_solid_cloud_is_split_into_open_arcs(self) -> None:
        raw = {
            "type": "CIRCLE_SOLID",
            "center_x": 10.0,
            "center_y": 20.0,
            "radius": 30.0,
            "flatness": 0.75,
            "tilt_angle": 0.0,
            "start_angle": 0.0,
            "arc_angle": math.pi,
        }
        curves = _circle_solid_to_curves(raw, TEMPLATE)
        self.assertGreater(len(curves), 1)
        self.assertTrue(all(item["type"] == "ARC" for item in curves))
        self.assertTrue(all(float(item["radius"]) > 0.0 for item in curves))

    def test_horizontal_ellipse_keeps_jww_start_sweep(self) -> None:
        start, sweep, flatness = 0.4, 2.7, 0.75
        span_start, span_end = _circle_solid_sample_span(start, sweep, flatness)
        self.assertAlmostEqual(span_start, start)
        self.assertAlmostEqual(span_end, start + sweep)

    def test_vertical_ellipse_keeps_stored_sweep_after_axis_swap(self) -> None:
        start, sweep, flatness = 3.5, 1.7, 1.2
        span_start, span_end = _circle_solid_sample_span(start, sweep, flatness)
        self.assertAlmostEqual(span_start, start - math.pi / 2.0)
        self.assertAlmostEqual(span_end, start + sweep - math.pi / 2.0)
        self.assertAlmostEqual(span_end - span_start, sweep)

    def test_vertical_sample_matches_unswapped_jww_ellipse(self) -> None:
        raw = {
            "center_x": 10.0,
            "center_y": -20.0,
            "radius": 40.0,
            "flatness": 1.25,
            "tilt_angle": 0.0,
            "start_angle": 1.2,
            "arc_angle": 1.7,
        }
        start = float(raw["start_angle"])
        sweep = float(raw["arc_angle"])
        span_start, span_end = _circle_solid_sample_span(start, sweep, raw["flatness"])
        sampled = _circle_solid_points(raw, span_start, span_end, 8)
        assert sampled is not None
        expected_start = _jww_ellipse_point(raw, start)
        expected_end = _jww_ellipse_point(raw, start + sweep)
        self.assertAlmostEqual(sampled[0][0], expected_start[0], places=6)
        self.assertAlmostEqual(sampled[0][1], expected_start[1], places=6)
        self.assertAlmostEqual(sampled[-1][0], expected_end[0], places=6)
        self.assertAlmostEqual(sampled[-1][1], expected_end[1], places=6)

    def test_vertical_clouds_chain_with_outward_lobes(self) -> None:
        for source in (TEST_JWW, SAMPLE_JWW):
            if not source.is_file():
                continue
            found_vertical = False
            for (radius, flatness), solids in _grouped_solids(source).items():
                if flatness <= 1.0:
                    continue
                found_vertical = True
                centroid_x = sum(item["center_x"] for item in solids) / len(solids)
                centroid_y = sum(item["center_y"] for item in solids) / len(solids)
                lobe_curves = _cloud_run_to_curves(solids, [TEMPLATE] * len(solids))
                gaps = []
                bulges = []
                for previous_arcs, current_arcs in zip(lobe_curves, lobe_curves[1:] + lobe_curves[:1]):
                    self.assertGreater(len(previous_arcs), 1)
                    gap = math.dist(
                        _arc_endpoint(previous_arcs[-1], "end_angle"),
                        _arc_endpoint(current_arcs[0], "start_angle"),
                    )
                    gaps.append(gap)
                    mid = previous_arcs[len(previous_arcs) // 2]
                    start_deg = float(mid["start_angle"])
                    end_deg = float(mid["end_angle"])
                    mid_rad = math.radians(start_deg + ((end_deg - start_deg) % 360.0) / 2.0)
                    mid_point = (
                        float(mid["center_x"]) + abs(float(mid["radius"])) * math.cos(mid_rad),
                        float(mid["center_y"]) + abs(float(mid["radius"])) * math.sin(mid_rad),
                    )
                    first = _arc_endpoint(previous_arcs[0], "start_angle")
                    last = _arc_endpoint(previous_arcs[-1], "end_angle")
                    mid_dist = math.hypot(mid_point[0] - centroid_x, mid_point[1] - centroid_y)
                    end_dist = 0.5 * (
                        math.hypot(first[0] - centroid_x, first[1] - centroid_y)
                        + math.hypot(last[0] - centroid_x, last[1] - centroid_y)
                    )
                    bulges.append(mid_dist - end_dist)
                self.assertLess(max(gaps), 2.0, msg=f"{source.name} r,f=({radius}, {flatness})")
                self.assertGreater(
                    sum(bulges) / len(bulges),
                    0.0,
                    msg=f"{source.name} r,f=({radius}, {flatness})",
                )
            self.assertTrue(found_vertical, msg=source.name)

    def test_restore_replaces_vertical_cloud_polygons(self) -> None:
        groups = _grouped_solids(TEST_JWW)
        vertical = next(solids for (_radius, flatness), solids in groups.items() if flatness > 1.0)
        polygons = [{"type": "FILLED_POLYGON", "layer": "0", "color": 1} for _ in vertical]
        restored = _restore_circle_solid_curves(polygons, vertical)
        self.assertGreater(restored, 0)
        arcs = [entity for entity in polygons if entity.get("type") == "ARC"]
        self.assertGreaterEqual(len(arcs), len(vertical) * 4)


if __name__ == "__main__":
    unittest.main()
