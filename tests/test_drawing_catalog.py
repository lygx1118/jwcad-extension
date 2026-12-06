from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import ezdxf

from jww_to_dwg.cad_dwg_ops import CatalogRow, write_catalog_csv
from jww_to_dwg.drawing_catalog import (
    CatalogText,
    catalog_field_value,
    catalog_header_key,
    catalog_stamp_values,
    column_text_x,
    detect_catalog_table,
    format_catalog_a1,
    is_catalog_frame_name,
    normalize_catalog_header,
    pick_catalog_template,
    write_catalog_drawing_dxf,
)
from jww_to_dwg.dwg_splitter import FrameUnit
from jww_to_dwg.titleblock import CadFrameTemplate, TempFrameRect


def _row(**kwargs: object) -> CatalogRow:
    values = {
        "图号": "258C2-H2-34-54",
        "图名": "电梯柱平面图",
        "版本": "B",
        "客户名称": "甲公司",
        "项目名称": "马城铁矿",
        "子项名称": "1号充填站结构施工图",
        "比例": "1:100",
        "日期": "2026.07",
    }
    values.update({str(key): str(value) for key, value in kwargs.items()})
    return CatalogRow(
        source=Path("src.dwg"),
        filename="a.dwg",
        values=values,
        width=841.0,
        height=594.0,
        drawing_number=str(values.get("图号") or ""),
        drawing_name=str(values.get("图名") or ""),
    )


