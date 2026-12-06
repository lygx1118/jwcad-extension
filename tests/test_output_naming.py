from __future__ import annotations

import unittest

from jww_to_dwg.output_naming import (
    SAMPLE_SHEET_NUMBER,
    SAMPLE_SUITE_NUMBER,
    describe_overwrite_results,
    drawing_number_from_named_stem,
    numbered_copy_name,
    preview_named_file,
    sample_sheet_values,
    sample_suite_values,
)


class OutputNamingTests(unittest.TestCase):
    def test_sheet_keeps_last_segment(self) -> None:
        tags = ["图号", "版本号"]
        self.assertEqual(sample_sheet_values(tags)["图号"], SAMPLE_SHEET_NUMBER)
        self.assertEqual(
            preview_named_file(tags, "-", suite=False, extension=".dwg"),
            "136C-8H-5-6-A.dwg",
        )
        self.assertEqual(
            preview_named_file(tags, "-", suite=False, extension=".pdf"),
            "136C-8H-5-6-A.pdf",
        )

    def test_suite_drops_last_segment(self) -> None:
        tags = ["图号", "版本号"]
        self.assertEqual(sample_suite_values(tags)["图号"], SAMPLE_SUITE_NUMBER)
        self.assertEqual(
            preview_named_file(tags, "-", suite=True, extension=".dwg"),
            "136C-8H-5-A.dwg",
        )
        self.assertEqual(
            preview_named_file(tags, "-", suite=True, extension=".pdf"),
            "136C-8H-5-A.pdf",
        )

    def test_empty_tags_prompt(self) -> None:
        self.assertIn("勾选", preview_named_file([], "-", suite=False, extension=".dwg"))

    def test_drawing_number_from_named_stem(self) -> None:
        self.assertEqual(
            drawing_number_from_named_stem(
                "中冶北方正门钢结构_11J3-H2-2-2",
                ["图名", "图号"],
                "_",
            ),
            "11J3-H2-2-2",
        )
        self.assertEqual(
            drawing_number_from_named_stem("11J3-H2-2-1", ["图号"], "-"),
            "11J3-H2-2-1",
        )

    def test_numbered_copy_uses_parentheses(self) -> None:
        self.assertEqual(numbered_copy_name("合成.pdf", 1), "合成-(1).pdf")
        self.assertEqual(numbered_copy_name("合成.pdf", 2), "合成-(2).pdf")

    def test_overwrite_results_show_both_outcomes(self) -> None:
        text = describe_overwrite_results("合成.pdf")
        self.assertIn("覆盖同名：合成.pdf", text)
        self.assertIn("合成-(1).pdf", text)
        self.assertIn("不覆盖同名", text)


if __name__ == "__main__":
    unittest.main()
