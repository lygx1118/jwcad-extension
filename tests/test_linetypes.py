from __future__ import annotations

import unittest

from jww_to_dwg.dxf_writer import cad_linetype_for_jww_pen_style


class JwwLinetypeMappingTests(unittest.TestCase):
    def test_ying_five_jww_linetypes(self) -> None:
        self.assertEqual(cad_linetype_for_jww_pen_style(1), "CONTINUOUS")
        self.assertEqual(cad_linetype_for_jww_pen_style(4), "DASHED")
        self.assertEqual(cad_linetype_for_jww_pen_style(6), "CENTER")
        self.assertEqual(cad_linetype_for_jww_pen_style(5), "CENTER2")
        self.assertEqual(cad_linetype_for_jww_pen_style(8), "PHANTOM")

    def test_zero_is_solid_like_lt1(self) -> None:
        self.assertEqual(cad_linetype_for_jww_pen_style(0), "CONTINUOUS")


if __name__ == "__main__":
    unittest.main()
