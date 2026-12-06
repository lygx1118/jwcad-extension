import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jww_to_dwg.titleblock import CadFrameTemplate, load_cad_frame_templates
from jww_to_dwg.titleblock_settings import TitleblockSettings


class TitleblockSizeProgressTests(unittest.TestCase):
    def test_load_cad_frame_templates_reports_per_file_progress(self) -> None:
        source_a = Path("D:/frames/a1.dwg")
        source_b = Path("D:/frames/a2.dwg")
        dxf_a = Path("D:/frames/dxf/a1.dxf")
        dxf_b = Path("D:/frames/dxf/a2.dxf")
        settings = TitleblockSettings(frame_files=[str(source_a), str(source_b)])
        events: list[tuple[int, int, str]] = []
        stages: list[str] = []

        with patch(
            "jww_to_dwg.titleblock._prepare_frame_dxf_paths",
            return_value=[(source_a, dxf_a), (source_b, dxf_b)],
        ), patch("jww_to_dwg.titleblock.explode_frame_dxf", return_value=0), patch(
            "jww_to_dwg.titleblock.measure_dxf_extents",
            side_effect=[(0.0, 0.0, 841.0, 594.0), (0.0, 0.0, 594.0, 841.0)],
        ), patch("jww_to_dwg.titleblock.tempfile.mkdtemp", return_value=tempfile.gettempdir()):
            templates, staging = load_cad_frame_templates(
                settings,
                oda_exe=None,
                oda_version="ACAD2018",
                progress=lambda current, total, message: events.append((current, total, message)),
                stage_progress=lambda current, total, message: stages.append(message),
            )

        self.assertEqual(staging, Path(tempfile.gettempdir()))
        self.assertEqual(len(templates), 2)
        self.assertIsInstance(templates[0], CadFrameTemplate)
        self.assertEqual(templates[0].width, 841.0)
        self.assertEqual(templates[1].height, 841.0)
        self.assertEqual(events[0][0], 0)
        self.assertEqual(events[0][1], 2)
        self.assertTrue(any("a1.dwg" in message for _current, _total, message in events))
        self.assertTrue(any("a2.dwg" in message for _current, _total, message in events))
        self.assertEqual(events[-1][:2], (2, 2))
        self.assertIn("", stages)


if __name__ == "__main__":
    unittest.main()
