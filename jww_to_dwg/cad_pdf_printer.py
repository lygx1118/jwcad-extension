"""Print PDF through AutoCAD / GstarCAD COM PlotToFile (logic from TakeTK)."""

from __future__ import annotations

import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import ezdxf
from pypdf import PdfReader

from jww_to_dwg.dwg_splitter import _convert_single_dwg_to_dxf, detect_frame_units
from jww_to_dwg.oda_converter import DwgCadCompat, describe_dwg_too_new, dwg_too_new_for_cad
from jww_to_dwg.pdf_print_settings import (
    ORIENTATION_ADAPTIVE,
    ORIENTATION_LANDSCAPE,
    ORIENTATION_PORTRAIT,
    PdfPrintSettings,
    orientation_from_frame_size,
    resolve_page_orientation,
)

LogCallback = Callable[[str], None]

try:
    import pythoncom
    import win32com.client
except ImportError:  # pragma: no cover
    pythoncom = None
    win32com = None

try:
    import win32print
except ImportError:  # pragma: no cover
    win32print = None

CAD_APPLICATION_AUTOCAD = "AutoCAD"
CAD_APPLICATION_GSTARCAD = "浩辰 CAD"
CAD_APPLICATION_OPTIONS = (CAD_APPLICATION_AUTOCAD, CAD_APPLICATION_GSTARCAD)
# Version-independent ProgID first, then AutoCAD.Application.N (2014 is .19).
# GetActiveObject("AutoCAD.Application") can miss a running older instance when
# the registry alias points at another version, or when CAD is busy.
_AUTOCAD_VERSIONED_PROGIDS = tuple(
    f"AutoCAD.Application.{index}" for index in range(16, 26)
)
_GSTARCAD_VERSIONED_PROGIDS = tuple(
    f"GstarCAD.Application.{year}" for year in range(2016, 2028)
) + tuple(f"GCAD.Application.{index}" for index in range(16, 26))
CAD_APPLICATION_PROGIDS = {
    CAD_APPLICATION_AUTOCAD: ("AutoCAD.Application",) + _AUTOCAD_VERSIONED_PROGIDS,
    CAD_APPLICATION_GSTARCAD: (
        "GstarCAD.Application",
        "GCAD.Application",
    )
    + _GSTARCAD_VERSIONED_PROGIDS,
}
GSTARCAD_PREFERRED_PDF_DEVICES = (
    "浩辰CAD PDF（高质量打印）.pc3",
    "浩辰CAD PDF (高质量打印).pc3",
    "GstarCAD PDF (High Quality Print).pc3",
    "浩辰CAD PDF（常规文档）.pc3",
    "浩辰CAD PDF (常规文档).pc3",
    "GstarCAD PDF (General Documentation).pc3",
)
DEFAULT_CAD_PLOT_DEVICE = "DWG To PDF.pc3"
DEFAULT_CAD_PLOT_STYLE = "monochrome.ctb"
CAD_PLOT_STYLE_OPTIONS = ("monochrome.ctb", "grayscale.ctb", "无")

COM_RETRY_DELAY_SECONDS = 1.0
COM_CALL_RETRY_COUNT = 6
COM_OPEN_RETRY_COUNT = 3
COM_CLOSE_RETRY_COUNT = 2
DOC_OPEN_SETTLE_SECONDS = 1.0
DOC_SWITCH_DELAY_SECONDS = 0.5

PlotBounds = tuple[float, float, float, float]
LINETYPE_PLOT_VARS = ("LTSCALE", "CELTSCALE", "PSLTSCALE", "MSLTSCALE", "CANNOSCALE")


def is_cad_pdf_available() -> bool:
    return win32com is not None and pythoncom is not None


def _log(logger: LogCallback | None, message: str) -> None:
    if logger:
        logger(message)


def list_cad_pdf_plot_devices() -> tuple[str, ...]:
    options = [DEFAULT_CAD_PLOT_DEVICE]
    for name in GSTARCAD_PREFERRED_PDF_DEVICES:
        if name not in options:
            options.append(name)
    if win32print is not None:
        try:
            for item in win32print.EnumPrinters(2):
                name = str(item[2]).strip()
                if name and name not in options:
                    options.append(name)
        except Exception:
            pass
    return tuple(options)


def normalized_cad_application(value: str) -> str:
    text = str(value or "").strip()
    if text in CAD_APPLICATION_PROGIDS:
        return text
    return CAD_APPLICATION_AUTOCAD


def normalized_cad_plot_style(value: str) -> str:
    text = str(value or "").strip()
    if text in CAD_PLOT_STYLE_OPTIONS:
        return text
    return DEFAULT_CAD_PLOT_STYLE


