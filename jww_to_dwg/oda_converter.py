from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Sequence

from jww_to_dwg.job_control import JobCancelled, get_active_job

if os.name == "nt":
    from ctypes import wintypes


ODA_VERSION_OPTIONS: tuple[str, ...] = (
    "ACAD2018",
    "ACAD2013",
    "ACAD2010",
    "ACAD2007",
    "ACAD2004",
    "ACAD2000",
    "ACAD14",
    "ACAD12",
)

# Intermediate DXF must match the ODA DWG version. Unicode DXF (R2007+)
# converted to ACAD2000 often garbles Simplified Chinese.
ODA_TO_DXF_VERSION: dict[str, str] = {
    "ACAD2018": "AC1032",
    "ACAD2013": "AC1027",
    "ACAD2010": "AC1024",
    "ACAD2007": "AC1021",
    "ACAD2004": "AC1018",
    "ACAD2000": "AC1015",
    "ACAD14": "AC1014",
    "ACAD12": "AC1009",
}


def dxf_version_for_oda(oda_version: str | None) -> str:
    key = str(oda_version or "").strip().upper()
    return ODA_TO_DXF_VERSION.get(key, "AC1024")


DWG_FORMAT_RANK: dict[str, int] = {
    "AC1009": 12,
    "AC1014": 14,
    "AC1015": 2000,
    "AC1018": 2004,
    "AC1021": 2007,
    "AC1024": 2010,
    "AC1027": 2013,
    "AC1032": 2018,
}
DWG_FORMAT_LABEL: dict[str, str] = {
    "AC1009": "AutoCAD R12",
    "AC1014": "AutoCAD R14",
    "AC1015": "AutoCAD 2000",
    "AC1018": "AutoCAD 2004",
    "AC1021": "AutoCAD 2007",
    "AC1024": "AutoCAD 2010",
    "AC1027": "AutoCAD 2013",
    "AC1032": "AutoCAD 2018",
}
_DXF_TO_ODA_VERSION = {code: name for name, code in ODA_TO_DXF_VERSION.items()}


def read_dwg_format_code(path: str | Path) -> str:
    header = Path(path).read_bytes()[:6]
    try:
        text = header.decode("ascii")
    except UnicodeDecodeError:
        return ""
    return text if text.startswith("AC") else ""


def parse_cad_version_numbers(version: str) -> tuple[int, int]:
    match = re.search(r"(\d+)\.(\d+)", str(version or ""))
    if not match:
        return 0, 0
    return int(match.group(1)), int(match.group(2))


def max_dwg_format_for_cad_version(version: str) -> str:
    major, _minor = parse_cad_version_numbers(version)
    if major <= 0:
        return "AC1032"
    if major <= 21:
        return "AC1027"
    return "AC1032"


def oda_version_for_dwg_format(code: str) -> str:
    return _DXF_TO_ODA_VERSION.get(str(code or "").strip().upper(), "ACAD2013")


def dwg_too_new_for_cad(path: str | Path, cad_version: str) -> bool:
    file_code = read_dwg_format_code(path)
    cad_code = max_dwg_format_for_cad_version(cad_version)
    return DWG_FORMAT_RANK.get(file_code, 0) > DWG_FORMAT_RANK.get(cad_code, 0)


def describe_dwg_too_new(path: str | Path, cad_version: str) -> str:
    file_path = Path(path)
    file_code = read_dwg_format_code(file_path) or "未知"
    cad_code = max_dwg_format_for_cad_version(cad_version)
    file_label = DWG_FORMAT_LABEL.get(file_code, file_code)
    cad_label = DWG_FORMAT_LABEL.get(cad_code, cad_code)
    major, minor = parse_cad_version_numbers(cad_version)
    cad_name = f"AutoCAD {major}.{minor}" if major else "当前 CAD"
    return (
        f"{file_path.name} 是 {file_label} 格式（{file_code}），"
        f"{cad_name} 最高只能打开 {cad_label}（{cad_code}）。"
        "请安装 ODA File Converter 以便自动降版本，或把图框另存为 AutoCAD 2013。"
    )


