from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from jww_to_dwg.dwg_split_settings import (
    build_split_filename,
    sanitize_filename_part,
    validate_dwg_split_settings,
    DwgSplitSettings,
)
from jww_to_dwg.dwg_splitter import _allocate_output_path


class DwgSplitSettingsTests(unittest.TestCase):
    def test_build_filename_from_two_tags(self) -> None:
        name = build_split_filename(
            ["图号", "版本"],
            {"图号": "A-101", "版本": "B"},
            "-",
        )
        self.assertEqual(name, "A-101-B.dwg")

    def test_build_filename_without_separator(self) -> None:
        name = build_split_filename(
            ["图号", "版本"],
            {"图号": "A101", "版本": "01"},
            "",
        )
        self.assertEqual(name, "A10101.dwg")

    def test_build_filename_skips_empty_tag_values(self) -> None:
        name = build_split_filename(
            ["图号", "版本"],
            {"图号": "A101", "版本": ""},
            "-",
        )
        self.assertEqual(name, "A101.dwg")

    def test_sanitize_filename_part(self) -> None:
        self.assertEqual(sanitize_filename_part('A/B:C'), "A_B_C")

    def test_validate_requires_selected_tags(self) -> None:
        settings = DwgSplitSettings(all_naming_tags=["图号"], selected_naming_tags=[])
        with self.assertRaises(ValueError):
            validate_dwg_split_settings(settings)

    def test_validate_rejects_missing_values(self) -> None:
        settings = DwgSplitSettings(
            all_naming_tags=["图号"],
            selected_naming_tags=["图号"],
        )
        with self.assertRaises(ValueError):
            build_split_filename(["图号"], {}, "-")

    def test_allocate_keeps_same_batch_names_distinct_when_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            reserved: set[str] = set()
            first = _allocate_output_path(
                folder, "子项_258C2-H2-34.dwg", overwrite=True, reserved=reserved
            )
            second = _allocate_output_path(
                folder, "子项_258C2-H2-34.dwg", overwrite=True, reserved=reserved
            )
            self.assertEqual(first.name, "子项_258C2-H2-34.dwg")
            self.assertEqual(second.name, "子项_258C2-H2-34-(1).dwg")


if __name__ == "__main__":
    unittest.main()