def normalized_cad_plot_device(value: str) -> str:
    text = str(value or "").strip() or DEFAULT_CAD_PLOT_DEVICE
    if not text.lower().endswith(".pc3"):
        return f"{text}.pc3"
    return text


def _is_call_rejected_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return (
        "call was rejected by callee" in text
        or "被呼叫方拒绝接收呼叫" in text
        or "被呼叫方拒绝接受呼叫" in text
        or ("拒绝" in text and ("呼叫" in text or "调用" in text))
    )


def _call_with_retry(func: Callable[[], object]) -> object:
    last_exc: Exception | None = None
    for attempt in range(COM_CALL_RETRY_COUNT + 1):
        try:
            return func()
        except Exception as exc:  # pragma: no cover - runtime integration
            last_exc = exc
            if attempt < COM_CALL_RETRY_COUNT and _is_call_rejected_error(exc):
                time.sleep(COM_RETRY_DELAY_SECONDS)
                continue
            break
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("CAD COM 调用失败。")


def _is_invalid_progid_error(exc: Exception) -> bool:
    text = str(exc)
    return "无效的类字符串" in text or "Invalid class string" in text.lower()


def _rot_display_names() -> tuple[str, ...]:
    if pythoncom is None:
        return ()
    names: list[str] = []
    try:
        context = pythoncom.CreateBindCtx(0)
        table = pythoncom.GetRunningObjectTable()
        for moniker in table.EnumRunning():
            try:
                names.append(str(moniker.GetDisplayName(context, None)))
            except Exception:
                continue
    except Exception:
        return ()
    return tuple(names)


def _progids_for_cad(cad_name: str) -> tuple[str, ...]:
    configured = CAD_APPLICATION_PROGIDS.get(cad_name, ())
    prefixes = {
        CAD_APPLICATION_AUTOCAD: ("AutoCAD.Application",),
        CAD_APPLICATION_GSTARCAD: ("GstarCAD.Application", "GCAD.Application"),
    }.get(cad_name, ())
    extra: list[str] = []
    for display in _rot_display_names():
        text = display.strip().lstrip("!")
        if any(text.lower().startswith(prefix.lower()) for prefix in prefixes):
            extra.append(text)
    return tuple(dict.fromkeys((*configured, *extra)))


def _get_active_cad(progid: str, retry_rejected: int) -> object:
    last_error: Exception | None = None
    attempts = max(0, int(retry_rejected)) + 1
    for attempt in range(attempts):
        try:
            cad = win32com.client.GetActiveObject(progid)
            _ = cad.Documents.Count
            return cad
        except Exception as exc:  # pragma: no cover - runtime integration
            last_error = exc
            if _is_invalid_progid_error(exc):
                break
            if attempt < attempts - 1 and _is_call_rejected_error(exc):
                time.sleep(COM_RETRY_DELAY_SECONDS)
                continue
            break
    if last_error is not None:
        raise last_error
    raise RuntimeError(f"无法连接 COM 对象 {progid}。")


def _other_cad_application(cad_name: str) -> str:
    if cad_name == CAD_APPLICATION_GSTARCAD:
        return CAD_APPLICATION_AUTOCAD
    return CAD_APPLICATION_GSTARCAD


def _connect_named_cad(cad_name: str, retries: int) -> object:
    last_error: Exception | None = None
    tried: list[str] = []
    for progid in _progids_for_cad(cad_name):
        tried.append(progid)
        try:
            return _get_active_cad(progid, retries)
        except Exception as exc:  # pragma: no cover
            last_error = exc
            continue
    shown = ", ".join(tried[:4])
    if len(tried) > 4:
        shown += "…"
    if last_error is not None:
        raise RuntimeError(
            f"未找到正在运行的{cad_name}（已尝试 {shown}）。"
        ) from last_error
    raise RuntimeError(f"未配置{cad_name} 的 COM 连接方式。")


def resolve_running_cad(
    application: str,
    *,
    retry_rejected: int | None = None,
    allow_fallback: bool = True,
) -> tuple[str, object]:
    """Connect to the selected CAD, or the other product if only that one is running."""
    preferred = normalized_cad_application(application)
    retries = COM_CALL_RETRY_COUNT if retry_rejected is None else max(0, int(retry_rejected))
    try:
        return preferred, _connect_named_cad(preferred, retries)
    except Exception as preferred_error:
        if not allow_fallback:
            raise
        other = _other_cad_application(preferred)
        try:
            return other, _connect_named_cad(other, retries)
        except Exception:
            raise RuntimeError(
                f"未找到正在运行的{preferred}，{other} 也未响应。"
                "请先启动要用的 CAD，关闭对话框后再连；"
                "本程序与 CAD 须同为 32 或 64 位、管理员权限一致。"
            ) from preferred_error


