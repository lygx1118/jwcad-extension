import tempfile
import unittest
from pathlib import Path

import ezdxf

from jww_to_dwg.dxf_writer import (
    copy_linetype_header_settings,
    finalize_and_save_dxf,
    finalize_split_drawing_for_save,
)
from jww_to_dwg.text_settings import TextSettings


class SplitDrawingFinalizeTests(unittest.TestCase):
    def test_finalize_split_drawing_sets_standard_style_and_vport(self) -> None:
        doc = ezdxf.new("AC1015")
        msp = doc.modelspace()
        msp.add_line((0, 0), (100, 50))
        msp.add_text("测试", dxfattribs={"insert": (10, 10), "height": 3})

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "split.dxf"
            settings = TextSettings(
                style_name="Standard",
                shx_font="romans.shx",
                use_big_font=True,
                big_font="@~!hztxt.shx",
            )
            finalize_split_drawing_for_save(doc, path, settings)

            saved = ezdxf.readfile(str(path))
            style = saved.styles.get("Standard")
            self.assertIsNotNone(style)
            self.assertEqual(str(style.dxf.font).casefold(), "romans.shx")
            self.assertEqual(str(style.dxf.bigfont).casefold(), "@~!hztxt.shx")
            self.assertEqual(str(saved.header.get("$TEXTSTYLE", "")), "Standard")

            vport = saved.viewports.get("*Active")
            if isinstance(vport, list):
                vport = vport[0]
            self.assertGreater(float(vport.dxf.height), 0)

    def test_copy_linetype_header_settings_preserves_ltscale(self) -> None:
        source = ezdxf.new("AC1015")
        source.header["$LTSCALE"] = 3.0
        source.header["$CELTSCALE"] = 1.0
        source.header["$PSLTSCALE"] = 0
        target = ezdxf.new("AC1015")
        copy_linetype_header_settings(source, target)
        self.assertAlmostEqual(float(target.header.get("$LTSCALE", 0)), 3.0)
        self.assertAlmostEqual(float(target.header.get("$CELTSCALE", 0)), 1.0)
        self.assertEqual(int(target.header.get("$PSLTSCALE", -1)), 0)

    def test_finalize_and_save_dxf_sets_active_vport(self) -> None:
        doc = ezdxf.new("AC1015")
        msp = doc.modelspace()
        msp.add_line((0, 0), (200, 100))

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "convert.dxf"
            finalize_and_save_dxf(doc, path)

            saved = ezdxf.readfile(str(path))
            vport = saved.viewports.get("*Active")
            if isinstance(vport, list):
                vport = vport[0]
            self.assertGreater(float(vport.dxf.height), 0)


if __name__ == "__main__":
    unittest.main()
