from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from jww_to_dwg.cad_dwg_ops import CatalogRow
from jww_to_dwg.catalog_writer import (
    CATALOG_BODY_COLOR,
    CATALOG_BODY_WIDTH,
    CATALOG_BODY_Y_SHIFT,
    catalog_body_entries,
    catalog_stamp_values,
    fallback_catalog_headers,
    fill_catalog_template_dxf,
    catalog_headers_from_dxf,
    catalog_suite_stem,
    find_catalog_frame_path,
    format_catalog_a1,
    group_catalog_rows_by_suite,
    layout_from_dxf_block,
    pick_catalog_block,
    sort_catalog_rows,
    write_catalog_csv,
    write_fallback_catalog_dxf,
)


class CatalogWriterTests(unittest.TestCase):
    def test_find_catalog_frame_prefers_sheet_index(self) -> None:
        files = [
            r"C:\frames\a1.dwg",
            r"C:\frames\a3-总图纸目录.dwg",
            r"C:\frames\a3-图纸目录.dwg",
        ]
        path = find_catalog_frame_path(files)
        self.assertIsNotNone(path)
        self.assertEqual(path.name, "a3-图纸目录.dwg")

    def test_find_catalog_frame_none_without_name(self) -> None:
        self.assertIsNone(find_catalog_frame_path([r"C:\frames\a1.dwg", r"C:\frames\a3.dwg"]))

    def test_fallback_headers_match_sheet_table(self) -> None:
        headers = fallback_catalog_headers(["图号", "版本号", "客户名称", "比例"])
        self.assertEqual(
            headers,
            ["序号", "图纸名称", "图号", "版本号", "折合A1", "客户名称", "比例"],
        )

    def test_stamp_values_from_majority(self) -> None:
        rows = [
            CatalogRow(
                source=Path("a.dwg"),
                filename="a.dwg",
                values={
                    "客户名称": "中冶北方工程技术有限公司",
                    "项目名称": "装修改造工程",
                    "子项名称": "正门钢结构",
                    "版本号": "A",
                    "比例": "1:1",
                    "日期": "2026.08",
                },
                width=841.0,
                height=594.0,
                drawing_number="1113-H2-2-2",
                drawing_name="钢结构说明",
            ),
            CatalogRow(
                source=Path("a.dwg"),
                filename="b.dwg",
                values={
                    "客户名称": "中冶北方工程技术有限公司",
                    "项目名称": "装修改造工程",
                    "子项名称": "正门钢结构",
                    "版本号": "A",
                    "比例": "1:1",
                },
                width=420.0,
                height=297.0,
                drawing_number="1113-H2-2-3",
                drawing_name="钢桁架立面图",
            ),
        ]
        stamp = catalog_stamp_values(rows, when=date(2026, 11, 30))
        self.assertEqual(stamp["图名"], "图纸目录")
        self.assertEqual(stamp["图号"], "1113-H2-2-1")
        self.assertEqual(stamp["日期"], "2026.11")
        self.assertEqual(stamp["客户名称"], "中冶北方工程技术有限公司")

    def test_csv_uses_sheet_columns(self) -> None:
        row = CatalogRow(
            source=Path("book.dwg"),
            filename="A-1.dwg",
            values={"版本号": "A", "客户名称": "甲公司", "比例": "1:1", "日期": "2026.8"},
            width=841.0,
            height=594.0,
            drawing_number="A-1",
            drawing_name="平面",
        )
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "图纸目录.csv"
            write_catalog_csv(path, [row], ["图号", "图名", "客户名称", "比例", "日期"])
            text = path.read_text(encoding="utf-8-sig")
            self.assertIn("图纸名称", text)
            self.assertIn("折合A1", text)
            self.assertIn("客户名称", text)
            self.assertIn("平面", text)
            self.assertNotIn("文件名", text.splitlines()[0])
            self.assertIn("1", text.splitlines()[1])

    def test_fallback_dxf_has_sheet_headers(self) -> None:
        row = CatalogRow(
            source=Path("book.dwg"),
            filename="A-1.dwg",
            values={"版本号": "B"},
            width=841.0,
            height=594.0,
            drawing_number="A-1",
            drawing_name="平面",
        )
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "图纸目录.dxf"
            write_fallback_catalog_dxf(path, [row], ["图号"])
            text = path.read_text(encoding="utf-8", errors="ignore")
            self.assertIn("图纸名称", text)
            self.assertIn("折合A1", text)
            self.assertIn("A-1", text)
            self.assertNotIn("INSERT", text)

    def test_template_csv_headers_match_catalog_dwg(self) -> None:
        source = Path(r"D:\Soft\Code\Ai_Test\TakeTK\图框文件-国内\dxf\a3-图纸目录.dxf")
        if not source.is_file():
            self.skipTest("sample catalog DXF not available")
        headers = catalog_headers_from_dxf(source)
        self.assertIn("图纸名称", headers)
        self.assertIn("图号", headers)
        self.assertNotIn("客户名称", headers)
        row = CatalogRow(
            source=Path("book.dwg"),
            filename="a.dwg",
            values={"版本号": "A", "客户名称": "甲公司"},
            width=841.0,
            height=594.0,
            drawing_number="1113-H2-2-2",
            drawing_name="钢结构说明",
        )
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "图纸目录.csv"
            write_catalog_csv(path, [row], headers=headers, include_total=True)
            lines = path.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(lines[0], ",".join(headers))
            self.assertIn("钢结构说明", lines[1])
            self.assertNotIn("甲公司", path.read_text(encoding="utf-8-sig"))
            self.assertIn("合计：", lines[-1])

    def test_fill_real_catalog_template_if_present(self) -> None:
        source = Path(r"D:\Soft\Code\Ai_Test\TakeTK\图框文件-国内\dxf\a3-图纸目录.dxf")
        if not source.is_file():
            self.skipTest("sample catalog DXF not available")
        import ezdxf

        doc = ezdxf.readfile(source)
        block = pick_catalog_block(doc)
        self.assertIsNotNone(block)
        layout = layout_from_dxf_block(block)
        self.assertGreaterEqual(len(layout.slots), 20)
        fields = {col.field for col in layout.ordered_slots()[0].columns}
        self.assertIn("图纸名称", fields)
        self.assertIn("图号", fields)
        self.assertIn("折合A1", fields)
        row = CatalogRow(
            source=Path("book.dwg"),
            filename="S-02.dwg",
            values={"版本号": "A", "客户名称": "测试客户"},
            width=841.0,
            height=594.0,
            drawing_number="1113-H2-2-2",
            drawing_name="钢结构说明",
        )
        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw) / "filled.dxf"
            written = fill_catalog_template_dxf(source, out, [row])
            self.assertGreater(written, 0)
            text = out.read_text(encoding="utf-8", errors="ignore")
            self.assertIn("钢结构说明", text)
            self.assertIn("1113-H2-2-2", text)
            filled = ezdxf.readfile(out)
            names = [
                entity
                for entity in filled.modelspace().query("TEXT")
                if str(entity.dxf.text) == "钢结构说明"
            ]
            self.assertTrue(names)
            sample = names[0]
            self.assertAlmostEqual(float(sample.dxf.height), 5.0)
            self.assertAlmostEqual(float(sample.dxf.width), CATALOG_BODY_WIDTH)
            style_name = str(sample.dxf.style or "")
            self.assertTrue(style_name)
            numbers = [
                entity
                for entity in filled.modelspace().query("TEXT")
                if str(entity.dxf.text) == "1113-H2-2-2"
            ]
            self.assertTrue(numbers)
            self.assertAlmostEqual(float(numbers[0].dxf.height), 3.5)
            self.assertEqual(int(sample.dxf.color), CATALOG_BODY_COLOR)
            self.assertEqual(int(numbers[0].dxf.color), CATALOG_BODY_COLOR)
            number_attr = None
            for insert in filled.modelspace().query("INSERT"):
                for attrib in insert.attribs:
                    if str(attrib.dxf.tag or "") == "图号":
                        number_attr = attrib
                        break
            self.assertIsNotNone(number_attr)
            self.assertIn("1113-H2-2", str(number_attr.dxf.text))
            self.assertEqual(int(number_attr.dxf.halign), 1)
            self.assertEqual(int(number_attr.dxf.valign), 2)
            self.assertLess(float(number_attr.dxf.insert.x), float(number_attr.dxf.align_point.x))

    def test_body_placement_matches_standard_catalog(self) -> None:
        source = Path(r"D:\Soft\Code\Ai_Test\TakeTK\图框文件-国内\dxf\a3-图纸目录.dxf")
        if not source.is_file():
            self.skipTest("sample catalog DXF not available")
        import ezdxf

        doc = ezdxf.readfile(source)
        layout = layout_from_dxf_block(pick_catalog_block(doc))
        row = CatalogRow(
            source=Path("book.dwg"),
            filename="a.dwg",
            values={"版本号": "A"},
            width=841.0,
            height=594.0,
            drawing_number="11J3-H2-2-2",
            drawing_name="钢结构说明",
        )
        entries = {}
        for item in catalog_body_entries([row], layout.ordered_slots()):
            entries.setdefault(item["field"], item)
        self.assertAlmostEqual(entries["图纸名称"]["x"], 248.0, delta=0.6)
        self.assertAlmostEqual(entries["图纸名称"]["y"], 273.5 + CATALOG_BODY_Y_SHIFT, delta=0.2)
        self.assertAlmostEqual(entries["图纸名称"]["height"], 5.0)
        self.assertAlmostEqual(entries["图号"]["x"], 323.0, delta=0.6)
        self.assertAlmostEqual(entries["图号"]["height"], 3.5)
        self.assertAlmostEqual(entries["版本号"]["height"], 4.0)
        self.assertAlmostEqual(entries["折合A1"]["height"], 4.0)
        self.assertEqual(entries["图纸名称"]["color"], CATALOG_BODY_COLOR)
        totals = [item for item in catalog_body_entries([row], layout.ordered_slots()) if item["text"] == "合计："]
        self.assertTrue(totals)
        self.assertAlmostEqual(totals[0]["y"], 252.5 + CATALOG_BODY_Y_SHIFT, delta=0.3)

    def test_group_catalog_rows_by_suite(self) -> None:
        def row(number: str) -> CatalogRow:
            return CatalogRow(
                source=Path("book.dwg"),
                filename=f"{number}.dwg",
                values={"图号": number},
                width=420.0,
                height=297.0,
                drawing_number=number,
                drawing_name="平面" if number.endswith("-2") else "图纸目录",
            )

        groups = group_catalog_rows_by_suite(
            [
                row("125C-2H-10-2"),
                row("125C-2H-11-1"),
                row("125C-2H-10-1"),
                row("125C-2H-11-2"),
            ]
        )
        self.assertEqual([key for key, _rows in groups], [("125C", "2H", "10"), ("125C", "2H", "11")])
        self.assertEqual(
            [item.drawing_number for item in groups[0][1]],
            ["125C-2H-10-1", "125C-2H-10-2"],
        )
        self.assertEqual(catalog_suite_stem(groups[0][0], multi=True), "图纸目录-125C-2H-10")
        self.assertEqual(catalog_suite_stem(groups[0][0], multi=False), "图纸目录")
        stamp = catalog_stamp_values(groups[0][1])
        self.assertEqual(stamp["图号"], "125C-2H-10-1")

    def test_sort_puts_minus_one_ahead_of_later_sheets(self) -> None:
        def row(number: str, name: str) -> CatalogRow:
            return CatalogRow(
                source=Path("book.dwg"),
                filename=f"{number}.dwg",
                values={"图号": number, "图名": name},
                width=420.0,
                height=297.0,
                drawing_number=number,
                drawing_name=name,
            )

        ordered = sort_catalog_rows(
            [
                row("125C-2H-10-10", "平面"),
                row("125C-2H-10-2", "说明"),
                row("125C-2H-10-1", "图纸目录"),
            ]
        )
        self.assertEqual(
            [item.drawing_number for item in ordered],
            ["125C-2H-10-1", "125C-2H-10-2", "125C-2H-10-10"],
        )

    def test_format_catalog_a1_matches_standard(self) -> None:
        self.assertEqual(format_catalog_a1(1.0), "1.0")
        self.assertEqual(format_catalog_a1(0.5), "0.5")
        self.assertEqual(format_catalog_a1(0.25), "0.25")
        self.assertEqual(format_catalog_a1(4.75), "4.75")


if __name__ == "__main__":
    unittest.main()