def connect_running_cad(application: str, *, retry_rejected: int | None = None) -> object:
    _name, cad = resolve_running_cad(application, retry_rejected=retry_rejected)
    return cad


def cad_instance_label(cad: object, application: str) -> str:
    name = normalized_cad_application(application)
    version = ""
    try:
        version = str(getattr(cad, "Version", "") or "").strip()
    except Exception:
        version = ""
    return f"{name} {version}".strip() if version else name


def probe_running_cad_match(application: str) -> tuple[str, str] | None:
    """Return (cad name, label) if a running instance answers COM."""
    if win32com is None or pythoncom is None:
        return None
    try:
        pythoncom.CoInitialize()
    except Exception:
        pass
    try:
        name, cad = resolve_running_cad(application, retry_rejected=1)
    except Exception:
        return None
    return name, cad_instance_label(cad, name)


def probe_running_cad(application: str) -> str | None:
    """Return a short label if a running CAD instance answers COM, else None."""
    match = probe_running_cad_match(application)
    return None if match is None else match[1]


def resolve_dwg_plot_bounds(
    dwg_path: Path,
    *,
    oda_exe: Path,
    oda_version: str,
    hide_oda_ui: bool = False,
    templates=None,
    match_tolerance: float = 1.0,
) -> PlotBounds:
    staging = Path(tempfile.mkdtemp(prefix="jww_cad_pdf_bounds_"))
    try:
        dxf_path = _convert_single_dwg_to_dxf(
            dwg_path,
            oda_exe=oda_exe,
            oda_version=oda_version,
            staging=staging,
            hide_oda_ui=hide_oda_ui,
        )
        doc = ezdxf.readfile(str(dxf_path))
        frames = detect_frame_units(doc, list(templates or []), match_tolerance)
        if len(frames) == 1:
            rect = frames[0].rect
            return rect.min_x, rect.min_y, rect.max_x, rect.max_y
        from ezdxf import bbox

        extents = bbox.extents(doc.modelspace(), fast=True)
        if extents is not None and extents.has_data:
            return (
                float(extents.extmin.x),
                float(extents.extmin.y),
                float(extents.extmax.x),
                float(extents.extmax.y),
            )
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    raise RuntimeError(f"无法确定 {dwg_path.name} 的打印窗口范围。")


def _orientation_name(orientation: str, bounds: PlotBounds) -> str:
    if orientation == ORIENTATION_PORTRAIT:
        return "纵向"
    if orientation == ORIENTATION_LANDSCAPE:
        return "横向"
    min_x, min_y, max_x, max_y = bounds
    resolved = orientation_from_frame_size(max_x - min_x, max_y - min_y)
    return "横向" if resolved == ORIENTATION_LANDSCAPE else "纵向"


def _paper_key(settings: PdfPrintSettings) -> str:
    return settings.normalized_paper_size()