class DwgCadCompat:
    """Convert DWG files that are newer than the running CAD before COM Open."""

    def __init__(
        self,
        *,
        oda_exe: str | Path | None = None,
        hide_ui: bool = True,
        logger=None,
    ) -> None:
        self.oda_exe = Path(oda_exe) if oda_exe else None
        self.hide_ui = hide_ui
        self.logger = logger
        self._dir: Path | None = None
        self._files: dict[str, Path] = {}

    def path_for(self, path: str | Path, cad_version: str) -> Path:
        source = Path(path).resolve()
        key = str(source).casefold()
        cached = self._files.get(key)
        if cached is not None and cached.is_file():
            return cached
        if not cad_version or not dwg_too_new_for_cad(source, cad_version):
            return source
        exe = self.oda_exe or find_oda_executable()
        if exe is None:
            raise RuntimeError(describe_dwg_too_new(source, cad_version))
        if self._dir is None:
            self._dir = Path(tempfile.mkdtemp(prefix="jww_cad_compat_"))
        target_format = max_dwg_format_for_cad_version(cad_version)
        converted = convert_single_dwg_to_version(
            source,
            self._dir / source.stem,
            oda_exe=exe,
            output_version=oda_version_for_dwg_format(target_format),
            hide_ui=self.hide_ui,
        )
        self._files[key] = converted
        if self.logger:
            self.logger(
                f"{source.name} 版本高于当前 CAD，已用 ODA 转为 "
                f"{oda_version_for_dwg_format(target_format)} 后再打开。"
            )
        return converted

    def close(self) -> None:
        if self._dir is not None:
            shutil.rmtree(self._dir, ignore_errors=True)
            self._dir = None
        self._files.clear()


def convert_single_dwg_to_version(
    source: str | Path,
    dest_dir: str | Path,
    *,
    oda_exe: str | Path,
    output_version: str,
    hide_ui: bool = True,
) -> Path:
    source_path = Path(source)
    work = Path(dest_dir)
    input_dir = work / "in"
    output_dir = work / "out"
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    staged = input_dir / source_path.name
    shutil.copy2(source_path, staged)
    result = convert_cad_folder(
        input_dir,
        output_dir,
        oda_exe=oda_exe,
        output_version=output_version,
        output_type="DWG",
        hide_ui=hide_ui,
    )
    converted = output_dir / source_path.name
    if not converted.is_file():
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            f"ODA 未能将 {source_path.name} 转为 {output_version}"
            + (f"：{detail}" if detail else "。")
        )
    return converted


_SW_HIDE = 0


def _hide_windows_for_pid(pid: int) -> None:
    if os.name != "nt":
        return
    user32 = ctypes.windll.user32
    process_id = wintypes.DWORD()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum_windows(hwnd: int, _lparam: int) -> bool:
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
        if process_id.value == pid:
            user32.ShowWindow(hwnd, _SW_HIDE)
        return True

    user32.EnumWindows(_enum_windows, 0)


