import tempfile
import unittest
from pathlib import Path

from jww_to_dwg.bootstrap import (
    format_external_file_warning,
    inspect_external_runtime_files,
)
from jww_to_dwg.config_manager import ConfigManager


class StartupExternalFileTests(unittest.TestCase):
    def test_missing_paths_produce_warning(self) -> None:
        items = inspect_external_runtime_files(
            oda_path=r"D:\not-exist\ODAFileConverter.exe",
            shx_font=r"D:\not-exist\romans.shx",
            big_font=r"D:\not-exist\HZTXT.SHX",
        )
        self.assertEqual([item["ok"] for item in items], ["0", "0", "0"])
        warning = format_external_file_warning(items)
        self.assertIn("ODA", warning)
        self.assertIn("SHX", warning)
        self.assertIn("大字体", warning)

    def test_existing_files_are_ok(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            oda = root / "ODAFileConverter.exe"
            shx = root / "romans.shx"
            big = root / "HZTXT.SHX"
            for path in (oda, shx, big):
                path.write_bytes(b"ok")
            items = inspect_external_runtime_files(
                oda_path=str(oda),
                shx_font=str(shx),
                big_font=str(big),
            )
            self.assertTrue(all(item["ok"] == "1" for item in items))
            self.assertEqual(format_external_file_warning(items), "")

    def test_corrupt_config_reports_load_error_without_using_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "app_config.json"
            path.write_text("{ not json", encoding="utf-8")
            manager = ConfigManager(path)
            self.assertIsNotNone(manager.load_error)
            self.assertIn("无法读取配置文件", manager.load_error or "")
            self.assertEqual(manager.data["window"]["width"], 980)
            original = path.read_text(encoding="utf-8")
            self.assertFalse(manager.save())
            self.assertEqual(path.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