@dataclass
class CadPdfSession:
    application: str = CAD_APPLICATION_AUTOCAD
    logger: LogCallback | None = None
    cad: object | None = None
    oda_exe: Path | None = None
    hide_oda_ui: bool = True
    _compat: DwgCadCompat | None = None

    def connect(self) -> None:
        if not is_cad_pdf_available():
            raise RuntimeError("当前 Python 环境未安装 pywin32，无法连接 CAD 后台打印。")
        pythoncom.CoInitialize()
        selected = normalized_cad_application(self.application)
        connected, self.cad = resolve_running_cad(self.application)
        if connected != selected:
            _log(
                self.logger,
                f"所选「{selected}」未运行，已改连正在运行的{cad_instance_label(self.cad, connected)}。",
            )
        self.application = connected
        _log(self.logger, f"已连接后台 CAD：{cad_instance_label(self.cad, self.application)}。")

    def close(self) -> None:
        self.cad = None
        if self._compat is not None:
            self._compat.close()
            self._compat = None
        if pythoncom is not None:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass

    def __enter__(self) -> "CadPdfSession":
        self.connect()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def plot_dwg_to_pdf(
        self,
        dwg_path: Path,
        pdf_path: Path,
        *,
        print_settings: PdfPrintSettings,
        bounds: PlotBounds,
        page_orientation: str | None = None,
    ) -> None:
        if self.cad is None:
            raise RuntimeError("尚未连接 CAD。")
        opened = False
        doc = self._find_open_document(dwg_path)
        if doc is None:
            doc = self._open_document(dwg_path)
            opened = doc is not None
        if doc is None:
            extra = ""
            try:
                if dwg_too_new_for_cad(dwg_path, self._cad_version()):
                    extra = describe_dwg_too_new(dwg_path, self._cad_version())
            except Exception:
                extra = ""
            raise RuntimeError(
                f"无法打开图纸：{dwg_path.name}" + (f"。{extra}" if extra else "")
            )
        try:
            orientation = page_orientation or print_settings.normalized_orientation()
            if orientation == ORIENTATION_ADAPTIVE:
                orientation = orientation_from_frame_size(
                    bounds[2] - bounds[0],
                    bounds[3] - bounds[1],
                )
            plot_bounds_to_pdf(
                doc,
                bounds,
                pdf_path,
                print_settings=print_settings,
                orientation_name=_orientation_name(orientation, bounds),
                cad_application=self.application,
                logger=self.logger,
            )
        finally:
            if opened:
                self._close_document(doc)

    def _find_open_document(self, path: Path) -> object | None:
        if self.cad is None:
            return None
        target = str(path.resolve()).casefold()
        try:
            documents = self.cad.Documents
            count = int(documents.Count)
        except Exception:
            return None
        for index in range(count):
            try:
                doc = documents.Item(index)
                name = str(doc.FullName or "").casefold()
            except Exception:
                continue
            if name == target:
                return doc
        return None

    def _cad_version(self) -> str:
        if self.cad is None:
            return ""
        try:
            return str(self.cad.Version or "")
        except Exception:
            return ""

    def _path_for_cad(self, path: Path) -> Path:
        if self._compat is None:
            self._compat = DwgCadCompat(
                oda_exe=self.oda_exe,
                hide_ui=self.hide_oda_ui,
                logger=lambda message: _log(self.logger, message),
            )
        return self._compat.path_for(path, self._cad_version())

    def _open_document(self, path: Path) -> object | None:
        if self.cad is None:
            return None
        open_path = self._path_for_cad(path)
        last_exc: Exception | None = None
        for attempt in range(COM_OPEN_RETRY_COUNT + 1):
            try:
                doc = self.cad.Documents.Open(str(open_path))
                time.sleep(DOC_OPEN_SETTLE_SECONDS)
                return doc
            except Exception as exc:  # pragma: no cover
                last_exc = exc
                if attempt < COM_OPEN_RETRY_COUNT and _is_call_rejected_error(exc):
                    time.sleep(COM_RETRY_DELAY_SECONDS)
                    continue
                _log(self.logger, f"!! CAD 无法打开 {open_path.name}：{exc}")
                return None
        if last_exc is not None:
            _log(self.logger, f"!! CAD 无法打开 {open_path.name}：{last_exc}")
        return None

    def _close_document(self, doc: object) -> None:
        for attempt in range(COM_CLOSE_RETRY_COUNT + 1):
            try:
                doc.Close(False)
                time.sleep(0.5)
                return
            except Exception as exc:  # pragma: no cover
                if attempt < COM_CLOSE_RETRY_COUNT and _is_call_rejected_error(exc):
                    time.sleep(COM_RETRY_DELAY_SECONDS)
                    continue
                _log(self.logger, f"!! CAD 未能关闭文档：{exc}")
                return


