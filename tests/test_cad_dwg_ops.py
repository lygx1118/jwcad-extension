from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jww_to_dwg.cad_dwg_ops import (
    allocate_catalog_paths,
    catalog_rows_from_frames,
    detect_cad_frame_units,
    templates_from_stored_sizes,
    write_catalog_csv,
    write_catalog_dxf,
)
from jww_to_dwg.oda_converter import (
    DwgCadCompat,
    dwg_too_new_for_cad,
    max_dwg_format_for_cad_version,
    read_dwg_format_code,
)
from jww_to_dwg.dwg_merge_settings import DwgMergeSettings
from jww_to_dwg.dwg_split_settings import DWG_ENGINE_CAD, DWG_ENGINE_ODA, DwgSplitSettings
from jww_to_dwg.dwg_splitter import FrameUnit
from jww_to_dwg.titleblock import CadFrameTemplate, TempFrameRect
from jww_to_dwg.titleblock_settings import TitleblockSettings


class _FakeSpace:
    def __init__(self, items: list[object]) -> None:
        self._items = items

    @property
    def Count(self) -> int:
        return len(self._items)

    def Item(self, index: int) -> object:
        return self._items[index]


class _FakeDoc:
    def __init__(self, items: list[object]) -> None:
        self.ModelSpace = _FakeSpace(items)


class _FakeInsert:
    def __init__(self, handle: str, min_xy: tuple[float, float], max_xy: tuple[float, float]) -> None:
        self.ObjectName = "AcDbBlockReference"
        self.Handle = handle
        self._min = min_xy
        self._max = max_xy

    def GetBoundingBox(self):
        return (self._min[0], self._min[1], 0.0), (self._max[0], self._max[1], 0.0)


