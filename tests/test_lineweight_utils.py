import unittest

from jww_to_dwg.lineweight_utils import (
    HAIRLINE_DXF_LINEWEIGHT,
    entity_width_mm,
    is_default_dxf_lineweight,
    mm_width_to_dxf_lineweight,
)
from ezdxf.lldxf.const import LINEWEIGHT_BYLAYER


class LineweightUtilsTests(unittest.TestCase):
    def test_hairline_mapping(self) -> None:
        self.assertEqual(mm_width_to_dxf_lineweight(0.0), HAIRLINE_DXF_LINEWEIGHT)
        self.assertEqual(mm_width_to_dxf_lineweight(0.3), 30)
        self.assertEqual(HAIRLINE_DXF_LINEWEIGHT, 0)

    def test_entity_width_prefers_constant_width(self) -> None:
        entity = {"line_width_mm": 0.0, "constant_width": 0.3}
        self.assertEqual(entity_width_mm(entity), 0.3)

    def test_default_lineweight_detection(self) -> None:
        self.assertTrue(is_default_dxf_lineweight(LINEWEIGHT_BYLAYER))
        self.assertTrue(is_default_dxf_lineweight(25))
        self.assertFalse(is_default_dxf_lineweight(30))


if __name__ == "__main__":
    unittest.main()