def plot_bounds_to_pdf(
    doc: object,
    bounds: PlotBounds,
    output_path: Path,
    *,
    print_settings: PdfPrintSettings,
    orientation_name: str,
    cad_application: str,
    logger: LogCallback | None = None,
) -> None:
    if win32com is None or pythoncom is None:
        raise RuntimeError("当前 Python 环境未安装 pywin32，无法打印 PDF。")
    if not isinstance(bounds, tuple) or len(bounds) < 4:
        raise RuntimeError("图框边界数据无效")
    _activate_document(doc)
    min_x, min_y, max_x, max_y = (float(bounds[index]) for index in range(4))
    try:
        layout = doc.Layouts.Item("Model")
    except Exception:
        layout = doc.ActiveLayout
    printer = normalized_cad_plot_device(print_settings.normalized_cad_plot_device())
    printer_config = printer
    fallback_printer_config = DEFAULT_CAD_PLOT_DEVICE
    orientation = orientation_name
    if orientation == "自适应":
        orientation = "横向" if (max_x - min_x) >= (max_y - min_y) else "纵向"
    is_gstarcad = normalized_cad_application(cad_application) == CAD_APPLICATION_GSTARCAD
    plot_style = normalized_cad_plot_style(print_settings.normalized_cad_plot_style())
    linetype_state = _prepare_linetype_scale_for_plot(doc, logger)
    window_bounds = _adjust_plot_window_for_target(doc, bounds)
    min_x, min_y, max_x, max_y = window_bounds
    lower_left = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, (min_x, min_y))
    upper_right = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, (max_x, max_y))
    previous_background_plot = None

    def plot_call(stage: str, callback: Callable[[], object]) -> object:
        try:
            return _call_with_retry(callback)
        except Exception as exc:
            raise RuntimeError(f"PDF 打印步骤“{stage}”失败：{exc}") from exc

    plot_call("切换到模型布局", lambda: setattr(doc, "ActiveLayout", layout))
    try:
        layout = doc.ActiveLayout
    except Exception as exc:
        raise RuntimeError(f"PDF 打印步骤“获取当前模型布局”失败：{exc}") from exc
    printer_config = _resolve_pdf_printer_config(layout, printer_config, is_gstarcad, logger)
    try:
        plot_call("设置打印设备", lambda: setattr(layout, "ConfigName", printer_config))
    except Exception:
        if printer_config.casefold() == fallback_printer_config.casefold():
            raise
        _log(logger, f"打印机 {printer_config} 不可用，改用 {fallback_printer_config}。")
        printer_config = fallback_printer_config
        plot_call("设置备用打印设备", lambda: setattr(layout, "ConfigName", printer_config))
    try:
        _call_with_retry(lambda: layout.RefreshPlotDeviceInfo())
        media_names = list(layout.GetCanonicalMediaNames())
        paper_key = _paper_key(print_settings)
        media_candidates = _get_pdf_media_name_candidates(media_names, paper_key, orientation)
    except Exception:
        media_candidates = []
        paper_key = _paper_key(print_settings)
    try:
        plot_window_type = getattr(win32com.client.constants, "acWindow")
    except Exception:
        plot_window_type = 4
    _apply_pdf_layout_plot_options(
        layout,
        lower_left,
        upper_right,
        plot_window_type,
        plot_style,
        plot_call,
        is_gstarcad=is_gstarcad,
    )
    plot = doc.Plot
    media_attempts = media_candidates if media_candidates else [None]
    rotation_attempts = _get_pdf_plot_rotation_candidates(orientation)
    verify_orientation = is_gstarcad
    last_actual_orientation: str | None = None
    gstarcad_thin_state: dict[str, object] | None = None
    try:
        previous_background_plot = doc.GetVariable("BACKGROUNDPLOT")
        doc.SetVariable("BACKGROUNDPLOT", 0)
    except Exception:
        previous_background_plot = None
    if is_gstarcad:
        gstarcad_thin_state = _begin_gstarcad_thin_line_plot(doc, logger)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        for media_index, media in enumerate(media_attempts):
            if media:
                plot_call("设置纸张", lambda value=media: setattr(layout, "CanonicalMediaName", value))
                _log(
                    logger,
                    f"CAD 打印：{printer_config}，纸张 {media}，方向 {orientation}。",
                )
            for rotation_index, rotation in enumerate(rotation_attempts):
                _apply_pdf_layout_plot_options(
                    layout,
                    lower_left,
                    upper_right,
                    plot_window_type,
                    plot_style,
                    plot_call,
                    plot_rotation=rotation,
                    is_gstarcad=is_gstarcad,
                )
                _regen_document(doc)
                result = _plot_pdf_to_file(plot, output_path, printer_config, plot_call)
                if result is False:
                    raise RuntimeError(f"CAD 未能生成 PDF：{output_path.name}")
                if not verify_orientation:
                    return
                actual_orientation = _get_pdf_page_orientation(output_path)
                if actual_orientation is None or actual_orientation == orientation:
                    return
                last_actual_orientation = actual_orientation
                is_last_attempt = (
                    media_index == len(media_attempts) - 1
                    and rotation_index == len(rotation_attempts) - 1
                )
                if not is_last_attempt:
                    _log(
                        logger,
                        f"浩辰 CAD 输出方向为{actual_orientation}，与期望{orientation}不一致，正在重试。",
                    )
                    try:
                        output_path.unlink()
                    except OSError:
                        pass
    finally:
        if gstarcad_thin_state is not None:
            _end_gstarcad_thin_line_plot(doc, gstarcad_thin_state)
        if previous_background_plot is not None:
            try:
                doc.SetVariable("BACKGROUNDPLOT", previous_background_plot)
            except Exception:
                pass
        _restore_system_variables(doc, linetype_state)

    if last_actual_orientation:
        raise RuntimeError(
            f"浩辰 CAD 生成的 PDF 方向仍为{last_actual_orientation}，期望为{orientation}。"
        )
    raise RuntimeError(f"CAD 未能生成 PDF：{output_path.name}")


