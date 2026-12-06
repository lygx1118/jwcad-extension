from __future__ import annotations

import importlib
import importlib.metadata
import subprocess
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENDOR_DIR = PROJECT_ROOT / "_vendor"
EZJWW_WHEEL_DIR = VENDOR_DIR / "ezjww" / "dist"
EZJWW_FORK_DOC = VENDOR_DIR / "ezjww" / "FORK.md"
REQUIRED_PYTHON = (3, 9)
REQUIRED_EZJWW = (0, 3, 1)
REQUIRED_EZDXF = (1, 4, 0)
REQUIRED_PYPDF = (4, 0, 0)
REQUIRED_PILLOW = (9, 0, 0)
ODA_DOWNLOAD_URL = "https://www.opendesign.com/guestfiles/oda_file_converter"

_STARTUP_LOG: list[str] = []
_CHECKED = False
_PYTHON_DEPS_OK = False


def get_startup_dependency_log() -> list[str]:
    return list(_STARTUP_LOG)


def python_dependencies_ok() -> bool:
    return _PYTHON_DEPS_OK


def _log(message: str) -> None:
    _STARTUP_LOG.append(message)
    print(message, flush=True)


def _parse_version(value: str) -> tuple[int, int, int]:
    parts: list[int] = []
    for token in str(value or "0").split("."):
        digits = ""
        for char in token:
            if char.isdigit():
                digits += char
            else:
                break
        parts.append(int(digits or 0))
        if len(parts) == 3:
            break
    while len(parts) < 3:
        parts.append(0)
    return parts[0], parts[1], parts[2]


def _installed_version(package: str) -> tuple[int, int, int] | None:
    try:
        return _parse_version(importlib.metadata.version(package))
    except importlib.metadata.PackageNotFoundError:
        return None


def _format_version(value: tuple[int, int, int]) -> str:
    return ".".join(str(part) for part in value)


def _python_command(*args: str) -> str:
    quoted = subprocess.list2cmdline([sys.executable, *args])
    return quoted


def _is_64bit_python() -> bool:
    return sys.maxsize > 2**32


def _latest_ezjww_wheel() -> Path | None:
    wheels = list(EZJWW_WHEEL_DIR.glob("ezjww-*.whl"))
    if not wheels:
        return None

    def key(path: Path) -> tuple[int, int, int]:
        name = path.name
        if name.count("-") >= 1:
            return _parse_version(name.split("-")[1])
        return (0, 0, 0)

    return max(wheels, key=key)


def _pip_install(spec: str) -> tuple[bool, str]:
    command = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        spec,
    ]
    completed = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = (completed.stdout or "") + (completed.stderr or "")
    output = output.strip()
    if completed.returncode == 0:
        importlib.invalidate_caches()
        return True, output
    preview = "\n".join(output.splitlines()[-8:]) if output else f"退出码 {completed.returncode}"
    return False, preview


def _log_pip_failure(spec: str, detail: str) -> None:
    _log(f"!! 自动安装失败：{spec}")
    if detail:
        for line in detail.splitlines():
            _log(f"    {line}")
    _log("请在命令提示符中手动执行：")
    _log(f"    {_python_command('-m', 'pip', 'install', spec)}")


def _check_python() -> bool:
    version = sys.version_info
    bitness = "64 位" if _is_64bit_python() else "32 位"
    _log(f"Python：{version.major}.{version.minor}.{version.micro}（{bitness}）")
    _log(f"    解释器：{sys.executable}")
    ok = True
    if (version.major, version.minor) < REQUIRED_PYTHON:
        _log(
            f"!! Python 版本过低。本程序需要 Python {REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]} 或更高。"
        )
        _log("安装方法：打开 https://www.python.org/downloads/ 下载 64 位安装包。")
        _log("    安装时勾选 Add python.exe to PATH，以及 tcl/tk 和 pip。")
        ok = False
    if not _is_64bit_python():
        _log("!! 当前是 32 位 Python。程序自带的 ezjww 库只支持 64 位。")
        _log("安装方法：卸载 32 位 Python，改装 64 位 Python 3.9 或更高。")
        _log("    下载地址：https://www.python.org/downloads/")
        ok = False
    return ok


def _check_tkinter() -> bool:
    try:
        import tkinter  # noqa: F401
    except Exception as exc:
        _log(f"!! 未安装 tkinter（程序界面需要）。原因：{exc}")
        _log("安装方法：重新运行 Python 安装程序，选择 Modify，勾选 tcl/tk and IDLE。")
        _log("    或从 https://www.python.org/downloads/ 重新安装 64 位 Python。")
        return False
    _log("tkinter：已安装（程序界面）")
    return True