def _hide_pid_windows_loop(pid: int, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            _hide_windows_for_pid(pid)
        except Exception:
            pass
        stop.wait(0.05)


def _stop_process(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            text=True,
            check=False,
        )
        return
    process.terminate()
    try:
        process.wait(timeout=2)
    except Exception:
        process.kill()


def _communicate_interruptible(
    process: subprocess.Popen[str],
) -> tuple[str, str]:
    job = get_active_job()
    if job is None:
        stdout, stderr = process.communicate()
        return stdout or "", stderr or ""
    while True:
        job.checkpoint(wait_if_paused=False)
        try:
            stdout, stderr = process.communicate(timeout=0.25)
            return stdout or "", stderr or ""
        except subprocess.TimeoutExpired:
            continue


def _run_oda_command(command: list[str], *, hide_ui: bool) -> subprocess.CompletedProcess[str]:
    job = get_active_job()
    if job is not None:
        job.checkpoint()
    run_kwargs: dict[str, object] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "check": False,
    }
    if job is None and (not hide_ui or os.name != "nt"):
        return subprocess.run(command, **run_kwargs)  # type: ignore[arg-type]

    popen_kwargs: dict[str, object] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if hide_ui and os.name == "nt":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = _SW_HIDE
        popen_kwargs["startupinfo"] = startupinfo
        popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    process = subprocess.Popen(command, **popen_kwargs)  # type: ignore[arg-type]
    stop = threading.Event()
    hider = None
    if hide_ui and os.name == "nt":
        hider = threading.Thread(
            target=_hide_pid_windows_loop,
            args=(process.pid, stop),
            daemon=True,
        )
        hider.start()
    try:
        stdout, stderr = _communicate_interruptible(process)
    except JobCancelled:
        _stop_process(process)
        try:
            process.communicate(timeout=2)
        except Exception:
            pass
        raise
    finally:
        stop.set()
        if hider is not None:
            hider.join(timeout=0.5)
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


COMMON_ODA_PATHS: tuple[str, ...] = (
    r"C:\Program Files\ODA\ODAFileConverter\ODAFileConverter.exe",
    r"C:\Program Files\ODA\ODAFileConverter 26.4.0\ODAFileConverter.exe",
    r"C:\Program Files\ODA\ODAFileConverter 25.12.0\ODAFileConverter.exe",
    r"C:\Program Files (x86)\ODA\ODAFileConverter\ODAFileConverter.exe",
)


def find_oda_executable(custom_path: str | Path | None = None) -> Path | None:
    if custom_path:
        candidate = Path(custom_path)
        if candidate.is_file():
            return candidate

    for item in COMMON_ODA_PATHS:
        candidate = Path(item)
        if candidate.is_file():
            return candidate

    oda_root = Path(r"C:\Program Files\ODA")
    if oda_root.is_dir():
        for child in sorted(oda_root.glob("**/ODAFileConverter.exe")):
            if child.is_file():
                return child
    return None


def convert_cad_folder(
    input_dir: str | Path,
    output_dir: str | Path,
    *,
    oda_exe: str | Path,
    output_version: str = "ACAD2018",
    output_type: str = "DWG",
    audit: bool = True,
    hide_ui: bool = False,
) -> subprocess.CompletedProcess[str]:
    exe = Path(oda_exe)
    if not exe.is_file():
        raise FileNotFoundError(f"找不到 ODA File Converter：{exe}")

    source_dir = Path(input_dir)
    target_dir = Path(output_dir)
    if not source_dir.is_dir():
        raise NotADirectoryError(f"CAD 输入目录不存在：{source_dir}")
    target_dir.mkdir(parents=True, exist_ok=True)
    kind = str(output_type or "DWG").strip().upper()
    if kind not in {"DWG", "DXF"}:
        raise ValueError(f"不支持的 ODA 输出类型：{output_type}")

    command: list[str] = [
        str(exe),
        str(source_dir),
        str(target_dir),
        output_version,
        kind,
        "0",
        "1" if audit else "0",
    ]
    return _run_oda_command(command, hide_ui=hide_ui)


def convert_dxf_folder_to_dwg(
    input_dir: str | Path,
    output_dir: str | Path,
    *,
    oda_exe: str | Path,
    output_version: str = "ACAD2018",
    audit: bool = True,
    hide_ui: bool = False,
) -> subprocess.CompletedProcess[str]:
    return convert_cad_folder(
        input_dir,
        output_dir,
        oda_exe=oda_exe,
        output_version=output_version,
        output_type="DWG",
        audit=audit,
        hide_ui=hide_ui,
    )


def collect_expected_dwg_paths(
    dxf_files: Sequence[Path],
    output_dir: Path,
) -> list[Path]:
    return [output_dir / f"{dxf_file.stem}.dwg" for dxf_file in dxf_files]


def cleanup_directory(path: str | Path) -> None:
    target = Path(path)
    if target.is_dir():
        shutil.rmtree(target, ignore_errors=True)