def print_dwg_to_pdf_via_cad(
    source_dwg: Path,
    target_pdf: Path,
    *,
    print_settings: PdfPrintSettings,
    oda_exe: Path | None = None,
    oda_version: str = "ACAD2018",
    hide_oda_ui: bool = False,
    templates=None,
    match_tolerance: float = 1.0,
    session: CadPdfSession | None = None,
    logger: LogCallback | None = None,
    stage_progress: Callable[[int, int, str], None] | None = None,
    titleblock_settings=None,
) -> None:
    if stage_progress:
        stage_progress(0, 0, f"正在分析 {source_dwg.name} 的打印范围 ...")
    owns_session = session is None
    active_session = session or CadPdfSession(
        application=print_settings.normalized_cad_application(),
        logger=logger,
        oda_exe=oda_exe,
        hide_oda_ui=hide_oda_ui,
    )
    if owns_session:
        active_session.connect()
    bounds = None
    try:
        from jww_to_dwg.cad_dwg_ops import CadDwgSession, resolve_plot_bounds_via_cad

        cad_session = CadDwgSession(
            application=print_settings.normalized_cad_application(),
            logger=logger,
            oda_exe=oda_exe,
            hide_oda_ui=hide_oda_ui,
        )
        cad_session.cad = active_session.cad
        bounds = resolve_plot_bounds_via_cad(
            cad_session,
            source_dwg,
            templates=templates,
            match_tolerance=match_tolerance,
            titleblock_settings=titleblock_settings,
        )
        _log(logger, f"打印窗口由 CAD 确定：{source_dwg.name}")
    except Exception as exc:
        if oda_exe is None:
            if owns_session:
                active_session.close()
            raise RuntimeError(f"无法用 CAD 确定打印范围：{exc}") from exc
        _log(logger, f"CAD 未能确定打印范围，改用 ODA：{exc}")
        bounds = resolve_dwg_plot_bounds(
            source_dwg,
            oda_exe=oda_exe,
            oda_version=oda_version,
            hide_oda_ui=hide_oda_ui,
            templates=templates,
            match_tolerance=match_tolerance,
        )
    if stage_progress:
        stage_progress(1, 4, f"正在通过 CAD 打印 {source_dwg.name} ...")
    page_orientation = resolve_page_orientation(
        print_settings,
        frame_width_mm=bounds[2] - bounds[0],
        frame_height_mm=bounds[3] - bounds[1],
    )
    try:
        active_session.plot_dwg_to_pdf(
            source_dwg,
            target_pdf,
            print_settings=print_settings,
            bounds=bounds,
            page_orientation=page_orientation,
        )
    finally:
        if owns_session:
            active_session.close()
    if stage_progress:
        stage_progress(4, 4, f"CAD 已生成 {target_pdf.name}")


def _activate_document(doc: object) -> None:
    doc.Activate()
    time.sleep(DOC_SWITCH_DELAY_SECONDS)


def _capture_system_variables(doc: object, names: tuple[str, ...]) -> dict[str, object]:
    captured: dict[str, object] = {}
    for name in names:
        try:
            captured[name] = doc.GetVariable(name)
        except Exception:
            pass
    return captured


def _restore_system_variables(doc: object, captured: dict[str, object]) -> None:
    for name, value in captured.items():
        try:
            doc.SetVariable(name, value)
        except Exception:
            pass


def _adjust_plot_window_for_target(doc: object, bounds: PlotBounds) -> PlotBounds:
    """Model-space window plot must account for the active view TARGET offset."""
    min_x, min_y, max_x, max_y = bounds
    try:
        target = doc.GetVariable("TARGET")
        if not isinstance(target, (list, tuple)) or len(target) < 2:
            return bounds
        tx, ty = float(target[0]), float(target[1])
    except Exception:
        return bounds
    if abs(tx) <= 1e-12 and abs(ty) <= 1e-12:
        return bounds
    return min_x - tx, min_y - ty, max_x - tx, max_y - ty


def _prepare_linetype_scale_for_plot(
    doc: object,
    logger: LogCallback | None,
) -> dict[str, object]:
    """Keep CAD PDF linetype spacing aligned with model-space DWG display."""
    state = _capture_system_variables(doc, LINETYPE_PLOT_VARS)
    ltscale = state.get("LTSCALE")
    if ltscale is not None:
        try:
            doc.SetVariable("LTSCALE", ltscale)
        except Exception:
            pass
    celtscale = state.get("CELTSCALE")
    if celtscale is not None:
        try:
            doc.SetVariable("CELTSCALE", celtscale)
        except Exception:
            pass
    try:
        if state.get("PSLTSCALE", 0) not in (0,):
            doc.SetVariable("PSLTSCALE", 0)
            _log(logger, "打印前将 PSLTSCALE 设为 0，按模型空间 LTSCALE 出图。")
    except Exception:
        pass
    try:
        if state.get("MSLTSCALE", 0) not in (0,):
            doc.SetVariable("MSLTSCALE", 0)
            _log(logger, "打印前将 MSLTSCALE 设为 0，使线型比例与 LTSCALE 一致。")
    except Exception:
        pass
    if ltscale is not None:
        _log(logger, f"CAD 打印线型比例：LTSCALE={ltscale}，CELTSCALE={celtscale or 1}。")
    _regen_all_document(doc)
    return state