class DrawingCatalogTests(unittest.TestCase):
    def test_normalize_and_map_headers(self) -> None:
        self.assertEqual(normalize_catalog_header("图  纸  名  称"), "图纸名称")
        self.assertEqual(catalog_header_key("折合A1"), "a1")
        self.assertEqual(catalog_header_key("版本号"), "revision")
        self.assertTrue(is_catalog_frame_name(Path(r"D:\tk\a3-图纸目录.dwg")))
        self.assertFalse(is_catalog_frame_name(Path(r"D:\tk\a1.dwg")))

    def test_detect_two_tables_like_a3_catalog(self) -> None:
        texts = [
            CatalogText(27.8, 286.8, 3.5, "序"),
            CatalogText(27.8, 282.8, 3.5, "号"),
            CatalogText(55.9, 285.1, 4.8, "图  纸  名  称"),
            CatalogText(126.8, 285.1, 4.8, "图  号"),
            CatalogText(155.2, 287.2, 3.0, "图纸"),
            CatalogText(155.2, 283.2, 3.0, "张数"),
            CatalogText(164.1, 286.0, 3.3, "折合A1"),
            CatalogText(176.8, 286.1, 3.3, "版本"),
            CatalogText(190.4, 285.1, 4.8, "备 注"),
            CatalogText(237.8, 286.8, 3.5, "序"),
            CatalogText(237.8, 282.8, 3.5, "号"),
            CatalogText(265.9, 285.1, 4.8, "图  纸  名  称"),
            CatalogText(336.8, 285.1, 4.8, "图  号"),
            CatalogText(27.6, 273.5, 2.0, "30"),
            CatalogText(27.6, 266.5, 2.0, "31"),
            CatalogText(238.3, 273.5, 2.0, "1"),
            CatalogText(238.3, 266.5, 2.0, "2"),
            CatalogText(236.0, 50.5, 3.0, "客户名称"),
            CatalogText(365.8, 22.4, 3.0, "比例"),
            CatalogText(365.8, 15.4, 3.0, "日期"),
        ]
        layout = detect_catalog_table(texts)
        self.assertIsNotNone(layout)
        assert layout is not None
        self.assertEqual(layout.slot_count, 4)
        keys = [col.key for col in layout.tables[0].columns]
        self.assertIn("index", keys)
        self.assertIn("name", keys)
        self.assertIn("number", keys)
        self.assertIn("a1", keys)
        self.assertIn("revision", keys)
        self.assertNotIn("customer", keys)
        self.assertNotIn("scale", keys)
        self.assertNotIn("date", keys)

    def test_a1_and_stamp_follow_sample_sheet(self) -> None:
        self.assertEqual(format_catalog_a1(1), "1.0")
        self.assertEqual(format_catalog_a1(0.25), "0.25")
        self.assertEqual(format_catalog_a1(9.75), "9.75")
        self.assertAlmostEqual(column_text_x("name", 243.0, 321.0, 266.0), 248.0)
        self.assertAlmostEqual(column_text_x("number", 321.0, 362.0, 337.0), 323.0)
        self.assertAlmostEqual(column_text_x("pages", 362.0, 373.0, 365.0), 366.0)
        self.assertAlmostEqual(column_text_x("a1", 373.0, 384.0, 374.0), 374.0)
        self.assertAlmostEqual(column_text_x("revision", 384.0, 395.0, 387.0), 388.0)
        stamp = catalog_stamp_values([_row(), _row(**{"图号": "258C2-H2-34-55", "图名": "剖面图"})], None)
        self.assertEqual(stamp["图名"], "图纸目录")
        self.assertEqual(stamp["图号"], "258C2-H2-34-1")
        self.assertEqual(stamp["比例"], "1:1")
        self.assertEqual(stamp["子项名称"], "1号充填站结构施工图")
        self.assertEqual(stamp["项目名称"], "马城铁矿")

    def test_field_values_match_screenshot_columns(self) -> None:
        row = _row()
        self.assertEqual(catalog_field_value(row, "index", 3), "3")
        self.assertEqual(catalog_field_value(row, "name", 3), "电梯柱平面图")
        self.assertEqual(catalog_field_value(row, "number", 3), "258C2-H2-34-54")
        self.assertEqual(catalog_field_value(row, "revision", 3), "B")
        self.assertEqual(catalog_field_value(row, "a1", 3), "1.0")
        self.assertEqual(catalog_field_value(row, "pages", 3), "1")
        self.assertEqual(catalog_field_value(row, "customer", 3), "甲公司")
        self.assertEqual(catalog_field_value(row, "project", 3), "马城铁矿")
        self.assertEqual(catalog_field_value(row, "subitem", 3), "1号充填站结构施工图")
        self.assertEqual(catalog_field_value(row, "scale", 3), "1:100")
        self.assertEqual(catalog_field_value(row, "date", 3), "2026.07")

    def test_pick_prefers_filename_with_catalog_mark(self) -> None:
        a1 = CadFrameTemplate(Path("a1.dwg"), Path("a1.dxf"), 0, 0, 841, 594)
        catalog = CadFrameTemplate(Path("a3-图纸目录.dwg"), Path("a3.dxf"), 0, 0, 420, 297)
        picked = pick_catalog_template([a1, catalog])
        self.assertIsNotNone(picked)
        assert picked is not None
        self.assertEqual(picked.source_path.name, "a3-图纸目录.dwg")

    def test_fallback_dxf_uses_screenshot_headers(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "图纸目录.dxf"
            write_catalog_drawing_dxf(path, [_row()])
            text = path.read_text(encoding="utf-8", errors="ignore")
            self.assertIn("图纸名称", text)
            self.assertIn("版本号", text)
            self.assertIn("折合A1", text)
            self.assertIn("客户名称", text)
            self.assertIn("电梯柱平面图", text)
            self.assertNotIn("转换", text)

    def test_fill_cells_on_external_catalog_table(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            frame_dxf = Path(raw) / "a3-图纸目录.dxf"
            doc = ezdxf.new(dxfversion="AC1024")
            msp = doc.modelspace()
            msp.add_lwpolyline([(0, 0), (420, 0), (420, 297), (0, 297)], close=True)
            msp.add_text("序", dxfattribs={"insert": (28.0, 287.0), "height": 3.5})
            msp.add_text("号", dxfattribs={"insert": (28.0, 283.0), "height": 3.5})
            msp.add_text("图纸名称", dxfattribs={"insert": (56.0, 285.0), "height": 4.0})
            msp.add_text("图号", dxfattribs={"insert": (127.0, 285.0), "height": 4.0})
            msp.add_text("1", dxfattribs={"insert": (28.0, 273.5), "height": 2.0})
            msp.add_text("2", dxfattribs={"insert": (28.0, 266.5), "height": 2.0})
            msp.add_text("3", dxfattribs={"insert": (28.0, 259.5), "height": 2.0})
            doc.saveas(str(frame_dxf))
            template = CadFrameTemplate(
                source_path=Path("a3-图纸目录.dwg"),
                dxf_path=frame_dxf,
                min_x=0.0,
                min_y=0.0,
                width=420.0,
                height=297.0,
            )
            out = Path(raw) / "out.dxf"
            write_catalog_drawing_dxf(
                out,
                [_row(), _row(**{"图号": "258C2-H2-34-55", "图名": "剖面图"})],
                templates=[template],
            )
            text = out.read_text(encoding="utf-8", errors="ignore")
            self.assertIn("电梯柱平面图", text)
            self.assertIn("剖面图", text)
            self.assertIn("258C2-H2-34-54", text)
            self.assertIn("258C2-H2-34-55", text)
            self.assertIn("图纸目录", text)
            self.assertIn("合计：", text)

    def test_csv_fallback_headers(self) -> None:
        frame = FrameUnit(
            rect=TempFrameRect(0, 0, 841, 594),
            template=CadFrameTemplate(Path("a1.dwg"), Path("a1.dxf"), 0, 0, 841, 594),
        )
        from jww_to_dwg.cad_dwg_ops import catalog_rows_from_frames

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
            self.assertIn("图纸名称", text)
            self.assertIn("平面", text)
            self.assertIn("A-1", text)
            self.assertIn("A-1-B.dwg", text)


if __name__ == "__main__":
    unittest.main()
