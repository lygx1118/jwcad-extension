from __future__ import annotations

import unittest
from pathlib import Path

from jww_to_dwg.dwg_split_settings import DwgSplitSettings
from jww_to_dwg.pdf_print_settings import PdfPrintSettings
from jww_to_dwg.pdf_printer import (
    _combined_pdf_name_for_group,
    _combined_pdf_page_bookmark,
    _try_combined_pdf_name_from_values,
    _try_pdf_name_from_values,
    group_dwgs_for_combined_pdf,
    pdf_filename_from_split_tags,
)


class PdfNamingTests(unittest.TestCase):
    def test_pdf_filename_matches_split_dwg_rules(self) -> None:
        settings = DwgSplitSettings(
            selected_naming_tags=["图号", "版本号"],
            naming_separator="-",
        )
        name = pdf_filename_from_split_tags(
            settings,
            {"图号": "231MH10-H2-5-1", "版本号": "B"},
        )
        self.assertEqual(name, "231MH10-H2-5-1-B.pdf")

    def test_try_pdf_name_skips_empty_tags(self) -> None:
        settings = DwgSplitSettings(selected_naming_tags=["图号"])
        self.assertIsNone(_try_pdf_name_from_values(settings, {"图号": ""}))
        self.assertEqual(
            _try_pdf_name_from_values(settings, {"图号": "A-101"}),
            "A-101.pdf",
        )

    def test_combined_name_uses_fixed_filename(self) -> None:
        settings = DwgSplitSettings(selected_naming_tags=["图号"])
        name = _combined_pdf_name_for_group(
            Path(r"D:\job"),
            [Path(r"D:\job\Dwg\136C-8H-5-6.dwg")],
            split_settings=settings,
            templates=None,
            match_tolerance=2.0,
            oda_exe=None,
            oda_version="ACAD2018",
            hide_oda_ui=True,
            source_stem="00",
            print_settings=PdfPrintSettings(
                combined_name_mode="fixed",
                combined_output_name="整套图",
            ),
        )
        self.assertEqual(name, "整套图.pdf")

    def test_combined_name_uses_suite_drawing_number(self) -> None:
        settings = DwgSplitSettings(
            selected_naming_tags=["图号", "版本号"],
            naming_separator="-",
        )
        name = _try_combined_pdf_name_from_values(
            settings,
            [
                {"图号": "136C-8H-5-6", "版本号": "A"},
                {"图号": "136C-8H-5-7", "版本号": "A"},
            ],
        )
        self.assertEqual(name, "136C-8H-5-A.pdf")
        self.assertEqual(
            _try_combined_pdf_name_from_values(
                settings,
                [{"图号": "136C-8H-5-6", "版本号": "B"}],
            ),
            "136C-8H-5-B.pdf",
        )

    def test_combined_page_bookmark_is_sheet_drawing_number(self) -> None:
        self.assertEqual(
            _combined_pdf_page_bookmark(
                {"图号": "136C-8H-5-6", "版本号": "A", "图名": "平面图"},
                "136C-8H-5-6-A",
            ),
            "136C-8H-5-6",
        )
        self.assertEqual(
            _combined_pdf_page_bookmark({"图号": ""}, "sheet-a"),
            "sheet-a",
        )
        self.assertEqual(
            _combined_pdf_page_bookmark(
                {},
                "中冶北方正门钢结构_11J3-H2-2-2",
                naming_tags=["图名", "图号"],
                separator="_",
            ),
            "11J3-H2-2-2",
        )

    def test_single_pdf_keeps_full_drawing_number(self) -> None:
        settings = DwgSplitSettings(selected_naming_tags=["图号"])
        self.assertEqual(
            _try_pdf_name_from_values(settings, {"图号": "136C-8H-5-6"}),
            "136C-8H-5-6.pdf",
        )

    def test_combined_name_prefers_split_stem_over_jww_source(self) -> None:
        settings = DwgSplitSettings(selected_naming_tags=["图号", "版本号"])
        name = _combined_pdf_name_for_group(
            Path(r"D:\job"),
            [Path(r"D:\job\Dwg\231MH10-H2-5-1-B.dwg")],
            split_settings=settings,
            templates=None,
            match_tolerance=2.0,
            oda_exe=None,
            oda_version="ACAD2018",
            hide_oda_ui=True,
            source_stem="00",
        )
        self.assertEqual(name, "231MH10-H2-5-1-B.pdf")

    def test_combined_name_does_not_use_jww_stem_when_dwg_exists(self) -> None:
        settings = DwgSplitSettings(selected_naming_tags=["图号"])
        name = _combined_pdf_name_for_group(
            Path(r"D:\job"),
            [Path(r"D:\job\Dwg\sheet-a.dwg")],
            split_settings=settings,
            templates=None,
            match_tolerance=2.0,
            oda_exe=None,
            oda_version="ACAD2018",
            hide_oda_ui=True,
            source_stem="00",
        )
        self.assertEqual(name, "sheet-a.pdf")

    def test_combined_pdf_group_sorts_drawing_number_numerically(self) -> None:
        folder = Path(r"D:\job\Dwg")
        grouped = group_dwgs_for_combined_pdf(
            [
                folder / "231MH10-H2-5-10.dwg",
                folder / "231MH10-H2-5-1.dwg",
                folder / "231MH10-H2-5-2.dwg",
            ]
        )
        names = [path.name for path in grouped[Path(r"D:\job")]]
        self.assertEqual(
            names,
            [
                "231MH10-H2-5-1.dwg",
                "231MH10-H2-5-2.dwg",
                "231MH10-H2-5-10.dwg",
            ],
        )


if __name__ == "__main__":
    unittest.main()