def _regen_all_document(doc: object) -> None:
    try:
        doc.Regen(1)
    except Exception:
        try:
            doc.Regen(0)
        except Exception:
            pass
    time.sleep(DOC_SWITCH_DELAY_SECONDS)


def _regen_document(doc: object) -> None:
    _regen_all_document(doc)


def _resolve_pdf_printer_config(
    layout: object,
    requested_config: str,
    is_gstarcad: bool,
    logger: LogCallback | None,
) -> str:
    devices = _list_plot_device_names(layout)
    if is_gstarcad and requested_config.casefold() == "dwg to pdf.pc3":
        preferred = _find_preferred_gstarcad_pdf_device(devices)
        if preferred:
            _log(logger, f"浩辰 CAD 改用 {preferred}，以保持细线与结构粗线对比。")
            return preferred
    if not devices:
        return requested_config
    for name in devices:
        if name.casefold() == requested_config.casefold():
            return name
    return requested_config


def _list_plot_device_names(layout: object) -> list[str]:
    try:
        names = layout.GetPlotDeviceNames()
    except Exception:
        return []
    result: list[str] = []
    for item in names:
        text = str(item).strip()
        if text:
            result.append(text)
    return result


def _find_preferred_gstarcad_pdf_device(devices: Sequence[str]) -> str | None:
    folded = {name.casefold(): name for name in devices}
    for candidate in GSTARCAD_PREFERRED_PDF_DEVICES:
        matched = folded.get(candidate.casefold())
        if matched:
            return matched
    for name in devices:
        lower = name.casefold()
        if "pdf" in lower and ("高质量" in name or "high quality" in lower):
            return name
    for name in devices:
        lower = name.casefold()
        if "pdf" in lower and ("常规文档" in name or "general documentation" in lower):
            return name
    return None


def _apply_pdf_layout_plot_options(
    layout: object,
    lower_left: object,
    upper_right: object,
    plot_window_type: int,
    plot_style: str,
    plot_call: Callable[[str, Callable[[], object]], object],
    *,
    plot_rotation: int | None = None,
    is_gstarcad: bool = False,
) -> None:
    paper_units_mm = 1
    try:
        paper_units_mm = int(getattr(win32com.client.constants, "acMillimeters"))
    except Exception:
        paper_units_mm = 1
    plot_call("设置窗口范围", lambda: layout.SetWindowToPlot(lower_left, upper_right))
    plot_call("设置打印范围", lambda: setattr(layout, "PlotType", plot_window_type))
    plot_call("设置居中", lambda: setattr(layout, "CenterPlot", True))
    plot_call("设置布满图纸", lambda: setattr(layout, "UseStandardScale", True))
    plot_call("设置适合比例", lambda: setattr(layout, "StandardScale", 0))
    if plot_rotation is not None:
        plot_call("设置打印方向", lambda value=plot_rotation: setattr(layout, "PlotRotation", value))
    use_styles = bool(plot_style and plot_style != "无")
    if use_styles:
        plot_call("设置打印样式", lambda: setattr(layout, "StyleSheet", plot_style))
    else:
        _try_plot_setattr(plot_call, "清除打印样式", layout, "StyleSheet", "")
    _try_plot_setattr(plot_call, "设置图纸单位为毫米", layout, "PaperUnits", paper_units_mm)
    _try_plot_setattr(plot_call, "按样式打印", layout, "PlotWithPlotStyles", use_styles)
    plot_object_lineweights = not is_gstarcad
    _try_plot_setattr(
        plot_call, "打印对象线宽", layout, "PlotWithLineweights", plot_object_lineweights
    )
    _try_plot_setattr(plot_call, "关闭比例线宽", layout, "ScaleLineweights", False)