def _check_and_install_pillow() -> bool:
    current = _installed_version("pillow")
    need = current is None or current < REQUIRED_PILLOW
    if not need:
        _log(
            f"Pillow：已安装 {_format_version(current)}（PDF 渲染需要，要求 >= {_format_version(REQUIRED_PILLOW)}）"
        )
        return True
    spec = "Pillow>=9.0.0"
    if current is None:
        _log("Pillow：未安装，正在自动安装（PDF 渲染需要）...")
    else:
        _log(
            f"Pillow：已安装 {_format_version(current)}，低于要求 {_format_version(REQUIRED_PILLOW)}，正在自动升级..."
        )
    ok, detail = _pip_install(spec)
    if not ok:
        _log_pip_failure(spec, detail)
        return False
    installed = _installed_version("pillow")
    if installed is None or installed < REQUIRED_PILLOW:
        _log("!! Pillow 安装后仍不可用。")
        _log("请在命令提示符中手动执行：")
        _log(f"    {_python_command('-m', 'pip', 'install', spec)}")
        return False
    _log(f"Pillow：自动安装成功，当前版本 {_format_version(installed)}")
    return True


def _check_and_install_pypdf() -> bool:
    current = _installed_version("pypdf")
    need = current is None or current < REQUIRED_PYPDF
    if not need:
        _log(
            f"pypdf：已安装 {_format_version(current)}（PDF 合并需要，要求 >= {_format_version(REQUIRED_PYPDF)}）"
        )
        return True
    spec = "pypdf>=4.0.0"
    if current is None:
        _log("pypdf：未安装，正在自动安装（PDF 打印需要）...")
    else:
        _log(
            f"pypdf：已安装 {_format_version(current)}，低于要求 {_format_version(REQUIRED_PYPDF)}，正在自动升级..."
        )
    ok, detail = _pip_install(spec)
    if not ok:
        _log_pip_failure(spec, detail)
        return False
    installed = _installed_version("pypdf")
    if installed is None or installed < REQUIRED_PYPDF:
        _log("!! pypdf 安装后仍不可用。")
        _log("请在命令提示符中手动执行：")
        _log(f"    {_python_command('-m', 'pip', 'install', spec)}")
        return False
    _log(f"pypdf：自动安装成功，当前版本 {_format_version(installed)}")
    return True


def _check_and_install_ezdxf() -> bool:
    current = _installed_version("ezdxf")
    need = current is None or current < REQUIRED_EZDXF
    if not need:
        _log(f"ezdxf：已安装 {_format_version(current)}（写出 DXF 需要，要求 >= {_format_version(REQUIRED_EZDXF)}）")
        return True
    spec = "ezdxf>=1.4.0"
    if current is None:
        _log("ezdxf：未安装，正在自动安装（写出 DXF 需要）...")
    else:
        _log(
            f"ezdxf：已安装 {_format_version(current)}，低于要求 {_format_version(REQUIRED_EZDXF)}，正在自动升级..."
        )
    ok, detail = _pip_install(spec)
    if not ok:
        _log_pip_failure(spec, detail)
        return False
    installed = _installed_version("ezdxf")
    if installed is None or installed < REQUIRED_EZDXF:
        _log("!! ezdxf 安装后仍不可用。")
        _log("请在命令提示符中手动执行：")
        _log(f"    {_python_command('-m', 'pip', 'install', spec)}")
        return False
    _log(f"ezdxf：自动安装成功，当前版本 {_format_version(installed)}")
    return True


def _ezjww_manual_help(wheel: Path | None) -> None:
    if wheel is not None:
        _log("请在命令提示符中手动执行：")
        _log(f"    {_python_command('-m', 'pip', 'install', '--force-reinstall', str(wheel))}")
        return
    _log("本机没有找到程序自带的简体中文 ezjww 安装包（wheel）。")
    _log(f"    期望位置：{EZJWW_WHEEL_DIR}\\ezjww-*.whl")
    _log("安装方法（任选其一）：")
    _log("    1. 从已经编好的电脑拷贝 _vendor\\ezjww\\dist\\ezjww-*.whl 到本机相同目录，然后执行：")
    _log(f"       {_python_command('-m', 'pip', 'install', '--force-reinstall', str(EZJWW_WHEEL_DIR / 'ezjww-*.whl'))}")
    _log(f"    2. 按 {EZJWW_FORK_DOC} 在本机安装 Rust 和 maturin 后重新构建。")


