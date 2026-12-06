from __future__ import annotations

import unittest

from jww_to_dwg.text_encoding import repair_jww_simplified_chinese


class TextEncodingGreekTests(unittest.TestCase):
    def test_beta_in_angle_range_is_kept(self) -> None:
        source = "15_<=β<=60_"
        self.assertEqual(repair_jww_simplified_chinese(source), source)

    def test_phi_prefix_is_kept(self) -> None:
        source = "φ420"
        self.assertEqual(repair_jww_simplified_chinese(source), source)

    def test_alpha_and_mu_are_kept(self) -> None:
        self.assertEqual(repair_jww_simplified_chinese("α=0.3"), "α=0.3")
        self.assertEqual(repair_jww_simplified_chinese("μ=0.3"), "μ=0.3")

    def test_halfwidth_katakana_misread_of_beta_roundtrips(self) -> None:
        # GBK β (A6C2) mis-decoded as CP932 becomes ｦﾞ.
        wrong = b"\xa6\xc2".decode("cp932", errors="replace")
        self.assertEqual(repair_jww_simplified_chinese(wrong), "β")


if __name__ == "__main__":
    unittest.main()