def _begin_gstarcad_thin_line_plot(
    doc: object,
    logger: LogCallback | None,
) -> dict[str, object]:
    state: dict[str, object] = {"lwdefault": None, "layers": []}
    try:
        state["lwdefault"] = doc.GetVariable("LWDEFAULT")
        doc.SetVariable("LWDEFAULT", 0)
        _log(logger, "浩辰 CAD 临时将默认线宽设为 0.00mm，细线按最细线出图。")
    except Exception:
        pass
    restored_layers: list[tuple[str, int]] = []
    try:
        for layer in doc.Layers:
            try:
                lineweight = int(layer.Lineweight)
            except Exception:
                continue
            if 0 < lineweight <= 25:
                restored_layers.append((str(layer.Name), lineweight))
                layer.Lineweight = 0
    except Exception:
        pass
    state["layers"] = restored_layers
    return state


def _end_gstarcad_thin_line_plot(doc: object, state: dict[str, object]) -> None:
    layers = state.get("layers") or []
    for name, lineweight in layers:
        try:
            doc.Layers.Item(name).Lineweight = lineweight
        except Exception:
            pass
    previous_default = state.get("lwdefault")
    if previous_default is not None:
        try:
            doc.SetVariable("LWDEFAULT", previous_default)
        except Exception:
            pass


def _try_plot_setattr(
    plot_call: Callable[[str, Callable[[], object]], object],
    stage: str,
    obj: object,
    name: str,
    value: object,
) -> bool:
    try:
        plot_call(stage, lambda: setattr(obj, name, value))
        return True
    except Exception:
        return False


def _get_pdf_media_name_candidates(
    media_names: Sequence[object],
    paper_key: str,
    orientation: str,
) -> list[str]:
    paper_sizes = {
        "A0": (841.0, 1189.0),
        "A1": (594.0, 841.0),
        "A2": (420.0, 594.0),
        "A3": (297.0, 420.0),
        "A4": (210.0, 297.0),
    }
    dimensions = paper_sizes.get(paper_key)
    candidates = [str(name) for name in media_names if paper_key in str(name).upper()]
    if not candidates or dimensions is None:
        return candidates
    short_side, long_side = dimensions
    wanted = (long_side, short_side) if orientation == "横向" else (short_side, long_side)
    reverse_wanted = (wanted[1], wanted[0])

    def media_rank(candidate: str) -> tuple[int, str]:
        dims = _extract_pdf_media_dimensions(candidate, paper_key)
        if dims is None:
            return (2, candidate.upper())
        if abs(dims[0] - wanted[0]) < 0.1 and abs(dims[1] - wanted[1]) < 0.1:
            return (0, candidate.upper())
        if abs(dims[0] - reverse_wanted[0]) < 0.1 and abs(dims[1] - reverse_wanted[1]) < 0.1:
            return (1, candidate.upper())
        return (2, candidate.upper())

    return sorted(dict.fromkeys(candidates), key=media_rank)


def _extract_pdf_media_dimensions(media_name: str, paper_key: str = "") -> tuple[float, float] | None:
    numbers = [float(value) for value in re.findall(r"\d+(?:\.\d+)?", str(media_name))]
    if len(numbers) < 2:
        return None
    if paper_key:
        paper_sizes = {
            "A0": (841.0, 1189.0),
            "A1": (594.0, 841.0),
            "A2": (420.0, 594.0),
            "A3": (297.0, 420.0),
            "A4": (210.0, 297.0),
        }
        expected = paper_sizes.get(paper_key)
        if expected is not None:
            expected_sorted = tuple(sorted(expected))
            for index in range(len(numbers) - 1):
                pair = (numbers[index], numbers[index + 1])
                pair_sorted = tuple(sorted(pair))
                if (
                    abs(pair_sorted[0] - expected_sorted[0]) < 0.1
                    and abs(pair_sorted[1] - expected_sorted[1]) < 0.1
                ):
                    return pair
    return numbers[-2], numbers[-1]


def _get_pdf_plot_rotation_candidates(orientation: str) -> list[int]:
    default_rotation = 0 if orientation == "横向" else 1
    candidates = [default_rotation, 1 - default_rotation, 3, 2]
    result: list[int] = []
    for value in candidates:
        if value not in result:
            result.append(value)
    return result


def _plot_pdf_to_file(
    plot: object,
    output_path: Path,
    printer_config: str,
    plot_call: Callable[[str, Callable[[], object]], object],
) -> object:
    try:
        return plot_call("输出 PDF", lambda: plot.PlotToFile(str(output_path), printer_config))
    except Exception as exc:
        if "输入无效" not in str(exc) and "invalid input" not in str(exc).lower():
            raise
        return plot_call("使用备用参数输出 PDF", lambda: plot.PlotToFile(str(output_path)))


def _get_pdf_page_orientation(output_path: Path) -> str | None:
    if not output_path.exists():
        return None
    try:
        reader = PdfReader(str(output_path))
        if not reader.pages:
            return None
        page = reader.pages[0]
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
    except Exception:
        return None
    return "横向" if width >= height else "纵向"