def _check_and_install_ezjww() -> bool:
    if not _is_64bit_python():
        _log("ezjww：跳过安装（当前 Python 不是 64 位）。")
        return False
    wheel = _latest_ezjww_wheel()
    current = _installed_version("ezjww")
    need = current is None or current < REQUIRED_EZJWW
    if not need:
        _log(
            f"ezjww：已安装 {_format_version(current)}（简体中文 JWW 解析库，要求 >= {_format_version(REQUIRED_EZJWW)}）"
        )
        return True
    if current is None:
        _log("ezjww：未安装（读取 JWW 需要简体中文解析库）。")
    else:
        _log(
            f"ezjww：已安装 {_format_version(current)}，低于要求或不是本程序自带的简体中文版。"
        )
    if wheel is None:
        _ezjww_manual_help(None)
        return False
    _log(f"正在用程序自带库安装：{wheel.name}")
    ok, detail = _pip_install(str(wheel))
    if not ok:
        _log_pip_failure(str(wheel), detail)
        _ezjww_manual_help(wheel)
        return False
    installed = _installed_version("ezjww")
    if installed is None or installed < REQUIRED_EZJWW:
        _log("!! ezjww 安装后仍不可用。")
        _ezjww_manual_help(wheel)
        return False
    _log(f"ezjww：自动安装成功，当前版本 {_format_version(installed)}")
    return True


def _check_tkinterdnd2() -> None:
    dnd_init = VENDOR_DIR / "tkinterdnd2" / "__init__.py"
    if dnd_init.is_file():
        _log(f"文件拖放组件 tkinterdnd2：程序已自带（{dnd_init.parent}）")
        _log("    无需另外安装。若拖放不可用，请用「添加文件」按钮选择 JWW。")
        return
    _log("!! 未找到程序自带的文件拖放组件 tkinterdnd2。")
    _log(f"    期望位置：{VENDOR_DIR}\\tkinterdnd2")
    _log("安装方法：从已经装好本程序的电脑拷贝 _vendor\\tkinterdnd2 目录到本机相同位置。")
    _log("    没有该组件时仍可运行，只是不能把文件拖进列表，请改用「添加文件」。")


def _configured_path_is_file(spec: str | Path | None) -> bool:
    text = str(spec or "").strip().strip('"')
    if not text:
        return False
    try:
        return Path(text).is_file()
    except OSError:
        return False


def _looks_like_filesystem_path(spec: str) -> bool:
    text = str(spec or "").strip()
    if not text:
        return False
    path = Path(text)
    return path.is_absolute() or bool(getattr(path, "drive", "")) or "/" in text or "\\" in text


def _resolve_font_file(spec: str | Path | None) -> Path | None:
    text = str(spec or "").strip().strip('"')
    if not text:
        return None
    if _looks_like_filesystem_path(text):
        path = Path(text)
        return path if path.is_file() else None
    from jww_to_dwg.pdf_fonts import find_shx_font

    return find_shx_font(text)


def inspect_external_runtime_files(
    *,
    oda_path: str | Path | None,
    shx_font: str | Path | None,
    big_font: str | Path | None,
) -> list[dict[str, str]]:
    """Check ODA converter and the two SHX glyph files. Does not raise."""
    items: list[dict[str, str]] = []

    oda_text = str(oda_path or "").strip()
    if oda_text:
        oda_ok = _configured_path_is_file(oda_text)
        oda_resolved = oda_text if oda_ok else ""
        oda_detail = (
            f"ODA File Converter：已找到（{oda_text}）"
            if oda_ok
            else f"ODA File Converter 不存在或路径不正确：{oda_text}"
        )
    else:
        from jww_to_dwg.oda_converter import find_oda_executable

        found = find_oda_executable()
        oda_ok = found is not None
        oda_resolved = str(found) if found is not None else ""
        oda_detail = (
            f"ODA File Converter：已找到（{found}）"
            if oda_ok
            else "未指定 ODA File Converter，且未能自动找到 ODAFileConverter.exe。"
        )
    items.append(
        {
            "label": "ODA 程序",
            "configured": oda_text,
            "resolved": oda_resolved,
            "ok": "1" if oda_ok else "0",
            "detail": oda_detail,
        }
    )

    for label, spec, empty_msg in (
        ("SHX 字体", shx_font, "未填写 SHX 字体文件路径。"),
        ("大字体", big_font, "未填写大字体（字形）文件路径。"),
    ):
        text = str(spec or "").strip()
        found = _resolve_font_file(text)
        if found is not None:
            detail = f"{label}：已找到（{found}）"
            items.append(
                {
                    "label": label,
                    "configured": text,
                    "resolved": str(found),
                    "ok": "1",
                    "detail": detail,
                }
            )
            continue
        if not text:
            detail = empty_msg
        else:
            detail = f"{label}文件不存在或路径不正确：{text}"
        items.append(
            {
                "label": label,
                "configured": text,
                "resolved": "",
                "ok": "0",
                "detail": detail,
            }
        )
    return items


