import json
import tempfile
import unittest
from pathlib import Path

from jww_to_dwg.scheme_manager import (
    SchemeStoreUnreadable,
    apply_scheme_to_config,
    delete_scheme,
    extract_scheme_settings,
    get_scheme,
    list_scheme_names,
    load_scheme_store,
    save_scheme_store,
    upsert_scheme,
)


class SchemeManagerTests(unittest.TestCase):
    def test_extract_skips_window_and_file_lists(self) -> None:
        snapshot = extract_scheme_settings(
            {
                "window": {"width": 1, "height": 1, "x": 0, "y": 0},
                "files": ["a.jww"],
                "split_files": ["a.dwg"],
                "print_files": ["b.dwg"],
                "ui": {
                    "active_tab": 4,
                    "oda_exe": "C:\\oda.exe",
                    "same_as_jww": False,
                    "output_dir": "D:\\out",
                },
                "text_settings": {"style_name": "Standard", "shx_font": "romans.shx"},
                "titleblock_settings": {"enabled": True, "lg": "2"},
            }
        )
        self.assertNotIn("window", snapshot)
        self.assertNotIn("files", snapshot)
        self.assertNotIn("active_tab", snapshot["ui"])
        self.assertEqual(snapshot["ui"]["oda_exe"], "C:\\oda.exe")
        self.assertFalse(snapshot["ui"]["same_as_jww"])
        self.assertEqual(snapshot["titleblock_settings"]["lg"], "2")
        self.assertIn("line_circle_arc", snapshot)
        self.assertIn("pdf_print_settings", snapshot)
        self.assertIn("dwg_merge_settings", snapshot)

    def test_apply_keeps_window_and_files(self) -> None:
        config = {
            "window": {"width": 900},
            "files": ["keep.jww"],
            "ui": {"active_tab": 2, "oda_exe": "old.exe", "same_as_jww": True},
            "titleblock_settings": {"lg": "0"},
        }
        apply_scheme_to_config(
            config,
            {
                "ui": {"oda_exe": "new.exe", "same_as_jww": False},
                "titleblock_settings": {"lg": "3", "enabled": True},
            },
        )
        self.assertEqual(config["window"]["width"], 900)
        self.assertEqual(config["files"], ["keep.jww"])
        self.assertEqual(config["ui"]["active_tab"], 2)
        self.assertEqual(config["ui"]["oda_exe"], "new.exe")
        self.assertFalse(config["ui"]["same_as_jww"])
        self.assertEqual(config["titleblock_settings"]["lg"], "3")

    def test_upsert_load_delete_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "app_schemes.json"
            store = upsert_scheme({}, " 甲工程 ", {"ui": {"oda_exe": "a.exe"}, "titleblock_settings": {"lg": "1"}})
            store = upsert_scheme(store, "乙工程", {"ui": {"oda_exe": "b.exe"}, "titleblock_settings": {"lg": "2"}})
            save_scheme_store(path, store)
            loaded = load_scheme_store(path)
            self.assertEqual(list_scheme_names(loaded), ["甲工程", "乙工程"])
            self.assertEqual(loaded["current"], "乙工程")
            first = get_scheme(loaded, "甲工程")
            self.assertIsNotNone(first)
            self.assertEqual(first["settings"]["ui"]["oda_exe"], "a.exe")
            self.assertEqual(first["settings"]["titleblock_settings"]["lg"], "1")
            store = upsert_scheme(loaded, "甲工程", {"ui": {"oda_exe": "a2.exe"}})
            self.assertEqual(get_scheme(store, "甲工程")["settings"]["ui"]["oda_exe"], "a2.exe")
            store = delete_scheme(store, "乙工程")
            self.assertEqual(list_scheme_names(store), ["甲工程"])
            self.assertEqual(store["current"], "甲工程")

    def test_legacy_dict_schemes_parse(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "app_schemes.json"
            path.write_text(
                json.dumps(
                    {
                        "schemes": {
                            "旧方案": {
                                "name": "旧方案",
                                "settings": {"ui": {"oda_exe": "x.exe"}},
                            }
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            loaded = load_scheme_store(path)
            self.assertEqual(list_scheme_names(loaded), ["旧方案"])
            self.assertEqual(get_scheme(loaded, "旧方案")["settings"]["ui"]["oda_exe"], "x.exe")

    def test_corrupt_scheme_file_reports_load_error(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "app_schemes.json"
            path.write_text("{ not json", encoding="utf-8")
            loaded = load_scheme_store(path)
            self.assertEqual(list_scheme_names(loaded), [])
            self.assertIn("无法读取方案文件", str(loaded.get("_load_error") or ""))
            original = path.read_text(encoding="utf-8")
            with self.assertRaises(SchemeStoreUnreadable):
                save_scheme_store(path, loaded)
            self.assertEqual(path.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