class CadDwgOpsTests(unittest.TestCase):
    def test_templates_from_stored_sizes(self) -> None:
        settings = TitleblockSettings(
            frame_files=[r"C:\frames\a1.dwg", r"C:\frames\a3.dwg"],
            frame_file_sizes={
                r"C:\frames\a1.dwg": {"width": "841", "height": "594"},
            },
        )
        templates = templates_from_stored_sizes(settings)
        self.assertEqual(len(templates), 1)
        self.assertAlmostEqual(templates[0].width, 841.0)
        self.assertAlmostEqual(templates[0].height, 594.0)

    def test_detect_insert_by_frame_size(self) -> None:
        template = CadFrameTemplate(
            source_path=Path("a1.dwg"),
            dxf_path=Path("a1.dxf"),
            min_x=0.0,
            min_y=0.0,
            width=841.0,
            height=594.0,
        )
        doc = _FakeDoc(
            [
                _FakeInsert("A1", (0.0, 0.0), (841.0, 594.0)),
                _FakeInsert("A2", (0.0, 0.0), (100.0, 80.0)),
            ]
        )
        units = detect_cad_frame_units(doc, [template], 2.0)
        self.assertEqual(len(units), 1)
        self.assertEqual(units[0].anchor_handle, "A1")
        self.assertAlmostEqual(units[0].rect.width, 841.0)

    def test_catalog_includes_drawing_list_sheet_sorted_by_number(self) -> None:
        template = CadFrameTemplate(
            source_path=Path("a3.dwg"),
            dxf_path=Path("a3.dxf"),
            min_x=0.0,
            min_y=0.0,
            width=420.0,
            height=297.0,
        )
        frames = [
            FrameUnit(rect=TempFrameRect(0, 0, 420, 297), template=template, anchor_handle="1"),
            FrameUnit(rect=TempFrameRect(430, 0, 850, 297), template=template, anchor_handle="2"),
        ]
        values = [
            {"图号": "S-10", "图名": "基础平面"},
            {"图号": "S-1", "图名": "结构图纸目录"},
        ]
        rows = catalog_rows_from_frames(Path("src.dwg"), frames, values, ["S-10.dwg", "目录.dwg"])
        self.assertEqual(len(rows), 2)
        self.assertEqual([row.drawing_number for row in rows], ["S-1", "S-10"])
        self.assertEqual(rows[0].drawing_name, "结构图纸目录")

    def test_write_catalog_csv(self) -> None:
        template = CadFrameTemplate(
            source_path=Path("a1.dwg"),
            dxf_path=Path("a1.dxf"),
            min_x=0.0,
            min_y=0.0,
            width=841.0,
            height=594.0,
        )
        frame = FrameUnit(rect=TempFrameRect(0, 0, 841, 594), template=template)
        rows = catalog_rows_from_frames(
            Path("book.dwg"),
            [frame],
            [{"图号": "A-1", "图名": "平面", "版本号": "B"}],
            ["A-1-B.dwg"],
        )
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "图纸目录.csv"
            write_catalog_csv(path, rows, ["图号", "图名", "版本号"])
            text = path.read_text(encoding="utf-8-sig")
            self.assertIn("A-1", text)
            self.assertIn("平面", text)
            self.assertNotIn("文件名", text.splitlines()[0])

    def test_write_catalog_dxf_has_table_text_not_frame(self) -> None:
        template = CadFrameTemplate(
            source_path=Path("a1.dwg"),
            dxf_path=Path("a1.dxf"),
            min_x=0.0,
            min_y=0.0,
            width=841.0,
            height=594.0,
        )
        frame = FrameUnit(rect=TempFrameRect(0, 0, 841, 594), template=template)
        rows = catalog_rows_from_frames(
            Path("book.dwg"),
            [frame],
            [{"图号": "A-1", "图名": "平面"}],
            ["A-1.dwg"],
        )
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "图纸目录.dxf"
            write_catalog_dxf(path, rows)
            text = path.read_text(encoding="utf-8", errors="ignore")
            self.assertTrue(path.is_file())
            self.assertIn("A-1", text)
            self.assertNotIn("INSERT", text)

    def test_allocate_catalog_paths_avoids_existing(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            folder = Path(raw)
            (folder / "图纸目录.csv").write_text("x", encoding="utf-8")
            csv_path, dwg_path = allocate_catalog_paths(folder, overwrite=False)
            self.assertEqual(csv_path.name, "图纸目录-(1).csv")
            self.assertEqual(dwg_path.name, "图纸目录-(1).dwg")
            suite_csv, suite_dwg = allocate_catalog_paths(
                folder, overwrite=True, stem="图纸目录-125C-2H-10"
            )
            self.assertEqual(suite_csv.name, "图纸目录-125C-2H-10.csv")
            self.assertEqual(suite_dwg.name, "图纸目录-125C-2H-10.dwg")

    def test_engine_roundtrip(self) -> None:
        split = DwgSplitSettings.from_dict({"engine": "cad", "write_catalog": False, "cad_application": "浩辰 CAD"})
        self.assertEqual(split.normalized_engine(), DWG_ENGINE_CAD)
        self.assertTrue(split.uses_cad_engine())
        self.assertFalse(split.to_dict()["write_catalog"])
        merge = DwgMergeSettings.from_dict({"engine": "oda"})
        self.assertEqual(merge.normalized_engine(), DWG_ENGINE_ODA)
        self.assertFalse(merge.uses_cad_engine())

    def test_autocad_2014_cannot_open_2018_dwg(self) -> None:
        self.assertEqual(max_dwg_format_for_cad_version("19.1s (LMS Tech)"), "AC1027")
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "a0.dwg"
            path.write_bytes(b"AC1032" + b"\x00" * 20)
            self.assertEqual(read_dwg_format_code(path), "AC1032")
            self.assertTrue(dwg_too_new_for_cad(path, "19.1s (LMS Tech)"))
            self.assertFalse(dwg_too_new_for_cad(path, "22.0"))
            compat = DwgCadCompat(oda_exe=None)
            with patch("jww_to_dwg.oda_converter.find_oda_executable", return_value=None):
                with self.assertRaises(RuntimeError) as raised:
                    compat.path_for(path, "19.1s (LMS Tech)")
            self.assertIn("AutoCAD 2018", str(raised.exception))
            self.assertIn("AC1027", str(raised.exception))
            compat.close()


if __name__ == "__main__":
    unittest.main()
