import unittest
from pathlib import Path

from jww_to_dwg.pdf_fonts import find_shx_font
from jww_to_dwg.text_settings import (
    TextSettings,
    cad_style_font_filename,
    validate_text_settings,
)


class TextFontPathTests(unittest.TestCase):
    def test_cad_style_font_filename_from_full_path(self) -> None:
        path = r"D:\Soft\jww\Font\@~!hztxt.shx"
        self.assertEqual(cad_style_font_filename(path), "@~!hztxt.shx")

    def test_cad_style_font_filename_from_short_name(self) -> None:
        self.assertEqual(cad_style_font_filename("romans"), "romans.shx")

    def test_validate_accepts_existing_font(self) -> None:
        font = find_shx_font("romans.shx")
        if font is None:
            self.skipTest("romans.shx not available")
        settings = TextSettings(shx_font=str(font), use_big_font=False)
        validate_text_settings(settings)

    def test_validate_rejects_missing_full_path(self) -> None:
        settings = TextSettings(
            shx_font=r"D:\not-exist\missing.shx",
            use_big_font=False,
        )
        with self.assertRaisesRegex(ValueError, "不存在"):
            validate_text_settings(settings)


if __name__ == "__main__":
    unittest.main()