def format_external_file_warning(items: list[dict[str, str]]) -> str:
    missing = [item for item in items if item.get("ok") != "1"]
    if not missing:
        return ""
    lines = [
        "启动时检查到下列文件不存在或路径不正确。",
        "请到「文件与输出」页指定 ODA 程序，到「文字设置」页指定两个字形文件。",
        "",
    ]
    for item in missing:
        lines.append(f"· {item.get('detail', item.get('label', ''))}")
    return "\n".join(lines)


def describe_oda_dependency(configured_path: str | Path | None = None) -> list[str]:
    """Return log lines for ODA File Converter. Safe to call after the UI has a saved path."""
    from jww_to_dwg.oda_converter import find_oda_executable

    lines: list[str] = []
    configured = str(configured_path or "").strip()
    if configured and not Path(configured).is_file():
        lines.append(f"!! 已保存的 ODA 路径无效：{configured}")
    found = find_oda_executable(configured or None)
    if found is not None:
        lines.append(f"ODA File Converter：已找到（{found}）")
        lines.append("    用于把中间 DXF 转成 DWG，无需打开 AutoCAD。")
        return lines
    lines.append("!! ODA File Converter：未检测到。写出 DWG 必须安装该免费程序。")
    lines.append("安装方法：")
    lines.append(f"    1. 浏览器打开 {ODA_DOWNLOAD_URL}")
    lines.append("    2. 下载 Windows 版 ODA File Converter 并安装（约几十 MB，免费）。")
    lines.append("    3. 回到本程序「文件与输出」页，在「ODA 程序」中浏览选择 ODAFileConverter.exe")
    lines.append("       常见路径：C:\\Program Files\\ODA\\ODAFileConverter\\ODAFileConverter.exe")
    lines.append("       或：C:\\Program Files\\ODA\\ODAFileConverter 26.4.0\\ODAFileConverter.exe")
    return lines


def _show_failure_window(lines: list[str]) -> None:
    try:
        import tkinter as tk
        from tkinter import scrolledtext, ttk
    except Exception:
        return

    root = tk.Tk()
    root.title("JWW 转 DWG 工具")
    root.geometry("860x520+120+80")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)

    body = ttk.Frame(root, padding=8)
    body.grid(row=0, column=0, sticky="nsew")
    body.columnconfigure(0, weight=1)
    body.rowconfigure(1, weight=1)

    ttk.Label(
        body,
        text="启动时缺少必要依赖，程序无法继续。请按下面说明安装后重新打开。",
        wraplength=820,
        justify="left",
    ).grid(row=0, column=0, sticky="w", pady=(0, 8))

    log_text = scrolledtext.ScrolledText(body, height=20, wrap="word")
    log_text.grid(row=1, column=0, sticky="nsew")
    log_text.insert("1.0", "\n".join(lines) + "\n")
    log_text.configure(state="disabled")

    bottom = ttk.Frame(root, padding=(8, 8))
    bottom.grid(row=1, column=0, sticky="ew")
    bottom.columnconfigure(0, weight=1)

    def copy_log() -> None:
        content = log_text.get("1.0", "end-1c")
        root.clipboard_clear()
        root.clipboard_append(content)

    ttk.Button(bottom, text="复制日志", command=copy_log).grid(row=0, column=0, sticky="w")
    ttk.Button(bottom, text="退出程序", command=root.destroy).grid(row=0, column=1, sticky="e")
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()


def ensure_runtime_dependencies() -> bool:
    """Check (and if possible install) Python packages. Do not install Rust or ODA."""
    global _CHECKED, _PYTHON_DEPS_OK
    if _CHECKED:
        return _PYTHON_DEPS_OK
    _CHECKED = True
    _STARTUP_LOG.clear()
    _log("-------- 运行依赖检查 --------")
    python_ok = _check_python()
    tk_ok = _check_tkinter()
    ezdxf_ok = False
    ezjww_ok = False
    pypdf_ok = False
    pillow_ok = False
    if python_ok:
        ezdxf_ok = _check_and_install_ezdxf()
        ezjww_ok = _check_and_install_ezjww()
        pypdf_ok = _check_and_install_pypdf()
        pillow_ok = _check_and_install_pillow()
    else:
        _log("已跳过 Python 包安装（请先按上面说明安装合适的 Python）。")
    _check_tkinterdnd2()
    _PYTHON_DEPS_OK = python_ok and tk_ok and ezdxf_ok and ezjww_ok and pypdf_ok and pillow_ok
    if _PYTHON_DEPS_OK:
        _log("Python 包依赖已就绪。")
    else:
        _log("-------- 依赖检查未通过，请按上面说明安装后重新打开程序 --------")
        _show_failure_window(_STARTUP_LOG)
    return _PYTHON_DEPS_OK
