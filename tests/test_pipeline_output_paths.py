import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jww_to_dwg.dwg_split_settings import (
    dxf_output_dir_for,
    dwg_output_dir_for,
    output_base_dir_for_jww,
)
from jww_to_dwg.pipeline import (
    CONVERT_NAME_SOURCE,
    CONVERT_NAME_TAGS,
    ConversionOptions,
    allocate_output_stem,
    dxf_output_dir_for_jww,
    normalize_convert_name_mode,
    oda_process_detail,
    resolve_converted_output_stem,
    run_batch_conversion,
)


class PipelineOutputPathTests(unittest.TestCase):
    def test_dxf_output_dir_for_jww(self) -> None:
        jww = Path(r"D:\Work\proj\NK6-07.jww")
        self.assertEqual(
            dxf_output_dir_for_jww(jww),
            Path(r"D:\Work\proj\Dxf"),
        )

    def test_dxf_output_dir_for_jww_with_custom_output(self) -> None:
        jww = Path(r"D:\Work\proj\NK6-07.jww")
        custom = Path(r"D:\Output")
        self.assertEqual(
            dxf_output_dir_for_jww(jww, custom),
            Path(r"D:\Output\Dxf"),
        )

    def test_dwg_output_dir_for(self) -> None:
        self.assertEqual(
            dwg_output_dir_for(Path(r"D:\Work\proj")),
            Path(r"D:\Work\proj\Dwg"),
        )
        self.assertEqual(
            dwg_output_dir_for(Path(r"D:\Work\proj\Dwg")),
            Path(r"D:\Work\proj\Dwg"),
        )

    def test_dxf_output_dir_for(self) -> None:
        self.assertEqual(
            dxf_output_dir_for(Path(r"D:\Work\proj")),
            Path(r"D:\Work\proj\Dxf"),
        )
        self.assertEqual(
            dxf_output_dir_for(Path(r"D:\Work\proj\Dxf")),
            Path(r"D:\Work\proj\Dxf"),
        )

    def test_output_base_dir_for_jww(self) -> None:
        jww = Path(r"D:\Work\proj\NK6-07.jww")
        self.assertEqual(output_base_dir_for_jww(jww), Path(r"D:\Work\proj"))
        self.assertEqual(
            output_base_dir_for_jww(jww, Path(r"D:\Output")),
            Path(r"D:\Output"),
        )

    def test_allocate_output_stem_checks_dxf_subdir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dwg_dir = root / "Dwg"
            dxf_dir = root / "Dxf"
            dwg_dir.mkdir()
            dxf_dir.mkdir()
            (dxf_dir / "NK6-07.dxf").write_text("dxf", encoding="utf-8")

            stem, renamed = allocate_output_stem(
                dwg_dir,
                "NK6-07",
                overwrite=False,
                check_dxf=True,
                dxf_output_dir=dxf_dir,
                reserved=set(),
            )
            self.assertEqual(stem, "NK6-07-(1)")
            self.assertTrue(renamed)

    def test_convert_name_mode_normalizes_to_source_or_tags(self) -> None:
        self.assertEqual(normalize_convert_name_mode(None), CONVERT_NAME_SOURCE)
        self.assertEqual(normalize_convert_name_mode("source"), CONVERT_NAME_SOURCE)
        self.assertEqual(normalize_convert_name_mode("tags"), CONVERT_NAME_TAGS)
        self.assertEqual(normalize_convert_name_mode("规则"), CONVERT_NAME_TAGS)

    def test_converted_stem_copies_jww_name(self) -> None:
        stem = resolve_converted_output_stem(
            "123",
            name_mode=CONVERT_NAME_SOURCE,
            naming_tags=["图号", "版本号"],
            naming_separator="-",
            frame_values=[{"图号": "231MH10-H2-5-1", "版本号": "B"}],
        )
        self.assertEqual(stem, "123")

    def test_converted_stem_uses_split_tag_rules(self) -> None:
        stem = resolve_converted_output_stem(
            "123",
            name_mode=CONVERT_NAME_TAGS,
            naming_tags=["图号", "版本号"],
            naming_separator="-",
            frame_values=[{"图号": "231MH10-H2-5-1", "版本号": "B"}],
        )
        self.assertEqual(stem, "231MH10-H2-5-B")

    def test_converted_stem_uses_suite_drawing_number(self) -> None:
        stem = resolve_converted_output_stem(
            "123",
            name_mode=CONVERT_NAME_TAGS,
            naming_tags=["图号", "版本号"],
            naming_separator="-",
            frame_values=[
                {"图号": "125C-2H-10-5", "版本号": "A"},
                {"图号": "125C-2H-10-6", "版本号": "A"},
                {"图号": "125C-2H-10-7", "版本号": "B"},
            ],
        )
        self.assertEqual(stem, "125C-2H-10-A")

    def test_converted_stem_falls_back_when_tags_empty(self) -> None:
        stem = resolve_converted_output_stem(
            "123",
            name_mode=CONVERT_NAME_TAGS,
            naming_tags=["图号"],
            naming_separator="-",
            frame_values=[{"图号": ""}],
        )
        self.assertEqual(stem, "123")

    def test_oda_process_detail_prefers_stderr(self) -> None:
        completed = subprocess.CompletedProcess(["oda"], 2, stdout="ok", stderr="bad dxf")
        self.assertEqual(oda_process_detail(completed), "bad dxf")

    def test_oda_nonzero_still_copies_generated_dwg(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            first = root / "a.jww"
            second = root / "b.jww"
            first.write_bytes(b"jww")
            second.write_bytes(b"jww")
            oda_exe = root / "ODAFileConverter.exe"
            oda_exe.write_bytes(b"exe")
            logs: list[str] = []

            def fake_convert(source, dxf_path, *args, **kwargs):
                Path(dxf_path).write_text("dxf", encoding="utf-8")
                return {
                    "write": {"written": 1, "skipped": 0},
                    "process": {},
                    "geometry": {},
                    "titleblock": {},
                }

            def fake_oda(input_dir, output_dir, **kwargs):
                src = Path(input_dir)
                dst = Path(output_dir)
                dst.mkdir(parents=True, exist_ok=True)
                first_dxf = sorted(src.glob("*.dxf"))[0]
                (dst / f"{first_dxf.stem}.dwg").write_bytes(b"dwg-ok")
                return subprocess.CompletedProcess(["oda"], 2, stdout="", stderr="second file failed")

            options = ConversionOptions(
                oda_exe=oda_exe,
                keep_dxf=False,
                overwrite_same_name=True,
            )
            with patch("jww_to_dwg.pipeline.convert_jww_to_dxf", side_effect=fake_convert), patch(
                "jww_to_dwg.pipeline.convert_dxf_folder_to_dwg",
                side_effect=fake_oda,
            ):
                batch = run_batch_conversion(
                    [first, second],
                    options,
                    logger=logs.append,
                )
            self.assertEqual(batch.success_count, 1)
            self.assertEqual(batch.failure_count, 1)
            self.assertIsNotNone(batch.results[0].dwg_path)
            self.assertTrue(batch.results[0].dwg_path.is_file())
            self.assertIsNone(batch.results[1].dwg_path)
            self.assertTrue(any("不中止整批" in line for line in logs))
            self.assertTrue(any("未生成 DWG" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
