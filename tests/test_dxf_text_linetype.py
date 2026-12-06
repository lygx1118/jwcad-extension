import tempfile
import unittest
from pathlib import Path

import ezdxf

from jww_to_dwg.dxf_writer import write_entities_to_dxf


class DxfTextLinetypeTests(unittest.TestCase):
    def test_jww_text_does_not_inherit_pen_style_linetype(self) -> None:
        entities = [
            {
                "type": "TEXT",
                "layer": "0",
                "pen_style": 4,
                "content": "α3-800型踏步板",
                "x": 0.0,
                "y": 0.0,
                "height": 3.5,
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "text.dxf"
            write_entities_to_dxf(path, [], entities)
            doc = ezdxf.readfile(str(path))
            text = doc.modelspace().query("TEXT")[0]
            self.assertEqual(str(text.dxf.linetype).upper(), "BYLAYER")


if __name__ == "__main__":
    unittest.main()
