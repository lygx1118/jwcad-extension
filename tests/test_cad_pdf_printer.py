import unittest
from unittest.mock import patch

from jww_to_dwg.cad_pdf_printer import (
    CAD_APPLICATION_AUTOCAD,
    CAD_APPLICATION_GSTARCAD,
    _adjust_plot_window_for_target,
    _extract_pdf_media_dimensions,
    _get_pdf_media_name_candidates,
    _get_pdf_plot_rotation_candidates,
    cad_instance_label,
    connect_running_cad,
    list_cad_pdf_plot_devices,
    normalized_cad_plot_device,
    resolve_running_cad,
)


class _FakeCad:
    def __init__(self, version: str = "19.1s (LMS Tech)") -> None:
        self.Version = version
        self.Documents = type("Docs", (), {"Count": 1})()


class CadPdfPrinterTests(unittest.TestCase):
    def test_list_cad_pdf_plot_devices_includes_dwg_to_pdf(self) -> None:
        devices = list_cad_pdf_plot_devices()
        self.assertIn("DWG To PDF.pc3", devices)

    def test_normalize_cad_plot_device_adds_pc3_suffix(self) -> None:
        self.assertEqual(normalized_cad_plot_device("DWG To PDF"), "DWG To PDF.pc3")

    def test_media_candidates_prefers_matching_orientation(self) -> None:
        media_names = ["ISO A3 (297.00 x 420.00 MM)", "ISO A3 (420.00 x 297.00 MM)"]
        candidates = _get_pdf_media_name_candidates(media_names, "A3", "横向")
        self.assertEqual(candidates[0], "ISO A3 (420.00 x 297.00 MM)")

    def test_extract_pdf_media_dimensions(self) -> None:
        dims = _extract_pdf_media_dimensions("ISO A3 (297.00 x 420.00 MM)", "A3")
        self.assertIsNotNone(dims)
        assert dims is not None
        self.assertAlmostEqual(dims[0], 297.0)
        self.assertAlmostEqual(dims[1], 420.0)

    def test_plot_rotation_candidates(self) -> None:
        self.assertEqual(_get_pdf_plot_rotation_candidates("横向")[0], 0)
        self.assertEqual(_get_pdf_plot_rotation_candidates("纵向")[0], 1)

    def test_adjust_plot_window_for_target(self) -> None:
        class _Doc:
            def GetVariable(self, name: str):
                if name == "TARGET":
                    return (10.0, 20.0, 0.0)
                raise KeyError(name)

        adjusted = _adjust_plot_window_for_target(_Doc(), (100.0, 200.0, 300.0, 400.0))
        self.assertEqual(adjusted, (90.0, 180.0, 290.0, 380.0))

    def test_connect_falls_back_to_versioned_progid(self) -> None:
        fake = _FakeCad()

        def get_active(progid: str):
            if progid == "AutoCAD.Application.19":
                return fake
            raise OSError("无效的类字符串")

        with (
            patch("jww_to_dwg.cad_pdf_printer._rot_display_names", return_value=()),
            patch("jww_to_dwg.cad_pdf_printer.win32com") as win32com,
        ):
            win32com.client.GetActiveObject.side_effect = get_active
            cad = connect_running_cad(CAD_APPLICATION_AUTOCAD, retry_rejected=0)
        self.assertIs(cad, fake)

    def test_connect_retries_when_cad_rejects_call(self) -> None:
        fake = _FakeCad()
        calls = {"n": 0}

        def get_active(progid: str):
            if progid != "AutoCAD.Application":
                raise OSError("无效的类字符串")
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError("Call was rejected by callee")
            return fake

        with (
            patch("jww_to_dwg.cad_pdf_printer._rot_display_names", return_value=()),
            patch("jww_to_dwg.cad_pdf_printer.time.sleep"),
            patch("jww_to_dwg.cad_pdf_printer.win32com") as win32com,
        ):
            win32com.client.GetActiveObject.side_effect = get_active
            cad = connect_running_cad(CAD_APPLICATION_AUTOCAD, retry_rejected=2)
        self.assertIs(cad, fake)
        self.assertEqual(calls["n"], 2)

    def test_cad_instance_label_includes_version(self) -> None:
        self.assertEqual(
            cad_instance_label(_FakeCad(), CAD_APPLICATION_AUTOCAD),
            "AutoCAD 19.1s (LMS Tech)",
        )

    def test_resolve_falls_back_from_gstarcad_to_running_autocad(self) -> None:
        fake = _FakeCad()

        def get_active(progid: str):
            if progid.startswith("AutoCAD.Application"):
                return fake
            raise OSError("操作无法使用")

        with (
            patch("jww_to_dwg.cad_pdf_printer._rot_display_names", return_value=()),
            patch("jww_to_dwg.cad_pdf_printer.win32com") as win32com,
        ):
            win32com.client.GetActiveObject.side_effect = get_active
            name, cad = resolve_running_cad(CAD_APPLICATION_GSTARCAD, retry_rejected=0)
        self.assertEqual(name, CAD_APPLICATION_AUTOCAD)
        self.assertIs(cad, fake)


if __name__ == "__main__":
    unittest.main()
