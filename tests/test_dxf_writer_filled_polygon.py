import tempfile
import unittest
from pathlib import Path

import ezdxf

from jww_to_dwg.dxf_writer import write_entities_to_dxf


class FilledPolygonDxfTests(unittest.TestCase):
    def test_filled_polygon_keeps_boundary_until_cloud_geometry_is_available(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "filled.dxf"
            stats = write_entities_to_dxf(
                output,
                [],
                [
                    {
                        "type": "FILLED_POLYGON",
                        "layer": "0",
                        "color": 1,
                        "line_width_mm": 1.0,
                        "points": [
                            {"x": 0.0, "y": 0.0},
                            {"x": 10.0, "y": 0.0},
                            {"x": 10.0, "y": 3.0},
                            {"x": 0.0, "y": 3.0},
                        ],
                    }
                ],
            )
            self.assertEqual(stats, {"written": 1, "skipped": 0})
            doc = ezdxf.readfile(output)
            entities = list(doc.modelspace())
            self.assertEqual([entity.dxftype() for entity in entities], ["LWPOLYLINE"])
            self.assertTrue(entities[0].closed)
            self.assertEqual(len(entities[0]), 4)


if __name__ == "__main__":
    unittest.main()
