from __future__ import annotations

import colorsys
import math
import random
import shutil
import sys
import threading
import tkinter as tk
from pathlib import Path
from typing import Any
from tkinter import filedialog, font as tkfont, messagebox, scrolledtext, simpledialog, ttk

from jww_to_dwg.bootstrap import (
    ensure_runtime_dependencies,
    format_external_file_warning,
    get_startup_dependency_log,
    inspect_external_runtime_files,
)

if not ensure_runtime_dependencies():
    raise SystemExit(1)

from jww_to_dwg.config_manager import ConfigManager
from jww_to_dwg.scheme_manager import (
    apply_scheme_to_config,
    delete_scheme,
    extract_scheme_settings,
    get_scheme,
    list_scheme_names,
    load_scheme_store,
    normalize_scheme_name,
    save_scheme_store,
    scheme_store_load_error,
    upsert_scheme,
)
from jww_to_dwg.geometry_settings import (
    CAD_COLOR_OPTIONS,
    JWW_LINE_COLOR_DEFS,
    LineCircleArcSettings,
    cad_color_from_label,
    cad_color_hex,
    cad_color_label,
    normalize_line_color_mappings,
    normalize_point_diameter_mappings,
    validate_line_circle_arc_settings,
)
from jww_to_dwg.oda_converter import ODA_VERSION_OPTIONS, find_oda_executable
from jww_to_dwg.dwg_split_settings import (
    DEFAULT_NAMING_SEPARATOR,
    DWG_ENGINE_CAD,
    DWG_ENGINE_LABELS,
    DWG_ENGINE_ODA,
    DwgSplitSettings,
    build_split_filename,
    normalize_naming_tag_order,
    validate_dwg_split_settings,
)
from jww_to_dwg.dwg_splitter import collect_split_output_paths, run_batch_dwg_split
from jww_to_dwg.dwg_merge_settings import (
    MERGE_LAYOUT_COLUMN,
    MERGE_LAYOUT_ROW,
    MERGE_NAME_FIXED,
    MERGE_NAME_LABELS,
    MERGE_NAME_TAGS,
    DwgMergeSettings,
    build_merge_filename,
    validate_dwg_merge_settings,
)
from jww_to_dwg.dwg_merger import run_dwg_merge
from jww_to_dwg.file_io import copy2_with_retry
from jww_to_dwg.cad_pdf_printer import (
    CAD_APPLICATION_OPTIONS,
    CAD_PLOT_STYLE_OPTIONS,
    is_cad_pdf_available,
    list_cad_pdf_plot_devices,
    probe_running_cad_match,
)
from jww_to_dwg.pdf_print_settings import (
    CAD_APPLICATION_AUTOCAD,
    DEFAULT_CAD_PLOT_DEVICE,
    DEFAULT_CAD_PLOT_STYLE,
    ORIENTATION_ADAPTIVE,
    ORIENTATION_LABELS,
    ORIENTATION_LANDSCAPE,
    ORIENTATION_PORTRAIT,
    PAPER_SIZE_OPTIONS,
    DEFAULT_COMBINED_PDF_NAME,
    PDF_COMBINED_NAME_FIXED,
    PDF_COMBINED_NAME_LABELS,
    PDF_COMBINED_NAME_TAGS,
    PDF_MODE_COMBINED,
    PDF_MODE_SINGLE,
    PDF_MODE_LABELS,
    PDF_RENDERER_CAD,
    PDF_RENDERER_LABELS,
    PDF_RENDERER_PROGRAM,
    PRINT_STYLE_COLOR,
    PRINT_STYLE_LABELS,
    PRINT_STYLE_MONOCHROME,
    PdfPrintSettings,
    validate_pdf_print_settings,
)
from jww_to_dwg.pdf_printer import run_batch_pdf_print
from jww_to_dwg.output_naming import (
    SAMPLE_SHEET_NUMBER,
    describe_overwrite_results,
    preview_named_file,
)
from jww_to_dwg.log_style import log_tag_for_message
from jww_to_dwg.program_help import PROGRAM_HELP_SECTIONS
from jww_to_dwg.job_control import (
    JobCancelled,
    JobControl,
    activate_job,
    deactivate_job,
)
from jww_to_dwg.pipeline import (
    CONVERT_NAME_LABELS,
    CONVERT_NAME_SOURCE,
    CONVERT_NAME_TAGS,
    ConversionOptions,
    normalize_convert_name_mode,
    run_batch_conversion,
)
from jww_to_dwg.titleblock_settings import (
    AttribTagStyle,
    DEFAULT_STAMP_HEIGHT,
    DEFAULT_STAMP_WIDTH,
    DEFAULT_PLAIN_STAMP_TAGS,
    DEFAULT_STAMP_SOURCE_MODE,
    FRAME_PLACE_MODE_PLAIN,
    FRAME_PLACE_MODE_WIRE,
    STAMP_SOURCE_DWG,
    STAMP_SOURCE_JWW,
    MAX_ATTRIB_TABLE_HEIGHT,
    MIN_ATTRIB_TABLE_HEIGHT,
    PlaceModeWireState,
    TitleblockSettings,
    WireLink,
    normalize_tag_name_list,
    rename_tag_in_list,
    retarget_tag_key,
    parse_attrib_table_height,
    reuse_tag_name_order,
    parse_frame_place_mode,
    parse_stamp_source_mode,
    place_mode_keeps_stamp_text,
    stamp_source_is_dwg,
    wire_state_key,
    parse_jww_index_set,
    parse_jww_pen_set,
    parse_optional_jww_pn,
    parse_titleblock_range,
    compare_jww_stamp_sheets,
    stamp_layout_brief,
    remap_wire_links_to_stamp_items,
    resolved_wire_targets,
    validate_titleblock_settings,
)
from jww_to_dwg.dwg_stamp import (
    inspect_dwg_stamps,
    parse_drawing_sheets_from_dwg,
    pick_representative_dwg_stamp_texts,
)
from jww_to_dwg.sheet_select import (
    SHEET_TABLE_DWG_PAGES,
    parse_drawing_sheets_from_file,
    pick_representative_stamp_texts,
    resolve_sheet_table_dwg_page,
    scan_jww_stamp_texts,
    sheet_cache_matches_sources,
    sheet_table_extra_tags,
    sheet_table_needs_reset,
)
from jww_to_dwg.sheet_select_ui import SheetSelectPanel
from jww_to_dwg.titleblock import (
    load_cad_frame_templates,
    load_frame_attribute_info,
    load_stamp_preview_primitives,
    remap_stamp_local_point,
    cad_text_tk_anchor,
    stamp_preview_width_factor,
    stamp_canvas_to_local,
    stamp_canvas_transform,
    stamp_local_to_canvas,
    stamp_preview_covers_size,
    stamp_wheel_zoom_factor,
    stamp_zoom_to_window,
    stamp_zoom_toward,
    _tk_event_number,
)
from jww_to_dwg.dimension_settings import (
    MODE_ARROW,
    MODE_DOT,
    MODE_TICK45,
    DimensionSettings,
    validate_dimension_settings,
)
from jww_to_dwg.lineweight_utils import (
    PDF_TEXT_STROKE_MEDIUM,
    PDF_TEXT_STROKE_THICK,
    PDF_TEXT_STROKE_THIN,
    PDF_TEXT_STROKE_THINNEST,
    normalize_pdf_text_stroke_level,
)
from jww_to_dwg.text_settings import (
    DEFAULT_BIG_FONT,
    DEFAULT_CAD_STYLE_NAME,
    DEFAULT_SHX_FONT,
    JWW_TEXT_DEFS,
    TextSettings,
    normalize_text_mappings,
    parse_text_replacement_pattern,
    validate_text_settings,
)


APP_TITLE = "JWW 转 DWG 工具"
WIRE_ROW_HEIGHT = 28
WIRE_TAG_SAMPLE_GAP_PX = 18
WIRE_TAG_NAME_PAD_PX = 10
WIRE_HEADER_HEIGHT = 24
WIRE_LIST_HEIGHT = 280
SPLIT_NAMING_LIST_MIN_HEIGHT = 80
SPLIT_NAMING_LIST_MAX_HEIGHT = 480
SPLIT_NAMING_LIST_DEFAULT_HEIGHT = 140
WIRE_ROW_EVEN_BG = "#ffffff"
WIRE_ROW_ODD_BG = "#e7eef7"
WIRE_ROW_SELECTED_BG = "#cfe3ff"


def wire_link_color(tag: str) -> str:
    """Stable, distinct color for one attribute-to-stamp wire."""
    seed = abs(hash(f"jww-wire::{tag}"))
    hue = (seed % 360) / 360.0
    sat = 0.70 + (seed % 21) / 100.0
    val = 0.62 + ((seed // 21) % 22) / 100.0
    red, green, blue = colorsys.hsv_to_rgb(hue, sat, val)
    return f"#{int(red * 255):02x}{int(green * 255):02x}{int(blue * 255):02x}"
APP_DIR = Path(__file__).resolve().parent.parent
VENDOR_DIR = APP_DIR / "_vendor"
CONFIG_PATH = APP_DIR / "app_config.json"
SCHEMES_PATH = APP_DIR / "app_schemes.json"
CAD_COLOR_COMBO_VALUES = [label for _code, label in CAD_COLOR_OPTIONS]

if str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))
try:
    from tkinterdnd2 import CF_HDROP, COPY, DND_FILES, TkinterDnD
except ImportError:  # pragma: no cover
    CF_HDROP = None
    COPY = "copy"
    DND_FILES = None
    TkinterDnD = None


def page_mousewheel_steps(delta: object, num: object) -> int | None:
    """Convert a wheel event into canvas yview units. Positive is down."""
    try:
        delta_val = int(float(delta or 0))
    except (TypeError, ValueError):
        delta_val = 0
    try:
        num_val = int(float(num or 0))
    except (TypeError, ValueError):
        num_val = 0
    if delta_val:
        steps = int(-delta_val / 120)
        if steps == 0:
            steps = -1 if delta_val > 0 else 1
        return steps
    if num_val == 4:
        return -1
    if num_val == 5:
        return 1
    return None


class ScrollableFrame(ttk.Frame):
    """Notebook page that scrolls as a whole; inner comboboxes and sliders ignore the wheel."""

    _SCROLL_TAG = "JwwPageScroll"
    _instances: list[ScrollableFrame] = []
    _class_bindings_ready = False

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.canvas = tk.Canvas(self, highlightthickness=0)
        self.scroll_y = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.scroll_x = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        self.inner = ttk.Frame(self.canvas)
        self.inner.bind("<Configure>", self._on_inner_configure)
        self._window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scroll_y.set, xscrollcommand=self.scroll_x.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scroll_y.grid(row=0, column=1, sticky="ns")
        self.scroll_x.grid(row=1, column=0, sticky="ew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        ScrollableFrame._instances.append(self)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._install_page_wheel()
        self._apply_page_scroll_bindtags(self)
        self.after_idle(lambda: self._apply_page_scroll_bindtags(self))

    def _install_page_wheel(self) -> None:
        if ScrollableFrame._class_bindings_ready:
            return
        ScrollableFrame._class_bindings_ready = True
        self.bind_class(self._SCROLL_TAG, "<MouseWheel>", ScrollableFrame._dispatch_wheel)
        self.bind_class(self._SCROLL_TAG, "<Button-4>", ScrollableFrame._dispatch_wheel)
        self.bind_class(self._SCROLL_TAG, "<Button-5>", ScrollableFrame._dispatch_wheel)
        self.bind_all("<MouseWheel>", ScrollableFrame._dispatch_wheel, add="+")
        self.bind_all("<Button-4>", ScrollableFrame._dispatch_wheel, add="+")
        self.bind_all("<Button-5>", ScrollableFrame._dispatch_wheel, add="+")

    def _on_destroy(self, _event: tk.Event | None = None) -> None:
        try:
            ScrollableFrame._instances.remove(self)
        except ValueError:
            pass

    def _on_inner_configure(self, event: tk.Event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self._apply_page_scroll_bindtags(event.widget)

    def _apply_page_scroll_bindtags(self, widget: tk.Misc) -> None:
        stack: list[tk.Misc] = [widget]
        while stack:
            current = stack.pop()
            try:
                tags = list(current.bindtags())
            except tk.TclError:
                continue
            if self._SCROLL_TAG not in tags:
                tags.insert(0, self._SCROLL_TAG)
                try:
                    current.bindtags(tuple(tags))
                except tk.TclError:
                    continue
            try:
                stack.extend(current.winfo_children())
            except tk.TclError:
                continue

    @staticmethod
    def _as_widget(target: object) -> tk.Misc | None:
        if isinstance(target, tk.Misc):
            return target
        if isinstance(target, str):
            for frame in ScrollableFrame._instances:
                try:
                    return frame.nametowidget(target)
                except tk.TclError:
                    continue
        return None

    @classmethod
    def _frame_for_widget(cls, widget: tk.Misc | None) -> ScrollableFrame | None:
        current: tk.Misc | None = widget
        seen: set[int] = set()
        while current is not None and id(current) not in seen:
            seen.add(id(current))
            if isinstance(current, ScrollableFrame):
                return current
            current = getattr(current, "master", None)
        return None

    @classmethod
    def _frame_at_pointer(cls) -> ScrollableFrame | None:
        for frame in cls._instances:
            try:
                if not frame.winfo_ismapped():
                    continue
                pointer_x, pointer_y = frame.winfo_pointerxy()
                left = int(frame.winfo_rootx())
                top = int(frame.winfo_rooty())
                right = left + int(frame.winfo_width())
                bottom = top + int(frame.winfo_height())
            except tk.TclError:
                continue
            if left <= pointer_x < right and top <= pointer_y < bottom:
                return frame
        return None

    @classmethod
    def _dispatch_wheel(cls, event: tk.Event) -> str | None:
        widget = cls._as_widget(getattr(event, "widget", None))
        if widget is not None and bool(getattr(widget, "_jww_wheel_zoom", False)):
            return None
        frame = cls._frame_for_widget(widget) or cls._frame_at_pointer()
        if frame is None:
            return None
        return frame._scroll_page(event)

    def _scroll_page(self, event: tk.Event) -> str:
        steps = page_mousewheel_steps(getattr(event, "delta", 0), getattr(event, "num", 0))
        if steps:
            self.canvas.yview_scroll(steps, "units")
        return "break"

    def _on_canvas_configure(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window_id, width=event.width)


class FileListbox(tk.Listbox):
    """Listbox with Windows-style Ctrl / Shift / rubber-band selection."""

    _DRAG_THRESHOLD = 4

    def __init__(self, parent: tk.Misc, **kwargs: object) -> None:
        kwargs.setdefault("selectmode", tk.EXTENDED)
        kwargs.setdefault("exportselection", False)
        super().__init__(parent, **kwargs)
        self._press: dict[str, object] | None = None
        self._marquee: tk.Toplevel | None = None
        self._marquee_active = False
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Control-a>", self._select_all)
        self.bind("<Control-A>", self._select_all)

    def _on_press(self, event: tk.Event) -> None:
        self.focus_set()
        ctrl = bool(event.state & 0x0004)
        shift = bool(event.state & 0x0001)
        self._press = {
            "x": event.x,
            "y": event.y,
            "ctrl": ctrl,
            "shift": shift,
            "base": set(self.curselection()) if ctrl and not shift else set(),
        }
        self._marquee_active = False

    def _on_drag(self, event: tk.Event) -> str | None:
        if self._press is None or bool(self._press["shift"]):
            return None
        dx = abs(event.x - int(self._press["x"]))
        dy = abs(event.y - int(self._press["y"]))
        if not self._marquee_active and dx < self._DRAG_THRESHOLD and dy < self._DRAG_THRESHOLD:
            return None
        self._marquee_active = True
        if event.y < 0:
            self.yview_scroll(-1, "units")
        elif event.y > self.winfo_height():
            self.yview_scroll(1, "units")
        x0 = int(self._press["x"])
        y0 = int(self._press["y"])
        self._show_marquee(x0, y0, event.x, event.y)
        self._select_box(y0, event.y, set(self._press["base"]))
        return "break"

    def _on_release(self, event: tk.Event) -> str | None:
        was_marquee = self._marquee_active
        self._hide_marquee()
        self._press = None
        self._marquee_active = False
        if was_marquee:
            return "break"
        return None

    def _select_box(self, y0: int, y1: int, extra: set[int]) -> None:
        if self.size() <= 0:
            return
        first = min(self.nearest(y0), self.nearest(y1))
        last = max(self.nearest(y0), self.nearest(y1))
        selected = set(range(first, last + 1)) | extra
        self.selection_clear(0, "end")
        for index in sorted(selected):
            self.selection_set(index)
        self.activate(last)
        self.see(last if y1 >= y0 else first)

    def _show_marquee(self, x0: int, y0: int, x1: int, y1: int) -> None:
        left = min(x0, x1)
        top = min(y0, y1)
        width = max(abs(x1 - x0), 1)
        height = max(abs(y1 - y0), 1)
        left = max(0, min(left, self.winfo_width() - 1))
        top = max(0, min(top, self.winfo_height() - 1))
        width = min(width, self.winfo_width() - left)
        height = min(height, self.winfo_height() - top)
        screen_x = self.winfo_rootx() + left
        screen_y = self.winfo_rooty() + top
        if self._marquee is None:
            band = tk.Toplevel(self)
            band.overrideredirect(True)
            band.attributes("-topmost", True)
            try:
                band.attributes("-alpha", 0.28)
            except tk.TclError:
                pass
            band.configure(bg="#3399FF")
            band.transient(self.winfo_toplevel())
            self._marquee = band
        self._marquee.geometry(f"{width}x{height}+{screen_x}+{screen_y}")

    def _hide_marquee(self) -> None:
        if self._marquee is not None:
            self._marquee.destroy()
            self._marquee = None

    def _select_all(self, _event: tk.Event | None = None) -> str:
        if self.size() > 0:
            self.selection_set(0, "end")
        return "break"


class ColorSwatch(tk.Frame):
    def __init__(self, parent: tk.Misc, color_hex: str, width: int = 88, height: int = 26) -> None:
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=color_hex,
            highlightthickness=1,
            highlightbackground="#808080",
            bd=0,
        )
        self.pack_propagate(False)
        self.grid_propagate(False)

    def set_color(self, color_hex: str) -> None:
        self.configure(bg=color_hex)


class ColorDot(tk.Canvas):
    def __init__(self, parent: tk.Misc, color_hex: str, size: int = 22) -> None:
        bg = ttk.Style().lookup("TFrame", "background") or "SystemButtonFace"
        super().__init__(
            parent,
            width=size,
            height=size,
            background=bg,
            highlightthickness=0,
            bd=0,
        )
        pad = 1
        self._oval = self.create_oval(
            pad,
            pad,
            size - pad,
            size - pad,
            fill=color_hex,
            outline="#808080",
            width=1,
        )

    def set_color(self, color_hex: str) -> None:
        self.itemconfigure(self._oval, fill=color_hex)


class CadColorCombo(tk.Frame):
    def __init__(self, parent: tk.Misc, textvariable: tk.StringVar) -> None:
        super().__init__(
            parent,
            highlightthickness=1,
            highlightbackground="#808080",
            bg="white",
        )
        self.var = textvariable
        self._popup: tk.Toplevel | None = None
        self._root_bind_id: str | None = None

        self._swatch = ColorSwatch(self, "#808080", width=28, height=16)
        self._swatch.pack(side="left", padx=(4, 6), pady=3)
        self._label = tk.Label(self, textvariable=self.var, bg="white", anchor="w")
        self._label.pack(side="left", fill="x", expand=True)
        self._arrow = tk.Label(self, text="▼", bg="white", padx=6)
        self._arrow.pack(side="right")
        self._enabled = True

        for widget in (self, self._label, self._arrow, self._swatch):
            widget.bind("<Button-1>", self._toggle_popup)
        self.var.trace_add("write", lambda *_args: self._refresh_swatch())
        self._refresh_swatch()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self._close_popup()
        bg = "white" if self._enabled else "#f0f0f0"
        fg = "black" if self._enabled else "#808080"
        self.configure(bg=bg, highlightbackground="#808080")
        self._label.configure(bg=bg, fg=fg)
        self._arrow.configure(bg=bg, fg=fg)
        if self._enabled:
            self._refresh_swatch()
        else:
            self._swatch.set_color("#c0c0c0")

    def _refresh_swatch(self) -> None:
        code = cad_color_from_label(self.var.get())
        self._swatch.set_color(cad_color_hex(code))

    def _toggle_popup(self, _event: tk.Event | None = None) -> None:
        if not self._enabled:
            return
        if self._popup is not None:
            self._close_popup()
            return
        self._open_popup()

    def _open_popup(self) -> None:
        popup = tk.Toplevel(self)
        popup.wm_overrideredirect(True)
        popup.configure(bg="#808080")
        self._popup = popup

        self.update_idletasks()
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height()
        width = max(self.winfo_width(), 180)
        popup.geometry(f"{width}x{min(19 * 28, 360)}+{x}+{y}")

        outer = tk.Frame(popup, bg="white")
        outer.pack(fill="both", expand=True, padx=1, pady=1)
        canvas = tk.Canvas(outer, bg="white", highlightthickness=0)
        scroll = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg="white")
        inner.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        for code, label in CAD_COLOR_OPTIONS:
            row = tk.Frame(inner, bg="white")
            row.pack(fill="x")
            swatch = ColorSwatch(row, cad_color_hex(code), width=28, height=16)
            swatch.pack(side="left", padx=(6, 8), pady=4)
            text = tk.Label(row, text=label, bg="white", anchor="w")
            text.pack(side="left", fill="x", expand=True)

            def _paint(_event: tk.Event, target: tk.Frame = row, label_widget: tk.Label = text, color: str = "#e6f0ff") -> None:
                target.configure(bg=color)
                label_widget.configure(bg=color)

            def _clear(_event: tk.Event, target: tk.Frame = row, label_widget: tk.Label = text) -> None:
                target.configure(bg="white")
                label_widget.configure(bg="white")

            for widget in (row, swatch, text):
                widget.bind("<Button-1>", lambda _event, value=label: self._choose(value))
                widget.bind("<Enter>", _paint)
                widget.bind("<Leave>", _clear)

        popup.bind("<Escape>", lambda _event: self._close_popup())
        self.after_idle(self._bind_root_click)
        popup.focus_set()

    def _bind_root_click(self) -> None:
        if self._popup is None:
            return
        self._root_bind_id = self.winfo_toplevel().bind("<Button-1>", self._on_root_click, add="+")

    def _on_root_click(self, event: tk.Event) -> None:
        if self._popup is None:
            return
        widget = str(event.widget)
        if widget.startswith(str(self)) or widget.startswith(str(self._popup)):
            return
        self._close_popup()

    def _choose(self, value: str) -> None:
        self.var.set(value)
        self._close_popup()

    def _close_popup(self) -> None:
        if self._popup is not None:
            self._popup.destroy()
            self._popup = None
        if self._root_bind_id is not None:
            try:
                self.winfo_toplevel().unbind("<Button-1>", self._root_bind_id)
            except tk.TclError:
                pass
            self._root_bind_id = None


class JwwToDwgApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.config_manager = ConfigManager(CONFIG_PATH)
        self.root.title(APP_TITLE)
        self._build_variables()
        self._build_ui()
        self._restore_state()
        self.root.protocol("WM_DELETE_WINDOW", self.on_exit)

    def _build_variables(self) -> None:
        ui = self.config_manager.data["ui"]
        self.output_dir_var = tk.StringVar(value=ui.get("output_dir", ""))
        self.same_as_jww_var = tk.BooleanVar(value=bool(ui.get("same_as_jww", True)))
        self.oda_exe_var = tk.StringVar(value=ui.get("oda_exe", ""))
        self.oda_version_var = tk.StringVar(value=ui.get("oda_version", "ACAD2018"))
        self.keep_dxf_var = tk.BooleanVar(value=bool(ui.get("keep_dxf", True)))
        self.overwrite_same_name_var = tk.BooleanVar(value=bool(ui.get("overwrite_same_name", False)))
        self.hide_oda_ui_var = tk.BooleanVar(value=bool(ui.get("hide_oda_ui", False)))
        self.convert_name_mode_var = tk.StringVar(
            value=normalize_convert_name_mode(str(ui.get("convert_name_mode", CONVERT_NAME_SOURCE) or CONVERT_NAME_SOURCE))
        )
        self.convert_naming_example_var = tk.StringVar(value="")
        self._init_geometry_variables()
        self._init_text_variables()
        self._init_dimension_variables()
        self._init_titleblock_variables()
        self._init_dwg_split_variables()
        self._init_dwg_merge_variables()
        self._init_pdf_print_variables()
        self._scheme_applying = False
        self._logged_config_save_block = False
        self._scheme_store = load_scheme_store(SCHEMES_PATH)
        self.scheme_name_var = tk.StringVar(value=str(self._scheme_store.get("current") or ""))
        self.progress_text_var = tk.StringVar(value="")
        self.sub_progress_text_var = tk.StringVar(value="")
        self._conversion_running = False
        self._job: JobControl | None = None
        self._sheet_read_running = False
        self._titleblock_size_running = False
        self._wire_load_running = False
        self._active_action = "convert"
        self.convert_button: ttk.Button | None = None
        self.pause_button: ttk.Button | None = None
        self.cancel_button: ttk.Button | None = None
        self.titleblock_size_button: ttk.Button | None = None
        self._drop_widgets: list[tk.Widget] = []
        self._split_drop_widgets: list[tk.Widget] = []
        self._merge_drop_widgets: list[tk.Widget] = []

    def _init_geometry_variables(self) -> None:
        saved = self.config_manager.data.get("line_circle_arc", {})
        settings = LineCircleArcSettings.from_dict(saved if isinstance(saved, dict) else None)
        self.line_mapping_rows: list[dict[str, tk.Variable]] = []
        self.point_mapping_rows: list[dict[str, tk.Variable]] = []
        normalized_mappings = normalize_line_color_mappings(settings.line_color_mappings)
        self._pending_line_mappings = [item.to_dict() for item in normalized_mappings]
        normalized_points = normalize_point_diameter_mappings(settings.point_diameter_mappings)
        self._pending_point_mappings = [item.to_dict() for item in normalized_points]

    def _init_text_variables(self) -> None:
        saved = self.config_manager.data.get("text_settings", {})
        settings = TextSettings.from_dict(saved if isinstance(saved, dict) else None)
        self.text_mapping_rows: list[dict[str, tk.Variable]] = []
        normalized = normalize_text_mappings(settings.text_mappings)
        self._pending_text_mappings = [item.to_dict() for item in normalized]
        self.style_name_var = tk.StringVar(value=settings.style_name or DEFAULT_CAD_STYLE_NAME)
        self.shx_font_var = tk.StringVar(value=settings.shx_font or DEFAULT_SHX_FONT)
        self.use_big_font_var = tk.BooleanVar(value=bool(settings.use_big_font))
        self.big_font_var = tk.StringVar(value=settings.big_font or DEFAULT_BIG_FONT)
        self.skip_layers_var = tk.StringVar(value=settings.skip_layers)
        self.skip_layers_enabled_var = tk.BooleanVar(value=bool(settings.skip_layers_enabled))
        self.text_replace_rows: list[dict[str, Any]] = []
        self._pending_text_replacements = [item.to_dict() for item in settings.text_replacements]
        self._selected_text_replace_row: dict[str, Any] | None = None

    def _init_dimension_variables(self) -> None:
        saved = self.config_manager.data.get("dimension_settings", {})
        settings = DimensionSettings.from_dict(saved if isinstance(saved, dict) else None)
        self.dimension_mode_var = tk.StringVar(value=settings.mode or MODE_TICK45)
        self.tick_length_var = tk.StringVar(value=settings.tick_length)
        self.tick_width_var = tk.StringVar(value=settings.tick_width)
        self.tick_color_var = tk.StringVar(
            value=cad_color_label(settings.tick_color) or CAD_COLOR_COMBO_VALUES[0]
        )
        self.arrow_color_var = tk.StringVar(
            value=cad_color_label(settings.arrow_color) or CAD_COLOR_COMBO_VALUES[0]
        )
        self.arrow_length_var = tk.StringVar(value=settings.arrow_length)
        self.arrow_angle_var = tk.StringVar(value=settings.arrow_angle)
        self.dot_diameter_var = tk.StringVar(value=settings.dot_diameter)
        self.dot_color_var = tk.StringVar(
            value=cad_color_label(settings.dot_color) or CAD_COLOR_COMBO_VALUES[0]
        )
        self.force_angular_arrows_var = tk.BooleanVar(value=bool(settings.force_angular_arrows))
        self.dimension_line_ly_var = tk.StringVar(value=settings.line_ly)
        self.dimension_line_lc_var = tk.StringVar(value=settings.line_lc)
        self.dimension_line_lt_var = tk.StringVar(value=settings.line_lt)
        self.dimension_point_pt_var = tk.StringVar(value=settings.point_pt)
        self.rebuild_as_cad_var = tk.BooleanVar(value=bool(settings.rebuild_as_cad))
        self.dimension_text_cn_var = tk.StringVar(value=settings.text_cn)

    def _init_titleblock_variables(self) -> None:
        saved = self.config_manager.data.get("titleblock_settings", {})
        settings = TitleblockSettings.from_dict(saved if isinstance(saved, dict) else None)
        self.titleblock_enabled_var = tk.BooleanVar(value=bool(settings.enabled))
        self.titleblock_lg_var = tk.StringVar(value=settings.lg)
        self.titleblock_ly_var = tk.StringVar(value=settings.ly)
        self.titleblock_lc_var = tk.StringVar(value=settings.lc)
        self.titleblock_lt_var = tk.StringVar(value=settings.lt)
        self.titleblock_pn_var = tk.StringVar(value=getattr(settings, "pn", "") or "")
        self.titleblock_tolerance_var = tk.StringVar(value=settings.match_tolerance)
        self.titleblock_attrib_tolerance_var = tk.StringVar(value=settings.attrib_text_tolerance)
        self.titleblock_range_x_var = tk.StringVar(value=settings.range_x)
        self.titleblock_range_y_var = tk.StringVar(value=settings.range_y)
        self.frame_place_mode_var = tk.StringVar(value=parse_frame_place_mode(settings.frame_place_mode))
        self.stamp_source_mode_var = tk.StringVar(
            value=parse_stamp_source_mode(getattr(settings, "stamp_source_mode", DEFAULT_STAMP_SOURCE_MODE))
        )
        self._active_place_mode = parse_frame_place_mode(settings.frame_place_mode)
        self._active_stamp_source = parse_stamp_source_mode(getattr(settings, "stamp_source_mode", DEFAULT_STAMP_SOURCE_MODE))
        self._place_mode_switch_lock = False
        self._place_mode_wire_states = {
            FRAME_PLACE_MODE_WIRE: (
                settings.place_mode_wire_states.get(FRAME_PLACE_MODE_WIRE) or PlaceModeWireState()
            ).copy(),
            FRAME_PLACE_MODE_PLAIN: (
                settings.place_mode_wire_states.get(FRAME_PLACE_MODE_PLAIN) or PlaceModeWireState()
            ).copy(),
            STAMP_SOURCE_DWG: (
                settings.place_mode_wire_states.get(STAMP_SOURCE_DWG) or PlaceModeWireState()
            ).copy(),
        }
        self.stamp_width_var = tk.StringVar(value=settings.stamp_width or DEFAULT_STAMP_WIDTH)
        self.stamp_height_var = tk.StringVar(value=settings.stamp_height or DEFAULT_STAMP_HEIGHT)
        self._pending_tag_anchors = dict(settings.tag_anchors)
        self._pending_wire_links = dict(settings.wire_links)
        self._wire_text_count = str(settings.wire_text_count or "")
        self._wire_texts: list[dict[str, Any]] = list(getattr(settings, "wire_stamp_items", []) or [])
        self._wire_stamp_primitives: list[dict[str, Any]] = list(
            getattr(settings, "wire_stamp_primitives", []) or []
        )
        self._wire_stamp_zoom = 1.0
        self._wire_stamp_pan_x = 0.0
        self._wire_stamp_pan_y = 0.0
        self._wire_stamp_pan_last: tuple[float, float] | None = None
        self._wire_stamp_view_size: tuple[float, float] | None = None
        self._wire_pending_tag: str | None = None
        self._wire_loaded_tags = normalize_tag_name_list(getattr(settings, "wire_tag_order", []))
        self._wire_load_running = False
        self.wire_tag_show_only_var = tk.BooleanVar(
            value=bool(getattr(settings, "wire_show_only_selected", False))
        )
        self.wire_tag_count_var = tk.StringVar(value="已勾选 0 个标签")
        self.wire_tag_vars: dict[str, tk.BooleanVar] = {}
        self.wire_name_vars: dict[str, tk.StringVar] = {}
        self.wire_height_vars: dict[str, tk.StringVar] = {}
        self.wire_width_vars: dict[str, tk.StringVar] = {}
        self.wire_tag_widgets: dict[str, ttk.Checkbutton] = {}
        self.wire_height_entries: dict[str, ttk.Entry] = {}
        self.wire_width_entries: dict[str, ttk.Entry] = {}
        self.wire_tag_row_widgets: dict[str, dict[str, tk.Widget]] = {}
        self.wire_text_row_widgets: list[dict[str, tk.Widget]] = []
        self._wire_block_styles: dict[str, tuple[float, float]] | None = None
        self._wire_rebuilding = False
        self._wire_selected_text_index: int | None = None
        self._preview_frame_file = str(settings.preview_frame_file or "")
        self._stamp_origin_x = str(settings.stamp_origin_x or "").strip()
        self._stamp_origin_y = str(settings.stamp_origin_y or "").strip()
        self._stamp_origin_file = str(settings.stamp_origin_file or "").strip()
        self._anchor_focus_tag: str | None = None
        if isinstance(saved, dict) and "anchor_tags" in saved:
            self._anchor_list_tags = normalize_tag_name_list(settings.anchor_tags)
        else:
            self._anchor_list_tags = normalize_tag_name_list(
                settings.anchor_tags or settings.selected_attrib_tags
            )
        self._stamp_preview_data: dict[str, Any] | None = None
        self._stamp_size_trace_guard = False
        self._stamp_loading = False
        self._stamp_preview_seq = 0
        self._stamp_preview_job: str | None = None
        self._stamp_preview_ready_tries = 0
        self._stamp_preview_auto_failed = False
        self._stamp_zoom = 1.0
        self._stamp_pan_x = 0.0
        self._stamp_pan_y = 0.0
        self._stamp_pan_last: tuple[float, float] | None = None
        self._stamp_box_start: tuple[float, float] | None = None
        self._stamp_box_item: int | None = None
        self._stamp_box_active = False
        self._pending_titleblock_files = list(settings.frame_files)
        self._pending_titleblock_sizes = dict(getattr(settings, "frame_file_sizes", {}) or {})
        self._pending_all_attrib_tags = list(settings.all_attrib_tags)
        self._pending_attrib_tags = list(settings.selected_attrib_tags)
        self._pending_attrib_tag_styles = dict(settings.attrib_tag_styles)
        self.attrib_tag_vars: dict[str, tk.BooleanVar] = {}
        self.attrib_tag_widgets: dict[str, ttk.Checkbutton] = {}
        self.attrib_height_vars: dict[str, tk.StringVar] = {}
        self.attrib_width_vars: dict[str, tk.StringVar] = {}
        self.attrib_height_entries: dict[str, ttk.Entry] = {}
        self.attrib_width_entries: dict[str, ttk.Entry] = {}
        self.attrib_tag_row_widgets: dict[str, dict[str, tk.Widget]] = {}
        self._all_attrib_tags: list[str] = []
        self._attrib_tags_loaded_from = ""
        self.attrib_tag_count_var = tk.StringVar(value="已勾选 0 个标签")
        self.attrib_fill_mode_var = tk.StringVar(value=settings.attrib_fill_mode)
        try:
            self._attrib_table_height = parse_attrib_table_height(settings.attrib_table_height)
        except ValueError:
            self._attrib_table_height = int(MIN_ATTRIB_TABLE_HEIGHT)
        self._attrib_table_resize_start_y = 0
        self._attrib_table_resize_start_height = self._attrib_table_height
        self.attrib_tag_show_only_var = tk.BooleanVar(
            value=bool(settings.show_only_selected_attrib_tags)
        )
        self.titleblock_debug_attrib_var = tk.BooleanVar(
            value=bool(settings.debug_attrib_positions)
        )
        self.select_by_drawing_props_var = tk.BooleanVar(
            value=bool(getattr(settings, "select_by_drawing_props", False))
        )
        self.skip_outside_frames_var = tk.BooleanVar(
            value=bool(getattr(settings, "skip_outside_frames", False))
        )
        self.sheet_table_dwg_page_var = tk.StringVar(
            value=str(getattr(settings, "sheet_table_dwg_page", "split") or "split")
        )
        self.update_catalog_date_var = tk.BooleanVar(
            value=bool(getattr(settings, "update_catalog_date", False))
        )
        self.unrotate_cw90_frames_var = tk.BooleanVar(
            value=bool(getattr(settings, "unrotate_cw90_frames", False))
        )
        self._pending_sheet_files = list(getattr(settings, "sheet_files", []) or [])
        self._pending_sheet_layout = {
            "column_widths": dict(getattr(settings, "sheet_table_column_widths", {}) or {}),
            "panel_height": str(getattr(settings, "sheet_panel_height", "") or "280"),
            "tree_height": str(getattr(settings, "sheet_tree_height", "") or "8"),
            "panel_scroll": float(getattr(settings, "sheet_panel_scroll", 0.0) or 0.0),
            "sort_column": str(getattr(settings, "sheet_sort_column", "") or "index"),
            "sort_reverse": bool(getattr(settings, "sheet_sort_reverse", False)),
        }
        self.sheet_select_panel = None

    def _init_dwg_split_variables(self) -> None:
        saved = self.config_manager.data.get("dwg_split_settings", {})
        settings = DwgSplitSettings.from_dict(saved if isinstance(saved, dict) else None)
        self.dwg_split_separator_var = tk.StringVar(value=settings.naming_separator)
        self.dwg_split_overwrite_var = tk.BooleanVar(value=bool(settings.overwrite))
        self.dwg_split_after_jww_var = tk.BooleanVar(value=bool(settings.split_after_jww_convert))
        self.dwg_split_engine_var = tk.StringVar(value=settings.normalized_engine())
        self.dwg_split_write_catalog_var = tk.BooleanVar(value=bool(settings.write_catalog))
        self._pending_split_naming_tags = list(settings.all_naming_tags)
        self._pending_split_selected_naming_tags = list(settings.selected_naming_tags)
        self.split_naming_tag_vars: dict[str, tk.BooleanVar] = {}
        self.split_naming_tag_widgets: dict[str, ttk.Checkbutton] = {}
        self.split_naming_row_widgets: dict[str, dict[str, tk.Widget]] = {}
        self._split_naming_tags: list[str] = []
        self._split_naming_focus_tag: str | None = None
        self.split_naming_count_var = tk.StringVar(value="已勾选 0 个命名标签")
        try:
            naming_height = int(self.config_manager.data.get("ui", {}).get("split_naming_list_height", SPLIT_NAMING_LIST_DEFAULT_HEIGHT))
        except (TypeError, ValueError):
            naming_height = SPLIT_NAMING_LIST_DEFAULT_HEIGHT
        self._split_naming_list_height = max(
            SPLIT_NAMING_LIST_MIN_HEIGHT, min(SPLIT_NAMING_LIST_MAX_HEIGHT, naming_height)
        )
        self._split_naming_resize_start_y = 0
        self._split_naming_resize_start_height = self._split_naming_list_height
        self.split_naming_example_var = tk.StringVar(value="")
        self.pdf_single_naming_example_var = tk.StringVar(value="")
        self.pdf_combined_naming_example_var = tk.StringVar(value="")
        self.split_cad_detect_var = tk.StringVar(value="")

    def _init_dwg_merge_variables(self) -> None:
        saved = self.config_manager.data.get("dwg_merge_settings", {})
        settings = DwgMergeSettings.from_dict(saved if isinstance(saved, dict) else None)
        self.dwg_merge_layout_var = tk.StringVar(value=settings.normalized_layout())
        self.dwg_merge_count_var = tk.StringVar(value=str(settings.frames_per_line))
        self.dwg_merge_gap_var = tk.StringVar(value=str(settings.gap_mm))
        self.dwg_merge_output_dir_var = tk.StringVar(value=settings.output_dir)
        self.dwg_merge_output_name_var = tk.StringVar(value=settings.output_name)
        self.dwg_merge_name_mode_var = tk.StringVar(value=settings.normalized_name_mode())
        self.merge_naming_example_var = tk.StringVar(value="")
        self.dwg_merge_overwrite_var = tk.BooleanVar(value=bool(settings.overwrite))
        self.dwg_merge_after_jww_var = tk.BooleanVar(value=bool(settings.merge_after_jww_convert))
        self.dwg_merge_engine_var = tk.StringVar(value=settings.normalized_engine())
        self.dwg_merge_write_catalog_var = tk.BooleanVar(value=bool(settings.write_catalog))
        self.merge_cad_detect_var = tk.StringVar(value="")
        self.merge_count_label_var = tk.StringVar(value="每行图框数量")

    def _init_pdf_print_variables(self) -> None:
        saved = self.config_manager.data.get("pdf_print_settings", {})
        saved_dict = saved if isinstance(saved, dict) else {}
        settings = PdfPrintSettings.from_dict(saved_dict)
        if "pdf_text_stroke" not in saved_dict:
            text_saved = self.config_manager.data.get("text_settings", {})
            if isinstance(text_saved, dict) and text_saved.get("pdf_text_stroke"):
                settings = PdfPrintSettings.from_dict(
                    {
                        **saved_dict,
                        "pdf_text_stroke": text_saved.get("pdf_text_stroke"),
                    }
                )
        self.pdf_mode_var = tk.StringVar(value=settings.normalized_mode())
        self.pdf_paper_var = tk.StringVar(value=settings.normalized_paper_size())
        self.pdf_orientation_var = tk.StringVar(value=settings.normalized_orientation())
        self.pdf_print_style_var = tk.StringVar(value=settings.normalized_print_style())
        self.pdf_print_overwrite_var = tk.BooleanVar(value=bool(settings.overwrite))
        self.pdf_print_after_jww_var = tk.BooleanVar(value=bool(settings.print_after_jww_convert))
        self.pdf_split_first_var = tk.BooleanVar(value=bool(settings.split_first))
        self.pdf_text_stroke_var = tk.StringVar(value=settings.normalized_pdf_text_stroke())
        self.pdf_renderer_var = tk.StringVar(value=settings.normalized_renderer())
        self.pdf_cad_application_var = tk.StringVar(value=settings.normalized_cad_application())
        self.pdf_cad_plot_device_var = tk.StringVar(value=settings.normalized_cad_plot_device())
        self.pdf_cad_plot_style_var = tk.StringVar(value=settings.normalized_cad_plot_style())
        self.pdf_cad_status_var = tk.StringVar(value=f"{settings.normalized_cad_application()} 未连接")
        self.pdf_combined_name_mode_var = tk.StringVar(value=settings.normalized_combined_name_mode())
        self.pdf_combined_output_name_var = tk.StringVar(value=settings.normalized_combined_output_name())
        self._cad_pdf_session = None

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.grid(row=0, column=0, sticky="nsew", padx=8, pady=(8, 0))

        self.geometry_tab = ScrollableFrame(self.notebook)
        self.point_tab = ScrollableFrame(self.notebook)
        self.text_tab = ScrollableFrame(self.notebook)
        self.dimension_tab = ScrollableFrame(self.notebook)
        self.titleblock_tab = ScrollableFrame(self.notebook)
        self.naming_tab = ScrollableFrame(self.notebook)
        self.processing_tab = ScrollableFrame(self.notebook)
        self.files_tab = ScrollableFrame(self.notebook)
        self.dwg_split_tab = ScrollableFrame(self.notebook)
        self.dwg_merge_tab = ScrollableFrame(self.notebook)
        self.pdf_print_tab = ScrollableFrame(self.notebook)
        self.log_tab = ttk.Frame(self.notebook)
        self.help_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.naming_tab, text="文件命名")
        self.notebook.add(self.processing_tab, text="处理方式")
        self.notebook.add(self.files_tab, text="文件与输出")
        self.notebook.add(self.geometry_tab, text="线、圆、弧设置")
        self.notebook.add(self.point_tab, text="点设置")
        self.notebook.add(self.text_tab, text="文字设置")
        self.notebook.add(self.dimension_tab, text="尺寸标注设置")
        self.notebook.add(self.titleblock_tab, text="套图框设置")
        self.notebook.add(self.dwg_split_tab, text="拆分 DWG")
        self.notebook.add(self.dwg_merge_tab, text="合成 DWG")
        self.notebook.add(self.pdf_print_tab, text="打印 PDF")
        self.notebook.add(self.log_tab, text="运行日志")
        self.notebook.add(self.help_tab, text="程序说明")

        self._build_geometry_tab(self.geometry_tab.inner)
        self._build_point_tab(self.point_tab.inner)
        self._build_text_tab(self.text_tab.inner)
        self._build_dimension_tab(self.dimension_tab.inner)
        self._build_titleblock_tab(self.titleblock_tab.inner)
        self._build_files_tab(self.files_tab.inner)
        self._build_naming_tab(self.naming_tab.inner)
        self._build_dwg_split_tab(self.dwg_split_tab.inner)
        self._build_dwg_merge_tab(self.dwg_merge_tab.inner)
        self._build_pdf_print_tab(self.pdf_print_tab.inner)
        self._build_processing_tab(self.processing_tab.inner)
        self._build_log_tab(self.log_tab)
        self._build_help_tab(self.help_tab)
        self.notebook.bind("<<NotebookTabChanged>>", self._on_notebook_tab_changed)
        self.root.after_idle(self._enable_file_drop)
        self.root.after_idle(self._enable_split_file_drop)
        self.root.after_idle(self._enable_merge_file_drop)
        self.root.after_idle(self._enable_print_file_drop)

        bottom = ttk.Frame(self.root, padding=(8, 8))
        bottom.grid(row=1, column=0, sticky="ew")
        bottom.columnconfigure(0, weight=1)

        progress_row = ttk.Frame(bottom)
        progress_row.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 8))
        progress_row.columnconfigure(0, weight=1)
        ttk.Label(progress_row, text="总进度").grid(row=0, column=0, sticky="w")
        self.progress_bar = ttk.Progressbar(progress_row, mode="determinate", maximum=100)
        self.progress_bar.grid(row=1, column=0, sticky="ew", pady=(2, 0))
        ttk.Label(progress_row, textvariable=self.progress_text_var).grid(
            row=2, column=0, sticky="w", pady=(4, 0)
        )
        ttk.Label(progress_row, text="当前步骤").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.sub_progress_bar = ttk.Progressbar(progress_row, mode="determinate", maximum=100)
        self.sub_progress_bar.grid(row=4, column=0, sticky="ew", pady=(2, 0))
        ttk.Label(progress_row, textvariable=self.sub_progress_text_var).grid(
            row=5, column=0, sticky="w", pady=(4, 0)
        )

        button_row = ttk.Frame(bottom)
        button_row.grid(row=1, column=0, sticky="ew")
        button_row.columnconfigure(3, weight=1)
        self.convert_button = ttk.Button(button_row, text="开始批量转换", command=self.start_conversion)
        self.convert_button.grid(row=0, column=0, sticky="w")
        self.pause_button = ttk.Button(
            button_row, text="暂停", command=self.toggle_job_pause, state="disabled"
        )
        self.pause_button.grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.cancel_button = ttk.Button(
            button_row, text="取消", command=self.cancel_running_job, state="disabled"
        )
        self.cancel_button.grid(row=0, column=2, sticky="w", padx=(8, 0))
        ttk.Button(button_row, text="退出程序", command=self.on_exit).grid(row=0, column=4, sticky="e")

    def _build_geometry_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)

        line_group = ttk.LabelFrame(parent, text="线、圆、弧的颜色与线宽映射", padding=8)
        line_group.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        line_group.columnconfigure(0, weight=1)

        table_shell = ttk.Frame(line_group)
        table_shell.grid(row=0, column=0, sticky="ew")

        headers = ("JWW 线色", "CAD 颜色", "线宽（Polyline）", "辅助线线宽")
        for column, title in enumerate(headers):
            ttk.Label(
                table_shell,
                text=title,
                anchor="center",
                relief="groove",
                padding=(4, 4),
            ).grid(row=0, column=column, sticky="ew", padx=(0, 4), pady=(0, 2))
            table_shell.columnconfigure(column, weight=1, uniform="line_map")

        self.line_mapping_rows_frame = table_shell

        for mapping in self._pending_line_mappings:
            self._add_line_mapping_row(mapping)

    def _build_point_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)

        point_group = ttk.LabelFrame(parent, text="点直径（mm）", padding=8)
        point_group.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        point_group.columnconfigure(0, weight=1)

        point_shell = ttk.Frame(point_group)
        point_shell.grid(row=0, column=0, sticky="ew")
        point_headers = ("JWW 点颜色", "点直径（mm）")
        for column, title in enumerate(point_headers):
            ttk.Label(
                point_shell,
                text=title,
                anchor="center",
                relief="groove",
                padding=(4, 4),
            ).grid(row=0, column=column, sticky="ew", padx=(0, 4), pady=(0, 2))
            point_shell.columnconfigure(column, weight=1, uniform="point_map")

        self.point_mapping_rows_frame = point_shell
        for mapping in self._pending_point_mappings:
            self._add_point_mapping_row(mapping)

    def _build_text_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)

        style_group = ttk.LabelFrame(parent, text="CAD 文字样式（与 AutoCAD「文字样式」对应）", padding=8)
        style_group.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        style_group.columnconfigure(1, weight=1)

        ttk.Label(style_group, text="样式名").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(style_group, textvariable=self.style_name_var, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=8
        )

        ttk.Label(style_group, text="SHX 字体文件").grid(row=1, column=0, sticky="w", pady=4)
        self.shx_font_entry = ttk.Entry(style_group, textvariable=self.shx_font_var)
        self.shx_font_entry.grid(row=1, column=1, sticky="ew", padx=8)
        ttk.Button(style_group, text="浏览", command=self.browse_shx_font).grid(
            row=1, column=2, sticky="e"
        )

        ttk.Checkbutton(
            style_group,
            text="使用大字体",
            variable=self.use_big_font_var,
            command=self._sync_big_font_entry_state,
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))

        ttk.Label(style_group, text="大字体文件").grid(row=3, column=0, sticky="w", pady=4)
        self.big_font_entry = ttk.Entry(style_group, textvariable=self.big_font_var)
        self.big_font_entry.grid(row=3, column=1, sticky="ew", padx=8)
        self.big_font_browse = ttk.Button(style_group, text="浏览", command=self.browse_big_font)
        self.big_font_browse.grid(row=3, column=2, sticky="e")
        self._sync_big_font_entry_state()

        skip_group = ttk.LabelFrame(parent, text="不转换的图层", padding=8)
        skip_group.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        skip_group.columnconfigure(1, weight=1)
        ttk.Checkbutton(
            skip_group,
            text="图层",
            variable=self.skip_layers_enabled_var,
            command=self._sync_skip_layers_entry_state,
        ).grid(row=0, column=0, sticky="w", pady=4)
        self.skip_layers_entry = ttk.Entry(skip_group, textvariable=self.skip_layers_var)
        self.skip_layers_entry.grid(row=0, column=1, sticky="ew", padx=8)
        self._sync_skip_layers_entry_state()

        replace_group = ttk.LabelFrame(parent, text="文字替换", padding=8)
        replace_group.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        replace_group.columnconfigure(0, weight=1)
        replace_buttons = ttk.Frame(replace_group)
        replace_buttons.grid(row=0, column=0, sticky="w", pady=(0, 6))
        ttk.Button(replace_buttons, text="添加", command=self._add_text_replace_row).grid(
            row=0, column=0, padx=(0, 8)
        )
        ttk.Button(replace_buttons, text="删除", command=self._remove_text_replace_row).grid(
            row=0, column=1
        )
        replace_shell = ttk.Frame(replace_group)
        replace_shell.grid(row=1, column=0, sticky="ew")
        replace_shell.columnconfigure(0, weight=1)
        self.text_replace_canvas = tk.Canvas(replace_shell, height=140, highlightthickness=0)
        self.text_replace_scroll = ttk.Scrollbar(
            replace_shell, orient="vertical", command=self.text_replace_canvas.yview
        )
        self.text_replace_inner = ttk.Frame(self.text_replace_canvas)
        self.text_replace_inner.bind(
            "<Configure>",
            lambda _event: self.text_replace_canvas.configure(
                scrollregion=self.text_replace_canvas.bbox("all")
            ),
        )
        self._text_replace_window_id = self.text_replace_canvas.create_window(
            (0, 0), window=self.text_replace_inner, anchor="nw"
        )
        self.text_replace_canvas.configure(yscrollcommand=self.text_replace_scroll.set)
        self.text_replace_canvas.grid(row=0, column=0, sticky="ew")
        self.text_replace_scroll.grid(row=0, column=1, sticky="ns")
        self.text_replace_canvas.bind(
            "<Configure>",
            lambda event: self.text_replace_canvas.itemconfigure(
                self._text_replace_window_id, width=event.width
            ),
        )
        self.text_replace_inner.columnconfigure(1, weight=1, uniform="text_replace_col")
        self.text_replace_inner.columnconfigure(3, weight=1, uniform="text_replace_col")
        ttk.Label(self.text_replace_inner, text="").grid(row=0, column=0, padx=(0, 8), pady=(0, 2))
        ttk.Label(
            self.text_replace_inner,
            text="被替换字符串",
            anchor="center",
            relief="groove",
            padding=(4, 4),
        ).grid(row=0, column=1, padx=(0, 4), pady=(0, 2), sticky="ew")
        ttk.Label(self.text_replace_inner, text="=", anchor="center").grid(
            row=0, column=2, padx=8, pady=(0, 2)
        )
        ttk.Label(
            self.text_replace_inner,
            text="替换成为字符串",
            anchor="center",
            relief="groove",
            padding=(4, 4),
        ).grid(row=0, column=3, padx=(0, 4), pady=(0, 2), sticky="ew")
        for item in self._pending_text_replacements:
            self._add_text_replace_row(item)

        text_group = ttk.LabelFrame(parent, text="文字字号映射", padding=8)
        text_group.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        text_group.columnconfigure(0, weight=1)

        text_shell = ttk.Frame(text_group)
        text_shell.grid(row=0, column=0, sticky="ew")
        text_headers = (
            "JWW 字号",
            "JWW 高度（mm）",
            "CAD 颜色",
            "CAD 高度（mm）",
            "宽高比",
        )
        for column, title in enumerate(text_headers):
            ttk.Label(
                text_shell,
                text=title,
                anchor="center",
                relief="groove",
                padding=(4, 4),
            ).grid(row=0, column=column, sticky="ew", padx=(0, 4), pady=(0, 2))
            text_shell.columnconfigure(column, weight=1, uniform="text_map")

        self.text_mapping_rows_frame = text_shell
        for mapping in self._pending_text_mappings:
            self._add_text_mapping_row(mapping)

    def _sync_big_font_entry_state(self) -> None:
        if not hasattr(self, "big_font_entry"):
            return
        state = "normal" if bool(self.use_big_font_var.get()) else "disabled"
        self.big_font_entry.configure(state=state)
        if hasattr(self, "big_font_browse"):
            self.big_font_browse.configure(state=state)

    def browse_shx_font(self) -> None:
        selected = filedialog.askopenfilename(
            title="选择 SHX 西文字体文件",
            filetypes=[
                ("SHX 字体", "*.shx"),
                ("SHP 字体", "*.shp"),
                ("所有文件", "*.*"),
            ],
        )
        if selected:
            self.shx_font_var.set(selected)

    def browse_big_font(self) -> None:
        selected = filedialog.askopenfilename(
            title="选择大字体文件",
            filetypes=[
                ("SHX 大字体", "*.shx"),
                ("SHP 字体", "*.shp"),
                ("所有文件", "*.*"),
            ],
        )
        if selected:
            self.big_font_var.set(selected)

    def _sync_skip_layers_entry_state(self) -> None:
        if not hasattr(self, "skip_layers_entry"):
            return
        state = "normal" if bool(self.skip_layers_enabled_var.get()) else "disabled"
        self.skip_layers_entry.configure(state=state)

    def _select_text_replace_row(self, row: dict[str, Any]) -> None:
        self._selected_text_replace_row = row

    def _add_text_replace_row(self, values: dict[str, Any] | None = None) -> None:
        if not hasattr(self, "text_replace_inner"):
            return
        values = values or {}
        enabled = tk.BooleanVar(value=bool(values.get("enabled", True)))
        find = tk.StringVar(value=str(values.get("find", "") or ""))
        replace = tk.StringVar(value=str(values.get("replace", "") or ""))
        if not find.get() and not replace.get() and values.get("pattern"):
            parsed = parse_text_replacement_pattern(str(values.get("pattern") or ""))
            if parsed is not None:
                find.set(parsed[0])
                replace.set(parsed[1])
        grid_row = len(self.text_replace_rows) + 1
        cell_pad = {"pady": 2, "sticky": "ew"}
        check = ttk.Checkbutton(self.text_replace_inner, variable=enabled)
        check.grid(row=grid_row, column=0, padx=(0, 8), pady=2)
        find_entry = ttk.Entry(self.text_replace_inner, textvariable=find)
        find_entry.grid(row=grid_row, column=1, padx=(0, 4), **cell_pad)
        eq_label = ttk.Label(self.text_replace_inner, text="=", anchor="center")
        eq_label.grid(row=grid_row, column=2, padx=8, pady=2)
        replace_entry = ttk.Entry(self.text_replace_inner, textvariable=replace)
        replace_entry.grid(row=grid_row, column=3, padx=(0, 4), **cell_pad)
        row: dict[str, Any] = {
            "enabled": enabled,
            "find": find,
            "replace": replace,
            "widgets": (check, find_entry, eq_label, replace_entry),
        }
        find_entry.bind("<FocusIn>", lambda _event, current=row: self._select_text_replace_row(current))
        replace_entry.bind("<FocusIn>", lambda _event, current=row: self._select_text_replace_row(current))
        self.text_replace_rows.append(row)
        self._select_text_replace_row(row)

    def _remove_text_replace_row(self) -> None:
        if not self.text_replace_rows:
            return
        target = self._selected_text_replace_row
        if target not in self.text_replace_rows:
            target = self.text_replace_rows[-1]
        self.text_replace_rows.remove(target)
        for widget in target.get("widgets") or ():
            try:
                widget.destroy()
            except tk.TclError:
                pass
        self._relayout_text_replace_rows()
        self._selected_text_replace_row = self.text_replace_rows[-1] if self.text_replace_rows else None
        if self._selected_text_replace_row is not None:
            self._select_text_replace_row(self._selected_text_replace_row)

    def _relayout_text_replace_rows(self) -> None:
        for index, item in enumerate(self.text_replace_rows):
            grid_row = index + 1
            widgets = item.get("widgets") or ()
            if len(widgets) != 4:
                continue
            check, find_entry, eq_label, replace_entry = widgets
            check.grid(row=grid_row, column=0, padx=(0, 8), pady=2)
            find_entry.grid(row=grid_row, column=1, padx=(0, 4), pady=2, sticky="ew")
            eq_label.grid(row=grid_row, column=2, padx=8, pady=2)
            replace_entry.grid(row=grid_row, column=3, padx=(0, 4), pady=2, sticky="ew")

    def _build_dimension_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)

        criteria_group = ttk.LabelFrame(parent, text="尺寸线识别条件", padding=8)
        criteria_group.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        criteria_group.columnconfigure(1, weight=1)
        criteria_group.columnconfigure(3, weight=1)
        ttk.Label(
            criteria_group,
            text="固定条件：尺寸线（含角度标注弧）两端有实点，尺寸值在尺寸线中点附近。尺寸引线可缺，不参与判定。",
        ).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))
        ttk.Label(criteria_group, text="尺寸线 ly").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(criteria_group, textvariable=self.dimension_line_ly_var, width=8).grid(
            row=1, column=1, sticky="w", padx=(0, 16)
        )
        ttk.Label(criteria_group, text="尺寸线 lc").grid(row=1, column=2, sticky="w", pady=4)
        ttk.Entry(criteria_group, textvariable=self.dimension_line_lc_var, width=8).grid(
            row=1, column=3, sticky="w"
        )
        ttk.Label(criteria_group, text="尺寸线 lt").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(criteria_group, textvariable=self.dimension_line_lt_var, width=8).grid(
            row=2, column=1, sticky="w", padx=(0, 16)
        )
        ttk.Label(criteria_group, text="尺寸点 pt").grid(row=2, column=2, sticky="w", pady=4)
        ttk.Entry(criteria_group, textvariable=self.dimension_point_pt_var, width=8).grid(
            row=2, column=3, sticky="w"
        )
        ttk.Label(criteria_group, text="尺寸值 cn").grid(row=3, column=0, sticky="w", pady=4)
        ttk.Entry(criteria_group, textvariable=self.dimension_text_cn_var, width=8).grid(
            row=3, column=1, sticky="w", padx=(0, 16)
        )
        ttk.Label(
            criteria_group,
            text="以上参数留空表示不限制该项。常用尺寸线为 ly1 lc1 lt1；"
            "ly 建议留空，以免漏识别不在图层 1 的尺寸线。"
            "lc=1 青色尺寸线，pt=5 粉色端点。"
            "尺寸值默认 cn3（JWW 3 号字）。留空表示不限字号。",
            wraplength=860,
            justify="left",
        ).grid(row=4, column=0, columnspan=4, sticky="w", pady=(8, 0))

        mode_group = ttk.LabelFrame(parent, text="标注形式", padding=8)
        mode_group.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ttk.Radiobutton(
            mode_group,
            text="圆点形式",
            variable=self.dimension_mode_var,
            value=MODE_DOT,
            command=self._sync_dimension_option_state,
        ).grid(row=0, column=0, sticky="w", padx=(0, 16))
        ttk.Radiobutton(
            mode_group,
            text="45°小短线",
            variable=self.dimension_mode_var,
            value=MODE_TICK45,
            command=self._sync_dimension_option_state,
        ).grid(row=0, column=1, sticky="w", padx=(0, 16))
        ttk.Radiobutton(
            mode_group,
            text="实心箭头",
            variable=self.dimension_mode_var,
            value=MODE_ARROW,
            command=self._sync_dimension_option_state,
        ).grid(row=0, column=2, sticky="w")

        dot_group = ttk.LabelFrame(parent, text="圆点参数", padding=8)
        dot_group.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        dot_group.columnconfigure(1, weight=1)

        ttk.Label(dot_group, text="小圆点直径（mm）").grid(row=0, column=0, sticky="w", pady=4)
        self.dot_diameter_entry = ttk.Entry(dot_group, textvariable=self.dot_diameter_var)
        self.dot_diameter_entry.grid(row=0, column=1, sticky="ew", padx=8)

        ttk.Label(dot_group, text="小圆点颜色").grid(row=1, column=0, sticky="w", pady=4)
        self.dot_color_combo = CadColorCombo(dot_group, self.dot_color_var)
        self.dot_color_combo.grid(row=1, column=1, sticky="ew", padx=8)

        tick_group = ttk.LabelFrame(parent, text="45°小短线参数", padding=8)
        tick_group.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        tick_group.columnconfigure(1, weight=1)

        ttk.Label(tick_group, text="长度（mm）").grid(row=0, column=0, sticky="w", pady=4)
        self.tick_length_entry = ttk.Entry(tick_group, textvariable=self.tick_length_var)
        self.tick_length_entry.grid(row=0, column=1, sticky="ew", padx=8)

        ttk.Label(tick_group, text="线宽（mm）").grid(row=1, column=0, sticky="w", pady=4)
        self.tick_width_entry = ttk.Entry(tick_group, textvariable=self.tick_width_var)
        self.tick_width_entry.grid(row=1, column=1, sticky="ew", padx=8)

        ttk.Label(tick_group, text="颜色").grid(row=2, column=0, sticky="w", pady=4)
        self.tick_color_combo = CadColorCombo(tick_group, self.tick_color_var)
        self.tick_color_combo.grid(row=2, column=1, sticky="ew", padx=8)

        arrow_group = ttk.LabelFrame(parent, text="实心箭头参数", padding=8)
        arrow_group.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        arrow_group.columnconfigure(1, weight=1)

        ttk.Label(arrow_group, text="颜色").grid(row=0, column=0, sticky="w", pady=4)
        self.arrow_color_combo = CadColorCombo(arrow_group, self.arrow_color_var)
        self.arrow_color_combo.grid(row=0, column=1, sticky="ew", padx=8)

        ttk.Label(arrow_group, text="长度（mm）").grid(row=1, column=0, sticky="w", pady=4)
        self.arrow_length_entry = ttk.Entry(arrow_group, textvariable=self.arrow_length_var)
        self.arrow_length_entry.grid(row=1, column=1, sticky="ew", padx=8)

        ttk.Label(arrow_group, text="角度（°）").grid(row=2, column=0, sticky="w", pady=4)
        self.arrow_angle_entry = ttk.Entry(arrow_group, textvariable=self.arrow_angle_var)
        self.arrow_angle_entry.grid(row=2, column=1, sticky="ew", padx=8)

        ttk.Checkbutton(
            parent,
            text="角度标注强制用箭头形式",
            variable=self.force_angular_arrows_var,
            command=self._sync_dimension_option_state,
        ).grid(row=5, column=0, sticky="w", pady=(8, 0))

        cad_group = ttk.LabelFrame(parent, text="CAD 尺寸对象", padding=8)
        cad_group.grid(row=6, column=0, sticky="ew", pady=(8, 0))
        ttk.Checkbutton(
            cad_group,
            text="重绘为 CAD 尺寸（可拉伸）",
            variable=self.rebuild_as_cad_var,
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            cad_group,
            text="默认关闭。打开后，把已识别的尺寸重绘为 AutoCAD 尺寸对象，拉伸定义点时尺寸值会重算。"
            "识别只看尺寸线（或角度弧）、两端尺寸点和中点附近的尺寸值；尺寸引线可有可无，不是判定条件。认不全的尺寸仍按上面的圆点/短线/箭头保留散元素。",
            wraplength=860,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(6, 0))

        self._sync_dimension_option_state()

    def _sync_dimension_option_state(self) -> None:
        if (
            not hasattr(self, "tick_length_entry")
            or not hasattr(self, "arrow_length_entry")
            or not hasattr(self, "dot_diameter_entry")
        ):
            return
        mode = self.dimension_mode_var.get()
        tick_state = "normal" if mode == MODE_TICK45 else "disabled"
        arrow_state = "normal" if mode == MODE_ARROW else "disabled"
        dot_state = "normal" if mode == MODE_DOT else "disabled"
        self.tick_length_entry.configure(state=tick_state)
        self.tick_width_entry.configure(state=tick_state)
        self.tick_color_combo.set_enabled(mode == MODE_TICK45)
        self.arrow_length_entry.configure(state=arrow_state)
        self.arrow_angle_entry.configure(state=arrow_state)
        self.arrow_color_combo.set_enabled(mode == MODE_ARROW)
        self.dot_diameter_entry.configure(state=dot_state)
        self.dot_color_combo.set_enabled(mode == MODE_DOT)

    def _build_titleblock_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)

        enable_row = ttk.Frame(parent)
        enable_row.grid(row=0, column=0, sticky="w", pady=(0, 8))
        ttk.Checkbutton(
            enable_row,
            text="启用套图框",
            variable=self.titleblock_enabled_var,
            command=self._sync_titleblock_option_state,
        ).grid(row=0, column=0, sticky="w")
        self.update_catalog_date_check = ttk.Checkbutton(
            enable_row,
            text="更改图纸目录日期为当前年月",
            variable=self.update_catalog_date_var,
            command=self._persist_state,
        )
        self.update_catalog_date_check.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.unrotate_cw90_frames_check = ttk.Checkbutton(
            enable_row,
            text="将顺时针转过 90° 的图框摆正为横版（避开相邻图框）",
            variable=self.unrotate_cw90_frames_var,
            command=self._persist_state,
        )
        self.unrotate_cw90_frames_check.grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))

        attr_group = ttk.LabelFrame(parent, text="临时图框线属性（JWW）", padding=8)
        attr_group.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        attr_group.columnconfigure(1, weight=1)
        attr_group.columnconfigure(3, weight=1)

        ttk.Label(attr_group, text="lg 图层组").grid(row=0, column=0, sticky="w", pady=4)
        self.titleblock_lg_entry = ttk.Entry(attr_group, textvariable=self.titleblock_lg_var)
        self.titleblock_lg_entry.grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Label(attr_group, text="ly 图层").grid(row=0, column=2, sticky="w", pady=4)
        self.titleblock_ly_entry = ttk.Entry(attr_group, textvariable=self.titleblock_ly_var)
        self.titleblock_ly_entry.grid(row=0, column=3, sticky="ew", padx=8)

        ttk.Label(attr_group, text="lc 线色").grid(row=1, column=0, sticky="w", pady=4)
        self.titleblock_lc_entry = ttk.Entry(attr_group, textvariable=self.titleblock_lc_var)
        self.titleblock_lc_entry.grid(row=1, column=1, sticky="ew", padx=8)
        ttk.Label(attr_group, text="lt 线型").grid(row=1, column=2, sticky="w", pady=4)
        self.titleblock_lt_entry = ttk.Entry(attr_group, textvariable=self.titleblock_lt_var)
        self.titleblock_lt_entry.grid(row=1, column=3, sticky="ew", padx=8)

        ttk.Label(attr_group, text="图框尺寸容差（mm）").grid(row=2, column=0, sticky="w", pady=4)
        self.titleblock_tolerance_entry = ttk.Entry(attr_group, textvariable=self.titleblock_tolerance_var)
        self.titleblock_tolerance_entry.grid(row=2, column=1, sticky="ew", padx=8)
        ttk.Label(attr_group, text="pn 点色").grid(row=2, column=2, sticky="w", pady=4)
        self.titleblock_pn_entry = ttk.Entry(attr_group, textvariable=self.titleblock_pn_var)
        self.titleblock_pn_entry.grid(row=2, column=3, sticky="ew", padx=8)

        ttk.Label(
            attr_group,
            text="lg / ly / lc / lt / pn 均可填多个，逗号分隔（如 ly 填 0,2 表示 F-0 和 F-2 都认）。pn 留空表示不限点色。",
            wraplength=860,
            justify="left",
        ).grid(row=3, column=0, columnspan=4, sticky="w", pady=(4, 8))

        ttk.Label(attr_group, text="图签范围 X（mm）").grid(row=4, column=0, sticky="w", pady=4)
        self.titleblock_range_x_entry = ttk.Entry(attr_group, textvariable=self.titleblock_range_x_var)
        self.titleblock_range_x_entry.grid(row=4, column=1, sticky="ew", padx=8)
        ttk.Label(attr_group, text="图签范围 Y（mm）").grid(row=4, column=2, sticky="w", pady=4)
        self.titleblock_range_y_entry = ttk.Entry(attr_group, textvariable=self.titleblock_range_y_var)
        self.titleblock_range_y_entry.grid(row=4, column=3, sticky="ew", padx=8)

        file_group = ttk.LabelFrame(parent, text="CAD 图框文件", padding=8)
        file_group.grid(row=2, column=0, sticky="ew")
        file_group.columnconfigure(0, weight=1)

        button_row = ttk.Frame(file_group)
        button_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(button_row, text="添加文件", command=self.add_titleblock_files).grid(
            row=0, column=0, padx=(0, 8)
        )
        ttk.Button(button_row, text="添加文件夹", command=self.add_titleblock_folder).grid(
            row=0, column=1, padx=(0, 8)
        )
        ttk.Button(button_row, text="移除选中", command=self.remove_titleblock_files).grid(
            row=0, column=2, padx=(0, 8)
        )
        ttk.Button(button_row, text="清空列表", command=self.clear_titleblock_files).grid(
            row=0, column=3, padx=(0, 8)
        )
        self.titleblock_size_button = ttk.Button(
            button_row, text="读取图框尺寸", command=self.refresh_titleblock_sizes
        )
        self.titleblock_size_button.grid(row=0, column=4)

        columns = ("path", "width", "height")
        self.titleblock_tree = ttk.Treeview(
            file_group,
            columns=columns,
            show="headings",
            height=8,
            selectmode="extended",
        )
        self.titleblock_tree.heading("path", text="图框文件")
        self.titleblock_tree.heading("width", text="宽（mm）")
        self.titleblock_tree.heading("height", text="高（mm）")
        self.titleblock_tree.column("path", width=560, anchor="w")
        self.titleblock_tree.column("width", width=90, anchor="center")
        self.titleblock_tree.column("height", width=90, anchor="center")
        self.titleblock_tree.grid(row=1, column=0, sticky="ew")
        tree_scroll = ttk.Scrollbar(file_group, orient="vertical", command=self.titleblock_tree.yview)
        tree_scroll.grid(row=1, column=1, sticky="ns")
        self.titleblock_tree.configure(yscrollcommand=tree_scroll.set)

        parent.rowconfigure(3, weight=1)
        self._build_titleblock_place_panel(parent)
        for path in self._pending_titleblock_files:
            size = self._pending_titleblock_sizes.get(path, {})
            self._append_titleblock_path(
                path,
                width=str(size.get("width", "") or ""),
                height=str(size.get("height", "") or ""),
            )
        self._restore_attrib_tags_from_config()
        self._build_sheet_select_panel(parent)
        self._sync_titleblock_option_state()
        self.titleblock_range_x_var.trace_add("write", lambda *_args: self._redraw_wire_stamp())
        self.titleblock_range_y_var.trace_add("write", lambda *_args: self._redraw_wire_stamp())


    def _build_titleblock_place_panel(self, parent: ttk.Frame) -> None:
        place_group = ttk.LabelFrame(parent, text="图签处理", padding=8)
        place_group.grid(row=3, column=0, sticky="nsew", pady=(8, 0))
        place_group.columnconfigure(0, weight=1)
        place_group.rowconfigure(3, weight=1)
        mode_row = ttk.Frame(place_group)
        mode_row.grid(row=0, column=0, sticky="w", pady=(0, 4))
        ttk.Label(mode_row, text="转图模式（图签预览）").pack(side="left")
        self.stamp_source_jww_radio = ttk.Radiobutton(
            mode_row,
            text="JWW",
            variable=self.stamp_source_mode_var,
            value=STAMP_SOURCE_JWW,
            command=self._on_stamp_source_mode_changed,
        )
        self.stamp_source_jww_radio.pack(side="left", padx=(8, 0))
        self.stamp_source_dwg_radio = ttk.Radiobutton(
            mode_row,
            text="DWG",
            variable=self.stamp_source_mode_var,
            value=STAMP_SOURCE_DWG,
            command=self._on_stamp_source_mode_changed,
        )
        self.stamp_source_dwg_radio.pack(side="left", padx=(8, 16))
        self.frame_place_wire_radio = ttk.Radiobutton(
            mode_row,
            text="块参照（回写属性）",
            variable=self.frame_place_mode_var,
            value=FRAME_PLACE_MODE_WIRE,
            command=self._on_frame_place_mode_changed,
        )
        self.frame_place_wire_radio.pack(side="left")
        self.frame_place_plain_radio = ttk.Radiobutton(
            mode_row,
            text="普通图形（不回写）",
            variable=self.frame_place_mode_var,
            value=FRAME_PLACE_MODE_PLAIN,
            command=self._on_frame_place_mode_changed,
        )
        self.frame_place_plain_radio.pack(side="left", padx=(16, 0))
        self.place_mode_hint_var = tk.StringVar(value="")
        ttk.Label(
            place_group,
            textvariable=self.place_mode_hint_var,
            wraplength=900,
        ).grid(row=1, column=0, sticky="w", pady=(0, 4))
        self._build_titleblock_wire_panel(place_group)
        self._sync_place_mode_panels()
        self.frame_place_mode_var.trace_add("write", lambda *_args: self._on_frame_place_mode_changed())

    def _build_titleblock_wire_panel(self, parent: ttk.Frame) -> None:
        body = ttk.Frame(parent)
        self.wire_place_body = body
        body.grid(row=3, column=0, columnspan=2, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(3, weight=1)
        tool = ttk.Frame(body)
        tool.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        self.wire_load_button = ttk.Button(
            tool, text="刷新图框标签属性", command=self._load_wire_frame_tags
        )
        self.wire_load_button.pack(side="left")
        self.wire_sample_button = ttk.Button(
            tool, text="刷新图签快照", command=self._load_wire_stamp_sample
        )
        self.wire_sample_button.pack(side="left", padx=(8, 0))
        self.stamp_dwg_source_frame = ttk.Frame(tool)
        ttk.Label(self.stamp_dwg_source_frame, text="图签来源：").pack(side="left")
        self._stamp_dwg_source_radios: dict[str, ttk.Radiobutton] = {}
        for page_id, label in SHEET_TABLE_DWG_PAGES:
            radio = ttk.Radiobutton(
                self.stamp_dwg_source_frame,
                text=label,
                value=page_id,
                variable=self.sheet_table_dwg_page_var,
                command=self._on_sheet_table_dwg_page_changed,
            )
            radio.pack(side="left", padx=(8, 0))
            self._stamp_dwg_source_radios[page_id] = radio
        self._sync_sheet_table_source_radios()
        self.wire_count_button = ttk.Button(
            tool, text="检查待转换的JWW图签", command=self._check_wire_stamp_counts
        )
        self.wire_count_button.pack(side="left", padx=(8, 0))
        self.wire_clear_button = ttk.Button(tool, text="清除连线", command=self._clear_wire_links)
        self.wire_clear_button.pack(side="left", padx=(8, 0))
        self.wire_tag_show_only_check = ttk.Checkbutton(
            tool,
            text="只显示勾选的项",
            variable=self.wire_tag_show_only_var,
            command=self._on_wire_show_only_toggle,
        )
        self.wire_tag_show_only_check.pack(side="left", padx=(16, 0))
        ttk.Label(
            tool,
            textvariable=self.wire_tag_count_var,
            font=("Microsoft YaHei", 10, "bold"),
        ).pack(side="left", padx=(16, 0))
        style_row = ttk.Frame(body)
        style_row.grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 4))
        self.wire_fill_table_radio = ttk.Radiobutton(
            style_row,
            text="按左侧表格字高和宽度因子回写",
            variable=self.attrib_fill_mode_var,
            value="manual",
            command=self._on_wire_fill_style_changed,
        )
        self.wire_fill_table_radio.pack(side="left")
        self.wire_fill_cell_radio = ttk.Radiobutton(
            style_row,
            text="字高不变，宽度因子按单元格自动调整",
            variable=self.attrib_fill_mode_var,
            value="auto",
            command=self._on_wire_fill_style_changed,
        )
        self.wire_fill_cell_radio.pack(side="left", padx=(16, 0))
        ttk.Label(body, text="图框属性名称").grid(row=2, column=0, sticky="w")
        ttk.Label(body, text="图签简图（点文字连线）").grid(row=2, column=1, sticky="w")
        lists = ttk.Frame(body)
        lists.grid(row=3, column=0, columnspan=3, sticky="nsew")
        lists.columnconfigure(0, weight=1)
        lists.columnconfigure(1, weight=1)
        lists.rowconfigure(1, weight=1)
        left_header = tk.Frame(lists, height=WIRE_HEADER_HEIGHT, bg="#f4f4f4")
        left_header.grid(row=0, column=0, sticky="ew", padx=(0, 2))
        left_header.grid_propagate(False)
        self._configure_wire_table_columns(left_header)
        ttk.Label(left_header, text="序号").grid(row=0, column=0, sticky="w", padx=(2, 6))
        ttk.Label(left_header, text="标签").grid(row=0, column=1, sticky="w", padx=(0, 8))
        ttk.Label(left_header, text="字高（mm）").grid(row=0, column=2, sticky="w", padx=(0, 8))
        ttk.Label(left_header, text="宽度因子").grid(row=0, column=3, sticky="w")
        right_header = tk.Frame(lists, height=WIRE_HEADER_HEIGHT, bg="#f4f4f4")
        right_header.grid(row=0, column=1, sticky="ew", padx=(2, 0))
        right_header.grid_propagate(False)
        ttk.Label(right_header, text="图签范围快照（充满画布，点文字连线）").pack(side="left", padx=(6, 8))
        left_shell = ttk.Frame(lists)
        left_shell.grid(row=1, column=0, sticky="nsew", padx=(0, 2))
        left_shell.rowconfigure(0, weight=1)
        left_shell.columnconfigure(0, weight=1)
        self.wire_tag_canvas = tk.Canvas(
            left_shell, height=WIRE_LIST_HEIGHT, highlightthickness=1, highlightbackground="#c0c0c0", background=WIRE_ROW_EVEN_BG
        )
        self.wire_tag_scroll = ttk.Scrollbar(left_shell, orient="vertical", command=self._on_wire_list_scroll)
        self.wire_tag_inner = tk.Frame(self.wire_tag_canvas, bg=WIRE_ROW_EVEN_BG)
        self._wire_window_id = self.wire_tag_canvas.create_window((0, 0), window=self.wire_tag_inner, anchor="nw")
        self.wire_tag_canvas.configure(yscrollcommand=self._on_wire_list_scrollset)
        self.wire_tag_canvas.grid(row=0, column=0, sticky="nsew")
        self.wire_tag_scroll.grid(row=0, column=1, sticky="ns")
        self.wire_tag_canvas.bind("<Configure>", self._on_wire_tag_canvas_configure)
        self.wire_tag_canvas.bind("<MouseWheel>", self._on_wire_list_mousewheel)
        right_shell = ttk.Frame(lists)
        right_shell.grid(row=1, column=1, sticky="nsew", padx=(2, 0))
        right_shell.rowconfigure(0, weight=1)
        right_shell.columnconfigure(0, weight=1)
        self.wire_stamp_canvas = tk.Canvas(
            right_shell,
            height=WIRE_LIST_HEIGHT,
            background="#f7f7f7",
            highlightthickness=1,
            highlightbackground="#c0c0c0",
            cursor="crosshair",
        )
        self.wire_stamp_canvas.grid(row=0, column=0, sticky="nsew")
        self.wire_stamp_canvas._jww_wheel_zoom = True  # type: ignore[attr-defined]
        self.wire_stamp_canvas.bind("<Button-1>", self._on_wire_stamp_click)
        self.wire_stamp_canvas.bind("<Double-Button-1>", self._on_wire_stamp_reset_view)
        self.wire_stamp_canvas.bind("<MouseWheel>", self._on_wire_stamp_wheel)
        self.wire_stamp_canvas.bind("<Button-4>", self._on_wire_stamp_wheel)
        self.wire_stamp_canvas.bind("<Button-5>", self._on_wire_stamp_wheel)
        self.wire_stamp_canvas.bind("<ButtonPress-3>", self._on_wire_stamp_pan_start)
        self.wire_stamp_canvas.bind("<B3-Motion>", self._on_wire_stamp_pan_move)
        self.wire_stamp_canvas.bind("<ButtonRelease-3>", self._on_wire_stamp_pan_end)
        self.wire_stamp_canvas.bind("<Configure>", self._on_wire_stamp_configure)
        self.wire_text_canvas = self.wire_stamp_canvas
        self.wire_text_inner = tk.Frame(right_shell)
        self._wire_text_window_id = None
        self._wire_stamp_hits: list[tuple[int, float, float]] = []
        left_buttons = ttk.Frame(lists)
        left_buttons.grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.wire_tag_up_button = ttk.Button(
            left_buttons, text="上移", command=lambda: self._move_wire_tag(-1)
        )
        self.wire_tag_up_button.pack(side="left")
        self.wire_tag_down_button = ttk.Button(
            left_buttons, text="下移", command=lambda: self._move_wire_tag(1)
        )
        self.wire_tag_down_button.pack(side="left", padx=(8, 0))
        self.wire_tag_add_button = ttk.Button(left_buttons, text="添加", command=self._add_wire_tag)
        self.wire_tag_add_button.pack(side="left", padx=(16, 0))
        self.wire_tag_rename_button = ttk.Button(
            left_buttons, text="修改", command=self._rename_selected_wire_tag
        )
        self.wire_tag_rename_button.pack(side="left", padx=(8, 0))
        self.wire_tag_remove_button = ttk.Button(
            left_buttons, text="删除", command=self._remove_selected_wire_tag
        )
        self.wire_tag_remove_button.pack(side="left", padx=(8, 0))
        self.wire_status_var = tk.StringVar(
            value="图框属性与代表图会保存在配置中，转换时不必重读。先点左侧属性名，再点简图上的文字连线。"
        )
        ttk.Label(body, textvariable=self.wire_status_var, wraplength=860).grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(6, 0)
        )
        self._refresh_wire_tag_list()
        self._refresh_wire_text_list()

    def _place_mode_hint_text(self) -> str:
        if stamp_source_is_dwg(self.stamp_source_mode_var.get()):
            return (
                "DWG 模式：图框已经套好。只读取图签，不改图中任何图元，"
                "不改块参照属性名称和值，没有回填。"
                "只对已有 DWG 做拆分、合成、打印 PDF、生成图纸目录。"
                "左侧字段名供命名和目录读取；连线只读单行文字。"
                "JWW / DWG 两套标签和连线分开记，手动切换，不跟当前页签联动。"
            )
        if place_mode_keeps_stamp_text(self.frame_place_mode_var.get()):
            return (
                "JWW · 普通图形：外部 CAD 图框仍按尺寸套到临时框上，但不写 ATTRIB。"
                "图签单行文字当普通 TEXT 进 CAD。左侧可自行增删字段名；连线供命名和图纸目录。"
                "即使图框本身是块参照，选此项也按普通图形处理。"
            )
        return (
            "JWW · 块参照：扫描外部 DWG 图框后，左侧列出块属性名（不可改名，可勾选显示）。"
            "连线把 JWW 图签文字回写到 ATTRIB，并删除对应单行文字。"
            "JWW 图上只有用户指定的外围框线；找不到框线且勾了套图框时会先警告，同意后本批只转图、不套框。"
        )

    def _sync_place_mode_panels(self) -> None:
        if hasattr(self, "place_mode_hint_var"):
            self.place_mode_hint_var.set(self._place_mode_hint_text())
        body = getattr(self, "wire_place_body", None)
        if body is not None:
            body.grid()
            self._refresh_wire_tag_list()
            self._redraw_wire_stamp()
        self._sync_attrib_fill_mode_radios()
        self._sync_wire_style_entry_state()
        self._sync_stamp_source_widgets()

    def _configure_wire_table_columns(self, frame: ttk.Frame) -> None:
        frame.columnconfigure(0, weight=0, minsize=36)
        frame.columnconfigure(1, weight=1, minsize=148)
        frame.columnconfigure(2, weight=0, minsize=84)
        frame.columnconfigure(3, weight=0, minsize=72)

    def _wire_tag_names(self) -> list[str]:
        loaded = normalize_tag_name_list(self._wire_loaded_tags)
        if loaded:
            return loaded
        return normalize_tag_name_list(self._all_attrib_tags or self._pending_all_attrib_tags)

    def _adopt_wire_tag_names(self, tags: list[str]) -> None:
        names = normalize_tag_name_list(tags)
        self._wire_loaded_tags = list(names)
        self._all_attrib_tags = list(names)
        self._pending_all_attrib_tags = list(names)

    def _visible_wire_tags(self) -> list[str]:
        tags = self._wire_tag_names()
        if not bool(self.wire_tag_show_only_var.get()):
            return tags
        return [
            tag
            for tag in tags
            if tag in self.wire_tag_vars and bool(self.wire_tag_vars[tag].get())
        ]

    def _wire_link_sample_text(self, tag: str) -> str:
        link = self._pending_wire_links.get(tag)
        if link is None:
            return ""
        text = str(link.text or "").strip()
        if not text:
            index_text = str(link.index or "").strip()
            if index_text.isdigit():
                index = int(index_text)
                if 0 <= index < len(getattr(self, "_wire_texts", []) or []):
                    text = str(self._wire_texts[index].get("content", "") or "").strip()
        return " ".join(text.split())

    def _wire_tag_sample_suffix(self, tag: str) -> str:
        sample = self._wire_link_sample_text(tag)
        if not sample:
            return ""
        if len(sample) > 36:
            sample = sample[:36] + "…"
        return f"（{sample}）"

    def _wire_tag_display_text(self, tag: str) -> str:
        suffix = self._wire_tag_sample_suffix(tag)
        return f"{tag}{suffix}" if suffix else tag

    def _wire_ui_font(self) -> tkfont.Font:
        try:
            return tkfont.nametofont("TkDefaultFont")
        except tk.TclError:
            return tkfont.Font()

    def _wire_tag_name_column_px(self) -> int:
        font = self._wire_ui_font()
        tags = self._wire_tag_names() or ["标签名称"]
        widest = max(font.measure(str(tag)) for tag in tags)
        return max(font.measure("标签名称"), widest) + WIRE_TAG_NAME_PAD_PX

    def _tag_name_from_display(self, displayed: str, current_tag: str) -> str:
        text = str(displayed or "").strip()
        if not text:
            return ""
        if text in {current_tag, self._wire_tag_display_text(current_tag)}:
            return current_tag
        if text.startswith(current_tag + "（") and text.endswith("）"):
            return current_tag
        if "（" in text and text.endswith("）"):
            return text[: text.rfind("（")].strip() or current_tag
        if "(" in text and text.endswith(")"):
            return text[: text.rfind("(")].strip() or current_tag
        return text

    def _set_wire_tag_name_display(self, tag: str) -> None:
        name_var = self.wire_name_vars.get(tag)
        if name_var is not None:
            name_var.set(tag)
        row_widgets = getattr(self, "wire_tag_row_widgets", {}).get(tag) or {}
        sample = row_widgets.get("sample")
        if sample is not None:
            try:
                sample.configure(text=self._wire_tag_sample_suffix(tag))
            except tk.TclError:
                pass

    def _selected_wire_tags(self) -> list[str]:
        return [
            tag
            for tag in self._wire_tag_names()
            if tag in self.wire_tag_vars and bool(self.wire_tag_vars[tag].get())
        ]

    def _sync_wire_tag_count(self, *_args: object) -> None:
        if getattr(self, "_wire_rebuilding", False):
            return
        total = len(self._wire_tag_names())
        selected = len(self._selected_wire_tags())
        if total <= 0:
            self.wire_tag_count_var.set("已勾选 0 个标签")
        else:
            self.wire_tag_count_var.set(f"已勾选 {selected} / {total} 个标签")
        self._apply_wire_tag_visibility()
        if getattr(self, "_place_mode_switch_lock", False) or getattr(self, "_scheme_applying", False):
            return
        if hasattr(self, "split_naming_inner"):
            self._sync_split_naming_from_titleblock(preserve_naming_selection=True)
        self._sync_sheet_table_columns()

    def _on_wire_show_only_toggle(self) -> None:
        self._apply_wire_tag_visibility()
        self._persist_state()

    def _wire_stripe_bg(self, index: int, *, selected: bool = False) -> str:
        if selected:
            return WIRE_ROW_SELECTED_BG
        return WIRE_ROW_EVEN_BG if index % 2 == 0 else WIRE_ROW_ODD_BG

    def _paint_wire_row(self, row_widgets: dict[str, tk.Widget], bg: str) -> None:
        for key in ("frame", "serial", "name", "name_holder", "sample"):
            widget = row_widgets.get(key)
            if widget is None:
                continue
            try:
                widget.configure(bg=bg)
            except tk.TclError:
                pass

    def _apply_wire_tag_visibility(self) -> None:
        if not hasattr(self, "wire_tag_row_widgets"):
            return
        show_only = bool(self.wire_tag_show_only_var.get())
        for tag in self._wire_tag_names():
            row_widgets = self.wire_tag_row_widgets.get(tag)
            if row_widgets is None:
                continue
            frame = row_widgets.get("frame")
            if frame is None:
                continue
            frame.pack_forget()
        row = 0
        for tag in self._wire_tag_names():
            row_widgets = self.wire_tag_row_widgets.get(tag)
            if row_widgets is None:
                continue
            checked = tag in self.wire_tag_vars and bool(self.wire_tag_vars[tag].get())
            if show_only and not checked:
                continue
            frame = row_widgets.get("frame")
            if frame is None:
                continue
            frame.pack(fill="x", side="top")
            selected = self._wire_pending_tag == tag
            self._paint_wire_row(row_widgets, self._wire_stripe_bg(row, selected=selected))
            serial = row_widgets.get("serial")
            if serial is not None:
                serial.configure(text=str(row + 1))
            row += 1
        self.root.after_idle(self._sync_wire_scrollregions)

    def _on_wire_tag_canvas_configure(self, event: tk.Event) -> None:
        if getattr(self, "_wire_window_id", None):
            self.wire_tag_canvas.itemconfigure(self._wire_window_id, width=event.width)
        self._sync_wire_scrollregions()

    def _on_wire_text_canvas_configure(self, event: tk.Event) -> None:
        if getattr(self, "_wire_text_window_id", None):
            self.wire_text_canvas.itemconfigure(self._wire_text_window_id, width=event.width)
        self._sync_wire_scrollregions()

    def _sync_wire_scrollregions(self) -> None:
        if not hasattr(self, "wire_tag_canvas"):
            return
        if getattr(self, "_wire_syncing_scroll", False):
            return
        self._wire_syncing_scroll = True
        try:
            left_h = max(int(self.wire_tag_inner.winfo_reqheight()), 1)
            left_w = max(int(self.wire_tag_canvas.winfo_width()), 1)
            if getattr(self, "_wire_window_id", None):
                self.wire_tag_canvas.itemconfigure(self._wire_window_id, width=left_w, height=left_h)
            self.wire_tag_canvas.configure(scrollregion=(0, 0, left_w, left_h))
        except tk.TclError:
            return
        finally:
            self._wire_syncing_scroll = False
        self._redraw_wire_canvas()

    def _on_wire_list_scroll(self, *args: object) -> None:
        self.wire_tag_canvas.yview(*args)
        self._redraw_wire_canvas()

    def _on_wire_list_scrollset(self, first: str, last: str) -> None:
        if hasattr(self, "wire_tag_scroll"):
            self.wire_tag_scroll.set(first, last)
        self._redraw_wire_canvas()

    def _on_wire_list_mousewheel(self, event: tk.Event) -> str:
        delta = int(-1 * (event.delta / 120))
        if hasattr(self, "wire_tag_canvas"):
            self.wire_tag_canvas.yview_scroll(delta, "units")
            if hasattr(self, "wire_text_canvas"):
                self.wire_text_canvas.yview_moveto(self.wire_tag_canvas.yview()[0])
        self._redraw_wire_canvas()
        return "break"

    def _on_wire_fill_style_changed(self) -> None:
        self._sync_wire_style_entry_state()
        self._sync_attrib_style_entry_state()
        self._persist_state()

    def _sync_wire_style_entry_state(self) -> None:
        if not hasattr(self, "wire_height_entries"):
            return
        tb_enabled = bool(self.titleblock_enabled_var.get())
        fill_enabled = self._attrib_fill_controls_enabled()
        manual = fill_enabled and str(self.attrib_fill_mode_var.get()).strip().lower() == "manual"
        style_state = "normal" if manual else "readonly"
        name_state = "normal" if tb_enabled else "disabled"
        for tag in self._wire_tag_names():
            height_entry = self.wire_height_entries.get(tag)
            width_entry = self.wire_width_entries.get(tag)
            row_widgets = self.wire_tag_row_widgets.get(tag) or {}
            name_entry = row_widgets.get("name")
            if height_entry is not None:
                height_entry.configure(state=style_state if fill_enabled else "disabled")
            if width_entry is not None:
                width_entry.configure(state=style_state if fill_enabled else "disabled")
            if name_entry is not None:
                try:
                    name_entry.configure(state=name_state)
                except tk.TclError:
                    pass

    def _bind_wire_tag_mousewheel(self, widget: tk.Widget) -> None:
        widget.bind("<MouseWheel>", self._on_wire_list_mousewheel)

    def _highlight_wire_tag_row(self, selected: str | None) -> None:
        row = 0
        for tag in self._visible_wire_tags():
            row_widgets = self.wire_tag_row_widgets.get(tag)
            if row_widgets is None:
                continue
            self._paint_wire_row(row_widgets, self._wire_stripe_bg(row, selected=bool(selected and tag == selected)))
            row += 1

    def _on_wire_tag_select(self, tag: str) -> None:
        self._wire_pending_tag = tag
        self._highlight_wire_tag_row(tag)
        self.wire_status_var.set(f"已选「{tag}」，再点简图上的文字完成连线。")

    def _move_wire_tag(self, delta: int) -> None:
        if not hasattr(self, "wire_tag_inner"):
            return
        visible = self._visible_wire_tags()
        tag = self._wire_pending_tag
        if not tag or tag not in visible:
            messagebox.showwarning(APP_TITLE, "请先点选左侧一个属性名称。")
            return
        vis_index = visible.index(tag)
        new_vis = vis_index + int(delta)
        if new_vis < 0 or new_vis >= len(visible):
            return
        tags = self._wire_tag_names()
        other = visible[new_vis]
        index = tags.index(tag)
        new_index = tags.index(other)
        tags[index], tags[new_index] = tags[new_index], tags[index]
        self._set_wire_tag_names(tags, select=tag)

    def _set_wire_tag_names(self, tags: list[str], *, select: str | None = None) -> None:
        names = normalize_tag_name_list(tags)
        keep = set(names)
        for tag in list(self._pending_wire_links):
            if tag not in keep:
                self._pending_wire_links.pop(tag, None)
        self._pending_attrib_tags = [tag for tag in self._pending_attrib_tags if tag in keep]
        self._adopt_wire_tag_names(names)
        if select in names:
            self._wire_pending_tag = select
        elif self._wire_pending_tag not in names:
            self._wire_pending_tag = names[0] if names else None
        self._rebuild_wire_tag_rows()
        if self._wire_pending_tag:
            self._on_wire_tag_select(self._wire_pending_tag)
        if hasattr(self, "split_naming_inner"):
            self._sync_split_naming_from_titleblock(preserve_naming_selection=True)
        self._sync_sheet_table_columns()
        if not getattr(self, "_place_mode_switch_lock", False):
            self._persist_state()

    def _ask_wire_tag_name(self, *, title: str, initial: str = "") -> str | None:
        return self._ask_anchor_tag_name(title=title, initial=initial)

    def _add_wire_tag(self) -> None:
        name = self._ask_wire_tag_name(title="添加图签标签")
        if not name:
            return
        tags = self._wire_tag_names()
        if name in tags:
            messagebox.showwarning(APP_TITLE, f"已有同名标签「{name}」。")
            return
        tags.append(name)
        self._set_wire_tag_names(tags, select=name)
        self.wire_status_var.set(f"已添加「{name}」。点选后可与右侧图签文字连线。")

    def _remove_selected_wire_tag(self) -> None:
        tag = self._wire_pending_tag
        if not tag or tag not in self._wire_tag_names():
            messagebox.showwarning(APP_TITLE, "请先点选左侧一个标签。")
            return
        tags = [item for item in self._wire_tag_names() if item != tag]
        self._set_wire_tag_names(tags)
        self.wire_status_var.set(f"已删除「{tag}」。")

    def _rename_selected_wire_tag(self) -> None:
        tag = self._wire_pending_tag
        if not tag or tag not in self._wire_tag_names():
            messagebox.showwarning(APP_TITLE, "请先点选左侧一个标签。")
            return
        name = self._ask_wire_tag_name(title="修改标签名称", initial=tag)
        if not name or name == tag:
            return
        self._rename_wire_tag(tag, name)

    def _rename_wire_tag(self, old: str, new: str) -> None:
        old_name = str(old or "").strip()
        new_name = str(new or "").strip()
        if not old_name or not new_name or old_name == new_name:
            return
        tags = self._wire_tag_names()
        if old_name not in tags:
            return
        if new_name in tags:
            messagebox.showwarning(APP_TITLE, f"已有同名标签「{new_name}」。")
            self._set_wire_tag_name_display(old_name)
            return
        renamed = rename_tag_in_list(tags, old_name, new_name)
        for mapping in (
            self.wire_tag_vars,
            self.wire_name_vars,
            self.wire_height_vars,
            self.wire_width_vars,
            self._pending_wire_links,
            self._pending_attrib_tag_styles,
            self.attrib_tag_vars,
            self.attrib_height_vars,
            self.attrib_width_vars,
        ):
            retarget_tag_key(mapping, old_name, new_name)
        self._pending_attrib_tags = rename_tag_in_list(self._pending_attrib_tags, old_name, new_name)
        self._set_wire_tag_names(renamed, select=new_name)
        self.wire_status_var.set(f"「{old_name}」已改为「{new_name}」。")

    def _begin_wire_tag_name_edit(self, tag: str) -> None:
        if getattr(self, "_wire_rebuilding", False):
            return
        if self._stamp_tag_names_locked():
            return
        name_var = self.wire_name_vars.get(tag)
        if name_var is not None:
            name_var.set(tag)

    def _commit_wire_tag_name(self, old: str) -> None:
        if getattr(self, "_wire_rebuilding", False):
            return
        name_var = self.wire_name_vars.get(old)
        if name_var is None:
            return
        new_name = self._tag_name_from_display(name_var.get(), old)
        if not new_name:
            self._set_wire_tag_name_display(old)
            messagebox.showwarning(APP_TITLE, "标签名称不能为空。")
            return
        if new_name == old:
            self._set_wire_tag_name_display(old)
            return
        self._rename_wire_tag(old, new_name)

    def _ensure_wire_tag_vars(self, tag: str, block_styles: dict[str, tuple[float, float]] | None) -> None:
        if tag not in self.wire_tag_vars:
            default_checked = True
            if self._pending_attrib_tags:
                default_checked = tag in self._pending_attrib_tags
            elif tag in self.attrib_tag_vars:
                default_checked = bool(self.attrib_tag_vars[tag].get())
            var = tk.BooleanVar(value=default_checked)
            var.trace_add("write", self._sync_wire_tag_count)
            self.wire_tag_vars[tag] = var
        if tag not in self.wire_name_vars:
            self.wire_name_vars[tag] = tk.StringVar(value=tag)
        else:
            self._set_wire_tag_name_display(tag)
        if tag not in self.wire_height_vars or tag not in self.wire_width_vars:
            height_text, width_text = self._style_values_for_tag(tag, block_styles)
            if tag not in self.wire_height_vars:
                self.wire_height_vars[tag] = tk.StringVar(value=height_text)
            if tag not in self.wire_width_vars:
                self.wire_width_vars[tag] = tk.StringVar(value=width_text)

    def _rebuild_wire_tag_rows(
        self, block_styles: dict[str, tuple[float, float]] | None = None
    ) -> None:
        if not hasattr(self, "wire_tag_inner"):
            return
        self._wire_rebuilding = True
        try:
            self._rebuild_wire_tag_rows_inner(block_styles)
        finally:
            self._wire_rebuilding = False
        self._sync_wire_style_entry_state()
        self._sync_wire_tag_count()
        self._highlight_wire_tag_row(self._wire_pending_tag)
        self.root.after_idle(self._redraw_wire_canvas)

    def _rebuild_wire_tag_rows_inner(
        self, block_styles: dict[str, tuple[float, float]] | None = None
    ) -> None:
        for child in self.wire_tag_inner.winfo_children():
            child.destroy()
        self.wire_tag_widgets = {}
        self.wire_height_entries = {}
        self.wire_width_entries = {}
        self.wire_tag_row_widgets = {}
        tags = self._wire_tag_names()
        self._adopt_wire_tag_names(tags)
        if not tags:
            tk.Label(
                self.wire_tag_inner,
                text="请点「添加」编写本工程图签项次，或点「刷新图框标签属性」。",
                bg=WIRE_ROW_EVEN_BG,
                anchor="w",
            ).pack(fill="x", padx=6, pady=6)
            return
        keep = set(tags)
        for mapping in (
            self.wire_tag_vars,
            self.wire_name_vars,
            self.wire_height_vars,
            self.wire_width_vars,
        ):
            for tag in list(mapping):
                if tag not in keep:
                    mapping.pop(tag, None)
        styles = block_styles if block_styles is not None else self._wire_block_styles
        name_col_px = self._wire_tag_name_column_px()
        for index, tag in enumerate(tags):
            self._ensure_wire_tag_vars(tag, styles)
            bg = self._wire_stripe_bg(index)
            row = tk.Frame(self.wire_tag_inner, bg=bg, height=WIRE_ROW_HEIGHT, highlightthickness=0)
            row.pack(fill="x", side="top")
            row.pack_propagate(False)
            serial = tk.Label(row, text=str(index + 1), width=3, anchor="e", bg=bg)
            serial.pack(side="left", padx=(4, 4))
            check = ttk.Checkbutton(row, variable=self.wire_tag_vars[tag])
            check.pack(side="left")
            name_holder = tk.Frame(row, bg=bg, width=name_col_px)
            name_holder.pack(side="left", fill="y", padx=(4, WIRE_TAG_SAMPLE_GAP_PX), pady=3)
            name_holder.pack_propagate(False)
            name = tk.Entry(
                name_holder,
                textvariable=self.wire_name_vars[tag],
                relief="flat",
                bg=bg,
                highlightthickness=0,
            )
            name.pack(fill="both", expand=True)
            name.bind("<FocusIn>", lambda _event, current=tag: self._begin_wire_tag_name_edit(current))
            name.bind("<FocusOut>", lambda _event, current=tag: self._commit_wire_tag_name(current))
            name.bind("<Return>", lambda _event, current=tag: self._commit_wire_tag_name(current))
            width_entry = ttk.Entry(row, textvariable=self.wire_width_vars[tag], width=8)
            width_entry.pack(side="right", padx=(0, 6), pady=3)
            height_entry = ttk.Entry(row, textvariable=self.wire_height_vars[tag], width=8)
            height_entry.pack(side="right", padx=(0, 6), pady=3)
            sample = tk.Label(
                row,
                text=self._wire_tag_sample_suffix(tag),
                bg=bg,
                fg="#3d3d3d",
                anchor="w",
            )
            sample.pack(side="left", fill="both", expand=True, padx=(0, 8), pady=3)
            self.wire_tag_widgets[tag] = check
            self.wire_height_entries[tag] = height_entry
            self.wire_width_entries[tag] = width_entry
            self.wire_tag_row_widgets[tag] = {
                "frame": row,
                "serial": serial,
                "check": check,
                "name_holder": name_holder,
                "name": name,
                "sample": sample,
                "height": height_entry,
                "width": width_entry,
            }
            for widget in (row, serial, name_holder, sample):
                widget.bind("<Button-1>", lambda _event, current=tag: self._on_wire_tag_select(current))
                self._bind_wire_tag_mousewheel(widget)
            name.bind("<Button-1>", lambda _event, current=tag: self._on_wire_tag_select(current))
            self._bind_wire_tag_mousewheel(name)
            check.bind("<ButtonRelease-1>", lambda _event, current=tag: self._on_wire_tag_select(current))
            self._bind_wire_tag_mousewheel(check)
            self._bind_wire_tag_mousewheel(height_entry)
            self._bind_wire_tag_mousewheel(width_entry)

    def _refresh_wire_tag_list(self) -> None:
        if not hasattr(self, "wire_tag_inner"):
            return
        tags = self._wire_tag_names()
        existing = list(self.wire_tag_row_widgets.keys())
        if existing != tags:
            self._rebuild_wire_tag_rows()
            return
        name_col_px = self._wire_tag_name_column_px()
        for tag in tags:
            self._set_wire_tag_name_display(tag)
            holder = (self.wire_tag_row_widgets.get(tag) or {}).get("name_holder")
            if holder is not None:
                try:
                    holder.configure(width=name_col_px)
                except tk.TclError:
                    pass
        self._sync_wire_tag_count()
        self._highlight_wire_tag_row(self._wire_pending_tag)
        self._redraw_wire_canvas()

    def _refresh_wire_text_list(self) -> None:
        self.wire_text_row_widgets = []
        self._redraw_wire_stamp()
        self.root.after_idle(self._redraw_wire_canvas)

    def _wire_stamp_size(self) -> tuple[float, float]:
        custom = getattr(self, "_wire_stamp_view_size", None)
        if isinstance(custom, (tuple, list)) and len(custom) == 2:
            try:
                width, height = float(custom[0]), float(custom[1])
                if width > 1.0 and height > 1.0:
                    return width, height
            except (TypeError, ValueError):
                pass
        try:
            width = parse_titleblock_range(self.titleblock_range_x_var.get(), label="图签范围 X")
            height = parse_titleblock_range(self.titleblock_range_y_var.get(), label="图签范围 Y")
        except ValueError:
            width, height = 180.0, 70.0
        return width, height

    def _hydrate_wire_texts_from_links(self) -> None:
        if self._wire_texts:
            return
        by_index: dict[int, dict[str, Any]] = {}
        extras: list[dict[str, Any]] = []
        for link in self._pending_wire_links.values():
            try:
                local_x = float(link.x) if str(link.x or "").strip() else None
                local_y = float(link.y) if str(link.y or "").strip() else None
            except ValueError:
                local_x, local_y = None, None
            item = {
                "content": str(link.text or "").strip(),
                "local_x": 0.0 if local_x is None else local_x,
                "local_y": 0.0 if local_y is None else local_y,
            }
            if not item["content"] and local_x is None:
                continue
            try:
                index = int(str(link.index or "").strip())
            except ValueError:
                extras.append(item)
                continue
            if index >= 0:
                by_index[index] = item
        if not by_index and not extras:
            return
        count = max(by_index) + 1 if by_index else 0
        items = [{"content": "", "local_x": 0.0, "local_y": 0.0} for _ in range(count)]
        for index, item in by_index.items():
            items[index] = item
        items.extend(extras)
        self._wire_texts = items
        if not str(getattr(self, "_wire_text_count", "") or "").strip():
            self._wire_text_count = str(len([item for item in items if item.get("content")]))

    def _stamp_preview_font(self, pixel_h: int):
        cache = getattr(self, "_stamp_preview_font_cache", None)
        if cache is None:
            cache = {}
            self._stamp_preview_font_cache = cache
        key = max(8, int(pixel_h))
        if key in cache:
            return cache[key]
        from PIL import ImageFont

        font = None
        for path in (
            Path(r"C:\Windows\Fonts\simsun.ttc"),
            Path(r"C:\Windows\Fonts\simhei.ttf"),
            Path(r"C:\Windows\Fonts\msyh.ttc"),
        ):
            if not path.is_file():
                continue
            try:
                font = ImageFont.truetype(str(path), key, index=0)
                break
            except Exception:
                continue
        cache[key] = font
        return font

    def _stamp_preview_photo(
        self,
        text: str,
        *,
        pixel_h: int,
        width_factor: float,
        fill: str,
        angle: float,
    ):
        try:
            from PIL import Image, ImageDraw, ImageTk
        except Exception:
            return None
        font = self._stamp_preview_font(pixel_h)
        if font is None:
            return None
        color = str(fill or "#111111").strip()
        if color.startswith("#") and len(color) == 7:
            rgba = (int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16), 255)
        else:
            rgba = (17, 17, 17, 255)
        try:
            left, top, right, bottom = font.getbbox(text)
        except Exception:
            return None
        width = max(1, int(right - left))
        height = max(1, int(bottom - top))
        image = Image.new("RGBA", (width + 4, height + 4), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.text((2 - left, 2 - top), text, font=font, fill=rgba)
        factor = stamp_preview_width_factor(width_factor)
        new_width = max(1, int(round(image.width * factor)))
        if new_width != image.width:
            image = image.resize((new_width, image.height), Image.Resampling.BILINEAR)
        if abs(float(angle or 0.0)) > 0.2:
            image = image.rotate(float(angle), expand=True, resample=Image.Resampling.BICUBIC)
        photo = ImageTk.PhotoImage(image)
        bucket = getattr(self, "_wire_stamp_images", None)
        if bucket is None:
            bucket = []
            self._wire_stamp_images = bucket
        bucket.append(photo)
        return photo

    def _create_wire_stamp_text(
        self,
        canvas: tk.Canvas,
        x: float,
        y: float,
        *,
        text: str,
        anchor: str,
        fill: str,
        pixel_h: int,
        angle: float = 0.0,
        width_factor: float = 0.7,
    ) -> None:
        size = max(8, min(36, int(pixel_h)))
        squeeze = stamp_preview_width_factor(width_factor) if float(width_factor or 0.0) < 0.99 else 1.0
        if squeeze < 0.99:
            photo = self._stamp_preview_photo(
                text,
                pixel_h=size,
                width_factor=squeeze,
                fill=fill,
                angle=angle,
            )
            if photo is not None:
                try:
                    canvas.create_image(x, y, image=photo, anchor=anchor, tags=("stamp_text",))
                    return
                except tk.TclError:
                    pass
        last_error: tk.TclError | None = None
        families = ("Microsoft YaHei UI", "Microsoft YaHei", "SimSun") if squeeze >= 0.99 else ("SimSun", "Microsoft YaHei UI", "Microsoft YaHei")
        font_size: int = size if squeeze >= 0.99 else -size
        for family in families:
            try:
                canvas.create_text(
                    x,
                    y,
                    text=text,
                    anchor=anchor,
                    fill=fill,
                    angle=angle,
                    font=(family, font_size),
                    tags=("stamp_text",),
                )
                return
            except tk.TclError as exc:
                last_error = exc
                try:
                    canvas.create_text(
                        x,
                        y,
                        text=text,
                        anchor=anchor,
                        fill=fill,
                        font=(family, font_size),
                        tags=("stamp_text",),
                    )
                    return
                except tk.TclError as nested:
                    last_error = nested
        if last_error is not None:
            canvas.create_text(x, y, text=text, anchor=anchor, fill=fill, tags=("stamp_text",))

    def _redraw_wire_stamp(self) -> None:
        canvas = getattr(self, "wire_stamp_canvas", None)
        if canvas is None:
            return
        if getattr(self, "_wire_stamp_redrawing", False):
            return
        self._wire_stamp_redrawing = True
        try:
            self._redraw_wire_stamp_body(canvas)
        finally:
            self._wire_stamp_redrawing = False

    def _redraw_wire_stamp_body(self, canvas: tk.Canvas) -> None:
        canvas.delete("all")
        self._wire_stamp_hits = []
        self._wire_stamp_images = []
        try:
            width = max(int(canvas.winfo_width()), 40)
            height = max(int(canvas.winfo_height()), 40)
        except tk.TclError:
            return
        stamp_w, stamp_h = self._wire_stamp_size()
        _sw, _sh, scale, offx, offy = stamp_canvas_transform(
            stamp_w,
            stamp_h,
            width,
            height,
            zoom=float(getattr(self, "_wire_stamp_zoom", 1.0) or 1.0),
            pan_x=float(getattr(self, "_wire_stamp_pan_x", 0.0) or 0.0),
            pan_y=float(getattr(self, "_wire_stamp_pan_y", 0.0) or 0.0),
            margin=0.0,
        )
        x0, y0 = stamp_local_to_canvas(0.0, 0.0, stamp_width=stamp_w, stamp_height=stamp_h, scale=scale, offset_x=offx, offset_y=offy)
        x1, y1 = stamp_local_to_canvas(stamp_w, stamp_h, stamp_width=stamp_w, stamp_height=stamp_h, scale=scale, offset_x=offx, offset_y=offy)
        canvas.create_rectangle(x0, y0, x1, y1, outline="#888888", fill="#ffffff")

        def _xy(local_x: float, local_y: float) -> tuple[float, float]:
            return stamp_local_to_canvas(
                local_x,
                local_y,
                stamp_width=stamp_w,
                stamp_height=stamp_h,
                scale=scale,
                offset_x=offx,
                offset_y=offy,
            )

        if not self._wire_texts:
            self._hydrate_wire_texts_from_links()
        dwg_mode = stamp_source_is_dwg(self.stamp_source_mode_var.get())
        wire_has_text = any(
            str(item.get("content", "") or "").strip()
            for item in (self._wire_texts or [])
        )
        snapshot_drawn = False
        primitive_texts = False
        for item in getattr(self, "_wire_stamp_primitives", []) or []:
            kind = str(item.get("type", "") or "")
            color = str(item.get("color", "") or "").strip() or "#444444"
            try:
                if kind == "fill":
                    points = []
                    for point in item.get("points") or []:
                        if isinstance(point, (list, tuple)) and len(point) >= 2:
                            points.extend(_xy(float(point[0]), float(point[1])))
                    if len(points) >= 6:
                        canvas.create_polygon(*points, fill=color, outline=color)
                        snapshot_drawn = True
                elif kind == "line":
                    p1 = _xy(float(item["x1"]), float(item["y1"]))
                    p2 = _xy(float(item["x2"]), float(item["y2"]))
                    stroke = max(1.0, float(item.get("width", 0.0) or 0.0) * scale)
                    canvas.create_line(p1[0], p1[1], p2[0], p2[1], fill=color, width=stroke)
                    snapshot_drawn = True
                elif kind == "circle":
                    cx, cy = _xy(float(item["x"]), float(item["y"]))
                    radius = float(item["r"]) * scale
                    canvas.create_oval(
                        cx - radius, cy - radius, cx + radius, cy + radius, outline=color
                    )
                    snapshot_drawn = True
                elif kind == "arc":
                    points = []
                    start = float(item.get("start", 0.0))
                    end = float(item.get("end", 0.0))
                    span = end - start
                    while span <= 0.0:
                        span += 360.0
                    steps = max(8, int(span / 6.0))
                    radius = float(item["r"])
                    cx = float(item["x"])
                    cy = float(item["y"])
                    for step in range(steps + 1):
                        angle = math.radians(start + span * step / steps)
                        pt = _xy(cx + radius * math.cos(angle), cy + radius * math.sin(angle))
                        points.extend(pt)
                    if len(points) >= 4:
                        canvas.create_line(*points, fill=color)
                        snapshot_drawn = True
                elif kind == "poly":
                    points = []
                    for point in item.get("points") or []:
                        if isinstance(point, (list, tuple)) and len(point) >= 2:
                            points.extend(_xy(float(point[0]), float(point[1])))
                    if len(points) >= 4:
                        canvas.create_line(*points, fill=color)
                        snapshot_drawn = True
                elif kind == "text":
                    content = str(item.get("content", "") or item.get("text", "") or "").strip()
                    if not content:
                        continue
                    snapshot_drawn = True
                    primitive_texts = True
                    if dwg_mode and wire_has_text:
                        continue
                    cx, cy = _xy(float(item["x"]), float(item["y"]))
                    height_mm = float(item.get("height", 2.5) or 2.5)
                    pixel_h = max(8, min(36, int(round(max(height_mm, 2.5) * scale))))
                    if dwg_mode:
                        anchor = str(item.get("anchor") or cad_text_tk_anchor(item.get("halign"), item.get("valign")))
                        width_factor = stamp_preview_width_factor(item.get("width_factor"))
                    else:
                        anchor = str(item.get("anchor") or "sw")
                        width_factor = 1.0
                    self._create_wire_stamp_text(
                        canvas,
                        cx,
                        cy,
                        text=content,
                        anchor=anchor,
                        fill=color,
                        pixel_h=pixel_h,
                        angle=float(item.get("rotation", 0.0) or 0.0),
                        width_factor=width_factor,
                    )
            except (KeyError, TypeError, ValueError, tk.TclError):
                continue
        if not self._wire_texts and not getattr(self, "_wire_stamp_primitives", None):
            canvas.create_text(
                width / 2,
                height / 2,
                text="点「刷新图签快照」读取一张图的图签范围\n已保存的连线会显示为配置中的文字位置",
                fill="#666666",
                justify="center",
            )
            return
        used_colors: dict[int, str] = {}
        for tag, link in self._pending_wire_links.items():
            if not str(link.index or "").strip().isdigit():
                continue
            used_colors[int(link.index)] = wire_link_color(tag)
        for index, item in enumerate(self._wire_texts):
            content = str(item.get("content", "") or "").strip()
            if not content:
                continue
            try:
                local_x = float(item.get("local_x"))
                local_y = float(item.get("local_y"))
            except (TypeError, ValueError):
                continue
            cx, cy = stamp_local_to_canvas(
                local_x,
                local_y,
                stamp_width=stamp_w,
                stamp_height=stamp_h,
                scale=scale,
                offset_x=offx,
                offset_y=offy,
            )
            selected = self._wire_selected_text_index == index
            fill = used_colors.get(index) or ("#1a5fb4" if selected else "#d9480f")
            canvas.create_oval(
                cx - 3, cy - 3, cx + 3, cy + 3, fill=fill, outline="#ffffff", tags=("stamp_dot",)
            )
            self._wire_stamp_hits.append((index, cx, cy))
            if (not dwg_mode) and primitive_texts:
                continue
            try:
                height = float(item.get("height", 2.5) or 2.5)
            except (TypeError, ValueError):
                height = 2.5
            pixel_h = max(8, min(36, int(round(max(height, 2.5) * scale))))
            try:
                rotation = float(item.get("rotation", 0.0) or 0.0)
            except (TypeError, ValueError):
                rotation = 0.0
            if dwg_mode:
                draw_x, draw_y = local_x, local_y
                anchor = str(item.get("anchor") or cad_text_tk_anchor(item.get("halign"), item.get("valign")) or "center")
                width_factor = stamp_preview_width_factor(item.get("width_factor"))
            else:
                try:
                    draw_x = float(item.get("local_left", local_x))
                    draw_y = float(item.get("local_bottom", local_y))
                except (TypeError, ValueError):
                    draw_x, draw_y = local_x, local_y
                anchor = "sw"
                width_factor = 1.0
            if not str(anchor).strip():
                anchor = "center"
            dx, dy = stamp_local_to_canvas(
                draw_x,
                draw_y,
                stamp_width=stamp_w,
                stamp_height=stamp_h,
                scale=scale,
                offset_x=offx,
                offset_y=offy,
            )
            text_fill = fill if not snapshot_drawn else "#111111"
            self._create_wire_stamp_text(
                canvas,
                dx,
                dy,
                text=content,
                anchor=anchor,
                fill=text_fill,
                pixel_h=pixel_h,
                angle=rotation,
                width_factor=width_factor,
            )
        self._redraw_wire_canvas()

    def _reset_wire_stamp_view(self) -> None:
        self._wire_stamp_zoom = 1.0
        self._wire_stamp_pan_x = 0.0
        self._wire_stamp_pan_y = 0.0
        self._wire_stamp_pan_last = None
        canvas = getattr(self, "wire_stamp_canvas", None)
        if canvas is not None:
            try:
                canvas.configure(cursor="crosshair")
            except tk.TclError:
                pass
        self._redraw_wire_stamp()

    def _on_wire_stamp_reset_view(self, _event: tk.Event) -> str:
        self._reset_wire_stamp_view()
        return "break"

    def _on_wire_stamp_wheel(self, event: tk.Event) -> str:
        factor = stamp_wheel_zoom_factor(getattr(event, "delta", 0), getattr(event, "num", 0))
        if factor is None:
            return "break"
        canvas = getattr(self, "wire_stamp_canvas", None)
        if canvas is None:
            return "break"
        try:
            width = max(int(canvas.winfo_width()), 1)
            height = max(int(canvas.winfo_height()), 1)
        except tk.TclError:
            return "break"
        stamp_w, stamp_h = self._wire_stamp_size()
        self._wire_stamp_zoom, self._wire_stamp_pan_x, self._wire_stamp_pan_y = stamp_zoom_toward(
            stamp_width=stamp_w,
            stamp_height=stamp_h,
            canvas_width=width,
            canvas_height=height,
            zoom=float(getattr(self, "_wire_stamp_zoom", 1.0) or 1.0),
            pan_x=float(getattr(self, "_wire_stamp_pan_x", 0.0) or 0.0),
            pan_y=float(getattr(self, "_wire_stamp_pan_y", 0.0) or 0.0),
            canvas_x=float(event.x),
            canvas_y=float(event.y),
            factor=factor,
        )
        self._redraw_wire_stamp()
        return "break"

    def _on_wire_stamp_pan_start(self, event: tk.Event) -> str:
        self._wire_stamp_pan_last = (float(event.x), float(event.y))
        canvas = getattr(self, "wire_stamp_canvas", None)
        if canvas is not None:
            try:
                canvas.configure(cursor="fleur")
            except tk.TclError:
                pass
        return "break"

    def _on_wire_stamp_pan_move(self, event: tk.Event) -> str:
        last = getattr(self, "_wire_stamp_pan_last", None)
        if last is None:
            return "break"
        self._wire_stamp_pan_x = float(getattr(self, "_wire_stamp_pan_x", 0.0) or 0.0) + (
            float(event.x) - last[0]
        )
        self._wire_stamp_pan_y = float(getattr(self, "_wire_stamp_pan_y", 0.0) or 0.0) + (
            float(event.y) - last[1]
        )
        self._wire_stamp_pan_last = (float(event.x), float(event.y))
        self._redraw_wire_stamp()
        return "break"

    def _on_wire_stamp_pan_end(self, _event: tk.Event) -> str:
        self._wire_stamp_pan_last = None
        canvas = getattr(self, "wire_stamp_canvas", None)
        if canvas is not None:
            try:
                canvas.configure(cursor="crosshair")
            except tk.TclError:
                pass
        return "break"

    def _on_wire_stamp_click(self, event: tk.Event) -> None:
        if not self._wire_stamp_hits:
            return
        nearest: tuple[float, int] | None = None
        for index, cx, cy in self._wire_stamp_hits:
            dist = (float(event.x) - cx) ** 2 + (float(event.y) - cy) ** 2
            if nearest is None or dist < nearest[0]:
                nearest = (dist, index)
        if nearest is None or nearest[0] > 22.0 ** 2:
            return
        self._on_wire_text_select(nearest[1])

    def _set_wire_load_running(self, running: bool) -> None:
        self._wire_load_running = running
        state = "disabled" if running else "normal"
        for name in (
            "wire_load_button",
            "wire_sample_button",
        ):
            button = getattr(self, name, None)
            if button is not None:
                button.configure(state=state)
        self._sync_action_button()
        self._sync_sheet_table_source_radios()

    def _ui_log_stage(self, message: str) -> None:
        self.append_log(message)
        self._update_stage_progress(0, 0, message)

    def _file_step_reporter(self, total: int, heading: str):
        state = {"index": 0}

        def on_step(message: str) -> None:
            current = state["index"]
            state["index"] = min(current + 1, max(total, 1))
            shown = min(current + 1, max(total, 1))
            self.root.after(
                0,
                self._update_progress,
                current,
                max(total, 1),
                f"{heading}（{shown}/{max(total, 1)}）",
            )
            self.root.after(0, self._ui_log_stage, message)

        return on_step

    def _load_wire_frame_tags(self) -> None:
        if self._is_busy():
            messagebox.showwarning(APP_TITLE, "正在处理其他任务，请稍后再刷新图框标签属性。")
            return
        frames = self._titleblock_tree_paths()
        if not frames:
            messagebox.showwarning(APP_TITLE, "请先添加 CAD 图框文件。")
            return
        self._set_wire_load_running(True)
        self._begin_wait_progress("正在读取图框属性…", total=1)
        self.wire_status_var.set("正在读取一个图框的属性名称…")
        oda_text = self.oda_exe_var.get().strip()
        oda_version = self.oda_version_var.get().strip() or "ACAD2018"
        hide_oda_ui = bool(self.hide_oda_ui_var.get())
        frame = frames[0]

        def worker() -> None:
            error: Exception | None = None
            tags: list[str] = []
            frame_name = Path(frame).name
            block_styles: dict[str, tuple[float, float]] = {}
            try:
                oda_exe = Path(oda_text) if oda_text else find_oda_executable()
                tags, block_styles, frame_name = load_frame_attribute_info(
                    TitleblockSettings(frame_files=[frame]),
                    oda_exe=oda_exe,
                    oda_version=oda_version,
                    hide_oda_ui=hide_oda_ui,
                    logger=lambda message: self.root.after(0, self._ui_log_stage, message),
                    frame_file=frame,
                )
            except Exception as exc:
                error = exc
            self.root.after(0, self._finish_wire_frame_tags, error, tags, frame_name, block_styles)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_wire_frame_tags(
        self,
        error: Exception | None,
        tags: list[str],
        frame_name: str,
        block_styles: dict[str, tuple[float, float]] | None = None,
    ) -> None:
        self._set_wire_load_running(False)
        if error is not None:
            self._finish_wait_progress("读取图框属性失败")
            self.wire_status_var.set(f"读取图框属性失败：{error}")
            messagebox.showerror(APP_TITLE, f"读取图框属性失败：{error}")
            return
        if not tags:
            tags = list(self._wire_loaded_tags) or list(self._all_attrib_tags) or list(DEFAULT_PLAIN_STAMP_TAGS)
            self.append_log(
                f"{frame_name} 没有块属性标签，已使用图签标签列表（"
                + "、".join(tags)
                + "）供连线和拆分/PDF 命名。"
            )
        self._adopt_wire_tag_names(reuse_tag_name_order(self._wire_loaded_tags, tags))
        self._wire_block_styles = dict(block_styles or {})
        for tag, (height, width_factor) in (block_styles or {}).items():
            saved = self._pending_attrib_tag_styles.get(tag)
            if saved is not None and str(saved.height or "").strip() and str(saved.width_factor or "").strip():
                continue
            self._pending_attrib_tag_styles[tag] = AttribTagStyle(
                height=self._format_attrib_style_number(height),
                width_factor=self._format_attrib_style_number(width_factor, decimals=2),
            )
        self._rebuild_wire_tag_rows(self._wire_block_styles)
        status = f"已从 {frame_name} 读取 {len(tags)} 个属性（已写入配置，转换不必再读）。"
        self.wire_status_var.set(status)
        self.append_log(status)
        self._finish_wait_progress("图框属性读取完成")
        self._persist_state()

    def _load_wire_stamp_sample(self) -> None:
        if self._is_busy():
            messagebox.showwarning(APP_TITLE, "正在处理其他任务，请稍后再刷新图签快照。")
            return
        dwg_mode = stamp_source_is_dwg(self.stamp_source_mode_var.get())
        jwws = self._jww_input_paths()
        dwgs: list[Path] = []
        if dwg_mode:
            dwgs = [Path(path) for path in self._sheet_table_source_paths()]
            if not dwgs:
                dwgs = [Path(path) for path in self._titleblock_tree_paths() if Path(path).is_file()]
        if dwg_mode and not dwgs:
            page = self._sheet_table_dwg_page_label(self._sheet_table_dwg_page())
            messagebox.showwarning(
                APP_TITLE,
                f"请先在「{page}」添加待处理的 DWG，或在本页添加 CAD 图框文件。",
            )
            return
        if (not dwg_mode) and not jwws:
            messagebox.showwarning(APP_TITLE, "请先添加 JWW 文件。")
            return
        try:
            settings = self._collect_titleblock_settings()
            parse_titleblock_range(settings.range_x, label="图签范围 X")
            parse_titleblock_range(settings.range_y, label="图签范围 Y")
        except ValueError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return
        self._set_wire_load_running(True)
        sources = dwgs if dwg_mode else jwws
        self._begin_wait_progress("正在读取图签快照…", total=max(len(sources), 1))
        self.wire_status_var.set("正在读取一张代表图的图签文字…")
        on_step = self._file_step_reporter(max(len(sources), 1), "正在读取图签快照")

        def worker() -> None:
            error: Exception | None = None
            sample: dict[str, Any] | None = None
            try:
                if dwg_mode:
                    oda_exe = Path(self.oda_exe_var.get().strip()) if self.oda_exe_var.get().strip() else find_oda_executable()
                    sample = pick_representative_dwg_stamp_texts(
                        dwgs,
                        settings,
                        oda_exe=oda_exe,
                        oda_version=self.oda_version_var.get().strip() or "ACAD2018",
                        hide_oda_ui=bool(self.hide_oda_ui_var.get()),
                        on_step=on_step,
                    )
                    if sample is None:
                        raise ValueError("未在 DWG / CAD 图框的图签范围内找到图签图形或文字。")
                else:
                    sample = pick_representative_stamp_texts(
                        jwws,
                        settings,
                        on_step=on_step,
                    )
                    if sample is None:
                        raise ValueError("未在 JWW 中找到图签范围内的单行文字。")
            except Exception as exc:
                error = exc
            self.root.after(0, self._finish_wire_stamp_sample, error, sample)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_wire_stamp_sample(
        self,
        error: Exception | None,
        sample: dict[str, Any] | None,
    ) -> None:
        self._set_wire_load_running(False)
        if error is not None:
            self._finish_wait_progress("读取图签快照失败")
            self.wire_status_var.set(f"读取代表图失败：{error}")
            messagebox.showerror(APP_TITLE, f"读取代表图失败：{error}")
            return
        if sample is None:
            self._finish_wait_progress("未读取到图签文字")
            self.wire_status_var.set("未读取到图签文字。")
            return
        items = list(sample.get("items") or [])
        count = int(sample.get("count", len(items)))
        label = str(sample.get("label", "")).strip() or "代表图"
        previous_items = [
            {key: value for key, value in item.items() if key != "entity"}
            for item in (getattr(self, "_wire_texts", []) or [])
        ]
        previous_links = dict(getattr(self, "_pending_wire_links", {}) or {})
        self._wire_texts = [
            {key: value for key, value in item.items() if key != "entity"}
            for item in items
        ]
        self._wire_stamp_primitives = list(sample.get("primitives") or [])
        try:
            view_w = float(sample.get("stamp_width") or 0.0)
            view_h = float(sample.get("stamp_height") or 0.0)
        except (TypeError, ValueError):
            view_w, view_h = 0.0, 0.0
        self._wire_stamp_view_size = (view_w, view_h) if view_w > 1.0 and view_h > 1.0 else None
        if previous_links:
            self._pending_wire_links = remap_wire_links_to_stamp_items(
                previous_links,
                self._wire_texts,
                sample_items=previous_items,
            )
        self._reset_wire_stamp_view()
        self._wire_text_count = str(count)
        self._refresh_wire_tag_list()
        self._refresh_wire_text_list()
        self._redraw_wire_stamp()
        self._schedule_wire_link_redraw()
        wired = len(self._pending_wire_links)
        status = f"简图取自 {label}（{count} 条文字）。"
        if wired:
            status += f"已按本模式 {wired} 条连线重画，左侧括号已对上当前图签文字。"
        else:
            status += "先点左侧属性名，再点简图文字连线。"
        self.wire_status_var.set(status)
        self.append_log(status)
        self._finish_wait_progress("图签快照读取完成")
        self._persist_state()

    def _check_wire_stamp_counts(self) -> None:
        if stamp_source_is_dwg(self.stamp_source_mode_var.get()):
            return
        if self._is_busy():
            messagebox.showwarning(APP_TITLE, "正在处理其他任务，请稍后再检查。")
            return
        jwws = self._jww_input_paths()
        if not jwws:
            messagebox.showwarning(APP_TITLE, "请先在「文件与输出」页添加待转换的 JWW 文件。")
            return
        try:
            settings = self._collect_titleblock_settings()
        except ValueError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return
        self._set_wire_load_running(True)
        self._begin_wait_progress("正在检查 JWW 图签…", total=max(len(jwws), 1))
        self.wire_status_var.set("正在检查各张 JWW 图签文字条数和摆放格局…")
        on_step = self._file_step_reporter(max(len(jwws), 1), "正在检查 JWW 图签")

        def worker() -> None:
            error: Exception | None = None
            warnings: list[str] = []
            sheet_count = 0
            majority_count = 0
            layout_text = ""
            try:
                rows = scan_jww_stamp_texts(
                    jwws,
                    settings,
                    on_step=on_step,
                )
                checked = compare_jww_stamp_sheets(rows)
                warnings = list(checked.warnings)
                sheet_count = checked.sheet_count
                majority_count = checked.majority_count
                layout_text = stamp_layout_brief(checked.majority_layout)
            except Exception as exc:
                error = exc
            self.root.after(
                0,
                self._finish_wire_stamp_counts,
                error,
                warnings,
                sheet_count,
                majority_count,
                layout_text,
            )

        threading.Thread(target=worker, daemon=True).start()

    def _finish_wire_stamp_counts(
        self,
        error: Exception | None,
        warnings: list[str],
        sheet_count: int = 0,
        majority_count: int = 0,
        layout_text: str = "",
    ) -> None:
        self._set_wire_load_running(False)
        if error is not None:
            self._finish_wait_progress("检查 JWW 图签失败")
            self.wire_status_var.set(f"检查失败：{error}")
            messagebox.showerror(APP_TITLE, f"检查 JWW 图签失败：{error}")
            return
        for line in warnings:
            self.append_log(line)
        if warnings:
            preview = "\n".join(warnings[:12])
            extra = "" if len(warnings) <= 12 else f"\n…另有 {len(warnings) - 12} 条，详见日志。"
            self._finish_wait_progress("JWW 图签检查完成")
            messagebox.showwarning(
                APP_TITLE,
                "下列 JWW 图签与本套多数不一致，请按图号改对应图纸：\n" + preview + extra,
            )
            self.wire_status_var.set(f"有 {len(warnings)} 处 JWW 图签与多数不一致，详见日志。")
            return
        if sheet_count <= 0:
            status = "未找到临时图框，无法检查 JWW 图签。"
            self.append_log(f"!! {status}")
            self.wire_status_var.set(status)
            self._finish_wait_progress(status)
            messagebox.showwarning(APP_TITLE, status)
            return
        layout_bit = f"，{layout_text}" if layout_text else ""
        status = (
            f"各张 JWW 图签一致（{sheet_count} 张，单行文字 {majority_count} 条{layout_bit}）。"
        )
        self.append_log(status)
        self.wire_status_var.set(status)
        self._finish_wait_progress("JWW 图签检查完成")
        messagebox.showinfo(APP_TITLE, status)

    def _listbox_has_items(self, name: str) -> bool:
        listbox = getattr(self, name, None)
        if listbox is None:
            return False
        try:
            return int(listbox.size()) > 0
        except (tk.TclError, TypeError, ValueError):
            return False

    def _sync_dwg_stamp_check_buttons(self) -> None:
        busy = self._is_busy() or bool(getattr(self, "_wire_load_running", False))
        page_buttons = (
            ("split_check_stamp_btn", "split_file_listbox"),
            ("merge_check_stamp_btn", "merge_file_listbox"),
            ("print_check_stamp_btn", "print_file_listbox"),
        )
        for button_name, listbox_name in page_buttons:
            has_files = self._listbox_has_items(listbox_name)
            button = getattr(self, button_name, None)
            if button is None:
                continue
            button.configure(state="disabled" if busy or not has_files else "normal")
        if hasattr(self, "sheet_select_panel"):
            self._sync_sheet_select_units()

    def _dwg_job_paths(self) -> list[Path]:
        paths: list[Path] = []
        seen: set[str] = set()
        for listbox_name in ("split_file_listbox", "merge_file_listbox", "print_file_listbox"):
            listbox = getattr(self, listbox_name, None)
            if listbox is None:
                continue
            for raw in listbox.get(0, "end"):
                path = Path(str(raw))
                key = str(path.resolve()).casefold() if path.exists() else str(path).casefold()
                if key in seen:
                    continue
                seen.add(key)
                paths.append(path)
        return paths

    def _dwg_paths_from_listbox(self, listbox_name: str) -> list[Path]:
        listbox = getattr(self, listbox_name, None)
        if listbox is None:
            return []
        paths: list[Path] = []
        seen: set[str] = set()
        for raw in listbox.get(0, "end"):
            path = Path(str(raw))
            key = str(path.resolve()).casefold() if path.exists() else str(path).casefold()
            if key in seen:
                continue
            seen.add(key)
            paths.append(path)
        return paths

    def _check_split_dwg_stamps(self) -> None:
        self._check_dwg_stamps(self._dwg_paths_from_listbox("split_file_listbox"), page_label="拆分 DWG")

    def _check_merge_dwg_stamps(self) -> None:
        self._check_dwg_stamps(self._dwg_paths_from_listbox("merge_file_listbox"), page_label="合成 DWG")

    def _check_print_dwg_stamps(self) -> None:
        self._check_dwg_stamps(self._dwg_paths_from_listbox("print_file_listbox"), page_label="打印 PDF")

    def _check_dwg_stamps(self, files: list[Path] | None = None, *, page_label: str = "") -> None:
        if self._is_busy():
            messagebox.showwarning(APP_TITLE, "正在处理其他任务，请稍后再检查 DWG 图签。")
            return
        files = list(files or [])
        if not files:
            where = f"「{page_label}」页" if page_label else "本页"
            messagebox.showwarning(APP_TITLE, f"请先在{where}添加 DWG 文件。")
            return
        try:
            settings = self._collect_titleblock_settings()
        except ValueError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return
        if not resolved_wire_targets(settings, job=STAMP_SOURCE_DWG):
            messagebox.showwarning(
                APP_TITLE,
                "请先在「套图框设置」切到 DWG 模式，连线要检查的图签字段。\n"
                "此项只核对这些连线文字，不检查块属性和未连线的文字。",
            )
            return
        self._set_wire_load_running(True)
        self._begin_wait_progress("正在检查 DWG 图签…", total=max(len(files), 1))
        if hasattr(self, "wire_status_var"):
            self.wire_status_var.set("正在检查各张 DWG 已连线字段…")
        oda_text = self.oda_exe_var.get().strip()
        oda_version = self.oda_version_var.get().strip() or "ACAD2018"
        hide_oda_ui = bool(self.hide_oda_ui_var.get())

        def worker() -> None:
            error: Exception | None = None
            warnings: list[str] = []
            sheet_count = 0
            majority_mode = ""
            tag_label = ""
            try:
                oda_exe = Path(oda_text) if oda_text else find_oda_executable()
                checked = inspect_dwg_stamps(
                    files,
                    titleblock_settings=settings,
                    oda_exe=oda_exe,
                    oda_version=oda_version,
                    hide_oda_ui=hide_oda_ui,
                    logger=lambda message: self.root.after(0, self.append_log, message),
                    on_step=lambda message: self.root.after(0, self._ui_log_stage, message),
                    progress=lambda current, total_count, message: self.root.after(
                        0, self._update_progress, current, total_count, message
                    ),
                    stage_progress=lambda current, total_count, message: self.root.after(
                        0, self._update_stage_progress, current, total_count, message
                    ),
                )
                warnings = list(checked.warnings)
                sheet_count = len(checked.sheets)
                majority_mode = checked.majority_mode
                tag_label = "、".join(checked.majority_tags)
            except Exception as exc:
                error = exc
            self.root.after(
                0,
                self._finish_dwg_stamp_check,
                error,
                warnings,
                sheet_count,
                majority_mode,
                tag_label,
            )

        threading.Thread(target=worker, daemon=True).start()

    def _finish_dwg_stamp_check(
        self,
        error: Exception | None,
        warnings: list[str],
        sheet_count: int,
        majority_mode: str,
        tag_label: str = "",
    ) -> None:
        self._set_wire_load_running(False)
        if error is not None:
            self._finish_wait_progress("检查 DWG 图签失败")
            if hasattr(self, "wire_status_var"):
                self.wire_status_var.set(f"检查 DWG 图签失败：{error}")
            self.append_log(f"!! 检查 DWG 图签失败：{error}")
            messagebox.showerror(APP_TITLE, f"检查 DWG 图签失败：{error}")
            return
        for line in warnings:
            self.append_log(line)
        if warnings:
            preview = "\n".join(warnings[:12])
            extra = "" if len(warnings) <= 12 else f"\n…另有 {len(warnings) - 12} 条，详见日志。"
            self._finish_wait_progress("DWG 图签检查完成")
            messagebox.showwarning(
                APP_TITLE,
                "下列图纸的已连线字段对不上：\n"
                + preview
                + extra,
            )
            if hasattr(self, "wire_status_var"):
                self.wire_status_var.set(f"有 {len(warnings)} 处已连线字段对不上，详见日志。")
            return
        fields = str(tag_label or "").strip() or "已连线字段"
        if majority_mode == "wired":
            status = f"各张 DWG 已连线字段均能对上（{sheet_count} 张：{fields}）。"
        elif majority_mode == "attrib":
            status = f"各张 DWG 图签一致（{sheet_count} 张，块属性标签）。"
        elif majority_mode == "text":
            status = f"各张 DWG 图签一致（{sheet_count} 张，单行文字条数和摆放格局）。"
        else:
            status = f"各张 DWG 图签一致（{sheet_count} 张）。"
        self.append_log(status)
        if hasattr(self, "wire_status_var"):
            self.wire_status_var.set(status)
        self._finish_wait_progress("DWG 图签检查完成")
        messagebox.showinfo(APP_TITLE, status)

    def _on_wire_text_select(self, text_index: int) -> None:
        if text_index < 0 or text_index >= len(self._wire_texts):
            return
        self._wire_selected_text_index = text_index
        tag = self._wire_pending_tag
        if not tag:
            self._redraw_wire_stamp()
            return
        for other, link in list(self._pending_wire_links.items()):
            if other != tag and str(link.index or "") == str(text_index):
                self._pending_wire_links.pop(other, None)
        item = self._wire_texts[text_index]
        content = str(item.get("content", "") or "")
        local_x = item.get("local_x")
        local_y = item.get("local_y")
        self._pending_wire_links[tag] = WireLink(
            index=str(text_index),
            text=content,
            x="" if local_x is None else f"{float(local_x):.3f}".rstrip("0").rstrip("."),
            y="" if local_y is None else f"{float(local_y):.3f}".rstrip("0").rstrip("."),
        )
        self._wire_pending_tag = None
        self.wire_status_var.set(f"已连接「{tag}」←「{content}」")
        self._refresh_wire_tag_list()
        self._refresh_wire_text_list()
        self._sync_sheet_table_columns()
        self._persist_state()

    def _clear_wire_links(self) -> None:
        if not messagebox.askyesno(APP_TITLE, "确定清除全部连线吗？"):
            return
        self._pending_wire_links = {}
        self._wire_pending_tag = None
        self.wire_status_var.set("已清除全部连线。")
        self._refresh_wire_tag_list()
        self._refresh_wire_text_list()
        self._sync_sheet_table_columns()
        self._persist_state()

    def _wire_row_center(self, row_widgets: dict[str, tk.Widget] | None, canvas: tk.Canvas) -> float | None:
        if not row_widgets:
            return None
        widget = row_widgets.get("frame") or row_widgets.get("serial")
        if widget is None:
            return None
        try:
            height = float(widget.winfo_height() or 0)
            if height <= 1.0:
                height = float(widget.winfo_reqheight() or 0)
            if height <= 1.0:
                return None
            return widget.winfo_rooty() + height * 0.5 - canvas.winfo_rooty()
        except tk.TclError:
            return None

    def _wire_links_drawn(self) -> bool:
        canvas = getattr(self, "wire_stamp_canvas", None)
        if canvas is None:
            return False
        try:
            return bool(canvas.find_withtag("wire_link"))
        except tk.TclError:
            return False

    def _schedule_wire_link_redraw(self) -> None:
        job = getattr(self, "_wire_link_redraw_job", None)
        if job is not None:
            return
        try:
            self._wire_link_redraw_job = self.root.after_idle(self._run_scheduled_wire_link_redraw)
        except tk.TclError:
            self._redraw_wire_canvas()

    def _run_scheduled_wire_link_redraw(self) -> None:
        self._wire_link_redraw_job = None
        self._redraw_wire_canvas()

    def _on_wire_stamp_configure(self, event: tk.Event) -> None:
        if getattr(self, "_wire_stamp_redrawing", False):
            return
        size = (int(event.width), int(event.height))
        if size == getattr(self, "_wire_stamp_canvas_size", None):
            return
        self._wire_stamp_canvas_size = size
        self._redraw_wire_stamp()

    def _redraw_wire_canvas(self) -> None:
        if getattr(self, "_wire_stamp_redrawing_links", False):
            return
        canvas = getattr(self, "wire_stamp_canvas", None)
        if canvas is None:
            return
        self._wire_stamp_redrawing_links = True
        try:
            canvas.delete("wire_link")
            tags = self._wire_tag_names()
            hits = {
                index: (cx, cy)
                for index, cx, cy in getattr(self, "_wire_stamp_hits", [])
            }
            for tag, link in self._pending_wire_links.items():
                if tag not in tags:
                    continue
                try:
                    text_index = int(link.index)
                except (TypeError, ValueError):
                    continue
                point = hits.get(text_index)
                if point is None:
                    continue
                left_y = self._wire_row_center(self.wire_tag_row_widgets.get(tag), canvas)
                if left_y is None:
                    continue
                cx, cy = point
                canvas.create_line(
                    0,
                    left_y,
                    cx - 3,
                    cy,
                    fill=wire_link_color(tag),
                    width=2,
                    tags=("wire_link",),
                )
            canvas.tag_raise("stamp_dot")
            canvas.tag_raise("stamp_text")
        except tk.TclError:
            return
        finally:
            self._wire_stamp_redrawing_links = False

    def _cancel_stamp_preview_job(self) -> None:
        job = getattr(self, "_stamp_preview_job", None)
        if not job:
            return
        try:
            self.root.after_cancel(job)
        except tk.TclError:
            pass
        self._stamp_preview_job = None

    def _schedule_stamp_preview_ready(
        self, *, reshuffle: bool = False, delay_ms: int = 0, reset_failure: bool = False
    ) -> None:
        self._cancel_stamp_preview_job()
        if reset_failure:
            self._stamp_preview_auto_failed = False
        if delay_ms <= 0:
            self._stamp_preview_ready_tries = 0

        def _run() -> None:
            self._stamp_preview_job = None
            self._stamp_preview_ready(reshuffle=reshuffle)

        if delay_ms > 0:
            self._stamp_preview_job = self.root.after(delay_ms, _run)
        else:
            self._stamp_preview_job = self.root.after_idle(_run)

    def _stamp_preview_ready(self, *, reshuffle: bool = False) -> None:
        if not hasattr(self, "stamp_canvas"):
            return
        try:
            mapped = bool(self.stamp_canvas.winfo_ismapped())
            width = int(self.stamp_canvas.winfo_width())
            height = int(self.stamp_canvas.winfo_height())
        except tk.TclError:
            return
        if not mapped or width <= 1 or height <= 1:
            tries = int(getattr(self, "_stamp_preview_ready_tries", 0) or 0) + 1
            self._stamp_preview_ready_tries = tries
            if tries <= 40:
                self._schedule_stamp_preview_ready(reshuffle=reshuffle, delay_ms=50)
                return
        self._stamp_preview_ready_tries = 0
        self._ensure_stamp_preview_loaded(reshuffle=reshuffle)
        try:
            self.root.after_idle(self._redraw_stamp_canvas)
        except tk.TclError:
            self._redraw_stamp_canvas()

    def _capture_place_mode_wire_state(self) -> PlaceModeWireState:
        names = self._wire_tag_names()
        if self.wire_tag_vars:
            selected = self._selected_wire_tags()
        else:
            selected = list(self._pending_attrib_tags)
        try:
            styles = self._collect_attrib_tag_styles_from_ui()
        except Exception:
            styles = dict(self._pending_attrib_tag_styles)
        return PlaceModeWireState(
            tag_order=normalize_tag_name_list(names),
            selected_tags=normalize_tag_name_list(selected),
            wire_links={
                tag: WireLink.from_dict(link.to_dict())
                for tag, link in self._pending_wire_links.items()
            },
            attrib_tag_styles={
                tag: AttribTagStyle.from_dict(style.to_dict())
                for tag, style in styles.items()
            },
        )

    def _commit_visible_wire_tag_names(self) -> None:
        for tag in list(self.wire_name_vars):
            name_var = self.wire_name_vars.get(tag)
            if name_var is None:
                continue
            new_name = self._tag_name_from_display(name_var.get(), tag)
            if not new_name or new_name == tag:
                self._set_wire_tag_name_display(tag)
                continue
            if new_name in self._wire_tag_names():
                self._set_wire_tag_name_display(tag)
                continue
            self._rename_wire_tag(tag, new_name)

    def _place_mode_label(self, mode: str) -> str:
        if mode == STAMP_SOURCE_DWG or stamp_source_is_dwg(mode):
            return "DWG 图签"
        if place_mode_keeps_stamp_text(mode):
            return "JWW 普通图形"
        return "JWW 块参照"

    def _current_wire_state_key(self) -> str:
        return wire_state_key(
            stamp_source=self.stamp_source_mode_var.get()
            if hasattr(self, "stamp_source_mode_var")
            else STAMP_SOURCE_JWW,
            place_mode=self.frame_place_mode_var.get()
            if hasattr(self, "frame_place_mode_var")
            else FRAME_PLACE_MODE_WIRE,
        )

    def _stamp_tag_names_locked(self) -> bool:
        return (not stamp_source_is_dwg(self.stamp_source_mode_var.get())) and (
            parse_frame_place_mode(self.frame_place_mode_var.get()) == FRAME_PLACE_MODE_WIRE
        )

    def _store_place_mode_wire_state(self, mode: str | None = None) -> None:
        key = str(mode or "").strip() or self._current_wire_state_key()
        captured = self._capture_place_mode_wire_state()
        existing = self._place_mode_wire_states.get(key)
        if (
            existing is not None
            and (existing.tag_order or existing.wire_links)
            and not (captured.tag_order or captured.wire_links)
        ):
            return
        self._place_mode_wire_states[key] = captured

    def _save_leaving_place_mode_now(self, leaving_mode: str) -> None:
        """Write the on-screen tags/wires into the mode being left, then save config."""
        self._commit_visible_wire_tag_names()
        self._store_place_mode_wire_state(leaving_mode)
        stored = self.config_manager.data.get("titleblock_settings")
        if not isinstance(stored, dict):
            stored = {}
            self.config_manager.data["titleblock_settings"] = stored
        stored["place_mode_wire_states"] = {
            mode: state.to_dict()
            for mode, state in self._place_mode_wire_states.items()
        }
        self._save_config_or_log()
        if hasattr(self, "wire_status_var"):
            self.wire_status_var.set(
                f"已保存「{self._place_mode_label(leaving_mode)}」的标签和连线。"
            )

    def _restore_place_mode_wire_state(self, mode: str) -> None:
        key = STAMP_SOURCE_DWG if mode == STAMP_SOURCE_DWG else parse_frame_place_mode(mode)
        state = (self._place_mode_wire_states.get(key) or PlaceModeWireState()).copy()
        if key == STAMP_SOURCE_DWG and not (state.tag_order or state.wire_links):
            state.tag_order = list(DEFAULT_PLAIN_STAMP_TAGS)
        names = normalize_tag_name_list(state.tag_order)
        selected = [tag for tag in normalize_tag_name_list(state.selected_tags) if tag in set(names)]
        self._pending_wire_links = {
            tag: WireLink.from_dict(link.to_dict())
            for tag, link in state.wire_links.items()
            if str(tag).strip()
        }
        self._pending_attrib_tag_styles = {
            tag: AttribTagStyle.from_dict(style.to_dict())
            for tag, style in state.attrib_tag_styles.items()
        }
        self._pending_attrib_tags = list(selected)
        self._adopt_wire_tag_names(names)
        self._wire_pending_tag = None
        for mapping in (
            self.wire_tag_vars,
            self.wire_name_vars,
            self.wire_height_vars,
            self.wire_width_vars,
        ):
            for tag in list(mapping):
                if tag not in names:
                    mapping.pop(tag, None)
        self._rebuild_wire_tag_rows()
        selected_set = set(selected)
        for tag, var in self.wire_tag_vars.items():
            var.set(tag in selected_set)
        self._redraw_wire_stamp()
        self._schedule_wire_link_redraw()

    def _on_frame_place_mode_changed(self, *_args: object) -> None:
        if getattr(self, "_place_mode_switch_lock", False):
            return
        if not hasattr(self, "wire_tag_inner"):
            return
        if stamp_source_is_dwg(self.stamp_source_mode_var.get()):
            self._sync_titleblock_option_state()
            self._sync_place_mode_panels()
            return
        new_mode = parse_frame_place_mode(self.frame_place_mode_var.get())
        leaving_mode = parse_frame_place_mode(getattr(self, "_active_place_mode", new_mode))
        if leaving_mode == new_mode:
            self._sync_titleblock_option_state()
            self._sync_place_mode_panels()
            return
        self._place_mode_switch_lock = True
        try:
            self._save_leaving_place_mode_now(leaving_mode)
            self._restore_place_mode_wire_state(new_mode)
            self._active_place_mode = new_mode
        finally:
            self._place_mode_switch_lock = False
        self._persist_state()
        self._sync_titleblock_option_state()
        self._sync_place_mode_panels()
        if hasattr(self, "split_naming_inner"):
            self._sync_split_naming_from_titleblock(preserve_naming_selection=True)
        self._sync_sheet_table_columns()

    def _on_stamp_source_mode_changed(self, *_args: object) -> None:
        if getattr(self, "_place_mode_switch_lock", False):
            return
        if not hasattr(self, "wire_tag_inner"):
            return
        new_source = parse_stamp_source_mode(self.stamp_source_mode_var.get())
        leaving_source = parse_stamp_source_mode(
            getattr(self, "_active_stamp_source", new_source)
        )
        if leaving_source == new_source:
            self._sync_place_mode_panels()
            return
        leaving_key = wire_state_key(
            stamp_source=leaving_source,
            place_mode=self.frame_place_mode_var.get(),
        )
        new_key = wire_state_key(
            stamp_source=new_source,
            place_mode=self.frame_place_mode_var.get(),
        )
        self._place_mode_switch_lock = True
        try:
            self._save_leaving_place_mode_now(leaving_key)
            self._restore_place_mode_wire_state(new_key)
            self._active_stamp_source = new_source
        finally:
            self._place_mode_switch_lock = False
        self._persist_state()
        self._sync_titleblock_option_state()
        self._sync_place_mode_panels()
        if hasattr(self, "split_naming_inner"):
            self._sync_split_naming_from_titleblock(preserve_naming_selection=True)
        self._sync_sheet_select_units()

    def _on_stamp_size_changed(self, *_args: object) -> None:
        if getattr(self, "_stamp_size_trace_guard", False):
            return
        if not hasattr(self, "stamp_canvas"):
            return
        try:
            width, height = self._current_stamp_size()
        except ValueError:
            self._redraw_stamp_canvas()
            return
        if stamp_preview_covers_size(self._stamp_preview_data, width, height):
            self._redraw_stamp_canvas()
            return
        self._stamp_preview_data = None
        if str(self.frame_place_mode_var.get()).strip() == "anchor_text":
            self._schedule_stamp_preview_ready(delay_ms=300, reset_failure=True)
        else:
            self._redraw_stamp_canvas()

    def _current_stamp_size(self) -> tuple[float, float]:
        from jww_to_dwg.titleblock_settings import parse_titleblock_range

        width = parse_titleblock_range(self.stamp_width_var.get(), label="图签宽度")
        height = parse_titleblock_range(self.stamp_height_var.get(), label="图签高度")
        return width, height

    def _anchor_display_text(self, tag: str) -> str:
        anchor = self._pending_tag_anchors.get(tag)
        if anchor is None or not str(anchor.x or "").strip() or not str(anchor.y or "").strip():
            return f"{tag}    未指定"
        try:
            x_val = float(anchor.x)
            y_val = float(anchor.y)
            return f"{tag}    {x_val:.1f}, {y_val:.1f} mm"
        except ValueError:
            return f"{tag}    未指定"

    def _refresh_anchor_tag_list(self) -> None:
        if not hasattr(self, "stamp_anchor_list"):
            return
        tags = normalize_tag_name_list(getattr(self, "_anchor_list_tags", []))
        current = self._anchor_focus_tag
        self.stamp_anchor_list.delete(0, "end")
        self._anchor_list_tags = list(tags)
        for tag in tags:
            self.stamp_anchor_list.insert("end", self._anchor_display_text(tag))
        if current in tags:
            index = tags.index(current)
            self.stamp_anchor_list.selection_set(index)
            self.stamp_anchor_list.see(index)
        elif tags:
            self._anchor_focus_tag = tags[0]
            self.stamp_anchor_list.selection_set(0)
        else:
            self._anchor_focus_tag = None
        self._redraw_stamp_canvas()
        self._sync_sheet_table_columns()

    def _ask_anchor_tag_name(self, *, title: str, initial: str = "") -> str | None:
        value = simpledialog.askstring(
            title,
            "请输入项次名称：",
            parent=self.root,
            initialvalue=initial,
        )
        if value is None:
            return None
        name = str(value).strip()
        if not name:
            messagebox.showwarning(APP_TITLE, "项次名称不能为空。")
            return None
        return name

    def _add_anchor_tag(self) -> None:
        name = self._ask_anchor_tag_name(title="添加图签项次")
        if not name:
            return
        if name in self._anchor_list_tags:
            messagebox.showwarning(APP_TITLE, f"已有同名项次「{name}」。")
            return
        self._anchor_list_tags.append(name)
        self._anchor_focus_tag = name
        self._refresh_anchor_tag_list()
        self._persist_state()
        if hasattr(self, "split_naming_inner"):
            self._sync_split_naming_from_titleblock(preserve_naming_selection=True)
        self.stamp_anchor_status_var.set(f"已添加「{name}」。请在画布上点选文字中心。")

    def _remove_anchor_tag(self) -> None:
        tag = self._anchor_focus_tag
        if not tag:
            self.stamp_anchor_status_var.set("请先在左侧选择一个项次。")
            return
        self._anchor_list_tags = [item for item in self._anchor_list_tags if item != tag]
        self._pending_tag_anchors.pop(tag, None)
        self._anchor_focus_tag = None
        self._refresh_anchor_tag_list()
        self._persist_state()
        if hasattr(self, "split_naming_inner"):
            self._sync_split_naming_from_titleblock(preserve_naming_selection=True)
        self.stamp_anchor_status_var.set(f"已删除「{tag}」。")

    def _rename_anchor_tag(self) -> None:
        tag = self._anchor_focus_tag
        if not tag:
            self.stamp_anchor_status_var.set("请先在左侧选择一个项次。")
            return
        name = self._ask_anchor_tag_name(title="修改项次名称", initial=tag)
        if not name or name == tag:
            return
        if name in self._anchor_list_tags:
            messagebox.showwarning(APP_TITLE, f"已有同名项次「{name}」。")
            return
        index = self._anchor_list_tags.index(tag)
        self._anchor_list_tags[index] = name
        if tag in self._pending_tag_anchors:
            self._pending_tag_anchors[name] = self._pending_tag_anchors.pop(tag)
        self._anchor_focus_tag = name
        self._refresh_anchor_tag_list()
        self._persist_state()
        if hasattr(self, "split_naming_inner"):
            self._sync_split_naming_from_titleblock(preserve_naming_selection=True)
        self.stamp_anchor_status_var.set(f"「{tag}」已改为「{name}」。")

    def _on_stamp_anchor_list_rename(self, _event: tk.Event | None = None) -> None:
        self._on_stamp_anchor_list_select(_event)
        self._rename_anchor_tag()

    def _on_stamp_anchor_list_select(self, _event: tk.Event | None = None) -> None:
        if not hasattr(self, "stamp_anchor_list"):
            return
        selection = self.stamp_anchor_list.curselection()
        if not selection:
            return
        index = int(selection[0])
        tags = list(getattr(self, "_anchor_list_tags", []))
        if 0 <= index < len(tags):
            self._anchor_focus_tag = tags[index]
            self._redraw_stamp_canvas()

    def _clear_current_tag_anchor(self) -> None:
        tag = self._anchor_focus_tag
        if not tag:
            self.stamp_anchor_status_var.set("请先在左侧选择一个项次。")
            return
        self._pending_tag_anchors.pop(tag, None)
        self._refresh_anchor_tag_list()
        self._persist_state()
        self.stamp_anchor_status_var.set(f"已清除「{tag}」锚点。")

    def _stamp_canvas_mapper(self) -> tuple[float, float, float, float, float] | None:
        if not hasattr(self, "stamp_canvas"):
            return None
        try:
            stamp_w, stamp_h = self._current_stamp_size()
        except ValueError:
            return None
        width = max(int(self.stamp_canvas.winfo_width()), 1)
        height = max(int(self.stamp_canvas.winfo_height()), 1)
        stamp_w, stamp_h, scale, offset_x, offset_y = stamp_canvas_transform(
            stamp_w,
            stamp_h,
            width,
            height,
            zoom=float(getattr(self, "_stamp_zoom", 1.0) or 1.0),
            pan_x=float(getattr(self, "_stamp_pan_x", 0.0) or 0.0),
            pan_y=float(getattr(self, "_stamp_pan_y", 0.0) or 0.0),
        )
        if scale <= 0:
            return None
        return stamp_w, stamp_h, scale, offset_x, offset_y

    def _stamp_canvas_to_local(
        self, event_x: float, event_y: float, *, clamp: bool = True
    ) -> tuple[float, float] | None:
        mapped = self._stamp_canvas_mapper()
        if mapped is None:
            return None
        stamp_w, stamp_h, scale, offset_x, offset_y = mapped
        return stamp_canvas_to_local(
            event_x,
            event_y,
            stamp_width=stamp_w,
            stamp_height=stamp_h,
            scale=scale,
            offset_x=offset_x,
            offset_y=offset_y,
            clamp=clamp,
        )

    def _reset_stamp_view(self) -> None:
        self._stamp_zoom = 1.0
        self._stamp_pan_x = 0.0
        self._stamp_pan_y = 0.0
        self._stamp_pan_last = None
        self._stamp_box_start = None
        self._stamp_box_active = False
        self._clear_stamp_zoom_box()
        self._redraw_stamp_canvas()

    def _on_stamp_canvas_configure(self, event: tk.Event) -> None:
        if int(_tk_event_number(getattr(event, "width", 0), 0.0)) <= 1 or int(_tk_event_number(getattr(event, "height", 0), 0.0)) <= 1:
            return
        self._redraw_stamp_canvas()

    def _stamp_event_canvas_xy(self, event: tk.Event) -> tuple[float, float]:
        """Return canvas item coordinates for a mouse event.

        The stamp canvas sits inside a scrolled frame. Screen-root conversion
        (`x_root - winfo_rootx`) is wrong there and shifts saved anchors up.
        Widget-local `event.x/y` plus canvasx/canvasy stay on the click point.
        """
        canvas = self.stamp_canvas
        x = _tk_event_number(getattr(event, "x", 0.0), 0.0)
        y = _tk_event_number(getattr(event, "y", 0.0), 0.0)
        try:
            return float(canvas.canvasx(x)), float(canvas.canvasy(y))
        except (TypeError, ValueError, tk.TclError):
            return float(x), float(y)

    def _on_stamp_pan_start(self, event: tk.Event) -> str:
        self._stamp_pan_last = (float(event.x), float(event.y))
        if hasattr(self, "stamp_canvas"):
            self.stamp_canvas.configure(cursor="fleur")
        return "break"

    def _on_stamp_pan_move(self, event: tk.Event) -> str:
        last = self._stamp_pan_last
        if last is None:
            return "break"
        self._stamp_pan_x += float(event.x) - last[0]
        self._stamp_pan_y += float(event.y) - last[1]
        self._stamp_pan_last = (float(event.x), float(event.y))
        self._redraw_stamp_canvas()
        return "break"

    def _on_stamp_pan_end(self, _event: tk.Event) -> str:
        self._stamp_pan_last = None
        if hasattr(self, "stamp_canvas"):
            self.stamp_canvas.configure(cursor="crosshair")
        return "break"

    def _redraw_stamp_canvas(self) -> None:
        if not hasattr(self, "stamp_canvas"):
            return
        if getattr(self, "_stamp_redrawing", False):
            return
        canvas = self.stamp_canvas
        self._stamp_redrawing = True
        try:
            self._redraw_stamp_canvas_body(canvas)
        except tk.TclError as exc:
            if hasattr(self, "stamp_anchor_status_var"):
                self.stamp_anchor_status_var.set(f"图签预览刷新失败：{exc}")
        finally:
            self._stamp_redrawing = False

    def _redraw_stamp_canvas_body(self, canvas: tk.Canvas) -> None:
        canvas.delete("all")
        mapped = self._stamp_canvas_mapper()
        if mapped is None:
            canvas.create_text(
                260,
                180,
                text="请填写有效的图签宽度和高度。",
                fill="#666666",
                font=("Microsoft YaHei UI", 11),
            )
            return
        stamp_w, stamp_h, scale, offset_x, offset_y = mapped

        def xy(local_x: float, local_y: float) -> tuple[float, float]:
            return (offset_x + local_x * scale, offset_y + (stamp_h - local_y) * scale)

        x0, y0 = xy(0.0, 0.0)
        x1, y1 = xy(stamp_w, stamp_h)
        canvas.create_rectangle(x0, y1, x1, y0, outline="#888888", fill="#ffffff")
        data = self._stamp_preview_data
        if not data:
            files = self._titleblock_tree_paths() if hasattr(self, "titleblock_tree") else []
            if getattr(self, "_stamp_loading", False):
                hint = "正在读取右下角图签预览…"
            elif not files:
                hint = "请先添加 CAD 图框文件。"
            elif getattr(self, "_stamp_preview_auto_failed", False):
                hint = "点击「换一张图框」读取右下角图签预览。"
            else:
                hint = "正在准备图签预览…"
            canvas.create_text(
                (x0 + x1) / 2.0,
                (y0 + y1) / 2.0,
                text=hint,
                fill="#666666",
                font=("Microsoft YaHei UI", 11),
                width=max(int(x1 - x0) - 20, 80),
            )
        else:
            for item in data.get("primitives", []):
                kind = str(item.get("type", ""))
                if kind == "line":
                    p1 = xy(float(item["x1"]), float(item["y1"]))
                    p2 = xy(float(item["x2"]), float(item["y2"]))
                    canvas.create_line(p1[0], p1[1], p2[0], p2[1], fill="#444444")
                elif kind == "circle":
                    cx, cy = xy(float(item["x"]), float(item["y"]))
                    radius = float(item["r"]) * scale
                    canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius, outline="#444444")
                elif kind == "arc":
                    points: list[float] = []
                    start = float(item.get("start", 0.0))
                    end = float(item.get("end", 0.0))
                    span = end - start
                    while span <= 0.0:
                        span += 360.0
                    steps = max(8, int(span / 6.0))
                    radius = float(item["r"])
                    cx = float(item["x"])
                    cy = float(item["y"])
                    for step in range(steps + 1):
                        angle = math.radians(start + span * step / steps)
                        pt = xy(cx + radius * math.cos(angle), cy + radius * math.sin(angle))
                        points.extend(pt)
                    if len(points) >= 4:
                        canvas.create_line(points, fill="#444444")
                elif kind == "poly":
                    coords: list[float] = []
                    for point in item.get("points", []) or []:
                        if not isinstance(point, (list, tuple)) or len(point) < 2:
                            continue
                        mapped_pt = xy(float(point[0]), float(point[1]))
                        coords.extend(mapped_pt)
                    if len(coords) >= 4:
                        canvas.create_line(coords, fill="#222222")
                elif kind == "text":
                    content = str(item.get("text", "") or "").strip()
                    if not content:
                        continue
                    pt = xy(float(item["x"]), float(item["y"]))
                    height_px = max(1.0, float(item.get("height", 2.5)) * scale)
                    width_factor = float(item.get("width_factor", 1.0) or 1.0)
                    if width_factor <= 0:
                        width_factor = 1.0
                    # Negative Tk size is pixels; SimSun is closer to SHX cell width than YaHei.
                    font_px = max(1, int(round(height_px)))
                    anchor = str(item.get("anchor") or cad_text_tk_anchor(item.get("halign"), item.get("valign")))
                    rotation = float(item.get("rotation", 0.0) or 0.0)
                    canvas.create_text(
                        pt[0],
                        pt[1],
                        text=content,
                        fill="#1f4f8a",
                        font=("SimSun", -font_px),
                        anchor=anchor,
                        angle=-rotation,
                    )
        for tag in list(getattr(self, "_anchor_list_tags", [])):
            anchor = self._pending_tag_anchors.get(tag)
            if anchor is None:
                continue
            try:
                local_x = float(anchor.x)
                local_y = float(anchor.y)
            except ValueError:
                continue
            pt = xy(local_x, local_y)
            color = "#d01010" if tag == self._anchor_focus_tag else "#0b6e4f"
            canvas.create_line(pt[0] - 6, pt[1], pt[0] + 6, pt[1], fill=color, width=2)
            canvas.create_line(pt[0], pt[1] - 6, pt[0], pt[1] + 6, fill=color, width=2)
            canvas.create_text(pt[0] + 8, pt[1] - 8, text=tag, fill=color, anchor="w")

    def _ensure_stamp_preview_loaded(self, *, reshuffle: bool = False) -> None:
        if not hasattr(self, "stamp_canvas"):
            return
        files = self._titleblock_tree_paths()
        if not files:
            self._stamp_preview_data = None
            self._preview_frame_file = ""
            self.stamp_preview_name_var.set("预览图框：（尚未添加图框文件）")
            self._redraw_stamp_canvas()
            return
        try:
            stamp_w, stamp_h = self._current_stamp_size()
        except ValueError as exc:
            self.stamp_anchor_status_var.set(str(exc))
            self._redraw_stamp_canvas()
            return
        if (
            not reshuffle
            and stamp_preview_covers_size(self._stamp_preview_data, stamp_w, stamp_h)
            and str(self._preview_frame_file or "") in files
        ):
            self._redraw_stamp_canvas()
            return
        chosen = str(self._preview_frame_file or "").strip()
        if reshuffle or chosen not in files:
            pool = [path for path in files if path != chosen] or files
            chosen = random.choice(pool)
        self._load_stamp_preview_file(chosen)

    def _reload_stamp_preview(self) -> None:
        self._stamp_preview_auto_failed = False
        self._ensure_stamp_preview_loaded(reshuffle=True)

    def _load_stamp_preview_file(self, path: str) -> None:
        from jww_to_dwg.titleblock import load_stamp_preview_primitives

        if (
            self._conversion_running
            or self._sheet_read_running
            or self._titleblock_size_running
            or self._wire_load_running
            or self._stamp_loading
        ):
            return
        try:
            stamp_w, stamp_h = self._current_stamp_size()
        except ValueError as exc:
            self.stamp_anchor_status_var.set(str(exc))
            return
        oda_exe = Path(self.oda_exe_var.get().strip()) if self.oda_exe_var.get().strip() else find_oda_executable()
        self._stamp_preview_seq = int(getattr(self, "_stamp_preview_seq", 0) or 0) + 1
        token = self._stamp_preview_seq
        self._stamp_loading = True
        self._sync_action_button()
        self._begin_wait_progress(f"正在读取图签预览：{Path(path).name}", total=1)
        self.stamp_preview_name_var.set(f"正在读取图签预览：{Path(path).name}")
        self._redraw_stamp_canvas()
        self._stamp_size_trace_guard = True
        try:
            self.root.update_idletasks()
        finally:
            self._stamp_size_trace_guard = False
        files = self._titleblock_tree_paths()
        oda_version = self.oda_version_var.get().strip() or "ACAD2018"
        hide_oda_ui = bool(self.hide_oda_ui_var.get())

        def worker() -> None:
            error: Exception | None = None
            data: dict[str, Any] | None = None
            try:
                data = load_stamp_preview_primitives(
                    files,
                    preview_file=path,
                    stamp_width=stamp_w,
                    stamp_height=stamp_h,
                    oda_exe=oda_exe,
                    oda_version=oda_version,
                    hide_oda_ui=hide_oda_ui,
                    logger=lambda message: self.root.after(0, self._ui_log_stage, message),
                )
            except Exception as exc:
                error = exc
            self.root.after(0, self._finish_stamp_preview_file, token, path, data, error)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_stamp_preview_file(
        self,
        token: int,
        path: str,
        data: dict[str, Any] | None,
        error: Exception | None,
    ) -> None:
        if token != int(getattr(self, "_stamp_preview_seq", 0) or 0):
            return
        self._stamp_loading = False
        self._sync_action_button()
        if error is not None:
            self._stamp_preview_data = None
            self.stamp_preview_name_var.set(f"预览图框：{Path(path).name}（读取失败）")
            self.stamp_anchor_status_var.set(f"读取图签预览失败：{error}")
            self._stamp_preview_auto_failed = True
            self._finish_wait_progress("读取图签预览失败")
            self._redraw_stamp_canvas()
            return
        if data is None:
            self._finish_wait_progress("未读取到图签预览")
            return
        self._stamp_preview_auto_failed = False
        self._stamp_preview_data = data
        self._preview_frame_file = str(data.get("source_path") or path)
        self._rebase_tag_anchors_to_stamp_origin(data)
        self.stamp_preview_name_var.set(f"预览图框：{Path(self._preview_frame_file).name}")
        self.stamp_anchor_status_var.set("左侧点选标签后，单击文字中心指定锚点。左键拖动框选放大，右键平移。")
        self._finish_wait_progress("图签预览读取完成")
        self._reset_stamp_view()
        try:
            self.root.after_idle(self._redraw_stamp_canvas)
        except tk.TclError:
            pass


    def _rebase_tag_anchors_to_stamp_origin(self, data: dict[str, Any]) -> None:
        try:
            new_x = float(data.get("stamp_min_x"))
            new_y = float(data.get("stamp_min_y"))
        except (TypeError, ValueError):
            return
        source = str(data.get("source_path") or self._preview_frame_file or "")
        old_file = str(getattr(self, "_stamp_origin_file", "") or "")
        old_x_text = str(getattr(self, "_stamp_origin_x", "") or "").strip()
        old_y_text = str(getattr(self, "_stamp_origin_y", "") or "").strip()
        changed = False
        if old_x_text and old_y_text and (not old_file or old_file == source):
            try:
                old_x = float(old_x_text)
                old_y = float(old_y_text)
            except ValueError:
                old_x = new_x
                old_y = new_y
            if abs(old_x - new_x) > 1e-6 or abs(old_y - new_y) > 1e-6:
                for anchor in self._pending_tag_anchors.values():
                    try:
                        local_x = float(anchor.x)
                        local_y = float(anchor.y)
                    except ValueError:
                        continue
                    remapped = remap_stamp_local_point(
                        local_x,
                        local_y,
                        from_min_x=old_x,
                        from_min_y=old_y,
                        to_min_x=new_x,
                        to_min_y=new_y,
                    )
                    anchor.x = f"{remapped[0]:.2f}"
                    anchor.y = f"{remapped[1]:.2f}"
                    changed = True
        origin_missing = not old_x_text or not old_y_text
        self._stamp_origin_x = f"{new_x:.6f}"
        self._stamp_origin_y = f"{new_y:.6f}"
        self._stamp_origin_file = source
        if changed:
            self._refresh_anchor_tag_list()
        if changed or origin_missing:
            self._persist_state()

    def _clear_stamp_zoom_box(self) -> None:
        self._stamp_box_item = None
        if hasattr(self, "stamp_canvas"):
            self.stamp_canvas.delete("stamp_zoom_box")

    def _on_stamp_box_start(self, event: tk.Event) -> str:
        if not hasattr(self, "stamp_canvas"):
            return "break"
        self._stamp_box_start = self._stamp_event_canvas_xy(event)
        self._stamp_box_active = False
        self._clear_stamp_zoom_box()
        try:
            self.stamp_canvas.grab_set()
        except tk.TclError:
            pass
        return "break"

    def _on_stamp_box_move(self, event: tk.Event) -> str:
        start = self._stamp_box_start
        if start is None or not hasattr(self, "stamp_canvas"):
            return "break"
        canvas_x, canvas_y = self._stamp_event_canvas_xy(event)
        if max(abs(canvas_x - start[0]), abs(canvas_y - start[1])) >= 8.0:
            self._stamp_box_active = True
        if not self._stamp_box_active:
            return "break"
        try:
            if self._stamp_box_item is not None:
                self.stamp_canvas.coords(self._stamp_box_item, start[0], start[1], canvas_x, canvas_y)
            else:
                self._stamp_box_item = int(
                    self.stamp_canvas.create_rectangle(
                        start[0],
                        start[1],
                        canvas_x,
                        canvas_y,
                        outline="#1f4f8a",
                        width=1,
                        dash=(4, 2),
                        tags="stamp_zoom_box",
                    )
                )
        except tk.TclError:
            self._stamp_box_item = None
        return "break"

    def _apply_stamp_zoom_window(self, x0: float, y0: float, x1: float, y1: float) -> bool:
        try:
            stamp_w, stamp_h = self._current_stamp_size()
        except ValueError:
            return False
        canvas_w = max(int(self.stamp_canvas.winfo_width()), 1)
        canvas_h = max(int(self.stamp_canvas.winfo_height()), 1)
        result = stamp_zoom_to_window(
            stamp_width=stamp_w,
            stamp_height=stamp_h,
            canvas_width=canvas_w,
            canvas_height=canvas_h,
            zoom=float(getattr(self, "_stamp_zoom", 1.0) or 1.0),
            pan_x=float(getattr(self, "_stamp_pan_x", 0.0) or 0.0),
            pan_y=float(getattr(self, "_stamp_pan_y", 0.0) or 0.0),
            x0=x0,
            y0=y0,
            x1=x1,
            y1=y1,
        )
        if result is None:
            return False
        self._stamp_zoom, self._stamp_pan_x, self._stamp_pan_y = result
        self._redraw_stamp_canvas()
        return True

    def _on_stamp_box_end(self, event: tk.Event) -> str:
        start = self._stamp_box_start
        active = bool(self._stamp_box_active)
        self._stamp_box_start = None
        self._stamp_box_active = False
        self._clear_stamp_zoom_box()
        if hasattr(self, "stamp_canvas"):
            try:
                self.stamp_canvas.grab_release()
            except tk.TclError:
                pass
        if start is None:
            return "break"
        canvas_x, canvas_y = self._stamp_event_canvas_xy(event)
        if active and self._apply_stamp_zoom_window(start[0], start[1], canvas_x, canvas_y):
            return "break"
        self._on_stamp_canvas_click(event, canvas_xy=start)
        return "break"

    def _on_stamp_canvas_click(
        self,
        event: tk.Event,
        canvas_xy: tuple[float, float] | None = None,
    ) -> None:
        if str(self.frame_place_mode_var.get()).strip() != "anchor_text":
            return
        if not bool(self.titleblock_enabled_var.get()):
            return
        tag = self._anchor_focus_tag
        if not tag:
            self.stamp_anchor_status_var.set("请先在左侧选择一个项次。")
            return
        canvas_x, canvas_y = canvas_xy if canvas_xy is not None else self._stamp_event_canvas_xy(event)
        local = self._stamp_canvas_to_local(canvas_x, canvas_y, clamp=True)
        if local is None:
            self.stamp_anchor_status_var.set("请点在图签范围以内。")
            return
        self._pending_tag_anchors[tag] = TagAnchor(
            x=f"{local[0]:.2f}",
            y=f"{local[1]:.2f}",
        )
        self._refresh_anchor_tag_list()
        self._persist_state()
        self.stamp_anchor_status_var.set(f"「{tag}」锚点：{local[0]:.1f}, {local[1]:.1f} mm（相对图签左下角）")

    def _restore_attrib_tags_from_config(self) -> None:
        mode = self._current_wire_state_key()
        state = self._place_mode_wire_states.get(mode) or PlaceModeWireState()
        if state.tag_order or state.wire_links or state.selected_tags:
            self._restore_place_mode_wire_state(mode)
        else:
            tags = list(self._wire_loaded_tags) or list(self._pending_all_attrib_tags)
            self._adopt_wire_tag_names(tags)
            self._rebuild_wire_tag_rows()
        self._hydrate_wire_texts_from_links()
        self._refresh_wire_text_list()
        names = self._wire_tag_names()
        if names:
            self.wire_status_var.set(
                f"已从配置恢复 {len(names)} 个属性。图框未改则不必重读；点「刷新jww图签」可更新简图。"
            )

    def reload_titleblock_attrib_tags(self) -> None:
        if not self._attrib_fill_controls_enabled():
            return
        if hasattr(self, "attrib_reload_button"):
            self.attrib_reload_button.configure(state="disabled")
        try:
            self._refresh_titleblock_attrib_tags(force=True)
            self._persist_state()
        finally:
            self._sync_titleblock_option_state()

    def _selected_attrib_tags(self) -> list[str]:
        if self.wire_tag_vars:
            return self._selected_wire_tags()
        return list(self._pending_attrib_tags)

    def _sync_attrib_tag_count(self, *_args: object) -> None:
        total = len(self.attrib_tag_vars)
        selected = len(self._selected_attrib_tags())
        if total <= 0:
            self.attrib_tag_count_var.set("已勾选 0 个标签")
            return
        self.attrib_tag_count_var.set(f"已勾选 {selected} / {total} 个标签")
        self._apply_attrib_tag_visibility()
        if hasattr(self, "split_naming_inner"):
            self._sync_split_naming_from_titleblock(preserve_naming_selection=True)
        self._sync_sheet_table_columns()

    def _configure_attrib_table_columns(self, frame: ttk.Frame) -> None:
        # Keep all three columns compact and adjacent on the left.
        frame.columnconfigure(0, weight=0, minsize=148)
        frame.columnconfigure(1, weight=0, minsize=84)
        frame.columnconfigure(2, weight=0, minsize=72)

    def _apply_attrib_table_height(self, height: int, *, persist: bool = False) -> None:
        clamped = max(MIN_ATTRIB_TABLE_HEIGHT, min(MAX_ATTRIB_TABLE_HEIGHT, int(height)))
        self._attrib_table_height = clamped
        if hasattr(self, "attrib_tag_canvas"):
            self.attrib_tag_canvas.configure(height=clamped)
        if persist:
            self._persist_state()

    def _on_attrib_table_sash_press(self, event: tk.Event) -> None:
        self._attrib_table_resize_start_y = int(event.y_root)
        self._attrib_table_resize_start_height = int(self._attrib_table_height)

    def _on_attrib_table_sash_drag(self, event: tk.Event) -> None:
        delta = int(event.y_root) - self._attrib_table_resize_start_y
        self._apply_attrib_table_height(self._attrib_table_resize_start_height + delta)

    def _on_attrib_table_sash_release(self, _event: tk.Event) -> None:
        self._persist_state()

    def _format_attrib_style_number(self, value: float, *, decimals: int = 3) -> str:
        text = f"{value:.{decimals}f}".rstrip("0").rstrip(".")
        return text or "0"

    def _style_values_for_tag(
        self,
        tag: str,
        block_styles: dict[str, tuple[float, float]] | None = None,
    ) -> tuple[str, str]:
        saved = self._pending_attrib_tag_styles.get(tag)
        if block_styles and tag in block_styles:
            height, width_factor = block_styles[tag]
            default_height = self._format_attrib_style_number(height)
            default_width = self._format_attrib_style_number(width_factor, decimals=2)
        elif saved is not None:
            default_height = str(saved.height or "").strip()
            default_width = str(saved.width_factor or "1.0").strip() or "1.0"
        else:
            default_height = ""
            default_width = "1.0"
        if saved is not None:
            height_text = str(saved.height or "").strip() or default_height
            width_text = str(saved.width_factor or "").strip() or default_width
            return height_text, width_text
        return default_height, default_width

    def _collect_attrib_tag_styles_from_ui(self) -> dict[str, AttribTagStyle]:
        styles: dict[str, AttribTagStyle] = {}
        wire_mode = (
            hasattr(self, "frame_place_mode_var")
            and parse_frame_place_mode(self.frame_place_mode_var.get()) == FRAME_PLACE_MODE_WIRE
        )
        tags = list(self._wire_tag_names())
        for tag in tags:
            if wire_mode:
                height_var = self.wire_height_vars.get(tag) or self.attrib_height_vars.get(tag)
                width_var = self.wire_width_vars.get(tag) or self.attrib_width_vars.get(tag)
            else:
                height_var = self.attrib_height_vars.get(tag) or self.wire_height_vars.get(tag)
                width_var = self.attrib_width_vars.get(tag) or self.wire_width_vars.get(tag)
            if height_var is None or width_var is None:
                continue
            styles[tag] = AttribTagStyle(
                height=height_var.get().strip(),
                width_factor=width_var.get().strip(),
            )
        return styles

    def _sync_stamp_source_widgets(self) -> None:
        dwg = stamp_source_is_dwg(self.stamp_source_mode_var.get())
        place_state = "disabled" if dwg else "normal"
        for widget in (
            getattr(self, "frame_place_wire_radio", None),
            getattr(self, "frame_place_plain_radio", None),
        ):
            if widget is not None:
                widget.configure(state=place_state)
        if getattr(self, "wire_load_button", None) is not None:
            self.wire_load_button.configure(
                state="normal" if (not dwg and self._stamp_tag_names_locked()) else "disabled"
            )
        count_button = getattr(self, "wire_count_button", None)
        if count_button is not None:
            count_on = (
                not dwg
                and not getattr(self, "_wire_load_running", False)
                and not self._is_busy()
                and bool(self.titleblock_enabled_var.get())
            )
            count_button.configure(state="normal" if count_on else "disabled")
        tag_edit = "disabled" if self._stamp_tag_names_locked() else "normal"
        for name in (
            "wire_tag_add_button",
            "wire_tag_rename_button",
            "wire_tag_remove_button",
        ):
            button = getattr(self, name, None)
            if button is not None:
                button.configure(state=tag_edit)
        for row in getattr(self, "wire_tag_row_widgets", {}).values():
            name = row.get("name")
            if name is not None:
                name.configure(state="disabled" if self._stamp_tag_names_locked() else "normal")
        unrotate = getattr(self, "unrotate_cw90_frames_check", None)
        if unrotate is not None:
            unrotate_on = (not dwg) and bool(self.titleblock_enabled_var.get())
            unrotate.configure(state="normal" if unrotate_on else "disabled")
        catalog_date = getattr(self, "update_catalog_date_check", None)
        if catalog_date is not None:
            date_on = (not dwg) and bool(self.titleblock_enabled_var.get())
            catalog_date.configure(state="normal" if date_on else "disabled")
        self._sync_sheet_table_source_radios()

    def _attrib_fill_controls_enabled(self) -> bool:
        if stamp_source_is_dwg(self.stamp_source_mode_var.get()):
            return False
        return bool(self.titleblock_enabled_var.get()) and not place_mode_keeps_stamp_text(
            self.frame_place_mode_var.get() if hasattr(self, "frame_place_mode_var") else FRAME_PLACE_MODE_WIRE
        )

    def _sync_attrib_fill_mode_radios(self) -> None:
        state = "normal" if self._attrib_fill_controls_enabled() else "disabled"
        for widget in (
            getattr(self, "wire_fill_table_radio", None),
            getattr(self, "wire_fill_cell_radio", None),
            getattr(self, "attrib_fill_auto_radio", None),
            getattr(self, "attrib_fill_manual_radio", None),
        ):
            if widget is None:
                continue
            try:
                widget.configure(state=state)
            except tk.TclError:
                pass

    def _sync_attrib_style_entry_state(self) -> None:
        if not hasattr(self, "attrib_height_entries"):
            return
        enabled = self._attrib_fill_controls_enabled()
        manual = enabled and str(self.attrib_fill_mode_var.get()).strip().lower() == "manual"
        style_state = "normal" if manual else "readonly"
        for tag in self._all_attrib_tags:
            height_entry = self.attrib_height_entries.get(tag)
            width_entry = self.attrib_width_entries.get(tag)
            if height_entry is not None:
                height_entry.configure(state=style_state if enabled else "disabled")
            if width_entry is not None:
                width_entry.configure(state=style_state if enabled else "disabled")
        self._sync_wire_style_entry_state()
        self._sync_attrib_fill_mode_radios()
        check = getattr(self, "attrib_tag_show_only_check", None)
        if check is not None:
            check.configure(state="normal" if enabled else "disabled")

    def _apply_attrib_tag_visibility(self) -> None:
        if not hasattr(self, "attrib_tag_row_widgets"):
            return
        show_only = bool(self.attrib_tag_show_only_var.get())
        row = 0
        for tag in self._all_attrib_tags:
            row_widgets = self.attrib_tag_row_widgets.get(tag)
            if row_widgets is None:
                continue
            visible = not show_only or bool(self.attrib_tag_vars[tag].get())
            placements = (
                ("check", 0, "w", (2, 12)),
                ("height", 1, "w", (0, 12)),
                ("width", 2, "w", (0, 2)),
            )
            for key, column, sticky, padx in placements:
                widget = row_widgets.get(key)
                if widget is None:
                    continue
                if visible:
                    widget.grid(row=row, column=column, sticky=sticky, padx=padx, pady=1)
                else:
                    widget.grid_remove()
            if visible:
                row += 1

    def _rebuild_attrib_tag_checks(
        self,
        tags: list[str],
        checked: list[str],
        block_styles: dict[str, tuple[float, float]] | None = None,
    ) -> None:
        for child in self.attrib_tag_inner.winfo_children():
            child.destroy()
        self.attrib_tag_vars = {}
        self.attrib_tag_widgets = {}
        self.attrib_height_vars = {}
        self.attrib_width_vars = {}
        self.attrib_height_entries = {}
        self.attrib_width_entries = {}
        self.attrib_tag_row_widgets = {}
        self._all_attrib_tags = list(tags)
        checked_set = set(checked)
        enabled = self._attrib_fill_controls_enabled()
        check_state = "normal" if enabled else "disabled"
        if not tags:
            ttk.Label(self.attrib_tag_inner, text="未读到图签属性标签。").grid(row=0, column=0, sticky="w")
            self._sync_attrib_tag_count()
            self._sync_attrib_style_entry_state()
            if hasattr(self, "wire_tag_inner"):
                self._refresh_wire_tag_list()
            return
        self._configure_attrib_table_columns(self.attrib_tag_inner)
        for index, tag in enumerate(tags):
            row = index
            var = tk.BooleanVar(value=tag in checked_set)
            self.attrib_tag_vars[tag] = var
            var.trace_add("write", self._sync_attrib_tag_count)
            check = ttk.Checkbutton(self.attrib_tag_inner, text=tag, variable=var, state=check_state)
            check.grid(row=row, column=0, sticky="w", padx=(2, 12), pady=1)
            self.attrib_tag_widgets[tag] = check
            height_text, width_text = self._style_values_for_tag(tag, block_styles)
            height_var = tk.StringVar(value=height_text)
            width_var = tk.StringVar(value=width_text)
            self.attrib_height_vars[tag] = height_var
            self.attrib_width_vars[tag] = width_var
            height_entry = ttk.Entry(self.attrib_tag_inner, textvariable=height_var, width=8)
            height_entry.grid(row=row, column=1, sticky="w", padx=(0, 12), pady=1)
            width_entry = ttk.Entry(self.attrib_tag_inner, textvariable=width_var, width=8)
            width_entry.grid(row=row, column=2, sticky="w", padx=(0, 2), pady=1)
            self.attrib_height_entries[tag] = height_entry
            self.attrib_width_entries[tag] = width_entry
            self.attrib_tag_row_widgets[tag] = {
                "check": check,
                "height": height_entry,
                "width": width_entry,
            }
        self._sync_attrib_tag_count()
        self._sync_attrib_style_entry_state()
        if hasattr(self, "wire_tag_inner"):
            self._refresh_wire_tag_list()

    def _refresh_titleblock_attrib_tags(self, *, force: bool = False) -> None:
        if not force or not hasattr(self, "attrib_tag_inner"):
            return
        files = self._titleblock_tree_paths()
        if not files:
            self._rebuild_attrib_tag_checks([], [])
            self.attrib_tag_hint_var.set("请先添加 CAD 图框文件，再点击「重新读取」读取标签。")
            self._attrib_tags_loaded_from = ""
            self._pending_all_attrib_tags = []
            return
        source = files[0]
        checked = self._selected_attrib_tags() or list(self._pending_attrib_tags)
        oda_exe = Path(self.oda_exe_var.get().strip()) if self.oda_exe_var.get().strip() else find_oda_executable()
        settings = TitleblockSettings(frame_files=files)
        self.attrib_tag_hint_var.set(f"正在读取图签标签：{Path(source).name}")
        self.root.update_idletasks()
        try:
            tags = load_frame_attribute_tags(
                settings,
                oda_exe=oda_exe,
                oda_version=self.oda_version_var.get().strip() or "ACAD2018",
                hide_oda_ui=bool(self.hide_oda_ui_var.get()),
                logger=self.append_log,
            )
            block_styles = load_frame_attribute_tag_styles(
                settings,
                oda_exe=oda_exe,
                oda_version=self.oda_version_var.get().strip() or "ACAD2018",
                hide_oda_ui=bool(self.hide_oda_ui_var.get()),
            )
        except Exception as exc:
            self._rebuild_attrib_tag_checks(list(self._pending_all_attrib_tags), checked)
            self.attrib_tag_hint_var.set(f"读取图签标签失败：{exc}")
            self._attrib_tags_loaded_from = ""
            return
        for tag, (height, width_factor) in block_styles.items():
            self._pending_attrib_tag_styles[tag] = AttribTagStyle(
                height=self._format_attrib_style_number(height),
                width_factor=self._format_attrib_style_number(width_factor, decimals=2),
            )
        tags = reuse_tag_name_order(
            list(self._all_attrib_tags) or list(self._pending_all_attrib_tags),
            tags,
        )
        self._rebuild_attrib_tag_checks(tags, checked, block_styles)
        self._pending_attrib_tags = [tag for tag in checked if tag in tags]
        self._pending_all_attrib_tags = list(tags)
        self._attrib_tags_loaded_from = source
        if tags:
            self.attrib_tag_hint_var.set(
                f"已从 {Path(source).name} 读取 {len(tags)} 个标签及字高、宽度因子。"
                "勾选后才会按位置回写；未勾选的保持图框原值。"
            )
        else:
            kept = list(dict.fromkeys(list(self._pending_all_attrib_tags) + list(checked)))
            if kept:
                self._rebuild_attrib_tag_checks(kept, checked, block_styles)
                self._pending_all_attrib_tags = list(kept)
                self._pending_attrib_tags = [tag for tag in checked if tag in kept]
                self.attrib_tag_hint_var.set(
                    f"{Path(source).name} 中没有属性标签，已保留现有标签列表，供固定位置写字使用。"
                )
            else:
                self.attrib_tag_hint_var.set(f"{Path(source).name} 中没有读到属性标签。")
        if hasattr(self, "split_naming_inner"):
            self._sync_split_naming_from_titleblock(preserve_naming_selection=True)
        self._sync_sheet_table_columns()

    def _mark_titleblock_files_changed(self) -> None:
        self._attrib_tags_loaded_from = ""
        files = self._titleblock_tree_paths() if hasattr(self, "titleblock_tree") else []
        if self._preview_frame_file and self._preview_frame_file not in files:
            self._preview_frame_file = ""
            self._stamp_preview_data = None
        if hasattr(self, "wire_status_var"):
            if self._titleblock_tree_paths():
                self.wire_status_var.set("图框文件已变化。如需更新属性名，请点「刷新图框标签属性」。")
            else:
                self.wire_status_var.set("请先添加 CAD 图框文件，再点「刷新图框标签属性」。")

    def _sync_titleblock_option_state(self) -> None:
        if not hasattr(self, "titleblock_lg_entry"):
            return
        enabled = bool(self.titleblock_enabled_var.get())
        dwg = stamp_source_is_dwg(self.stamp_source_mode_var.get()) if hasattr(self, "stamp_source_mode_var") else False
        state = "normal" if enabled else "disabled"
        jww_extra = "normal" if enabled and not dwg else "disabled"
        for widget in (
            self.titleblock_lg_entry,
            self.titleblock_ly_entry,
            self.titleblock_lc_entry,
            self.titleblock_lt_entry,
            getattr(self, "titleblock_pn_entry", None),
            self.titleblock_tolerance_entry,
            self.titleblock_range_x_entry,
            self.titleblock_range_y_entry,
        ):
            if widget is None:
                continue
            widget.configure(state=state)
        sheet_panel = getattr(self, "sheet_select_panel", None)
        enabled_check = getattr(sheet_panel, "enabled_check", None)
        if enabled_check is not None:
            enabled_check.configure(state=("disabled" if dwg else "normal"))
        skip_outside = getattr(sheet_panel, "skip_outside_check", None)
        if skip_outside is not None:
            skip_outside.configure(state=("normal" if enabled and not dwg else "disabled"))
        for widget in (
            getattr(self, "update_catalog_date_check", None),
            getattr(self, "unrotate_cw90_frames_check", None),
        ):
            if widget is not None:
                widget.configure(state=jww_extra)
        attrib_fill_state = "normal" if self._attrib_fill_controls_enabled() else "disabled"
        self._sync_attrib_fill_mode_radios()
        for widget in (
            getattr(self, "attrib_reload_button", None),
            getattr(self, "attrib_tag_show_only_check", None),
        ):
            if widget is None:
                continue
            widget.configure(state=attrib_fill_state)
        if hasattr(self, "attrib_tag_widgets"):
            for widget in self.attrib_tag_widgets.values():
                widget.configure(state=attrib_fill_state)
        self._sync_attrib_style_entry_state()
        place_state = state
        for widget in (
            getattr(self, "frame_place_attrib_radio", None),
            getattr(self, "frame_place_anchor_radio", None),
            getattr(self, "frame_place_wire_radio", None),
            getattr(self, "frame_place_plain_radio", None),
        ):
            if widget is not None:
                widget.configure(state=place_state)
        anchor_enabled = False
        anchor_state = "normal" if anchor_enabled else "disabled"
        for widget in (
            getattr(self, "stamp_width_entry", None),
            getattr(self, "stamp_height_entry", None),
            getattr(self, "stamp_reload_button", None),
            getattr(self, "stamp_clear_anchor_button", None),
            getattr(self, "stamp_reset_button", None),
            getattr(self, "stamp_anchor_list", None),
            getattr(self, "stamp_add_tag_button", None),
            getattr(self, "stamp_remove_tag_button", None),
            getattr(self, "stamp_rename_tag_button", None),
        ):
            if widget is None:
                continue
            try:
                widget.configure(state=anchor_state)
            except tk.TclError:
                pass
        wire_enabled = bool(self.titleblock_enabled_var.get())
        wire_state = "normal" if wire_enabled else "disabled"
        for widget in (
            getattr(self, "wire_sheet_combo", None),
            getattr(self, "wire_load_button", None),
            getattr(self, "wire_sample_button", None),
            getattr(self, "wire_clear_button", None),
            getattr(self, "wire_tag_up_button", None),
            getattr(self, "wire_tag_down_button", None),
            getattr(self, "wire_tag_add_button", None),
            getattr(self, "wire_tag_rename_button", None),
            getattr(self, "wire_tag_remove_button", None),
            getattr(self, "wire_tag_show_only_check", None),
        ):
            if widget is None:
                continue
            try:
                widget.configure(state=wire_state)
            except tk.TclError:
                pass
        if hasattr(self, "wire_tag_widgets"):
            for widget in self.wire_tag_widgets.values():
                widget.configure(state=wire_state)
        self._sync_wire_style_entry_state()
        self._sync_stamp_source_widgets()

    def _titleblock_tree_paths(self) -> list[str]:
        paths: list[str] = []
        for item in self.titleblock_tree.get_children():
            values = self.titleblock_tree.item(item, "values")
            if values:
                paths.append(str(values[0]))
        return paths

    def _titleblock_tree_sizes(self) -> dict[str, dict[str, str]]:
        sizes: dict[str, dict[str, str]] = {}
        for item in self.titleblock_tree.get_children():
            values = self.titleblock_tree.item(item, "values")
            if not values:
                continue
            path = str(values[0]).strip()
            width = str(values[1]).strip() if len(values) > 1 else ""
            height = str(values[2]).strip() if len(values) > 2 else ""
            if path and width and height:
                sizes[path] = {"width": width, "height": height}
        return sizes

    def _append_titleblock_path(self, path: str, *, width: str = "", height: str = "") -> None:
        normalized = str(Path(path))
        existing = set(self._titleblock_tree_paths())
        if normalized in existing:
            return
        self.titleblock_tree.insert("", "end", values=(normalized, width, height))
        self._mark_titleblock_files_changed()

    def add_titleblock_files(self) -> None:
        selected = filedialog.askopenfilenames(
            title="选择 CAD 图框文件",
            filetypes=[("CAD 图框", "*.dwg *.dxf"), ("DWG 文件", "*.dwg"), ("DXF 文件", "*.dxf"), ("所有文件", "*.*")],
        )
        for path in selected:
            self._append_titleblock_path(path)

    def add_titleblock_folder(self) -> None:
        folder = filedialog.askdirectory(title="选择包含 CAD 图框的文件夹")
        if not folder:
            return
        root = Path(folder)
        paths = sorted([*root.glob("*.dwg"), *root.glob("*.dxf"), *root.glob("*.DWG"), *root.glob("*.DXF")])
        for path in paths:
            self._append_titleblock_path(str(path))

    def remove_titleblock_files(self) -> None:
        for item in reversed(self.titleblock_tree.selection()):
            self.titleblock_tree.delete(item)
        self._mark_titleblock_files_changed()

    def clear_titleblock_files(self) -> None:
        for item in self.titleblock_tree.get_children():
            self.titleblock_tree.delete(item)
        self._mark_titleblock_files_changed()

    def refresh_titleblock_sizes(self) -> None:
        if self._is_busy():
            if self._titleblock_size_running:
                return
            messagebox.showwarning(APP_TITLE, "正在处理，请稍后再读取图框尺寸。")
            return
        settings = self._collect_titleblock_settings()
        if not settings.frame_files:
            messagebox.showwarning(APP_TITLE, "请先添加 CAD 图框文件。")
            return
        oda_exe = Path(self.oda_exe_var.get().strip()) if self.oda_exe_var.get().strip() else find_oda_executable()
        total = max(len(settings.frame_files), 1)
        self._reset_progress()
        self._set_titleblock_size_running(True)
        self._update_progress(0, total, "准备读取图框尺寸...")
        self._update_stage_progress(0, 0, "正在准备 CAD 图框文件...")
        self.append_log("开始读取 CAD 图框尺寸。")

        def worker() -> None:
            staging = None
            templates = []
            error: Exception | None = None
            try:
                templates, staging = load_cad_frame_templates(
                    settings,
                    oda_exe=oda_exe,
                    oda_version=self.oda_version_var.get().strip() or "ACAD2018",
                    hide_oda_ui=bool(self.hide_oda_ui_var.get()),
                    logger=lambda message: self.root.after(0, self.append_log, message),
                    progress=lambda current, total_count, message: self.root.after(
                        0, self._update_progress, current, total_count, message
                    ),
                    stage_progress=lambda current, total_count, message: self.root.after(
                        0, self._update_stage_progress, current, total_count, message
                    ),
                )
            except Exception as extra_exc:
                error = extra_exc
            self.root.after(0, self._finish_titleblock_sizes, templates, staging, error)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_titleblock_sizes(self, templates, staging, error: Exception | None) -> None:
        try:
            if error is not None:
                messagebox.showerror(APP_TITLE, str(error))
                self.append_log(f"读取图框尺寸失败：{error}")
                self._reset_progress()
                return
            by_source = {str(item.source_path): item for item in templates}
            for item_id in self.titleblock_tree.get_children():
                values = list(self.titleblock_tree.item(item_id, "values"))
                template = by_source.get(str(values[0]))
                if template is None:
                    continue
                values[1] = f"{template.width:.3f}"
                values[2] = f"{template.height:.3f}"
                self.titleblock_tree.item(item_id, values=values)
            self.append_log("已读取 CAD 图框尺寸")
            completed = max(len(templates), 1)
            self._update_progress(completed, completed, "图框尺寸读取完成")
            self._update_stage_progress(0, 0, "")
        finally:
            if staging is not None:
                shutil.rmtree(staging, ignore_errors=True)
            self._set_titleblock_size_running(False)

    def _collect_titleblock_settings(self) -> TitleblockSettings:
        if not getattr(self, "_place_mode_switch_lock", False):
            self._store_place_mode_wire_state(self._current_wire_state_key())
        return TitleblockSettings.from_dict(
            {
                "enabled": bool(self.titleblock_enabled_var.get()),
                "lg": self.titleblock_lg_var.get().strip(),
                "ly": self.titleblock_ly_var.get().strip(),
                "lc": self.titleblock_lc_var.get().strip(),
                "lt": self.titleblock_lt_var.get().strip(),
                "pn": self.titleblock_pn_var.get().strip(),
                "match_tolerance": self.titleblock_tolerance_var.get().strip(),
                "range_x": self.titleblock_range_x_var.get().strip(),
                "range_y": self.titleblock_range_y_var.get().strip(),
                "frame_files": self._titleblock_tree_paths(),
                "frame_file_sizes": self._titleblock_tree_sizes(),
                "all_attrib_tags": list(self._all_attrib_tags) or list(self._wire_loaded_tags),
                "selected_attrib_tags": self._selected_attrib_tags() or list(self._pending_attrib_tags),
                "show_only_selected_attrib_tags": bool(self.wire_tag_show_only_var.get()),
                "attrib_fill_mode": self.attrib_fill_mode_var.get().strip() or "auto",
                "attrib_tag_styles": {
                    tag: style.to_dict()
                    for tag, style in self._collect_attrib_tag_styles_from_ui().items()
                },
                "frame_place_mode": parse_frame_place_mode(self.frame_place_mode_var.get()),
                "stamp_source_mode": parse_stamp_source_mode(self.stamp_source_mode_var.get()),
                "wire_links": {
                    tag: link.to_dict()
                    for tag, link in self._pending_wire_links.items()
                },
                "wire_tag_order": normalize_tag_name_list(getattr(self, "_wire_loaded_tags", [])),
                "place_mode_wire_states": {
                    mode: state.to_dict()
                    for mode, state in getattr(self, "_place_mode_wire_states", {}).items()
                },
                "wire_show_only_selected": bool(self.wire_tag_show_only_var.get()),
                "wire_text_count": str(getattr(self, "_wire_text_count", "") or ""),
                "wire_stamp_items": [
                    {
                        "content": str(item.get("content", "") or ""),
                        "local_x": item.get("local_x"),
                        "local_y": item.get("local_y"),
                    }
                    for item in getattr(self, "_wire_texts", [])
                ],
                "wire_stamp_primitives": list(getattr(self, "_wire_stamp_primitives", []) or []),
                "select_by_drawing_props": bool(self.select_by_drawing_props_var.get()),
                "skip_outside_frames": bool(self.skip_outside_frames_var.get()),
                "update_catalog_date": bool(self.update_catalog_date_var.get()),
                "unrotate_cw90_frames": bool(self.unrotate_cw90_frames_var.get()),
                **self._sheet_select_settings_dict(),
            }
        )

    def _sheet_select_settings_dict(self) -> dict[str, object]:
        panel = getattr(self, "sheet_select_panel", None)
        if panel is None:
            return {
                "sheet_files": [
                    item.to_dict() if hasattr(item, "to_dict") else item
                    for item in getattr(self, "_pending_sheet_files", [])
                ],
                "sheet_table_column_widths": dict(self._pending_sheet_layout.get("column_widths", {})),
                "sheet_panel_height": str(self._pending_sheet_layout.get("panel_height", "280")),
                "sheet_tree_height": str(self._pending_sheet_layout.get("tree_height", "8")),
                "sheet_panel_scroll": float(self._pending_sheet_layout.get("panel_scroll", 0.0) or 0.0),
                "sheet_sort_column": str(self._pending_sheet_layout.get("sort_column", "index")),
                "sheet_sort_reverse": bool(self._pending_sheet_layout.get("sort_reverse", False)),
                "sheet_table_dwg_page": str(self.sheet_table_dwg_page_var.get() or "split"),
            }
        layout = panel.layout_dict()
        return {
            "sheet_files": [item.to_dict() for item in panel.collect_states()],
            "sheet_table_column_widths": layout["sheet_table_column_widths"],
            "sheet_panel_height": layout["sheet_panel_height"],
            "sheet_tree_height": layout["sheet_tree_height"],
            "sheet_panel_scroll": layout["sheet_panel_scroll"],
            "sheet_sort_column": layout["sheet_sort_column"],
            "sheet_sort_reverse": layout["sheet_sort_reverse"],
            "sheet_table_dwg_page": str(self.sheet_table_dwg_page_var.get() or "split"),
        }

    def _jww_input_paths(self) -> list[str]:
        if not hasattr(self, "file_listbox"):
            return []
        return [str(Path(path)) for path in self.file_listbox.get(0, "end")]

    def _on_sheet_select_option_change(self) -> None:
        self._sync_sheet_table_columns()
        self._persist_state()
        if not bool(self.select_by_drawing_props_var.get()):
            return
        if self._conversion_running or self._sheet_read_running or self._titleblock_size_running:
            return
        panel = getattr(self, "sheet_select_panel", None)
        if panel is None:
            return
        if any(bool(item.sheets) for item in panel.collect_states()):
            return
        if not self._sheet_table_source_paths():
            return
        self.read_drawing_sheet_properties()

    def _build_sheet_select_panel(self, parent: ttk.Frame) -> None:
        self.sheet_select_panel = SheetSelectPanel(
            parent,
            enabled_var=self.select_by_drawing_props_var,
            skip_outside_var=self.skip_outside_frames_var,
            on_read=self.read_drawing_sheet_properties,
            on_change=self._on_sheet_select_option_change,
            on_clear=self.clear_drawing_sheet_table,
        )
        self.sheet_select_panel.frame.grid(row=5, column=0, sticky="ew", pady=(8, 0))
        self.sheet_select_panel.configure_layout(
            column_widths=self._pending_sheet_layout.get("column_widths"),
            panel_height=self._pending_sheet_layout.get("panel_height"),
            tree_height=self._pending_sheet_layout.get("tree_height"),
            panel_scroll=self._pending_sheet_layout.get("panel_scroll", 0.0),
            sort_column=str(self._pending_sheet_layout.get("sort_column", "index")),
            sort_reverse=bool(self._pending_sheet_layout.get("sort_reverse", False)),
        )
        self.sheet_select_panel.rebuild([], self._pending_sheet_files, restore_scroll=False)
        self._sync_sheet_table_columns()
        self._sync_titleblock_option_state()
        self._sync_sheet_select_units()

    def _sheet_table_dwg_listbox_name(self, page: str | None = None) -> str:
        chosen = page or str(self.sheet_table_dwg_page_var.get() or "split")
        mapping = {
            "split": "split_file_listbox",
            "merge": "merge_file_listbox",
            "print": "print_file_listbox",
        }
        return mapping.get(chosen, "split_file_listbox")

    def _dwg_pages_with_files(self) -> list[str]:
        pages: list[str] = []
        for page_id, _label in SHEET_TABLE_DWG_PAGES:
            if self._dwg_paths_from_listbox(self._sheet_table_dwg_listbox_name(page_id)):
                pages.append(page_id)
        return pages

    def _sheet_table_dwg_page(self) -> str:
        available = self._dwg_pages_with_files()
        current = str(self.sheet_table_dwg_page_var.get() or "").strip()
        page = resolve_sheet_table_dwg_page(available, current)
        if page != current:
            self.sheet_table_dwg_page_var.set(page)
        return page

    def _sheet_table_dwg_page_label(self, page: str) -> str:
        for page_id, label in SHEET_TABLE_DWG_PAGES:
            if page_id == page:
                return label
        return "待处理 DWG"

    def _sheet_table_source_paths(self) -> list[str]:
        if stamp_source_is_dwg(self.stamp_source_mode_var.get()):
            page = self._sheet_table_dwg_page()
            return [str(path) for path in self._dwg_paths_from_listbox(self._sheet_table_dwg_listbox_name(page))]
        return self._jww_input_paths()

    def _sync_sheet_table_source_radios(self) -> None:
        if not hasattr(self, "sheet_table_dwg_page_var"):
            return
        pages = self._dwg_pages_with_files()
        visible = stamp_source_is_dwg(self.stamp_source_mode_var.get())
        selected = self._sheet_table_dwg_page() if pages else str(self.sheet_table_dwg_page_var.get() or "split")
        panel = getattr(self, "sheet_select_panel", None)
        if panel is not None:
            panel.configure_dwg_source_radios(
                list(SHEET_TABLE_DWG_PAGES),
                variable=self.sheet_table_dwg_page_var,
                selected=selected,
                visible=visible,
                enabled_pages=pages,
                on_change=self._on_sheet_table_dwg_page_changed,
            )
        self._sync_stamp_preview_dwg_source(visible=visible, enabled_pages=pages)

    def _sync_stamp_preview_dwg_source(self, *, visible: bool, enabled_pages: list[str]) -> None:
        frame = getattr(self, "stamp_dwg_source_frame", None)
        radios = getattr(self, "_stamp_dwg_source_radios", None)
        if frame is None or not radios:
            return
        if visible:
            frame.pack(side="left", padx=(16, 0), after=self.wire_sample_button)
        else:
            frame.pack_forget()
        busy = bool(getattr(self, "_wire_load_running", False)) or self._is_busy()
        enabled = set(enabled_pages)
        for page_id, radio in radios.items():
            radio.configure(state=("disabled" if (not visible or busy or page_id not in enabled) else "normal"))

    def _on_sheet_table_dwg_page_changed(self) -> None:
        self._sync_sheet_select_units()

    def _sync_sheet_select_units(self) -> bool:
        panel = getattr(self, "sheet_select_panel", None)
        if panel is None:
            return False
        self._sync_sheet_table_source_radios()
        paths = self._sheet_table_source_paths()
        previous = panel.collect_states()
        had_sheets = any(bool(item.sheets) for item in previous)
        dwg = stamp_source_is_dwg(self.stamp_source_mode_var.get())
        if not sheet_table_needs_reset(previous, paths):
            if not had_sheets:
                if paths:
                    if dwg:
                        page = self._sheet_table_dwg_page()
                        panel.set_status(
                            "已准备 %d 个%s。点「读取图纸属性」读取各 DWG 中的图纸。"
                            % (len(paths), self._sheet_table_dwg_page_label(page))
                        )
                    else:
                        panel.set_status(
                            "已准备 %d 个待转换 JWW。点「读取图纸属性」读取各文件中的图纸。"
                            % len(paths)
                        )
                elif dwg:
                    panel.set_status("请先在「拆分 DWG / 合成 DWG / 打印 PDF」页添加待处理的 DWG 文件。")
                else:
                    panel.set_status("请先在「文件与输出」页添加待转换的 JWW 文件。")
            return False
        panel.rebuild(paths, [])
        panel.set_status("待转换文件已变化，请重新读取图纸属性。")
        if had_sheets:
            if dwg:
                self.append_log("待处理 DWG 文件已变化，已清空图纸属性表，请重新读取。")
            else:
                self.append_log("待转换 JWW 文件已变化，已清空图纸属性表，请重新读取。")
        self._persist_state()
        return had_sheets

    def _sync_sheet_table_columns(self, templates: list | None = None) -> None:
        panel = getattr(self, "sheet_select_panel", None)
        if panel is None:
            return
        if getattr(self, "_place_mode_switch_lock", False):
            return
        try:
            settings = self._collect_titleblock_settings()
        except Exception:
            return
        panel.set_property_tags(sheet_table_extra_tags(settings, templates))

    def clear_drawing_sheet_table(self) -> None:
        panel = getattr(self, "sheet_select_panel", None)
        if panel is None:
            return
        if self._conversion_running:
            messagebox.showwarning(APP_TITLE, "正在转换，请稍后再清空图纸属性。")
            return
        if self._sheet_read_running or self._titleblock_size_running:
            return
        panel.clear_table()
        self.append_log("已清空图纸属性表。")

    def read_drawing_sheet_properties(self) -> None:
        dwg = stamp_source_is_dwg(self.stamp_source_mode_var.get())
        files = self._sheet_table_source_paths()
        if not files:
            if dwg:
                messagebox.showwarning(
                    APP_TITLE,
                    "请先在「拆分 DWG」「合成 DWG」或「打印 PDF」页添加至少一个 DWG 文件。",
                )
            else:
                messagebox.showwarning(APP_TITLE, "请先在「文件与输出」页添加至少一个 JWW 文件。")
            return
        if self._conversion_running:
            messagebox.showwarning(APP_TITLE, "正在转换，请稍后再读取图纸属性。")
            return
        if self._sheet_read_running or self._titleblock_size_running:
            return
        try:
            settings = self._collect_titleblock_settings()
            if not dwg:
                parse_jww_index_set(settings.lg, label="lg（图层组）", maximum=15)
                parse_jww_index_set(settings.ly, label="ly（图层）", maximum=15)
                parse_jww_pen_set(settings.lc, label="lc（线色）")
                parse_jww_pen_set(settings.lt, label="lt（线型）")
                parse_optional_jww_pn(getattr(settings, "pn", "") or "", label="pn（点色）")
        except Exception as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return
        panel = self.sheet_select_panel
        if panel is None:
            return
        panel.set_reading(True)
        self._sheet_read_running = True
        self._sync_action_button()
        self._reset_progress()
        total_steps = max(len(files), 1)
        self._update_progress(0, total_steps, "准备读取图纸属性...")
        oda_text = self.oda_exe_var.get().strip()
        oda_version = self.oda_version_var.get().strip() or "ACAD2018"
        hide_oda_ui = bool(self.hide_oda_ui_var.get())
        source_kind = "DWG" if dwg else "JWW"

        def report(current: int, total: int, message: str, stage: str = "") -> None:
            self.root.after(0, self._report_sheet_read_progress, current, total, message, stage)

        def worker() -> None:
            results: list[tuple[str, list, str]] = []
            error: Exception | None = None
            try:
                oda_exe = Path(oda_text) if oda_text else find_oda_executable()
                current = 0
                for index, path in enumerate(files, start=1):
                    name = Path(path).name
                    report(
                        current,
                        total_steps,
                        f"正在读取图纸属性（{index}/{len(files)}）：{name}",
                        f"正在解析 {name}",
                    )

                    def on_step(message: str, file_index: int = index, file_name: str = name, done: int = current) -> None:
                        report(
                            done,
                            total_steps,
                            f"正在读取图纸属性（{file_index}/{len(files)}）：{file_name}",
                            message,
                        )

                    if dwg:
                        sheets, message = parse_drawing_sheets_from_dwg(
                            path,
                            settings,
                            oda_exe=oda_exe,
                            oda_version=oda_version,
                            hide_oda_ui=hide_oda_ui,
                            templates=[],
                            logger=lambda text: self.root.after(0, self.append_log, text),
                            on_step=on_step,
                        )
                    else:
                        sheets, message = parse_drawing_sheets_from_file(
                            path,
                            settings,
                            logger=lambda text: self.root.after(0, self.append_log, text),
                            on_step=on_step,
                        )
                    results.append((path, sheets, message))
                    current += 1
                    report(current, total_steps, f"已完成 {index}/{len(files)}：{name}")
            except Exception as extra_exc:
                error = extra_exc
            extra_tags = sheet_table_extra_tags(settings)
            self.root.after(
                0,
                lambda: self._finish_read_drawing_sheets(
                    results, error, extra_tags, source_kind
                ),
            )

        threading.Thread(target=worker, daemon=True).start()

    def _report_sheet_read_progress(self, current: int, total: int, message: str, stage: str = "") -> None:
        self._update_progress(current, total, message)
        if stage:
            self._update_stage_progress(0, 0, stage)
        else:
            self._update_stage_progress(0, 0, "")

    def _finish_read_drawing_sheets(
        self,
        results: list,
        error: Exception | None,
        extra_tags: list[str] | None = None,
        source_kind: str = "JWW",
    ) -> None:
        self._sheet_read_running = False
        self._sync_action_button()
        panel = getattr(self, "sheet_select_panel", None)
        if panel is not None:
            panel.set_reading(False)
        if error is not None:
            messagebox.showerror(APP_TITLE, str(error))
            if panel is not None:
                panel.set_status(f"读取失败：{error}")
            self.append_log(f"读取图纸属性失败：{error}")
            self._reset_progress()
            return
        if panel is not None:
            if extra_tags is not None:
                panel.set_property_tags(extra_tags)
            else:
                self._sync_sheet_table_columns()
            for path, sheets, message in results:
                panel.apply_parsed(path, sheets, message)
            total_sheets = sum(len(sheets) for _path, sheets, _message in results)
            suspect_count = sum(
                1 for _path, sheets, _message in results for sheet in sheets if sheet.suspect_tags
            )
            status = (
                f"已按代表图连线提取 {len(results)} 个{source_kind} 文件、共 {total_sheets} 张图纸的图签，请核对照表。"
            )
            if suspect_count:
                status += f" 有 {suspect_count} 张图的图签与本文件多数不一致，已标黄加粗。"
            panel.set_status(status)
        self.append_log(
            f"已按图纸属性读取 {len(results)} 个 {source_kind} 文件，共 "
            f"{sum(len(sheets) for _path, sheets, _message in results)} 张图纸。"
        )
        self._update_progress(
            max(self.progress_bar.cget("maximum"), 1),
            max(int(self.progress_bar.cget("maximum") or 1), 1),
            "图纸属性读取完成",
        )
        self._update_stage_progress(0, 0, "")
        self._persist_state()

    def _add_line_mapping_row(self, values: dict[str, str] | None = None) -> None:
        row_index = len(self.line_mapping_rows)
        definition = JWW_LINE_COLOR_DEFS[row_index]
        values = values or {}
        jww_color = definition["id"]
        cad_color = str(values.get("cad_color", "") or "")
        row_vars = {
            "jww_color": tk.StringVar(value=jww_color),
            "cad_color": tk.StringVar(value=cad_color_label(cad_color) or CAD_COLOR_COMBO_VALUES[0]),
            "line_width": tk.StringVar(value=str(values.get("line_width", "") or "")),
            "aux_line_width": tk.StringVar(value=str(values.get("aux_line_width", "") or "")),
        }
        self.line_mapping_rows.append(row_vars)
        grid_row = row_index + 1
        cell_pad = {"padx": (0, 4), "pady": 2, "sticky": "ew"}

        label_cell = ttk.Frame(self.line_mapping_rows_frame)
        label_cell.grid(row=grid_row, column=0, **cell_pad)
        label_cell.columnconfigure(1, weight=1)
        ColorSwatch(label_cell, definition["swatch"]).grid(row=0, column=0, padx=(0, 6))
        ttk.Label(label_cell, text=definition["label"]).grid(row=0, column=1, sticky="w")

        CadColorCombo(self.line_mapping_rows_frame, row_vars["cad_color"]).grid(
            row=grid_row,
            column=1,
            **cell_pad,
        )

        for column, key in enumerate(("line_width", "aux_line_width"), start=2):
            ttk.Entry(self.line_mapping_rows_frame, textvariable=row_vars[key]).grid(
                row=grid_row,
                column=column,
                **cell_pad,
            )

    def _add_point_mapping_row(self, values: dict[str, str] | None = None) -> None:
        row_index = len(self.point_mapping_rows)
        definition = JWW_LINE_COLOR_DEFS[row_index]
        values = values or {}
        row_vars = {
            "jww_color": tk.StringVar(value=definition["id"]),
            "diameter": tk.StringVar(value=str(values.get("diameter", "") or "")),
        }
        self.point_mapping_rows.append(row_vars)
        grid_row = row_index + 1
        cell_pad = {"padx": (0, 4), "pady": 2, "sticky": "ew"}

        label_cell = ttk.Frame(self.point_mapping_rows_frame)
        label_cell.grid(row=grid_row, column=0, **cell_pad)
        label_cell.columnconfigure(1, weight=1)
        ColorDot(label_cell, definition["swatch"]).grid(row=0, column=0, padx=(0, 6))
        ttk.Label(label_cell, text=definition["label"]).grid(row=0, column=1, sticky="w")

        ttk.Entry(self.point_mapping_rows_frame, textvariable=row_vars["diameter"]).grid(
            row=grid_row,
            column=1,
            **cell_pad,
        )

    def _add_text_mapping_row(self, values: dict[str, str] | None = None) -> None:
        row_index = len(self.text_mapping_rows)
        definition = JWW_TEXT_DEFS[row_index]
        values = values or {}
        cad_color = str(values.get("cad_color", "") or "")
        row_vars = {
            "font_id": tk.StringVar(value=definition["id"]),
            "jww_height": tk.StringVar(value=str(values.get("jww_height", "") or "")),
            "cad_color": tk.StringVar(value=cad_color_label(cad_color) or CAD_COLOR_COMBO_VALUES[0]),
            "cad_height": tk.StringVar(value=str(values.get("cad_height", "") or "")),
            "width_ratio": tk.StringVar(value=str(values.get("width_ratio", "") or "")),
        }
        self.text_mapping_rows.append(row_vars)
        grid_row = row_index + 1
        cell_pad = {"padx": (0, 4), "pady": 2, "sticky": "ew"}

        ttk.Label(self.text_mapping_rows_frame, text=definition["label"]).grid(
            row=grid_row,
            column=0,
            **cell_pad,
        )
        ttk.Entry(self.text_mapping_rows_frame, textvariable=row_vars["jww_height"]).grid(
            row=grid_row,
            column=1,
            **cell_pad,
        )
        CadColorCombo(self.text_mapping_rows_frame, row_vars["cad_color"]).grid(
            row=grid_row,
            column=2,
            **cell_pad,
        )
        ttk.Entry(self.text_mapping_rows_frame, textvariable=row_vars["cad_height"]).grid(
            row=grid_row,
            column=3,
            **cell_pad,
        )
        ttk.Entry(self.text_mapping_rows_frame, textvariable=row_vars["width_ratio"]).grid(
            row=grid_row,
            column=4,
            **cell_pad,
        )

    def _collect_line_circle_arc_settings(self) -> LineCircleArcSettings:
        mappings = []
        for row_vars in self.line_mapping_rows:
            mappings.append(
                {
                    "jww_color": row_vars["jww_color"].get().strip(),
                    "cad_color": cad_color_from_label(row_vars["cad_color"].get()),
                    "line_width": row_vars["line_width"].get().strip(),
                    "aux_line_width": row_vars["aux_line_width"].get().strip(),
                }
            )
        point_mappings = []
        for row_vars in self.point_mapping_rows:
            point_mappings.append(
                {
                    "jww_color": row_vars["jww_color"].get().strip(),
                    "diameter": row_vars["diameter"].get().strip(),
                }
            )
        return LineCircleArcSettings.from_dict(
            {
                "line_color_mappings": mappings,
                "point_diameter_mappings": point_mappings,
            }
        )

    def _collect_text_settings(self) -> TextSettings:
        mappings = []
        for row_vars in self.text_mapping_rows:
            mappings.append(
                {
                    "font_id": row_vars["font_id"].get().strip(),
                    "jww_height": row_vars["jww_height"].get().strip(),
                    "cad_color": cad_color_from_label(row_vars["cad_color"].get()),
                    "cad_height": row_vars["cad_height"].get().strip(),
                    "width_ratio": row_vars["width_ratio"].get().strip(),
                }
            )
        return TextSettings.from_dict(
            {
                "style_name": self.style_name_var.get().strip() or DEFAULT_CAD_STYLE_NAME,
                "shx_font": self.shx_font_var.get().strip(),
                "use_big_font": bool(self.use_big_font_var.get()),
                "big_font": self.big_font_var.get().strip(),
                "skip_layers": self.skip_layers_var.get().strip(),
                "skip_layers_enabled": bool(self.skip_layers_enabled_var.get()),
                "text_replacements": [
                    {
                        "enabled": bool(row["enabled"].get()),
                        "find": row["find"].get(),
                        "replace": row["replace"].get(),
                    }
                    for row in self.text_replace_rows
                ],
                "text_mappings": mappings,
            }
        )

    def _collect_dimension_settings(self) -> DimensionSettings:
        return DimensionSettings.from_dict(
            {
                "mode": self.dimension_mode_var.get().strip() or MODE_TICK45,
                "line_ly": self.dimension_line_ly_var.get().strip(),
                "line_lc": self.dimension_line_lc_var.get().strip(),
                "line_lt": self.dimension_line_lt_var.get().strip(),
                "point_pt": self.dimension_point_pt_var.get().strip(),
                "tick_length": self.tick_length_var.get().strip(),
                "tick_width": self.tick_width_var.get().strip(),
                "tick_color": cad_color_from_label(self.tick_color_var.get()),
                "arrow_color": cad_color_from_label(self.arrow_color_var.get()),
                "arrow_length": self.arrow_length_var.get().strip(),
                "arrow_angle": self.arrow_angle_var.get().strip(),
                "dot_diameter": self.dot_diameter_var.get().strip(),
                "dot_color": cad_color_from_label(self.dot_color_var.get()),
                "force_angular_arrows": bool(self.force_angular_arrows_var.get()),
                "rebuild_as_cad": bool(self.rebuild_as_cad_var.get()),
                "text_cn": self.dimension_text_cn_var.get().strip(),
            }
        )

    def _build_files_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)

        scheme_group = ttk.LabelFrame(parent, text="参数方案", padding=8)
        scheme_group.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        scheme_group.columnconfigure(1, weight=1)
        ttk.Label(scheme_group, text="当前方案").grid(row=0, column=0, sticky="w")
        self.scheme_combo = ttk.Combobox(
            scheme_group,
            textvariable=self.scheme_name_var,
            state="readonly",
            width=36,
        )
        self.scheme_combo.grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(scheme_group, text="保存方案", command=self.save_current_scheme).grid(
            row=0, column=2, padx=(0, 8)
        )
        ttk.Button(scheme_group, text="另存为", command=self.save_scheme_as).grid(
            row=0, column=3, padx=(0, 8)
        )
        ttk.Button(scheme_group, text="加载方案", command=self.load_selected_scheme).grid(
            row=0, column=4, padx=(0, 8)
        )
        ttk.Button(scheme_group, text="删除方案", command=self.delete_selected_scheme).grid(
            row=0, column=5
        )
        ttk.Label(
            scheme_group,
            text="保存各页用户参数（不含窗口位置和待处理文件列表）。可保存多套，加载后还原到界面。",
        ).grid(row=1, column=0, columnspan=6, sticky="w", pady=(6, 0))
        self._refresh_scheme_combo()

        file_group = ttk.LabelFrame(parent, text="JWW 文件列表（可拖入文件或文件夹）", padding=8)
        file_group.grid(row=1, column=0, sticky="nsew", pady=(0, 8))
        file_group.columnconfigure(0, weight=1)
        file_group.rowconfigure(1, weight=1)
        self.file_group = file_group

        button_row = ttk.Frame(file_group)
        button_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(button_row, text="添加文件", command=self.add_files).grid(row=0, column=0, padx=(0, 8))
        ttk.Button(button_row, text="添加文件夹", command=self.add_folder).grid(row=0, column=1, padx=(0, 8))
        ttk.Button(button_row, text="移除选中", command=self.remove_selected_files).grid(row=0, column=2, padx=(0, 8))
        ttk.Button(button_row, text="清空列表", command=self.clear_files).grid(row=0, column=3)

        self.file_listbox = FileListbox(file_group, height=12)
        self.file_listbox.grid(row=1, column=0, sticky="nsew")
        file_scroll = ttk.Scrollbar(file_group, orient="vertical", command=self.file_listbox.yview)
        file_scroll.grid(row=1, column=1, sticky="ns")
        self.file_listbox.configure(yscrollcommand=file_scroll.set)

        output_group = ttk.LabelFrame(parent, text="输出与 ODA 设置", padding=8)
        output_group.grid(row=2, column=0, sticky="ew")
        output_group.columnconfigure(1, weight=1)

        ttk.Label(output_group, text="结果文件存放目录").grid(row=0, column=0, sticky="w", pady=4)
        self.output_dir_entry = ttk.Entry(output_group, textvariable=self.output_dir_var)
        self.output_dir_entry.grid(row=0, column=1, sticky="ew", padx=8)
        self.output_dir_browse = ttk.Button(output_group, text="浏览", command=self.browse_output_dir)
        self.output_dir_browse.grid(row=0, column=2)

        ttk.Checkbutton(
            output_group,
            text="与 JWW 文件相同目录",
            variable=self.same_as_jww_var,
            command=self._sync_output_dir_state,
        ).grid(row=1, column=1, sticky="w", padx=8, pady=(0, 4))

        ttk.Label(output_group, text="ODA 程序").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(output_group, textvariable=self.oda_exe_var).grid(row=2, column=1, sticky="ew", padx=8)
        ttk.Button(output_group, text="浏览", command=self.browse_oda_exe).grid(row=2, column=2)

        ttk.Label(output_group, text="DWG 版本").grid(row=3, column=0, sticky="w", pady=4)
        ttk.Combobox(
            output_group,
            textvariable=self.oda_version_var,
            values=ODA_VERSION_OPTIONS,
            state="readonly",
        ).grid(row=3, column=1, sticky="w", padx=8)

        option_row = ttk.Frame(output_group)
        option_row.grid(row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Checkbutton(option_row, text="保留中间 DXF 文件", variable=self.keep_dxf_var).grid(
            row=0, column=0, padx=(0, 16)
        )
        ttk.Checkbutton(output_group, text="隐藏 ODA 程序界面", variable=self.hide_oda_ui_var).grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(4, 0)
        )
        ttk.Label(
            output_group,
            text="JWW 转换始终走 ODA。拆分 / 合成 / 打印用 ODA 还是后台 CAD，在「处理方式」页设置。",
            wraplength=720,
            justify="left",
            foreground="#444444",
        ).grid(row=8, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Label(output_group, text="输出 DWG 文件名").grid(row=6, column=0, sticky="nw", pady=(10, 0))
        ttk.Label(
            output_group,
            text="在「文件命名」页统一设置。本页写出的是整本 DWG（一个 JWW 里的全部图，图号用套图编号）。",
            wraplength=720,
            justify="left",
        ).grid(row=6, column=1, columnspan=2, sticky="w", padx=8, pady=(10, 0))
        self._sync_output_dir_state()

    def _on_convert_name_mode_changed(self) -> None:
        self._update_convert_naming_example()
        self._persist_state()

    def _on_naming_overwrite_changed(self) -> None:
        self._update_split_naming_example()
        self._persist_state()

    def _add_overwrite_radios(self, parent: ttk.Frame, row: int, var: tk.BooleanVar) -> None:
        row_fr = ttk.Frame(parent)
        row_fr.grid(row=row, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Label(row_fr, text="同名文件").grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(
            row_fr,
            text="覆盖同名",
            variable=var,
            value=True,
            command=self._on_naming_overwrite_changed,
        ).grid(row=0, column=1, sticky="w", padx=(8, 0))
        ttk.Radiobutton(
            row_fr,
            text="不覆盖同名",
            variable=var,
            value=False,
            command=self._on_naming_overwrite_changed,
        ).grid(row=0, column=2, sticky="w", padx=(16, 0))

    def _update_convert_naming_example(self) -> None:
        if not hasattr(self, "convert_naming_example_var"):
            return
        if normalize_convert_name_mode(self.convert_name_mode_var.get()) != CONVERT_NAME_TAGS:
            self.convert_naming_example_var.set(
                "示例：00.jww → Dwg\\00.dwg。"
                f"{describe_overwrite_results('00.dwg')}（保留 DXF 时同名写入 Dxf）。"
            )
            return
        selected = self._selected_split_naming_tags() if hasattr(self, "_selected_split_naming_tags") else []
        separator = self.dwg_split_separator_var.get()
        example_name = preview_named_file(selected, separator, suite=True, extension=".dwg")
        self.convert_naming_example_var.set(describe_overwrite_results(example_name))

    def _build_naming_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)

        ttk.Label(
            parent,
            text=(
                "五种出图共用下面勾选的图签标签、顺序和分隔符。"
                "差别只在图号：一文件一图写单张完整图号（136C-8H-5-6）；"
                "一文件多图写整套图号（去掉最后一段，136C-8H-5）。"
            ),
            wraplength=920,
            justify="left",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        rule_group = ttk.LabelFrame(parent, text="共用图签标签（组成文件名的各段）", padding=8)
        rule_group.grid(row=1, column=0, sticky="nsew", pady=(0, 8))
        rule_group.columnconfigure(0, weight=1)
        rule_group.rowconfigure(2, weight=1)

        control_row = ttk.Frame(rule_group)
        control_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(control_row, text="同步套图框标签", command=self.reload_split_naming_tags).grid(
            row=0, column=0, padx=(0, 8)
        )
        ttk.Button(control_row, text="上移", command=lambda: self._move_split_naming_tag(-1)).grid(
            row=0, column=1, padx=(0, 8)
        )
        ttk.Button(control_row, text="下移", command=lambda: self._move_split_naming_tag(1)).grid(
            row=0, column=2, padx=(0, 8)
        )
        ttk.Label(control_row, textvariable=self.split_naming_count_var).grid(row=0, column=3, sticky="w")

        sep_row = ttk.Frame(rule_group)
        sep_row.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(sep_row, text="标签分隔符").grid(row=0, column=0, sticky="w")
        ttk.Entry(sep_row, textvariable=self.dwg_split_separator_var, width=12).grid(
            row=0, column=1, sticky="w", padx=(8, 0)
        )
        self.dwg_split_separator_var.trace_add("write", self._update_split_naming_example)
        self.split_naming_hint_var = tk.StringVar(value="")
        tag_shell = ttk.Frame(rule_group)
        tag_shell.grid(row=2, column=0, sticky="nsew")
        tag_shell.columnconfigure(0, weight=1)
        tag_shell.rowconfigure(0, weight=1)
        self.split_naming_canvas = tk.Canvas(
            tag_shell, height=self._split_naming_list_height, highlightthickness=1, highlightbackground="#c0c0c0"
        )
        self.split_naming_scroll = ttk.Scrollbar(
            tag_shell, orient="vertical", command=self.split_naming_canvas.yview
        )
        self.split_naming_inner = ttk.Frame(self.split_naming_canvas)
        self.split_naming_inner.bind(
            "<Configure>",
            lambda _event: self.split_naming_canvas.configure(
                scrollregion=self.split_naming_canvas.bbox("all")
            ),
        )
        self._split_naming_window_id = self.split_naming_canvas.create_window(
            (0, 0), window=self.split_naming_inner, anchor="nw"
        )
        self.split_naming_canvas.configure(yscrollcommand=self.split_naming_scroll.set)
        self.split_naming_canvas.grid(row=0, column=0, sticky="nsew")
        self.split_naming_scroll.grid(row=0, column=1, sticky="ns")
        self.split_naming_canvas.bind(
            "<Configure>",
            lambda event: self.split_naming_canvas.itemconfigure(
                self._split_naming_window_id, width=event.width
            ),
        )
        self.split_naming_sash = tk.Frame(
            tag_shell,
            height=6,
            bg="#c0c0c0",
            cursor="sb_v_double_arrow",
            relief="raised",
            bd=1,
        )
        self.split_naming_sash.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        self.split_naming_sash.bind("<Button-1>", self._on_split_naming_sash_press)
        self.split_naming_sash.bind("<B1-Motion>", self._on_split_naming_sash_drag)
        self.split_naming_sash.bind("<ButtonRelease-1>", self._on_split_naming_sash_release)

        cases = ttk.LabelFrame(parent, text="五种出图的文件名", padding=8)
        cases.grid(row=2, column=0, sticky="ew")
        cases.columnconfigure(1, weight=1)

        convert_row = ttk.Frame(cases)
        convert_row.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        ttk.Label(convert_row, text="1. 单纯转换 JWW → 整本 DWG", font=("", 9, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        ttk.Label(
            convert_row,
            text="一个 JWW（一张或多张图）转成一个 DWG。图号写整套（136C-8H-5-6 → 136C-8H-5）。",
            wraplength=900,
            justify="left",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 4))
        ttk.Radiobutton(
            convert_row,
            text=CONVERT_NAME_LABELS[CONVERT_NAME_SOURCE],
            variable=self.convert_name_mode_var,
            value=CONVERT_NAME_SOURCE,
            command=self._on_convert_name_mode_changed,
        ).grid(row=2, column=0, sticky="w")
        ttk.Radiobutton(
            convert_row,
            text=CONVERT_NAME_LABELS[CONVERT_NAME_TAGS],
            variable=self.convert_name_mode_var,
            value=CONVERT_NAME_TAGS,
            command=self._on_convert_name_mode_changed,
        ).grid(row=2, column=1, sticky="w", padx=(16, 0))
        self._add_overwrite_radios(convert_row, 3, self.overwrite_same_name_var)
        ttk.Label(
            convert_row,
            textvariable=self.convert_naming_example_var,
            wraplength=900,
            justify="left",
            foreground="#444444",
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(2, 0))

        split_row = ttk.Frame(cases)
        split_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        ttk.Label(split_row, text="2. 拆分 DWG（一文件一张图）", font=("", 9, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            split_row,
            text="每张图一个 DWG。图号写该张完整编号。读不到图签时跳过该图。",
            wraplength=900,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))
        self._add_overwrite_radios(split_row, 2, self.dwg_split_overwrite_var)
        ttk.Label(
            split_row,
            textvariable=self.split_naming_example_var,
            wraplength=900,
            justify="left",
            foreground="#444444",
        ).grid(row=3, column=0, sticky="w", pady=(2, 0))

        merge_row = ttk.Frame(cases)
        merge_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        ttk.Label(merge_row, text="3. 合成 DWG（所有图一个文件）", font=("", 9, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(
            merge_row,
            text="全部图框排进一个 DWG。图号写整套。",
            wraplength=900,
            justify="left",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 4))
        ttk.Radiobutton(
            merge_row,
            text=MERGE_NAME_LABELS[MERGE_NAME_FIXED],
            variable=self.dwg_merge_name_mode_var,
            value=MERGE_NAME_FIXED,
            command=self._on_merge_name_mode_changed,
        ).grid(row=2, column=0, sticky="w")
        ttk.Radiobutton(
            merge_row,
            text=MERGE_NAME_LABELS[MERGE_NAME_TAGS],
            variable=self.dwg_merge_name_mode_var,
            value=MERGE_NAME_TAGS,
            command=self._on_merge_name_mode_changed,
        ).grid(row=2, column=1, sticky="w", padx=(16, 0))
        ttk.Label(merge_row, text="固定文件名").grid(row=3, column=0, sticky="w", pady=(4, 0))
        self.dwg_merge_output_name_entry = ttk.Entry(
            merge_row, textvariable=self.dwg_merge_output_name_var, width=32
        )
        self.dwg_merge_output_name_entry.grid(row=3, column=1, sticky="w", padx=(8, 0), pady=(4, 0))
        self.dwg_merge_output_name_var.trace_add("write", lambda *_args: self._update_merge_naming_example())
        self._add_overwrite_radios(merge_row, 4, self.dwg_merge_overwrite_var)
        ttk.Label(
            merge_row,
            textvariable=self.merge_naming_example_var,
            wraplength=900,
            justify="left",
            foreground="#444444",
        ).grid(row=5, column=0, columnspan=3, sticky="w", pady=(2, 0))

        pdf_single_row = ttk.Frame(cases)
        pdf_single_row.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        ttk.Label(pdf_single_row, text="4. 拆分打印 PDF（一文件一张图）", font=("", 9, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            pdf_single_row,
            text="每张图一个 PDF。规则与拆分 DWG 相同，只是扩展名为 .pdf。图号写该张完整编号。",
            wraplength=900,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))
        self._add_overwrite_radios(pdf_single_row, 2, self.pdf_print_overwrite_var)
        ttk.Label(
            pdf_single_row,
            textvariable=self.pdf_single_naming_example_var,
            wraplength=900,
            justify="left",
            foreground="#444444",
        ).grid(row=3, column=0, sticky="w", pady=(2, 0))

        pdf_combined_row = ttk.Frame(cases)
        pdf_combined_row.grid(row=4, column=0, columnspan=2, sticky="ew")
        ttk.Label(pdf_combined_row, text="5. 汇总打印 PDF（所有图一个文件）", font=("", 9, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(
            pdf_combined_row,
            text=(
                f"多张图合并成一个 PDF。文件名可选固定名或整套图号。"
                f"每一页书签只写该张图号（如 {SAMPLE_SHEET_NUMBER}），不含版本等其它段。"
            ),
            wraplength=900,
            justify="left",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 4))
        ttk.Radiobutton(
            pdf_combined_row,
            text=PDF_COMBINED_NAME_LABELS[PDF_COMBINED_NAME_FIXED],
            variable=self.pdf_combined_name_mode_var,
            value=PDF_COMBINED_NAME_FIXED,
            command=self._on_pdf_combined_name_mode_changed,
        ).grid(row=2, column=0, sticky="w")
        ttk.Radiobutton(
            pdf_combined_row,
            text=PDF_COMBINED_NAME_LABELS[PDF_COMBINED_NAME_TAGS],
            variable=self.pdf_combined_name_mode_var,
            value=PDF_COMBINED_NAME_TAGS,
            command=self._on_pdf_combined_name_mode_changed,
        ).grid(row=2, column=1, sticky="w", padx=(16, 0))
        ttk.Label(pdf_combined_row, text="固定文件名").grid(row=3, column=0, sticky="w", pady=(4, 0))
        self.pdf_combined_output_name_entry = ttk.Entry(
            pdf_combined_row, textvariable=self.pdf_combined_output_name_var, width=32
        )
        self.pdf_combined_output_name_entry.grid(row=3, column=1, sticky="w", padx=(8, 0), pady=(4, 0))
        self.pdf_combined_output_name_var.trace_add(
            "write", lambda *_args: self._update_pdf_combined_naming_example()
        )
        self._add_overwrite_radios(pdf_combined_row, 4, self.pdf_print_overwrite_var)
        ttk.Label(
            pdf_combined_row,
            textvariable=self.pdf_combined_naming_example_var,
            wraplength=900,
            justify="left",
            foreground="#444444",
        ).grid(row=5, column=0, columnspan=3, sticky="w", pady=(2, 0))

        self._sync_split_naming_from_titleblock(preserve_naming_selection=True)
        self._sync_merge_name_mode_state()
        self._sync_pdf_combined_name_mode_state()

    def _build_dwg_split_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)

        chain_row = ttk.Frame(parent)
        chain_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.dwg_split_after_jww_check = ttk.Checkbutton(
            chain_row,
            text="继续拆分正在转换的 JWW 文件",
            variable=self.dwg_split_after_jww_var,
            command=self._on_split_after_jww_toggle,
        )
        self.dwg_split_after_jww_check.grid(row=0, column=0, sticky="w")

        ttk.Label(
            parent,
            text="拆分用程序方式还是 CAD 后台，在「处理方式」页设置。",
            foreground="#444444",
        ).grid(row=1, column=0, sticky="w", pady=(0, 8))

        file_group = ttk.LabelFrame(parent, text="DWG 文件列表（可拖入文件或文件夹）", padding=8)
        file_group.grid(row=2, column=0, sticky="nsew", pady=(0, 8))
        file_group.columnconfigure(0, weight=1)
        file_group.rowconfigure(1, weight=1)
        self.split_file_group = file_group

        button_row = ttk.Frame(file_group)
        button_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.split_add_files_btn = ttk.Button(button_row, text="添加文件", command=self.add_split_files)
        self.split_add_files_btn.grid(row=0, column=0, padx=(0, 8))
        self.split_add_folder_btn = ttk.Button(button_row, text="添加文件夹", command=self.add_split_folder)
        self.split_add_folder_btn.grid(row=0, column=1, padx=(0, 8))
        self.split_remove_files_btn = ttk.Button(
            button_row, text="移除选中", command=self.remove_selected_split_files
        )
        self.split_remove_files_btn.grid(row=0, column=2, padx=(0, 8))
        self.split_clear_files_btn = ttk.Button(button_row, text="清空列表", command=self.clear_split_files)
        self.split_clear_files_btn.grid(row=0, column=3)
        self.split_check_stamp_btn = ttk.Button(button_row, text="检查待转换的DWG图签", command=self._check_split_dwg_stamps, state="disabled")
        self.split_check_stamp_btn.grid(row=0, column=4, padx=(8, 0))

        self.split_file_listbox = FileListbox(file_group, height=12)
        self.split_file_listbox.grid(row=1, column=0, sticky="nsew")
        split_scroll = ttk.Scrollbar(file_group, orient="vertical", command=self.split_file_listbox.yview)
        split_scroll.grid(row=1, column=1, sticky="ns")
        self.split_file_listbox.configure(yscrollcommand=split_scroll.set)

        name_group = ttk.LabelFrame(parent, text="单张 DWG 文件名", padding=8)
        name_group.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(
            name_group,
            text="文件名和同名覆盖在「文件命名」页设置：一文件一张图，图号写该张完整编号。",
            wraplength=860,
            justify="left",
        ).grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(
            name_group,
            text="同时生成图纸目录（CSV / DWG）",
            variable=self.dwg_split_write_catalog_var,
            command=self._persist_state,
        ).grid(row=1, column=0, sticky="w", pady=(6, 0))

        self._sync_split_after_jww_state()

    def _build_dwg_merge_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)

        chain_row = ttk.Frame(parent)
        chain_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.dwg_merge_after_jww_check = ttk.Checkbutton(
            chain_row,
            text="继续合成正在转换的 JWW 文件",
            variable=self.dwg_merge_after_jww_var,
            command=self._on_merge_after_jww_toggle,
        )
        self.dwg_merge_after_jww_check.grid(row=0, column=0, sticky="w")

        ttk.Label(
            parent,
            text="合成用程序方式还是 CAD 后台，在「处理方式」页设置。",
            foreground="#444444",
        ).grid(row=1, column=0, sticky="w", pady=(0, 8))

        file_group = ttk.LabelFrame(parent, text="待合成的 DWG 文件列表（可拖入文件或文件夹）", padding=8)
        file_group.grid(row=2, column=0, sticky="nsew", pady=(0, 8))
        file_group.columnconfigure(0, weight=1)
        file_group.rowconfigure(1, weight=1)
        self.merge_file_group = file_group

        button_row = ttk.Frame(file_group)
        button_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.merge_add_files_btn = ttk.Button(button_row, text="添加文件", command=self.add_merge_files)
        self.merge_add_files_btn.grid(row=0, column=0, padx=(0, 8))
        self.merge_add_folder_btn = ttk.Button(button_row, text="添加文件夹", command=self.add_merge_folder)
        self.merge_add_folder_btn.grid(row=0, column=1, padx=(0, 8))
        self.merge_remove_files_btn = ttk.Button(
            button_row, text="移除选中", command=self.remove_selected_merge_files
        )
        self.merge_remove_files_btn.grid(row=0, column=2, padx=(0, 8))
        self.merge_clear_files_btn = ttk.Button(button_row, text="清空列表", command=self.clear_merge_files)
        self.merge_clear_files_btn.grid(row=0, column=3)
        self.merge_check_stamp_btn = ttk.Button(button_row, text="检查待转换的DWG图签", command=self._check_merge_dwg_stamps, state="disabled")
        self.merge_check_stamp_btn.grid(row=0, column=4, padx=(8, 0))

        self.merge_file_listbox = FileListbox(file_group, height=12)
        self.merge_file_listbox.grid(row=1, column=0, sticky="nsew")
        merge_scroll = ttk.Scrollbar(file_group, orient="vertical", command=self.merge_file_listbox.yview)
        merge_scroll.grid(row=1, column=1, sticky="ns")
        self.merge_file_listbox.configure(yscrollcommand=merge_scroll.set)

        layout_group = ttk.LabelFrame(parent, text="图框排列", padding=8)
        layout_group.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(
            layout_group,
            text="按图签图号顺序排列全部图框。读不到图号的图框排在最后。",
        ).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))
        ttk.Radiobutton(
            layout_group,
            text="按行排列（从左到右，再换下一行）",
            variable=self.dwg_merge_layout_var,
            value=MERGE_LAYOUT_ROW,
            command=self._sync_merge_layout_labels,
        ).grid(row=1, column=0, columnspan=2, sticky="w")
        ttk.Radiobutton(
            layout_group,
            text="按列排列（从上到下，再换下一列）",
            variable=self.dwg_merge_layout_var,
            value=MERGE_LAYOUT_COLUMN,
            command=self._sync_merge_layout_labels,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 8))
        ttk.Label(layout_group, textvariable=self.merge_count_label_var).grid(
            row=3, column=0, sticky="w"
        )
        ttk.Spinbox(
            layout_group,
            from_=1,
            to=99,
            textvariable=self.dwg_merge_count_var,
            width=8,
        ).grid(row=3, column=1, sticky="w", padx=(8, 24))
        ttk.Label(layout_group, text="图框间距（mm）").grid(row=3, column=2, sticky="w")
        ttk.Entry(layout_group, textvariable=self.dwg_merge_gap_var, width=8).grid(
            row=3, column=3, sticky="w", padx=(8, 0)
        )

        output_group = ttk.LabelFrame(parent, text="输出文件", padding=8)
        output_group.grid(row=4, column=0, sticky="ew")
        output_group.columnconfigure(1, weight=1)
        ttk.Label(output_group, text="输出目录").grid(row=0, column=0, sticky="w")
        ttk.Entry(output_group, textvariable=self.dwg_merge_output_dir_var).grid(
            row=0, column=1, sticky="ew", padx=(8, 8)
        )
        ttk.Button(output_group, text="浏览…", command=self._browse_merge_output_dir).grid(
            row=0, column=2, sticky="e"
        )
        ttk.Label(
            output_group,
            text="文件名和同名覆盖在「文件命名」页设置（固定名或按图签写整套图号）。",
            wraplength=860,
            justify="left",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Checkbutton(
            output_group,
            text="同时生成图纸目录（CSV / DWG）",
            variable=self.dwg_merge_write_catalog_var,
            command=self._persist_state,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(
            output_group,
            text="目录留空则写到列表中第一个 DWG 的同一文件夹。链式转换时写到转换输出的 Dwg 目录。",
        ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))
        self._sync_merge_layout_labels()
        self._sync_merge_after_jww_state()
        self._sync_merge_name_mode_state()

    def _sync_merge_layout_labels(self) -> None:
        if self.dwg_merge_layout_var.get() == MERGE_LAYOUT_COLUMN:
            self.merge_count_label_var.set("每列图框数量")
        else:
            self.merge_count_label_var.set("每行图框数量")

    def _browse_merge_output_dir(self) -> None:
        folder = filedialog.askdirectory(title="选择合成 DWG 输出目录")
        if folder:
            self.dwg_merge_output_dir_var.set(folder)

    def _on_merge_name_mode_changed(self) -> None:
        self._sync_merge_name_mode_state()
        self._persist_state()

    def _sync_merge_name_mode_state(self) -> None:
        uses_tags = self.dwg_merge_name_mode_var.get().strip() == MERGE_NAME_TAGS
        if hasattr(self, "dwg_merge_output_name_entry"):
            self.dwg_merge_output_name_entry.configure(state="disabled" if uses_tags else "normal")
        self._update_merge_naming_example()

    def _update_merge_naming_example(self) -> None:
        if not hasattr(self, "merge_naming_example_var"):
            return
        if self.dwg_merge_name_mode_var.get().strip() != MERGE_NAME_TAGS:
            name = str(self.dwg_merge_output_name_var.get() or "").strip() or "合成.dwg"
            self.merge_naming_example_var.set(describe_overwrite_results(name))
            return
        selected = self._selected_split_naming_tags() if hasattr(self, "_selected_split_naming_tags") else []
        separator = self.dwg_split_separator_var.get()
        example_name = preview_named_file(selected, separator, suite=True, extension=".dwg")
        self.merge_naming_example_var.set(describe_overwrite_results(example_name))

    def _build_pdf_print_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)

        chain_row = ttk.Frame(parent)
        chain_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.pdf_print_after_jww_check = ttk.Checkbutton(
            chain_row,
            text="继续打印正在转换的 JWW 文件",
            variable=self.pdf_print_after_jww_var,
            command=self._on_pdf_print_after_jww_toggle,
        )
        self.pdf_print_after_jww_check.grid(row=0, column=0, sticky="w")

        file_group = ttk.LabelFrame(parent, text=self._print_file_group_title(), padding=8)
        file_group.grid(row=1, column=0, sticky="nsew", pady=(0, 8))
        file_group.columnconfigure(0, weight=1)
        file_group.rowconfigure(1, weight=1)
        self.print_file_group = file_group

        button_row = ttk.Frame(file_group)
        button_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.print_add_files_btn = ttk.Button(button_row, text="添加文件", command=self.add_print_files)
        self.print_add_files_btn.grid(row=0, column=0, padx=(0, 8))
        self.print_add_folder_btn = ttk.Button(button_row, text="添加文件夹", command=self.add_print_folder)
        self.print_add_folder_btn.grid(row=0, column=1, padx=(0, 8))
        self.print_remove_files_btn = ttk.Button(
            button_row, text="移除选中", command=self.remove_selected_print_files
        )
        self.print_remove_files_btn.grid(row=0, column=2, padx=(0, 8))
        self.print_clear_files_btn = ttk.Button(button_row, text="清空列表", command=self.clear_print_files)
        self.print_clear_files_btn.grid(row=0, column=3)
        self.print_check_stamp_btn = ttk.Button(button_row, text="检查待转换的DWG图签", command=self._check_print_dwg_stamps, state="disabled")
        self.print_check_stamp_btn.grid(row=0, column=4, padx=(8, 0))

        self.print_file_listbox = FileListbox(file_group, height=12)
        self.print_file_listbox.grid(row=1, column=0, sticky="nsew")
        print_scroll = ttk.Scrollbar(file_group, orient="vertical", command=self.print_file_listbox.yview)
        print_scroll.grid(row=1, column=1, sticky="ns")
        self.print_file_listbox.configure(yscrollcommand=print_scroll.set)

        mode_group = ttk.LabelFrame(parent, text="PDF 输出方式", padding=8)
        mode_group.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        ttk.Radiobutton(
            mode_group,
            text=PDF_MODE_LABELS[PDF_MODE_SINGLE],
            variable=self.pdf_mode_var,
            value=PDF_MODE_SINGLE,
        ).grid(row=0, column=0, sticky="w", padx=(0, 24))
        ttk.Radiobutton(
            mode_group,
            text=PDF_MODE_LABELS[PDF_MODE_COMBINED],
            variable=self.pdf_mode_var,
            value=PDF_MODE_COMBINED,
        ).grid(row=0, column=1, sticky="w")
        ttk.Checkbutton(
            mode_group,
            text="先拆分 DWG 文件",
            variable=self.pdf_split_first_var,
            command=self._on_pdf_split_first_toggle,
        ).grid(row=1, column=0, sticky="w", pady=(8, 0), padx=(0, 24))
        ttk.Label(
            mode_group,
            text="文件名、同名覆盖和合成 PDF 书签在「文件命名」页设置。程序渲染或 CAD 后台打印在「处理方式」页设置。",
            wraplength=860,
            justify="left",
            foreground="#444444",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))

        paper_group = ttk.LabelFrame(parent, text="纸张设置", padding=8)
        paper_group.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        self.pdf_paper_group = paper_group
        ttk.Label(paper_group, text="纸张").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.pdf_paper_combo = ttk.Combobox(
            paper_group,
            textvariable=self.pdf_paper_var,
            values=PAPER_SIZE_OPTIONS,
            state="readonly",
            width=8,
        )
        self.pdf_paper_combo.grid(row=0, column=1, sticky="w", padx=(0, 24))
        ttk.Label(paper_group, text="方向").grid(row=0, column=2, sticky="w", padx=(0, 8))
        ttk.Radiobutton(
            paper_group,
            text=ORIENTATION_LABELS[ORIENTATION_LANDSCAPE],
            variable=self.pdf_orientation_var,
            value=ORIENTATION_LANDSCAPE,
        ).grid(row=0, column=3, sticky="w", padx=(0, 16))
        ttk.Radiobutton(
            paper_group,
            text=ORIENTATION_LABELS[ORIENTATION_PORTRAIT],
            variable=self.pdf_orientation_var,
            value=ORIENTATION_PORTRAIT,
        ).grid(row=0, column=4, sticky="w", padx=(0, 16))
        ttk.Radiobutton(
            paper_group,
            text=ORIENTATION_LABELS[ORIENTATION_ADAPTIVE],
            variable=self.pdf_orientation_var,
            value=ORIENTATION_ADAPTIVE,
        ).grid(row=0, column=5, sticky="w")
        self.pdf_program_style_label = ttk.Label(paper_group, text="样式")
        self.pdf_program_style_label.grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(8, 0))
        self.pdf_program_style_mono = ttk.Radiobutton(
            paper_group,
            text=PRINT_STYLE_LABELS[PRINT_STYLE_MONOCHROME],
            variable=self.pdf_print_style_var,
            value=PRINT_STYLE_MONOCHROME,
        )
        self.pdf_program_style_mono.grid(row=1, column=1, sticky="w", padx=(0, 24), pady=(8, 0))
        self.pdf_program_style_color = ttk.Radiobutton(
            paper_group,
            text=PRINT_STYLE_LABELS[PRINT_STYLE_COLOR],
            variable=self.pdf_print_style_var,
            value=PRINT_STYLE_COLOR,
        )
        self.pdf_program_style_color.grid(row=1, column=2, sticky="w", pady=(8, 0))
        self.pdf_text_stroke_label = ttk.Label(paper_group, text="文字线宽")
        self.pdf_text_stroke_label.grid(row=2, column=0, sticky="w", padx=(0, 8), pady=(8, 0))
        stroke_options = (
            (PDF_TEXT_STROKE_THINNEST, 1),
            (PDF_TEXT_STROKE_THIN, 2),
            (PDF_TEXT_STROKE_MEDIUM, 3),
            (PDF_TEXT_STROKE_THICK, 4),
        )
        self.pdf_text_stroke_buttons = []
        for label, column in stroke_options:
            button = ttk.Radiobutton(
                paper_group,
                text=label,
                variable=self.pdf_text_stroke_var,
                value=label,
            )
            button.grid(row=2, column=column, sticky="w", padx=(0, 16), pady=(8, 0))
            self.pdf_text_stroke_buttons.append(button)

        self._sync_pdf_print_after_jww_state()
        self._sync_pdf_split_first_state()

    def _build_processing_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)

        ttk.Label(
            parent,
            text=(
                "程序方式：经 ODA 把 DWG 转成 DXF 再处理，不占用正在打开的 CAD。"
                "CAD 后台：连接已启动的 AutoCAD / 浩辰，直接打开加密 DWG，不经过 ODA。"
                "JWW 转 DWG 只能用程序方式（ODA）。"
            ),
            wraplength=920,
            justify="left",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        quick = ttk.Frame(parent)
        quick.grid(row=1, column=0, sticky="w", pady=(0, 8))
        ttk.Button(
            quick,
            text="拆分 / 合成 / 打印全部用程序方式",
            command=lambda: self._apply_all_processing_engines(cad=False),
        ).grid(row=0, column=0, padx=(0, 8))
        ttk.Button(
            quick,
            text="拆分 / 合成 / 打印全部用 CAD 后台",
            command=lambda: self._apply_all_processing_engines(cad=True),
        ).grid(row=0, column=1)

        cases = ttk.LabelFrame(parent, text="各功能用哪种方式", padding=8)
        cases.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        cases.columnconfigure(1, weight=1)

        convert_row = ttk.Frame(cases)
        convert_row.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(convert_row, text="1. 单纯转换 JWW → DWG", font=("", 9, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            convert_row,
            text="固定为程序方式：JWW → DXF → ODA → DWG。ODA 路径和版本在「文件与输出」页。",
            wraplength=900,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        split_row = ttk.Frame(cases)
        split_row.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(split_row, text="2. 拆分 DWG", font=("", 9, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(
            split_row,
            text="程序方式：ODA 转 DXF 后按图框拆出。CAD 后台：正在运行的 CAD 按图框 WBLOCK 拆出单张。",
            wraplength=900,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(2, 4))
        ttk.Radiobutton(
            split_row,
            text=DWG_ENGINE_LABELS[DWG_ENGINE_ODA],
            variable=self.dwg_split_engine_var,
            value=DWG_ENGINE_ODA,
            command=self._on_split_engine_changed,
        ).grid(row=2, column=0, sticky="w")
        ttk.Radiobutton(
            split_row,
            text=DWG_ENGINE_LABELS[DWG_ENGINE_CAD],
            variable=self.dwg_split_engine_var,
            value=DWG_ENGINE_CAD,
            command=self._on_split_engine_changed,
        ).grid(row=3, column=0, sticky="w", pady=(2, 0))
        ttk.Label(
            split_row,
            textvariable=self.split_cad_detect_var,
            wraplength=900,
            justify="left",
            foreground="#444444",
        ).grid(row=4, column=0, sticky="w", pady=(2, 0))

        merge_row = ttk.Frame(cases)
        merge_row.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(merge_row, text="3. 合成 DWG", font=("", 9, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(
            merge_row,
            text="程序方式：经 ODA 读图框再汇总。CAD 后台：正在运行的 CAD 打开源 DWG 并 CopyObjects 汇总。",
            wraplength=900,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(2, 4))
        ttk.Radiobutton(
            merge_row,
            text=DWG_ENGINE_LABELS[DWG_ENGINE_ODA],
            variable=self.dwg_merge_engine_var,
            value=DWG_ENGINE_ODA,
            command=self._on_merge_engine_changed,
        ).grid(row=2, column=0, sticky="w")
        ttk.Radiobutton(
            merge_row,
            text=DWG_ENGINE_LABELS[DWG_ENGINE_CAD],
            variable=self.dwg_merge_engine_var,
            value=DWG_ENGINE_CAD,
            command=self._on_merge_engine_changed,
        ).grid(row=3, column=0, sticky="w", pady=(2, 0))
        ttk.Label(
            merge_row,
            textvariable=self.merge_cad_detect_var,
            wraplength=900,
            justify="left",
            foreground="#444444",
        ).grid(row=4, column=0, sticky="w", pady=(2, 0))

        pdf_row = ttk.Frame(cases)
        pdf_row.grid(row=3, column=0, sticky="ew")
        ttk.Label(pdf_row, text="4. 打印 PDF（单张或合成）", font=("", 9, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            pdf_row,
            text="程序渲染：ODA 转 DXF 后由程序描边出 PDF。CAD 后台打印：由正在运行的 CAD 出图，文字线宽与 CAD 一致。",
            wraplength=900,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(2, 4))
        ttk.Radiobutton(
            pdf_row,
            text=PDF_RENDERER_LABELS[PDF_RENDERER_PROGRAM],
            variable=self.pdf_renderer_var,
            value=PDF_RENDERER_PROGRAM,
            command=self._on_pdf_renderer_changed,
        ).grid(row=2, column=0, sticky="w")
        ttk.Radiobutton(
            pdf_row,
            text=PDF_RENDERER_LABELS[PDF_RENDERER_CAD],
            variable=self.pdf_renderer_var,
            value=PDF_RENDERER_CAD,
            command=self._on_pdf_renderer_changed,
        ).grid(row=3, column=0, sticky="w", pady=(2, 0))

        self.pdf_cad_group = ttk.LabelFrame(parent, text="CAD 后台共用设置（拆分 / 合成 / 打印）", padding=8)
        self.pdf_cad_group.grid(row=3, column=0, sticky="ew")
        ttk.Label(self.pdf_cad_group, text="CAD 软件").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.pdf_cad_application_combo = ttk.Combobox(
            self.pdf_cad_group,
            textvariable=self.pdf_cad_application_var,
            values=CAD_APPLICATION_OPTIONS,
            state="readonly",
            width=14,
        )
        self.pdf_cad_application_combo.grid(row=0, column=1, sticky="w", padx=(0, 24))
        self.pdf_cad_application_combo.bind("<<ComboboxSelected>>", self._on_pdf_cad_application_changed)
        ttk.Label(self.pdf_cad_group, text="连接状态").grid(row=0, column=2, sticky="w", padx=(0, 8))
        pdf_cad_status_frame = ttk.Frame(self.pdf_cad_group)
        pdf_cad_status_frame.grid(row=0, column=3, sticky="w")
        self.pdf_cad_connection_light = tk.Canvas(
            pdf_cad_status_frame,
            width=18,
            height=18,
            highlightthickness=0,
        )
        self.pdf_cad_connection_light.grid(row=0, column=0, padx=(0, 8))
        self.pdf_cad_connection_light.create_oval(2, 2, 16, 16, fill="#d93025", outline="", tags="lamp")
        ttk.Label(pdf_cad_status_frame, textvariable=self.pdf_cad_status_var).grid(row=0, column=1, sticky="w")
        self.pdf_cad_connect_btn = ttk.Button(
            self.pdf_cad_group,
            text="连接后台 CAD",
            command=self.connect_pdf_cad,
        )
        self.pdf_cad_connect_btn.grid(row=0, column=4, sticky="w", padx=(16, 8))
        self.pdf_cad_disconnect_btn = ttk.Button(
            self.pdf_cad_group,
            text="断开连接",
            command=self.disconnect_pdf_cad,
        )
        self.pdf_cad_disconnect_btn.grid(row=0, column=5, sticky="w")
        ttk.Label(self.pdf_cad_group, text="打印设备").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(8, 0))
        self.pdf_cad_plot_device_combo = ttk.Combobox(
            self.pdf_cad_group,
            textvariable=self.pdf_cad_plot_device_var,
            values=list_cad_pdf_plot_devices(),
            width=36,
        )
        self.pdf_cad_plot_device_combo.grid(row=1, column=1, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(self.pdf_cad_group, text="打印样式").grid(row=1, column=3, sticky="w", padx=(0, 8), pady=(8, 0))
        self.pdf_cad_plot_style_combo = ttk.Combobox(
            self.pdf_cad_group,
            textvariable=self.pdf_cad_plot_style_var,
            values=CAD_PLOT_STYLE_OPTIONS,
            state="readonly",
            width=18,
        )
        self.pdf_cad_plot_style_combo.grid(row=1, column=4, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(
            self.pdf_cad_group,
            text="需先启动 AutoCAD 或浩辰 CAD。打印设备 / 样式只用于 CAD 后台打印；拆分和合成只使用上面的 CAD 软件。",
            foreground="#666666",
            wraplength=900,
            justify="left",
        ).grid(row=2, column=0, columnspan=6, sticky="w", pady=(8, 0))

        self._sync_pdf_renderer_state()
        self._set_pdf_cad_connection_state(False)
        self._refresh_cad_detect_status()

    def _apply_all_processing_engines(self, *, cad: bool) -> None:
        if cad:
            self.dwg_split_engine_var.set(DWG_ENGINE_CAD)
            self.dwg_merge_engine_var.set(DWG_ENGINE_CAD)
            self.pdf_renderer_var.set(PDF_RENDERER_CAD)
        else:
            self.dwg_split_engine_var.set(DWG_ENGINE_ODA)
            self.dwg_merge_engine_var.set(DWG_ENGINE_ODA)
            self.pdf_renderer_var.set(PDF_RENDERER_PROGRAM)
        self._sync_pdf_renderer_state()
        self._persist_state()
        self._refresh_cad_detect_status()

    def _build_log_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=1)

        button_row = ttk.Frame(parent)
        button_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(button_row, text="复制日志", command=self.copy_log).grid(row=0, column=0, padx=(0, 8))
        ttk.Button(button_row, text="清空日志", command=self.clear_log).grid(row=0, column=1)

        self._log_font = ("Microsoft YaHei", 9)
        self.log_text = scrolledtext.ScrolledText(parent, height=24, state="disabled", font=self._log_font)
        self.log_text.grid(row=1, column=0, sticky="nsew")
        bold_font = (self._log_font[0], self._log_font[1], "bold")
        self.log_text.tag_configure(
            "log_error",
            foreground="#c00000",
            font=bold_font,
        )
        self.log_text.tag_configure(
            "log_warning",
            foreground="#c00000",
            font=bold_font,
        )
        self.log_text.tag_configure(
            "log_success",
            foreground="#000000",
            font=bold_font,
        )
        self.log_text.tag_configure(
            "log_key",
            foreground="#000000",
            font=bold_font,
        )

    def _build_help_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)

        self.help_text = scrolledtext.ScrolledText(
            parent,
            wrap="word",
            state="disabled",
            font=("Microsoft YaHei", 10),
            padx=10,
            pady=8,
        )
        self.help_text.grid(row=0, column=0, sticky="nsew")
        self.help_text.tag_configure(
            "help_title",
            font=("Microsoft YaHei", 11, "bold"),
            spacing1=14,
            spacing3=6,
        )
        self.help_text.tag_configure(
            "help_body",
            font=("Microsoft YaHei", 10),
            lmargin1=16,
            lmargin2=16,
            spacing1=2,
            spacing3=10,
        )
        self.help_text.configure(state="normal")
        for section in PROGRAM_HELP_SECTIONS:
            self.help_text.insert("end", section["title"] + "\n", "help_title")
            self.help_text.insert("end", section["body"] + "\n", "help_body")
        self.help_text.configure(state="disabled")

    def _restore_state(self) -> None:
        window = self.config_manager.data.get("window", {})
        geometry = f"{window.get('width', 980)}x{window.get('height', 720)}"
        geometry += f"+{window.get('x', 120)}+{window.get('y', 80)}"
        self.root.geometry(geometry)

        for file_path in self.config_manager.data.get("files", []):
            if Path(file_path).is_file():
                self.file_listbox.insert("end", file_path)

        for file_path in self.config_manager.data.get("split_files", []):
            if Path(file_path).is_file():
                self.split_file_listbox.insert("end", file_path)

        for file_path in self.config_manager.data.get("merge_files", []):
            if Path(file_path).is_file():
                self.merge_file_listbox.insert("end", file_path)

        for file_path in self.config_manager.data.get("print_files", []):
            if Path(file_path).is_file():
                self.print_file_listbox.insert("end", file_path)

        if not self.oda_exe_var.get().strip():
            detected = find_oda_executable()
            if detected:
                self.oda_exe_var.set(str(detected))

        active_tab = int(self.config_manager.data.get("ui", {}).get("active_tab", 0))
        if 0 <= active_tab < self.notebook.index("end"):
            self.notebook.select(active_tab)

        self._sync_action_button()
        self._restore_split_naming_tags_from_config()
        self._sync_split_after_jww_state()
        self._sync_merge_after_jww_state()
        self._sync_pdf_print_after_jww_state()
        panel = getattr(self, "sheet_select_panel", None)
        if panel is not None:
            self._sync_sheet_table_columns()
            paths = self._jww_input_paths()
            saved = list(self._pending_sheet_files)
            if sheet_cache_matches_sources(saved, paths):
                panel.rebuild(paths, saved)
                if any(state.sheets for state in saved):
                    panel.set_status("已恢复上次读取的图纸属性（待转换文件未变化）。")
            else:
                panel.rebuild(paths, [])
                if paths:
                    panel.set_status("待转换文件已变化或尚未读取，请重新读取图纸属性。")
            panel.configure_layout(
                column_widths=self._pending_sheet_layout.get("column_widths"),
                panel_height=self._pending_sheet_layout.get("panel_height"),
                tree_height=self._pending_sheet_layout.get("tree_height"),
                panel_scroll=self._pending_sheet_layout.get("panel_scroll", 0.0),
                sort_column=str(self._pending_sheet_layout.get("sort_column", "index")),
                sort_reverse=bool(self._pending_sheet_layout.get("sort_reverse", False)),
            )
        self.clear_log(initial=True)
        self._log_dependency_report()
        self.root.after_idle(self._warn_missing_external_files)
        self.root.after_idle(self._refresh_cad_detect_status)

    def append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        tag = log_tag_for_message(message)
        if tag:
            self.log_text.insert("end", message + "\n", tag)
        else:
            self.log_text.insert("end", message + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def clear_log(self, initial: bool = False) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        if initial:
            self.append_log("程序已启动。运行日志每次启动时自动清空。")

    def _external_file_checks(self) -> list[dict[str, str]]:
        return inspect_external_runtime_files(
            oda_path=self.oda_exe_var.get().strip(),
            shx_font=self.shx_font_var.get().strip(),
            big_font=self.big_font_var.get().strip(),
        )

    def _log_dependency_report(self) -> None:
        for message in get_startup_dependency_log():
            self.append_log(message)
        load_error = str(getattr(self.config_manager, "load_error", "") or "").strip()
        if load_error:
            self.append_log(f"!! {load_error}")
        scheme_error = str(self._scheme_store.get("_load_error") or "").strip()
        if scheme_error:
            self.append_log(f"!! {scheme_error}")
        for item in self._external_file_checks():
            detail = str(item.get("detail", "")).strip()
            if not detail:
                continue
            if item.get("ok") == "1":
                self.append_log(detail)
            else:
                self.append_log(f"!! {detail}")
        self.append_log("-------- 依赖检查完成 --------")

    def _warn_missing_external_files(self) -> None:
        warning = format_external_file_warning(self._external_file_checks())
        if not warning:
            return
        messagebox.showwarning(APP_TITLE, warning)

    def _is_busy(self) -> bool:
        return (
            self._conversion_running
            or self._sheet_read_running
            or self._titleblock_size_running
            or self._wire_load_running
            or bool(getattr(self, "_stamp_loading", False))
        )

    def _set_conversion_running(self, running: bool) -> None:
        self._conversion_running = running
        if not running:
            self._job = None
        self._sync_action_button()
        self._sync_job_buttons()

    def _sync_job_buttons(self) -> None:
        running = bool(self._conversion_running)
        paused = bool(self._job is not None and self._job.is_paused())
        pause_button = getattr(self, "pause_button", None)
        if pause_button is not None:
            pause_button.configure(
                state="normal" if running and self._job is not None and not self._job.is_cancelled() else "disabled",
                text="继续" if paused else "暂停",
            )
        cancel_button = getattr(self, "cancel_button", None)
        if cancel_button is not None:
            cancel_button.configure(
                state="normal" if running and self._job is not None else "disabled"
            )

    def toggle_job_pause(self) -> None:
        job = self._job
        if job is None or not self._conversion_running:
            return
        if job.is_paused():
            job.resume()
            self.append_log("已继续。")
            if self.sub_progress_text_var.get() == "已暂停":
                self.sub_progress_text_var.set("继续处理...")
        else:
            job.pause()
            self.append_log("已暂停。当前步骤结束后等待继续。")
            self.sub_progress_text_var.set("已暂停")
        self._sync_job_buttons()

    def cancel_running_job(self) -> None:
        job = self._job
        if job is None or not self._conversion_running:
            return
        if not messagebox.askyesno(APP_TITLE, "确定取消当前任务？已经完成的文件会保留。"):
            return
        job.cancel()
        self.append_log("正在取消...")
        self.sub_progress_text_var.set("正在取消...")
        self._sync_job_buttons()

    def _finish_job_cancelled(self, message: str) -> None:
        self._stop_sub_progress()
        detail = str(message or "用户已取消").strip()
        self.append_log(f"已取消：{detail}。已经完成的文件会保留。")
        self.progress_text_var.set("已取消")
        self.sub_progress_text_var.set("")
        self._set_conversion_running(False)
        messagebox.showinfo(APP_TITLE, "任务已取消。已经完成的文件会保留。")

    def _set_titleblock_size_running(self, running: bool) -> None:
        self._titleblock_size_running = running
        button = getattr(self, "titleblock_size_button", None)
        if button is not None:
            button.configure(state="disabled" if running else "normal")
        self._sync_action_button()

    def _on_split_engine_changed(self) -> None:
        self._sync_pdf_renderer_state()
        self._persist_state()
        self._refresh_cad_detect_status()

    def _on_merge_engine_changed(self) -> None:
        self._sync_pdf_renderer_state()
        self._persist_state()
        self._refresh_cad_detect_status()

    def _apply_detected_cad_application(self, cad_name: str) -> None:
        current = self.pdf_cad_application_var.get().strip() or CAD_APPLICATION_AUTOCAD
        if cad_name == current:
            return
        self._cad_detecting = True
        try:
            self.pdf_cad_application_var.set(cad_name)
        finally:
            self._cad_detecting = False
        self._persist_state()

    def _refresh_cad_detect_status(self) -> None:
        application = self.pdf_cad_application_var.get().strip() or CAD_APPLICATION_AUTOCAD
        match = probe_running_cad_match(application) if is_cad_pdf_available() else None
        cad_name, detected = match if match else (application, None)
        if detected:
            self._apply_detected_cad_application(cad_name)
            application = cad_name
        split_cad = self.dwg_split_engine_var.get().strip() == DWG_ENGINE_CAD
        merge_cad = self.dwg_merge_engine_var.get().strip() == DWG_ENGINE_CAD
        if split_cad:
            self.split_cad_detect_var.set(
                f"已检测到 {detected}，开始拆分时将连接。"
                if detected
                else f"未检测到正在运行的{application}。"
            )
        else:
            self.split_cad_detect_var.set("")
        if merge_cad:
            self.merge_cad_detect_var.set(
                f"已检测到 {detected}，开始合成时将连接。"
                if detected
                else f"未检测到正在运行的{application}。"
            )
        else:
            self.merge_cad_detect_var.set("")
        if self._cad_pdf_session is not None:
            self._set_pdf_cad_connection_state(True, detected)
            return
        if detected:
            self.pdf_cad_status_var.set(f"已检测到 {detected}")
            if hasattr(self, "pdf_cad_connection_light"):
                self.pdf_cad_connection_light.itemconfigure("lamp", fill="#e6a700")
        else:
            self._set_pdf_cad_connection_state(False)

    def _on_split_after_jww_toggle(self) -> None:
        if bool(self.dwg_split_after_jww_var.get()):
            self.clear_split_files()
        self._sync_split_after_jww_state()

    def _sync_split_after_jww_state(self) -> None:
        chained = bool(self.dwg_split_after_jww_var.get())
        manual_state = "disabled" if chained else "normal"
        for widget in (
            getattr(self, "split_add_files_btn", None),
            getattr(self, "split_add_folder_btn", None),
            getattr(self, "split_remove_files_btn", None),
            getattr(self, "split_clear_files_btn", None),
            getattr(self, "split_file_listbox", None),
        ):
            if widget is not None:
                widget.configure(state=manual_state)
        self._sync_action_button()

    def _on_merge_after_jww_toggle(self) -> None:
        if bool(self.dwg_merge_after_jww_var.get()):
            self.clear_merge_files()
        self._sync_merge_after_jww_state()

    def _sync_merge_after_jww_state(self) -> None:
        chained = bool(self.dwg_merge_after_jww_var.get())
        manual_state = "disabled" if chained else "normal"
        for widget in (
            getattr(self, "merge_add_files_btn", None),
            getattr(self, "merge_add_folder_btn", None),
            getattr(self, "merge_remove_files_btn", None),
            getattr(self, "merge_clear_files_btn", None),
            getattr(self, "merge_file_listbox", None),
        ):
            if widget is not None:
                widget.configure(state=manual_state)
        self._sync_action_button()

    def _on_pdf_print_after_jww_toggle(self) -> None:
        if bool(self.pdf_print_after_jww_var.get()):
            self.clear_print_files()
        self._sync_pdf_print_after_jww_state()

    def _sync_pdf_print_after_jww_state(self) -> None:
        chained = bool(self.pdf_print_after_jww_var.get())
        manual_state = "disabled" if chained else "normal"
        for widget in (
            getattr(self, "print_add_files_btn", None),
            getattr(self, "print_add_folder_btn", None),
            getattr(self, "print_remove_files_btn", None),
            getattr(self, "print_clear_files_btn", None),
            getattr(self, "print_file_listbox", None),
        ):
            if widget is not None:
                widget.configure(state=manual_state)
        self._sync_action_button()

    def _print_file_group_title(self) -> str:
        if bool(self.pdf_split_first_var.get()):
            return "待拆分并打印的 DWG 文件列表（可含多图框整本，可拖入文件或文件夹）"
        return "待打印 DWG 文件列表（可拖入文件或文件夹）"

    def _on_pdf_split_first_toggle(self) -> None:
        self._sync_pdf_split_first_state()

    def _sync_pdf_split_first_state(self) -> None:
        group = getattr(self, "print_file_group", None)
        if group is not None:
            group.configure(text=self._print_file_group_title())
        self._sync_action_button()

    def _set_print_file_list(self, paths: list[Path]) -> None:
        self.print_file_listbox.delete(0, "end")
        for path in paths:
            self.print_file_listbox.insert("end", str(path))
        self._sync_dwg_stamp_check_buttons()

    def _set_split_file_list(self, paths: list[Path]) -> None:
        self.split_file_listbox.delete(0, "end")
        for path in paths:
            self.split_file_listbox.insert("end", str(path))
        self._sync_dwg_stamp_check_buttons()

    def _set_merge_file_list(self, paths: list[Path]) -> None:
        self.merge_file_listbox.delete(0, "end")
        for path in paths:
            self.merge_file_listbox.insert("end", str(path))
        self._sync_dwg_stamp_check_buttons()

    @staticmethod
    def _collect_generated_dwg_paths(batch_result) -> list[Path]:
        paths: list[Path] = []
        seen: set[str] = set()
        for item in batch_result.results:
            if not item.success or item.dwg_path is None:
                continue
            dwg_path = Path(item.dwg_path)
            if not dwg_path.is_file():
                continue
            key = str(dwg_path.resolve()).casefold()
            if key in seen:
                continue
            seen.add(key)
            paths.append(dwg_path)
        return paths

    @staticmethod
    def _collect_generated_dwg_dxf_map(batch_result) -> dict[str, Path]:
        mapping: dict[str, Path] = {}
        for item in batch_result.results:
            if not item.success or item.dwg_path is None or item.dxf_path is None:
                continue
            dxf_path = Path(item.dxf_path)
            if not dxf_path.is_file():
                continue
            dwg_key = str(Path(item.dwg_path).resolve()).casefold()
            mapping[dwg_key] = dxf_path
        return mapping

    def _validate_split_after_jww_prerequisites(
        self,
        *,
        titleblock_settings: TitleblockSettings,
        split_settings: DwgSplitSettings,
    ) -> None:
        validate_dwg_split_settings(split_settings)

    def _validate_merge_after_jww_prerequisites(
        self,
        *,
        titleblock_settings: TitleblockSettings,
        merge_settings: DwgMergeSettings,
        split_settings: DwgSplitSettings | None = None,
    ) -> None:
        validate_dwg_merge_settings(merge_settings)
        if merge_settings.uses_tag_naming():
            validate_dwg_split_settings(split_settings or DwgSplitSettings())

    def _validate_print_after_jww_prerequisites(
        self,
        *,
        titleblock_settings: TitleblockSettings,
        split_settings: DwgSplitSettings,
        print_settings: PdfPrintSettings,
    ) -> None:
        self._validate_split_after_jww_prerequisites(
            titleblock_settings=titleblock_settings,
            split_settings=split_settings,
        )
        validate_pdf_print_settings(print_settings)
        if print_settings.normalized_mode() == PDF_MODE_COMBINED:
            validate_dwg_split_settings(split_settings)

    @staticmethod
    def _map_split_outputs_to_source_stems(split_result) -> dict[Path, str]:
        mapping: dict[Path, str] = {}
        for item in split_result.file_results:
            source_stem = item.source.stem
            for path in item.output_files:
                mapping[Path(path)] = source_stem
        return mapping

    def _reset_progress(self) -> None:
        self._stop_sub_progress()
        self.progress_bar.configure(value=0, maximum=100)
        self.progress_text_var.set("")
        self.sub_progress_text_var.set("")

    def _begin_wait_progress(self, message: str, *, total: int = 1) -> None:
        self._reset_progress()
        self._update_progress(0, max(int(total), 1), message)
        self._update_stage_progress(0, 0, message)

    def _finish_wait_progress(self, message: str = "") -> None:
        try:
            maximum = max(int(self.progress_bar.cget("maximum") or 1), 1)
        except (tk.TclError, TypeError, ValueError):
            maximum = 1
        if message:
            self._update_progress(maximum, maximum, message)
            self._update_stage_progress(0, 0, "")
        else:
            self._reset_progress()

    def _stop_sub_progress(self) -> None:
        try:
            self.sub_progress_bar.stop()
        except tk.TclError:
            pass
        self.sub_progress_bar.configure(mode="determinate", value=0, maximum=100)

    def _update_progress(self, current: int, total: int, message: str) -> None:
        if total <= 0:
            self.progress_bar.configure(value=0, maximum=100)
        else:
            self.progress_bar.configure(maximum=total, value=current)
        self.progress_text_var.set(message)
        try:
            self.root.update_idletasks()
        except tk.TclError:
            pass

    def _update_stage_progress(self, current: int, total: int, message: str) -> None:
        if total <= 0:
            if message:
                self._stop_sub_progress()
                self.sub_progress_bar.configure(mode="indeterminate")
                self.sub_progress_bar.start(12)
                self.sub_progress_text_var.set(message)
            else:
                self._stop_sub_progress()
                self.sub_progress_text_var.set("")
            try:
                self.root.update_idletasks()
            except tk.TclError:
                pass
            return
        try:
            self.sub_progress_bar.stop()
        except tk.TclError:
            pass
        self.sub_progress_bar.configure(mode="determinate", maximum=max(1, total), value=current)
        self.sub_progress_text_var.set(message)
        try:
            self.root.update_idletasks()
        except tk.TclError:
            pass

    def _show_conversion_summary(self, total_files: int, result) -> None:
        success_count = result.success_count
        failure_count = result.failure_count
        message = (
            f"总计：{total_files} 个文件\n"
            f"成功：{success_count} 个\n"
            f"失败：{failure_count} 个"
        )
        if failure_count == 0:
            messagebox.showinfo("转换完成", message)
        elif success_count == 0:
            messagebox.showerror("转换失败", message)
        else:
            messagebox.showwarning("转换完成（部分失败）", message)

    @staticmethod
    def _merge_result_line(merge_result) -> str:
        if merge_result is None:
            return ""
        if getattr(merge_result, "success", False) and merge_result.output_dwg:
            extra = ""
            missing = int(getattr(merge_result, "missing_number_count", 0) or 0)
            if missing:
                extra = f"，未读到图号 {missing} 个"
            return (
                f"合成：{merge_result.frame_count} 个图框 -> {merge_result.output_dwg}{extra}"
            )
        return f"合成失败：{getattr(merge_result, 'message', '') or '未生成综合 DWG'}"

    def _finish_conversion_pipeline(
        self,
        total_files: int,
        convert_result,
        *,
        dwg_paths: list[Path] | None = None,
        split_result=None,
        merge_result=None,
        print_result=None,
        pdf_paths: list[Path] | None = None,
        skipped: str = "",
    ) -> None:
        if dwg_paths:
            if split_result is not None:
                self._set_split_file_list(dwg_paths)
            if merge_result is not None:
                self._set_merge_file_list(dwg_paths)
        if pdf_paths:
            self._set_print_file_list(pdf_paths)
        elif print_result is not None and dwg_paths:
            self._set_print_file_list(dwg_paths)
        self._stop_sub_progress()
        self._set_conversion_running(False)
        merge_line = self._merge_result_line(merge_result)
        parts = [
            f"转换 {convert_result.success_count}/{total_files}",
        ]
        if merge_result is not None:
            if merge_result.success:
                parts.append(f"合成 {merge_result.frame_count} 框")
            else:
                parts.append("合成失败")
        if split_result is not None:
            parts.append(f"拆分 {split_result.split_file_count} 张")
        if print_result is not None:
            parts.append(f"PDF {print_result.pdf_file_count} 个")
        if skipped:
            parts.append(skipped)
        self.append_log("；".join(parts))
        message = (
            f"JWW 转换：{total_files} 个文件，成功 {convert_result.success_count} 个，"
            f"失败 {convert_result.failure_count} 个"
        )
        if dwg_paths:
            message += f"\n生成 DWG：{len(dwg_paths)} 个"
        if merge_line:
            message += f"\n{merge_line}"
        if split_result is not None:
            message += (
                f"\n拆分：成功 {split_result.success_count} 个，失败 {split_result.failure_count} 个，"
                f"生成 {split_result.split_file_count} 张 DWG"
            )
        if print_result is not None:
            message += (
                f"\nPDF：成功 {print_result.success_count} 个，失败 {print_result.failure_count} 个，"
                f"生成 {print_result.pdf_file_count} 个文件"
            )
        if skipped:
            message += f"\n{skipped}"
        failures = convert_result.failure_count
        successes = convert_result.success_count
        if split_result is not None:
            failures += split_result.failure_count
            successes += split_result.success_count
        if print_result is not None:
            failures += print_result.failure_count
            successes += print_result.success_count
        if merge_result is not None:
            if merge_result.success:
                successes += 1
            else:
                failures += 1
        names: list[str] = ["转换"]
        if merge_result is not None:
            names.append("合成")
        if split_result is not None:
            names.append("拆分")
        if print_result is not None:
            names.append("打印")
        if len(names) == 1:
            title_ok = "转换完成"
            title_bad = "转换失败"
            title_mix = "转换完成（部分失败）"
        elif len(names) == 2:
            title_ok = f"{names[0]}并{names[1]}完成"
            title_bad = f"{names[0]}并{names[1]}失败"
            title_mix = f"{names[0]}并{names[1]}完成（部分失败）"
        else:
            joined = "、".join(names[:-1])
            title_ok = f"{joined}并{names[-1]}完成"
            title_bad = f"{joined}并{names[-1]}失败"
            title_mix = f"{joined}并{names[-1]}完成（部分失败）"
        if failures == 0:
            messagebox.showinfo(title_ok, message)
        elif successes == 0:
            messagebox.showerror(title_bad, message)
        else:
            messagebox.showwarning(title_mix, message)

    def _finish_conversion_and_split(
        self,
        total_files: int,
        convert_result,
        split_result,
        dwg_paths: list[Path],
    ) -> None:
        self._set_split_file_list(dwg_paths)
        self._stop_sub_progress()
        summary = (
            f"转换成功 {convert_result.success_count}，失败 {convert_result.failure_count}；"
            f"拆分成功 {split_result.success_count}，失败 {split_result.failure_count}，"
            f"生成 {split_result.split_file_count} 个单张 DWG"
        )
        self.append_log(summary)
        self._set_conversion_running(False)
        message = (
            f"JWW 转换：{total_files} 个文件，成功 {convert_result.success_count} 个，"
            f"失败 {convert_result.failure_count} 个\n"
            f"自动填入 {len(dwg_paths)} 个 DWG\n"
            f"拆分：成功 {split_result.success_count} 个，失败 {split_result.failure_count} 个\n"
            f"生成单张 DWG：{split_result.split_file_count} 个"
        )
        if convert_result.failure_count == 0 and split_result.failure_count == 0:
            messagebox.showinfo("转换并拆分完成", message)
        elif convert_result.success_count == 0 and split_result.success_count == 0:
            messagebox.showerror("转换并拆分失败", message)
        else:
            messagebox.showwarning("转换并拆分完成（部分失败）", message)

    def _finish_conversion_split_and_print(
        self,
        total_files: int,
        convert_result,
        split_result,
        print_result,
        dwg_paths: list[Path],
        pdf_paths: list[Path],
    ) -> None:
        self._set_split_file_list(dwg_paths)
        self._set_print_file_list(dwg_paths)
        self._stop_sub_progress()
        summary = (
            f"转换 {convert_result.success_count}/{total_files}；"
            f"拆分 {split_result.split_file_count} 张；"
            f"PDF {print_result.pdf_file_count} 个"
        )
        self.append_log(summary)
        self._set_conversion_running(False)
        message = (
            f"JWW 转换：成功 {convert_result.success_count} 个，失败 {convert_result.failure_count} 个\n"
            f"拆分：成功 {split_result.success_count} 个，失败 {split_result.failure_count} 个，"
            f"生成 {split_result.split_file_count} 张 DWG\n"
            f"PDF：成功 {print_result.success_count} 个，失败 {print_result.failure_count} 个，"
            f"生成 {print_result.pdf_file_count} 个文件"
        )
        if (
            convert_result.failure_count == 0
            and split_result.failure_count == 0
            and print_result.failure_count == 0
        ):
            messagebox.showinfo("转换、拆分并打印完成", message)
        elif (
            convert_result.success_count == 0
            and split_result.success_count == 0
            and print_result.success_count == 0
        ):
            messagebox.showerror("转换、拆分并打印失败", message)
        else:
            messagebox.showwarning("转换、拆分并打印完成（部分失败）", message)

    def _finish_conversion_with_split_skipped(
        self,
        total_files: int,
        convert_result,
        reason: str,
    ) -> None:
        self._stop_sub_progress()
        self.append_log(f"转换完成，未继续拆分：{reason}")
        self._set_conversion_running(False)
        self._show_conversion_summary(total_files, convert_result)

    def _finish_conversion_success(self, total_files: int, result) -> None:
        self._stop_sub_progress()
        summary = f"完成：成功 {result.success_count}，失败 {result.failure_count}"
        self.append_log(summary)
        self._set_conversion_running(False)
        self._show_conversion_summary(total_files, result)

    def _finish_conversion_error(self, exc: Exception) -> None:
        self._stop_sub_progress()
        self.append_log(f"!! 批量转换失败：{exc}")
        self._set_conversion_running(False)
        self._reset_progress()
        messagebox.showerror(APP_TITLE, str(exc))

    def copy_log(self) -> None:
        content = self.log_text.get("1.0", "end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        self.append_log("日志已复制到剪贴板")

    def add_files(self) -> None:
        selected = filedialog.askopenfilenames(
            title="选择 JWW 文件",
            filetypes=[("JWW 文件", "*.jww"), ("所有文件", "*.*")],
        )
        self._append_paths(selected)

    def add_folder(self) -> None:
        folder = filedialog.askdirectory(title="选择包含 JWW 的文件夹")
        if not folder:
            return
        paths = sorted(Path(folder).rglob("*.jww"))
        self._append_paths([str(path) for path in paths])

    def _append_paths(self, paths: tuple[str, ...] | list[str]) -> int:
        existing = set(self.file_listbox.get(0, "end"))
        added = 0
        for path in paths:
            normalized = str(Path(path))
            if normalized not in existing:
                self.file_listbox.insert("end", normalized)
                existing.add(normalized)
                added += 1
        if added:
            self._sync_sheet_select_units()
        return added

    def _collect_dropped_jww_paths(self, raw_paths: list[str]) -> list[str]:
        collected: list[str] = []
        seen: set[str] = set()
        for raw in raw_paths:
            path = Path(raw)
            candidates: list[Path]
            if path.is_dir():
                candidates = sorted(path.rglob("*.jww"))
            elif path.is_file() and path.suffix.lower() == ".jww":
                candidates = [path]
            else:
                continue
            for item in candidates:
                text = str(item)
                if text not in seen:
                    seen.add(text)
                    collected.append(text)
        return collected

    def _handle_dropped_files(self, raw_paths: list[str]) -> None:
        jww_paths = self._collect_dropped_jww_paths(raw_paths)
        added = self._append_paths(jww_paths)
        if added:
            self.append_log(f"拖入添加了 {added} 个 JWW 文件。")
        else:
            self.append_log("拖入的内容里没有可添加的 JWW 文件。")

    def _split_drop_data(self, data: object) -> list[str]:
        text = str(data or "").strip()
        if not text:
            return []
        try:
            parts = [str(item) for item in self.root.tk.splitlist(text)]
        except tk.TclError:
            parts = [text]
        cleaned: list[str] = []
        for item in parts:
            path_text = item.strip().strip("{}")
            if path_text:
                cleaned.append(path_text)
        return cleaned

    def _on_file_drop(self, event: tk.Event) -> str:
        self._handle_dropped_files(self._split_drop_data(getattr(event, "data", "")))
        return COPY

    def _on_drop_enter(self, _event: tk.Event) -> str:
        return COPY

    def _enable_file_drop(self) -> None:
        if DND_FILES is None or TkinterDnD is None:
            self.append_log("当前环境未加载文件拖放组件，请用“添加文件”按钮选择 JWW。")
            return
        widgets: list[tk.Widget] = [
            self.file_listbox,
            self.file_group,
            self.files_tab.inner,
            self.files_tab.canvas,
        ]
        drop_types = [DND_FILES]
        if CF_HDROP:
            drop_types.append(CF_HDROP)
        hooked = 0
        for widget in widgets:
            try:
                widget.drop_target_register(*drop_types)
                widget.dnd_bind("<<DropEnter>>", self._on_drop_enter)
                widget.dnd_bind("<<DropPosition>>", self._on_drop_enter)
                widget.dnd_bind("<<Drop>>", self._on_file_drop)
                hooked += 1
                self._drop_widgets.append(widget)
            except Exception as exc:
                self.append_log(f"启用文件拖放失败：{exc}")
                return
        if hooked:
            self.append_log("文件列表已支持从 Total Commander 或资源管理器拖入 JWW 文件。")

    def _disable_file_drop(self) -> None:
        for widget in self._drop_widgets:
            try:
                widget.drop_target_unregister()
            except Exception:
                pass
        self._drop_widgets.clear()

    def remove_selected_files(self) -> None:
        selected = list(self.file_listbox.curselection())
        for index in reversed(selected):
            self.file_listbox.delete(index)
        self._sync_sheet_select_units()

    def clear_files(self) -> None:
        count = int(self.file_listbox.size())
        if count <= 0:
            return
        confirmed = messagebox.askyesno(
            APP_TITLE,
            f"确定清空待转换的 JWW 文件列表吗？当前共 {count} 个文件。",
        )
        if not confirmed:
            return
        self.file_listbox.delete(0, "end")
        self._sync_sheet_select_units()

    def add_split_files(self) -> None:
        selected = filedialog.askopenfilenames(
            title="选择 DWG 文件",
            filetypes=[("DWG 文件", "*.dwg"), ("所有文件", "*.*")],
        )
        self._append_split_paths(selected)

    def add_split_folder(self) -> None:
        folder = filedialog.askdirectory(title="选择包含 DWG 的文件夹")
        if not folder:
            return
        paths = sorted(Path(folder).rglob("*.dwg"))
        self._append_split_paths([str(path) for path in paths])

    def _append_split_paths(self, paths: tuple[str, ...] | list[str]) -> int:
        existing = set(self.split_file_listbox.get(0, "end"))
        added = 0
        for path in paths:
            normalized = str(Path(path))
            if normalized not in existing:
                self.split_file_listbox.insert("end", normalized)
                existing.add(normalized)
                added += 1
        self._sync_dwg_stamp_check_buttons()
        return added

    def _collect_dropped_dwg_paths(self, raw_paths: list[str]) -> list[str]:
        collected: list[str] = []
        seen: set[str] = set()
        for raw in raw_paths:
            path = Path(raw)
            candidates: list[Path]
            if path.is_dir():
                candidates = sorted(path.rglob("*.dwg"))
            elif path.is_file() and path.suffix.lower() == ".dwg":
                candidates = [path]
            else:
                continue
            for item in candidates:
                text = str(item)
                if text not in seen:
                    seen.add(text)
                    collected.append(text)
        return collected

    def _handle_dropped_split_files(self, raw_paths: list[str]) -> None:
        dwg_paths = self._collect_dropped_dwg_paths(raw_paths)
        added = self._append_split_paths(dwg_paths)
        if added:
            self.append_log(f"拖入添加了 {added} 个 DWG 文件。")
        else:
            self.append_log("拖入的内容里没有可添加的 DWG 文件。")

    def _on_split_file_drop(self, event: tk.Event) -> str:
        self._handle_dropped_split_files(self._split_drop_data(getattr(event, "data", "")))
        return COPY

    def _enable_split_file_drop(self) -> None:
        if DND_FILES is None or CF_HDROP is None:
            return
        hooked = False
        for widget in (
            self.split_file_listbox,
            self.split_file_group,
            self.dwg_split_tab.inner,
            self.dwg_split_tab.canvas,
        ):
            try:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._on_split_file_drop)
                widget.dnd_bind("<<DragEnter>>", self._on_drop_enter)
                self._split_drop_widgets.append(widget)
                hooked = True
            except Exception as exc:
                self.append_log(f"启用 DWG 拆分拖放失败：{exc}")
                return
        if hooked:
            self.append_log("拆分 DWG 列表已支持从 Total Commander 或资源管理器拖入 DWG 文件。")

    def _disable_split_file_drop(self) -> None:
        for widget in self._split_drop_widgets:
            try:
                widget.drop_target_unregister()
            except Exception:
                pass
        self._split_drop_widgets.clear()

    def remove_selected_split_files(self) -> None:
        selected = list(self.split_file_listbox.curselection())
        for index in reversed(selected):
            self.split_file_listbox.delete(index)
        self._sync_dwg_stamp_check_buttons()

    def clear_split_files(self) -> None:
        self.split_file_listbox.delete(0, "end")
        self._sync_dwg_stamp_check_buttons()

    def add_merge_files(self) -> None:
        selected = filedialog.askopenfilenames(
            title="选择待合成 DWG 文件",
            filetypes=[("DWG 文件", "*.dwg"), ("所有文件", "*.*")],
        )
        self._append_merge_paths(selected)

    def add_merge_folder(self) -> None:
        folder = filedialog.askdirectory(title="选择包含待合成 DWG 的文件夹")
        if not folder:
            return
        paths = sorted(Path(folder).rglob("*.dwg"))
        self._append_merge_paths([str(path) for path in paths])

    def _append_merge_paths(self, paths: tuple[str, ...] | list[str]) -> int:
        existing = set(self.merge_file_listbox.get(0, "end"))
        added = 0
        for path in paths:
            normalized = str(Path(path))
            if normalized not in existing:
                self.merge_file_listbox.insert("end", normalized)
                existing.add(normalized)
                added += 1
        self._sync_dwg_stamp_check_buttons()
        return added

    def _handle_dropped_merge_files(self, raw_paths: list[str]) -> None:
        dwg_paths = self._collect_dropped_dwg_paths(raw_paths)
        added = self._append_merge_paths(dwg_paths)
        if added:
            self.append_log(f"拖入添加了 {added} 个待合成 DWG 文件。")
        else:
            self.append_log("拖入的内容里没有可添加的 DWG 文件。")

    def _on_merge_file_drop(self, event: tk.Event) -> str:
        self._handle_dropped_merge_files(self._split_drop_data(getattr(event, "data", "")))
        return COPY

    def _enable_merge_file_drop(self) -> None:
        if DND_FILES is None or CF_HDROP is None:
            return
        if getattr(self, "_merge_drop_widgets", None):
            return
        self._merge_drop_widgets: list[tk.Widget] = []
        hooked = False
        for widget in (
            self.merge_file_listbox,
            self.merge_file_group,
            self.dwg_merge_tab.inner,
            self.dwg_merge_tab.canvas,
        ):
            try:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._on_merge_file_drop)
                widget.dnd_bind("<<DragEnter>>", self._on_drop_enter)
                self._merge_drop_widgets.append(widget)
                hooked = True
            except Exception as extra_exc:
                self.append_log(f"启用 DWG 合成拖放失败：{extra_exc}")
                return
        if hooked:
            self.append_log("合成 DWG 列表已支持从 Total Commander 或资源管理器拖入 DWG 文件。")

    def _disable_merge_file_drop(self) -> None:
        for widget in getattr(self, "_merge_drop_widgets", []):
            try:
                widget.drop_target_unregister()
            except Exception:
                pass
        self._merge_drop_widgets = []

    def remove_selected_merge_files(self) -> None:
        selected = list(self.merge_file_listbox.curselection())
        for index in reversed(selected):
            self.merge_file_listbox.delete(index)
        self._sync_dwg_stamp_check_buttons()

    def clear_merge_files(self) -> None:
        self.merge_file_listbox.delete(0, "end")
        self._sync_dwg_stamp_check_buttons()

    def add_print_files(self) -> None:
        selected = filedialog.askopenfilenames(
            title="选择待打印 DWG 文件",
            filetypes=[("DWG 文件", "*.dwg"), ("所有文件", "*.*")],
        )
        self._append_print_paths(selected)

    def add_print_folder(self) -> None:
        folder = filedialog.askdirectory(title="选择包含待打印 DWG 的文件夹")
        if not folder:
            return
        paths = sorted(Path(folder).rglob("*.dwg"))
        self._append_print_paths([str(path) for path in paths])

    def _append_print_paths(self, paths: tuple[str, ...] | list[str]) -> int:
        existing = set(self.print_file_listbox.get(0, "end"))
        added = 0
        for path in paths:
            normalized = str(Path(path))
            if normalized not in existing:
                self.print_file_listbox.insert("end", normalized)
                existing.add(normalized)
                added += 1
        self._sync_dwg_stamp_check_buttons()
        return added

    def _collect_dropped_print_dwg_paths(self, raw_paths: list[str]) -> list[str]:
        collected: list[str] = []
        seen: set[str] = set()
        for raw in raw_paths:
            path = Path(raw)
            candidates: list[Path]
            if path.is_dir():
                candidates = sorted(path.rglob("*.dwg"))
            elif path.is_file() and path.suffix.lower() == ".dwg":
                candidates = [path]
            else:
                continue
            for item in candidates:
                text = str(item)
                if text not in seen:
                    seen.add(text)
                    collected.append(text)
        return collected

    def _handle_dropped_print_files(self, raw_paths: list[str]) -> None:
        dwg_paths = self._collect_dropped_print_dwg_paths(raw_paths)
        added = self._append_print_paths(dwg_paths)
        if added:
            self.append_log(f"拖入添加了 {added} 个待打印 DWG 文件。")
        else:
            self.append_log("拖入的内容里没有可添加的 DWG 文件。")

    def _on_print_file_drop(self, event: tk.Event) -> str:
        self._handle_dropped_print_files(self._split_drop_data(getattr(event, "data", "")))
        return COPY

    def _enable_print_file_drop(self) -> None:
        if DND_FILES is None or CF_HDROP is None:
            return
        if getattr(self, "_print_drop_widgets", None):
            return
        self._print_drop_widgets: list[tk.Widget] = []
        hooked = False
        for widget in (
            self.print_file_listbox,
            self.print_file_group,
            self.pdf_print_tab.inner,
            self.pdf_print_tab.canvas,
        ):
            try:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._on_print_file_drop)
                widget.dnd_bind("<<DragEnter>>", self._on_drop_enter)
                self._print_drop_widgets.append(widget)
                hooked = True
            except Exception as exc:
                self.append_log(f"启用 PDF 打印拖放失败：{exc}")
                return
        if hooked:
            self.append_log("打印 PDF 列表已支持从 Total Commander 或资源管理器拖入 DWG 文件。")

    def _disable_print_file_drop(self) -> None:
        for widget in getattr(self, "_print_drop_widgets", []):
            try:
                widget.drop_target_unregister()
            except Exception:
                pass
        self._print_drop_widgets = []

    def remove_selected_print_files(self) -> None:
        selected = list(self.print_file_listbox.curselection())
        for index in reversed(selected):
            self.print_file_listbox.delete(index)
        self._sync_dwg_stamp_check_buttons()

    def clear_print_files(self) -> None:
        self.print_file_listbox.delete(0, "end")
        self._sync_dwg_stamp_check_buttons()

    def _titleblock_tags_for_split_naming(self) -> list[str]:
        selected = self._selected_attrib_tags()
        if selected:
            return normalize_tag_name_list(selected)
        return normalize_tag_name_list(self._pending_attrib_tags)

    def _sync_split_naming_from_titleblock(self, *, preserve_naming_selection: bool = True) -> None:
        if not hasattr(self, "split_naming_inner"):
            return
        available = self._titleblock_tags_for_split_naming()
        available_set = set(available)
        if not available:
            self._rebuild_split_naming_tag_checks([], [])
            self._pending_split_naming_tags = []
            self._pending_split_selected_naming_tags = []
            return

        if preserve_naming_selection and self.split_naming_tag_vars:
            naming_checked = self._selected_split_naming_tags()
        else:
            naming_checked = [
                tag
                for tag in self._pending_split_selected_naming_tags
                if tag in available_set
            ]

        ordered: list[str] = []
        seen: set[str] = set()
        prior_order = (
            list(self._split_naming_tags)
            if self._split_naming_tags
            else list(self._pending_split_naming_tags)
        )
        for tag in prior_order:
            if tag in available_set and tag not in seen:
                ordered.append(tag)
                seen.add(tag)
        for tag in available:
            if tag not in seen:
                ordered.append(tag)
                seen.add(tag)

        naming_checked = [tag for tag in naming_checked if tag in available_set]
        self._rebuild_split_naming_tag_checks(ordered, naming_checked)
        self._pending_split_naming_tags = list(ordered)
        self._pending_split_selected_naming_tags = list(naming_checked)

    def _apply_split_naming_list_height(self, height: int, *, persist: bool = False) -> None:
        clamped = max(
            SPLIT_NAMING_LIST_MIN_HEIGHT, min(SPLIT_NAMING_LIST_MAX_HEIGHT, int(height))
        )
        self._split_naming_list_height = clamped
        canvas = getattr(self, "split_naming_canvas", None)
        if canvas is not None:
            canvas.configure(height=clamped)
        if persist:
            self._persist_state()

    def _on_split_naming_sash_press(self, event: tk.Event) -> None:
        self._split_naming_resize_start_y = int(event.y_root)
        self._split_naming_resize_start_height = int(self._split_naming_list_height)

    def _on_split_naming_sash_drag(self, event: tk.Event) -> None:
        delta = int(event.y_root) - self._split_naming_resize_start_y
        self._apply_split_naming_list_height(self._split_naming_resize_start_height + delta)

    def _on_split_naming_sash_release(self, _event: tk.Event) -> None:
        self._persist_state()

    def _restore_split_naming_tags_from_config(self) -> None:
        if not hasattr(self, "split_naming_inner"):
            return
        self._sync_split_naming_from_titleblock(preserve_naming_selection=True)

    def reload_split_naming_tags(self) -> None:
        self._sync_split_naming_from_titleblock(preserve_naming_selection=True)
        self._persist_state()

    def _selected_split_naming_tags(self) -> list[str]:
        selected: list[str] = []
        for tag in self._split_naming_tags:
            var = self.split_naming_tag_vars.get(tag)
            if var is not None and bool(var.get()):
                selected.append(tag)
        return selected

    def _update_split_naming_example(self, *_args: object) -> None:
        if not hasattr(self, "split_naming_example_var"):
            return
        selected = self._selected_split_naming_tags()
        separator = self.dwg_split_separator_var.get()
        self.split_naming_example_var.set(
            describe_overwrite_results(
                preview_named_file(selected, separator, suite=False, extension=".dwg")
            )
        )
        if hasattr(self, "pdf_single_naming_example_var"):
            self.pdf_single_naming_example_var.set(
                describe_overwrite_results(
                    preview_named_file(selected, separator, suite=False, extension=".pdf")
                )
            )
        self._update_pdf_combined_naming_example()
        self._update_merge_naming_example()
        self._update_convert_naming_example()

    def _on_pdf_combined_name_mode_changed(self) -> None:
        self._sync_pdf_combined_name_mode_state()
        self._persist_state()

    def _sync_pdf_combined_name_mode_state(self) -> None:
        uses_tags = self.pdf_combined_name_mode_var.get().strip() == PDF_COMBINED_NAME_TAGS
        if hasattr(self, "pdf_combined_output_name_entry"):
            self.pdf_combined_output_name_entry.configure(
                state="disabled" if uses_tags else "normal"
            )
        self._update_pdf_combined_naming_example()

    def _update_pdf_combined_naming_example(self) -> None:
        if not hasattr(self, "pdf_combined_naming_example_var"):
            return
        bookmark = f"书签：{SAMPLE_SHEET_NUMBER}、136C-8H-5-7、…"
        if self.pdf_combined_name_mode_var.get().strip() != PDF_COMBINED_NAME_TAGS:
            name = str(self.pdf_combined_output_name_var.get() or "").strip() or DEFAULT_COMBINED_PDF_NAME
            if not name.lower().endswith(".pdf"):
                name = f"{name}.pdf"
            self.pdf_combined_naming_example_var.set(
                f"{describe_overwrite_results(name)}；{bookmark}"
            )
            return
        selected = self._selected_split_naming_tags() if hasattr(self, "_selected_split_naming_tags") else []
        separator = self.dwg_split_separator_var.get()
        combined = preview_named_file(selected, separator, suite=True, extension=".pdf")
        self.pdf_combined_naming_example_var.set(
            f"{describe_overwrite_results(combined)}；{bookmark}"
        )

    def _sync_split_naming_tag_count(self, *_args: object) -> None:
        total = len(self.split_naming_tag_vars)
        selected = len(self._selected_split_naming_tags())
        if total <= 0:
            self.split_naming_count_var.set("已勾选 0 个命名标签")
        else:
            self.split_naming_count_var.set(f"已勾选 {selected} / {total} 个用于命名的标签")
        self._update_split_naming_example()

    def _set_split_naming_focus(self, tag: str) -> None:
        self._split_naming_focus_tag = tag
        for item, widgets in self.split_naming_row_widgets.items():
            shell = widgets.get("shell")
            if shell is None:
                continue
            shell.configure(relief="solid" if item == tag else "flat", borderwidth=1 if item == tag else 0)

    def _rebuild_split_naming_tag_checks(
        self,
        tags: list[str],
        checked: list[str] | None = None,
    ) -> None:
        for child in self.split_naming_inner.winfo_children():
            child.destroy()
        self.split_naming_tag_vars = {}
        self.split_naming_tag_widgets = {}
        self.split_naming_row_widgets = {}
        checked_set = {str(tag).strip() for tag in (checked or []) if str(tag).strip()}
        self._split_naming_tags = [str(tag).strip() for tag in tags if str(tag).strip()]
        if not self._split_naming_tags:
            ttk.Label(
                self.split_naming_inner,
                text="请先在「套图框设置」页勾选用于回填的图签标签；本列表只显示这些标签。",
            ).grid(row=0, column=0, sticky="w")
            self._split_naming_focus_tag = None
            self._sync_split_naming_tag_count()
            return
        for row_index, tag in enumerate(self._split_naming_tags):
            shell = ttk.Frame(self.split_naming_inner, padding=(0, 2))
            shell.grid(row=row_index, column=0, sticky="ew")
            var = tk.BooleanVar(value=tag in checked_set)
            self.split_naming_tag_vars[tag] = var
            var.trace_add("write", self._sync_split_naming_tag_count)
            check = ttk.Checkbutton(shell, text=tag, variable=var)
            check.pack(side="left", anchor="w")
            for widget in (shell, check):
                widget.bind("<Button-1>", lambda _event, value=tag: self._set_split_naming_focus(value), add="+")
            self.split_naming_tag_widgets[tag] = check
            self.split_naming_row_widgets[tag] = {"shell": shell, "check": check}
        if self._split_naming_focus_tag not in self._split_naming_tags:
            self._split_naming_focus_tag = self._split_naming_tags[0]
        self._set_split_naming_focus(self._split_naming_focus_tag or self._split_naming_tags[0])
        self._sync_split_naming_tag_count()

    def _move_split_naming_tag(self, delta: int) -> None:
        if not self._split_naming_tags:
            return
        tag = self._split_naming_focus_tag
        if not tag or tag not in self._split_naming_tags:
            messagebox.showinfo(APP_TITLE, "请先点击要移动的标签行。")
            return
        index = self._split_naming_tags.index(tag)
        new_index = index + delta
        if new_index < 0 or new_index >= len(self._split_naming_tags):
            return
        ordered = list(self._split_naming_tags)
        ordered[index], ordered[new_index] = ordered[new_index], ordered[index]
        self._rebuild_split_naming_tag_checks(ordered, self._selected_split_naming_tags())
        self._set_split_naming_focus(tag)

    def _on_notebook_tab_changed(self, _event: tk.Event | None = None) -> None:
        try:
            selected = self.notebook.select()
            tab_text = self.notebook.tab(selected, "text")
        except tk.TclError:
            tab_text = ""
        if tab_text == "拆分 DWG":
            self._sync_split_naming_from_titleblock(preserve_naming_selection=True)
        if tab_text == "套图框设置":
            self._sync_sheet_select_units()
            self._wire_stamp_canvas_size = None
            try:
                self.root.after_idle(self._redraw_wire_stamp)
            except tk.TclError:
                self._redraw_wire_stamp()
        self._sync_action_button()

    def _sync_action_button(self) -> None:
        if self.convert_button is None:
            return
        running_state = "disabled" if self._is_busy() else "normal"
        size_button = getattr(self, "titleblock_size_button", None)
        if size_button is not None:
            size_button.configure(state="disabled" if self._is_busy() else "normal")
        wire_load_button = getattr(self, "wire_load_button", None)
        if wire_load_button is not None:
            wire_load_button.configure(state="disabled" if self._is_busy() else "normal")
        if not self._is_busy() and hasattr(self, "_sync_stamp_source_widgets"):
            self._sync_stamp_source_widgets()
        self._sync_dwg_stamp_check_buttons()
        try:
            selected = self.notebook.select()
            tab_text = self.notebook.tab(selected, "text")
        except tk.TclError:
            tab_text = ""
        chained_split = bool(self.dwg_split_after_jww_var.get())
        chained_merge = bool(self.dwg_merge_after_jww_var.get())
        chained_print = bool(self.pdf_print_after_jww_var.get())
        dwg_mode = stamp_source_is_dwg(self.stamp_source_mode_var.get())
        if tab_text == "打印 PDF":
            self._active_action = "print"
            if chained_print and not dwg_mode:
                self.convert_button.configure(
                    text="请到「文件与输出」页转换",
                    command=self.start_print,
                    state="disabled",
                )
            elif bool(self.pdf_split_first_var.get()):
                self.convert_button.configure(
                    text="开始拆分并打印",
                    command=self.start_print,
                    state=running_state,
                )
            else:
                self.convert_button.configure(
                    text="开始打印",
                    command=self.start_print,
                    state=running_state,
                )
        elif tab_text == "拆分 DWG":
            self._active_action = "split"
            if (chained_split or chained_print) and not dwg_mode:
                self.convert_button.configure(
                    text="请到「文件与输出」页转换",
                    command=self.start_split,
                    state="disabled",
                )
            else:
                self.convert_button.configure(
                    text="开始批量拆分",
                    command=self.start_split,
                    state=running_state,
                )
        elif tab_text == "合成 DWG":
            self._active_action = "merge"
            if chained_merge and not dwg_mode:
                self.convert_button.configure(
                    text="请到「文件与输出」页转换",
                    command=self.start_merge,
                    state="disabled",
                )
            else:
                self.convert_button.configure(
                    text="开始合成 DWG",
                    command=self.start_merge,
                    state=running_state,
                )
        elif dwg_mode:
            self._active_action = "convert"
            self.convert_button.configure(
                text="DWG 模式请拆分/合成/打印",
                command=self.start_conversion,
                state="disabled",
            )
        elif chained_print:
            self._active_action = "convert"
            self.convert_button.configure(
                text="开始批量转换并拆分打印",
                command=self.start_conversion,
                state=running_state,
            )
        elif chained_split and chained_merge:
            self._active_action = "convert"
            self.convert_button.configure(
                text="开始批量转换并拆分合成",
                command=self.start_conversion,
                state=running_state,
            )
        elif chained_merge:
            self._active_action = "convert"
            self.convert_button.configure(
                text="开始批量转换并合成",
                command=self.start_conversion,
                state=running_state,
            )
        elif chained_split:
            self._active_action = "convert"
            self.convert_button.configure(
                text="开始批量转换并拆分",
                command=self.start_conversion,
                state=running_state,
            )
        else:
            self._active_action = "convert"
            self.convert_button.configure(
                text="开始批量转换",
                command=self.start_conversion,
                state=running_state,
            )

    def _collect_dwg_merge_settings(self) -> DwgMergeSettings:
        return DwgMergeSettings(
            layout_mode=self.dwg_merge_layout_var.get(),
            frames_per_line=self.dwg_merge_count_var.get(),
            gap_mm=self.dwg_merge_gap_var.get(),
            output_dir=self.dwg_merge_output_dir_var.get().strip(),
            output_name=self.dwg_merge_output_name_var.get(),
            name_mode=self.dwg_merge_name_mode_var.get().strip() or MERGE_NAME_FIXED,
            overwrite=bool(self.dwg_merge_overwrite_var.get()),
            merge_after_jww_convert=bool(self.dwg_merge_after_jww_var.get()),
            engine=self.dwg_merge_engine_var.get().strip() or DWG_ENGINE_ODA,
            cad_application=self.pdf_cad_application_var.get().strip() or CAD_APPLICATION_AUTOCAD,
            write_catalog=bool(self.dwg_merge_write_catalog_var.get()),
        )

    def _collect_dwg_split_settings(self) -> DwgSplitSettings:
        all_tags = list(self._split_naming_tags)
        selected = self._selected_split_naming_tags()
        all_tags, selected = normalize_naming_tag_order(all_tags, selected)
        return DwgSplitSettings(
            all_naming_tags=all_tags,
            selected_naming_tags=selected,
            naming_separator=self.dwg_split_separator_var.get(),
            overwrite=bool(self.dwg_split_overwrite_var.get()),
            split_after_jww_convert=bool(self.dwg_split_after_jww_var.get()),
            engine=self.dwg_split_engine_var.get().strip() or DWG_ENGINE_ODA,
            cad_application=self.pdf_cad_application_var.get().strip() or CAD_APPLICATION_AUTOCAD,
            write_catalog=bool(self.dwg_split_write_catalog_var.get()),
        )

    def _collect_pdf_print_settings(self) -> PdfPrintSettings:
        return PdfPrintSettings(
            mode=self.pdf_mode_var.get().strip() or PDF_MODE_SINGLE,
            paper_size=self.pdf_paper_var.get().strip() or PAPER_SIZE_OPTIONS[3],
            orientation=self.pdf_orientation_var.get().strip() or ORIENTATION_LANDSCAPE,
            print_style=self.pdf_print_style_var.get().strip() or PRINT_STYLE_MONOCHROME,
            print_after_jww_convert=bool(self.pdf_print_after_jww_var.get()),
            overwrite=bool(self.pdf_print_overwrite_var.get()),
            split_first=bool(self.pdf_split_first_var.get()),
            pdf_text_stroke=normalize_pdf_text_stroke_level(
                self.pdf_text_stroke_var.get().strip()
            ),
            renderer=self.pdf_renderer_var.get().strip() or PDF_RENDERER_PROGRAM,
            cad_application=self.pdf_cad_application_var.get().strip() or CAD_APPLICATION_AUTOCAD,
            cad_plot_device=self.pdf_cad_plot_device_var.get().strip() or DEFAULT_CAD_PLOT_DEVICE,
            cad_plot_style=self.pdf_cad_plot_style_var.get().strip() or DEFAULT_CAD_PLOT_STYLE,
            combined_name_mode=self.pdf_combined_name_mode_var.get().strip() or PDF_COMBINED_NAME_TAGS,
            combined_output_name=self.pdf_combined_output_name_var.get().strip() or DEFAULT_COMBINED_PDF_NAME,
        )

    def _on_pdf_renderer_changed(self) -> None:
        self._sync_pdf_renderer_state()
        self._persist_state()
        self._refresh_cad_detect_status()

    def _on_pdf_cad_application_changed(self, _event=None) -> None:
        if getattr(self, "_cad_detecting", False):
            return
        self.disconnect_pdf_cad()
        self._persist_state()
        self._refresh_cad_detect_status()

    def _set_pdf_cad_connection_state(self, connected: bool, label: str | None = None) -> None:
        application = self.pdf_cad_application_var.get().strip() or CAD_APPLICATION_AUTOCAD
        if connected:
            self.pdf_cad_status_var.set(f"已连接 {label or application}")
            color = "#1e8e3e"
        else:
            self.pdf_cad_status_var.set(f"{application} 未连接")
            color = "#d93025"
        if hasattr(self, "pdf_cad_connection_light"):
            self.pdf_cad_connection_light.itemconfigure("lamp", fill=color)

    def _sync_pdf_renderer_state(self) -> None:
        uses_cad = self.pdf_renderer_var.get().strip() == PDF_RENDERER_CAD
        cad_needed = uses_cad or (
            self.dwg_split_engine_var.get().strip() == DWG_ENGINE_CAD
            or self.dwg_merge_engine_var.get().strip() == DWG_ENGINE_CAD
        )
        if hasattr(self, "pdf_cad_application_combo"):
            self.pdf_cad_application_combo.configure(state="readonly" if cad_needed else "disabled")
            self.pdf_cad_connect_btn.configure(state="normal" if cad_needed else "disabled")
            self.pdf_cad_disconnect_btn.configure(state="normal" if cad_needed else "disabled")
            self.pdf_cad_plot_style_combo.configure(state="readonly" if uses_cad else "disabled")
            self.pdf_cad_plot_device_combo.configure(state="normal" if uses_cad else "disabled")
            if uses_cad:
                self.pdf_cad_plot_device_combo.configure(values=list_cad_pdf_plot_devices())
        if not hasattr(self, "pdf_program_style_mono"):
            return
        program_state = "disabled" if uses_cad else "normal"
        for widget in (
            self.pdf_program_style_mono,
            self.pdf_program_style_color,
            *self.pdf_text_stroke_buttons,
        ):
            widget.configure(state=program_state)
        muted = "#999999" if uses_cad else ""
        self.pdf_program_style_label.configure(foreground=muted)
        self.pdf_text_stroke_label.configure(foreground=muted)

    def connect_pdf_cad(self) -> None:
        if not is_cad_pdf_available():
            messagebox.showwarning(APP_TITLE, "当前 Python 环境未安装 pywin32，无法连接 CAD。")
            return
        if self._is_busy():
            messagebox.showwarning(APP_TITLE, "正在处理其他任务，请稍后再连接 CAD。")
            return
        from jww_to_dwg.cad_pdf_printer import CadPdfSession

        self.disconnect_pdf_cad()
        application = self.pdf_cad_application_var.get().strip() or CAD_APPLICATION_AUTOCAD
        self._begin_wait_progress("正在连接 CAD…", total=1)
        try:
            oda_text = self.oda_exe_var.get().strip()
            session = CadPdfSession(
                application=application,
                logger=lambda message: self._ui_log_stage(message),
                oda_exe=Path(oda_text) if oda_text else None,
                hide_oda_ui=bool(self.hide_oda_ui_var.get()),
            )
            session.connect()
            self._cad_pdf_session = session
            from jww_to_dwg.cad_pdf_printer import cad_instance_label

            self._apply_detected_cad_application(session.application)
            self._set_pdf_cad_connection_state(
                True, cad_instance_label(session.cad, session.application)
            )
            self._finish_wait_progress("CAD 已连接")
        except Exception as extra_exc:
            self._cad_pdf_session = None
            self._refresh_cad_detect_status()
            self._finish_wait_progress("连接 CAD 失败")
            messagebox.showerror(APP_TITLE, f"连接 CAD 失败：{extra_exc}")

    def disconnect_pdf_cad(self) -> None:
        session = self._cad_pdf_session
        self._cad_pdf_session = None
        if session is not None:
            try:
                session.close()
            except Exception:
                pass
        self._refresh_cad_detect_status()

    def _show_split_summary(self, total_files: int, result) -> None:
        message = (
            f"总计：{total_files} 个 DWG 文件\n"
            f"成功：{result.success_count} 个\n"
            f"失败：{result.failure_count} 个\n"
            f"生成拆分文件：{result.split_file_count} 个"
        )
        if result.failure_count == 0:
            messagebox.showinfo("拆分完成", message)
        elif result.success_count == 0:
            messagebox.showerror("拆分失败", message)
        else:
            messagebox.showwarning("拆分完成（部分失败）", message)

    def _finish_split_success(self, total_files: int, result) -> None:
        self._stop_sub_progress()
        summary = (
            f"完成：成功 {result.success_count}，失败 {result.failure_count}，"
            f"生成 {result.split_file_count} 个文件"
        )
        self.append_log(summary)
        self._set_conversion_running(False)
        self._show_split_summary(total_files, result)

    def _show_print_summary(self, total_files: int, result) -> None:
        message = (
            f"总计：{total_files} 个 DWG 文件\n"
            f"成功：{result.success_count} 个\n"
            f"失败：{result.failure_count} 个\n"
            f"生成 PDF 文件：{result.pdf_file_count} 个"
        )
        if result.failure_count == 0:
            messagebox.showinfo("打印完成", message)
        elif result.success_count == 0:
            messagebox.showerror("打印失败", message)
        else:
            messagebox.showwarning("打印完成（部分失败）", message)

    def _finish_print_success(self, total_files: int, result) -> None:
        self._stop_sub_progress()
        summary = (
            f"完成：成功 {result.success_count}，失败 {result.failure_count}，"
            f"生成 {result.pdf_file_count} 个 PDF"
        )
        self.append_log(summary)
        self._set_conversion_running(False)
        self._show_print_summary(total_files, result)

    def _finish_print_after_split(self, total_files: int, split_result, print_result) -> None:
        self._stop_sub_progress()
        self._set_conversion_running(False)
        if print_result is None:
            summary = (
                f"拆分成功 {split_result.success_count}，失败 {split_result.failure_count}，"
                f"未生成单张 DWG，已跳过打印"
            )
            self.append_log(summary)
            message = (
                f"总计：{total_files} 个 DWG 文件\n"
                f"拆分：成功 {split_result.success_count} 个，失败 {split_result.failure_count} 个\n"
                f"生成单张 DWG：{split_result.split_file_count} 个\n"
                f"未打印 PDF。"
            )
            if split_result.success_count == 0:
                messagebox.showerror("拆分失败，未打印", message)
            else:
                messagebox.showwarning("拆分完成，未打印", message)
            return
        summary = (
            f"拆分 {split_result.split_file_count} 张；"
            f"PDF {print_result.pdf_file_count} 个"
        )
        self.append_log(summary)
        message = (
            f"总计：{total_files} 个 DWG 文件\n"
            f"拆分：成功 {split_result.success_count} 个，失败 {split_result.failure_count} 个，"
            f"生成 {split_result.split_file_count} 张 DWG\n"
            f"PDF：成功 {print_result.success_count} 个，失败 {print_result.failure_count} 个，"
            f"生成 {print_result.pdf_file_count} 个文件"
        )
        if split_result.failure_count == 0 and print_result.failure_count == 0:
            messagebox.showinfo("拆分并打印完成", message)
        elif split_result.success_count == 0 and print_result.success_count == 0:
            messagebox.showerror("拆分并打印失败", message)
        else:
            messagebox.showwarning("拆分并打印完成（部分失败）", message)

    def start_split(self) -> None:
        if self._is_busy():
            return
        if (not stamp_source_is_dwg(self.stamp_source_mode_var.get())) and (
            bool(self.dwg_split_after_jww_var.get()) or bool(self.pdf_print_after_jww_var.get())
        ):
            messagebox.showinfo(
                APP_TITLE,
                "已勾选继续处理正在转换的 JWW 文件。"
                "请到「文件与输出」页添加 JWW 并点击开始批量转换。",
            )
            return

        files = [Path(path) for path in self.split_file_listbox.get(0, "end")]
        if not files:
            messagebox.showwarning(APP_TITLE, "请先添加至少一个 DWG 文件。")
            return

        try:
            split_settings = self._collect_dwg_split_settings()
            validate_dwg_split_settings(split_settings)
            titleblock_settings = self._collect_titleblock_settings()
            text_settings = self._collect_text_settings()
            validate_text_settings(text_settings)
        except ValueError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return

        if split_settings.uses_cad_engine():
            if not is_cad_pdf_available():
                messagebox.showwarning(APP_TITLE, "CAD 后台拆分需要安装 pywin32，当前环境不可用。")
                return
            oda_exe = Path(self.oda_exe_var.get().strip()) if self.oda_exe_var.get().strip() else find_oda_executable()
        else:
            oda_exe = Path(self.oda_exe_var.get().strip()) if self.oda_exe_var.get().strip() else None
            if oda_exe is None:
                detected = find_oda_executable()
                if detected is None:
                    messagebox.showwarning(APP_TITLE, "请先指定 ODA File Converter 程序路径。")
                    return
                oda_exe = detected

        self.clear_log()
        self._reset_progress()
        self._job = JobControl()
        self._set_conversion_running(True)
        self.append_log("开始批量拆分 DWG。")
        total_files = len(files)

        def worker() -> None:
            token = activate_job(self._job)
            try:
                result = run_batch_dwg_split(
                    files,
                    titleblock_settings=titleblock_settings,
                    split_settings=split_settings,
                    oda_exe=oda_exe,
                    oda_version=self.oda_version_var.get().strip() or "ACAD2018",
                    hide_oda_ui=bool(self.hide_oda_ui_var.get()),
                    text_settings=text_settings,
                    logger=lambda message: self.root.after(0, self.append_log, message),
                    progress=lambda current, total, message: self.root.after(
                        0, self._update_progress, current, total, message
                    ),
                    stage_progress=lambda current, total, message: self.root.after(
                        0, self._update_stage_progress, current, total, message
                    ),
                )
                self.root.after(0, self._finish_split_success, total_files, result)
            except JobCancelled as extra_exc:
                self.root.after(0, self._finish_job_cancelled, str(extra_exc))
            except Exception as exc:
                self.root.after(0, self._finish_conversion_error, exc)
            finally:
                deactivate_job(token)

        threading.Thread(target=worker, daemon=True).start()

    def start_merge(self) -> None:
        if self._is_busy():
            return
        if (not stamp_source_is_dwg(self.stamp_source_mode_var.get())) and bool(
            self.dwg_merge_after_jww_var.get()
        ):
            messagebox.showinfo(
                APP_TITLE,
                "已勾选继续合成正在转换的 JWW 文件。"
                "请到「文件与输出」页添加 JWW 并点击开始批量转换并合成。",
            )
            return
        files = [Path(path) for path in self.merge_file_listbox.get(0, "end")]
        if not files:
            messagebox.showwarning(APP_TITLE, "请先添加至少一个 DWG 文件。")
            return
        try:
            merge_settings = self._collect_dwg_merge_settings()
            validate_dwg_merge_settings(merge_settings)
            split_settings = self._collect_dwg_split_settings()
            titleblock_settings = self._collect_titleblock_settings()
            text_settings = self._collect_text_settings()
            validate_text_settings(text_settings)
            if merge_settings.uses_tag_naming():
                validate_dwg_split_settings(split_settings)
        except ValueError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return

        if merge_settings.uses_cad_engine():
            if not is_cad_pdf_available():
                messagebox.showwarning(APP_TITLE, "CAD 后台合成需要安装 pywin32，当前环境不可用。")
                return
            oda_exe = Path(self.oda_exe_var.get().strip()) if self.oda_exe_var.get().strip() else find_oda_executable()
        else:
            oda_exe = Path(self.oda_exe_var.get().strip()) if self.oda_exe_var.get().strip() else None
            if oda_exe is None:
                detected = find_oda_executable()
                if detected is None:
                    messagebox.showwarning(APP_TITLE, "请先指定 ODA File Converter 程序路径。")
                    return
                oda_exe = detected

        self.clear_log()
        self._reset_progress()
        self._job = JobControl()
        self._set_conversion_running(True)
        self.append_log("开始合成 DWG。")
        total_files = len(files)

        def worker() -> None:
            token = activate_job(self._job)
            try:
                result = run_dwg_merge(
                    files,
                    titleblock_settings=titleblock_settings,
                    merge_settings=merge_settings,
                    oda_exe=oda_exe,
                    oda_version=self.oda_version_var.get().strip() or "ACAD2018",
                    hide_oda_ui=bool(self.hide_oda_ui_var.get()),
                    text_settings=text_settings,
                    split_settings=split_settings,
                    logger=lambda message: self.root.after(0, self.append_log, message),
                    progress=lambda current, total, message: self.root.after(
                        0, self._update_progress, current, total, message
                    ),
                    stage_progress=lambda current, total, message: self.root.after(
                        0, self._update_stage_progress, current, total, message
                    ),
                )
                self.root.after(0, self._finish_merge_success, total_files, result)
            except JobCancelled as extra_exc:
                self.root.after(0, self._finish_job_cancelled, str(extra_exc))
            except Exception as extra_exc:
                self.root.after(0, self._finish_conversion_error, extra_exc)
            finally:
                deactivate_job(token)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_merge_success(self, total_files: int, result) -> None:
        self._stop_sub_progress()
        output = str(result.output_dwg) if result.output_dwg else ""
        summary = (
            f"完成：{total_files} 个源文件，合成 {result.frame_count} 个图框"
            + (f" -> {output}" if output else "")
        )
        self.append_log(summary)
        self._set_conversion_running(False)
        message = (
            f"源 DWG：{total_files} 个\n"
            f"图框：{result.frame_count} 个\n"
            f"输出：{output or '（未生成）'}"
        )
        if result.missing_number_count:
            message += f"\n未读到图号：{result.missing_number_count} 个（已排在最后）"
        if result.success:
            messagebox.showinfo("合成完成", message)
        else:
            messagebox.showerror("合成失败", result.message or message)

    def start_print(self) -> None:
        if self._is_busy():
            return
        if (not stamp_source_is_dwg(self.stamp_source_mode_var.get())) and bool(
            self.pdf_print_after_jww_var.get()
        ):
            messagebox.showinfo(
                APP_TITLE,
                "已勾选继续处理正在转换的 JWW 文件。"
                "请到「文件与输出」页添加 JWW 并点击开始批量转换。",
            )
            return

        files = [Path(path) for path in self.print_file_listbox.get(0, "end")]
        if not files:
            messagebox.showwarning(APP_TITLE, "请先添加至少一个 DWG 文件。")
            return

        try:
            print_settings = self._collect_pdf_print_settings()
            validate_pdf_print_settings(print_settings)
            split_settings = self._collect_dwg_split_settings()
            titleblock_settings = self._collect_titleblock_settings()
            text_settings = self._collect_text_settings()
            validate_text_settings(text_settings)
            if print_settings.split_first:
                validate_dwg_split_settings(split_settings)
            elif print_settings.normalized_mode() == PDF_MODE_COMBINED:
                validate_dwg_split_settings(split_settings)
        except ValueError as extra_exc:
            messagebox.showerror(APP_TITLE, str(extra_exc))
            return

        uses_cad = print_settings.uses_cad_renderer() or (
            bool(print_settings.split_first) and split_settings.uses_cad_engine()
        )
        if uses_cad and not is_cad_pdf_available():
            messagebox.showwarning(APP_TITLE, "CAD 后台处理需要安装 pywin32，当前环境不可用。")
            return
        need_oda = (not print_settings.uses_cad_renderer()) or (
            bool(print_settings.split_first) and not split_settings.uses_cad_engine()
        )
        oda_exe = Path(self.oda_exe_var.get().strip()) if self.oda_exe_var.get().strip() else find_oda_executable()
        if need_oda and oda_exe is None:
            messagebox.showwarning(APP_TITLE, "请先指定 ODA File Converter 程序路径。")
            return

        self.clear_log()
        self._reset_progress()
        self._job = JobControl()
        self._set_conversion_running(True)
        split_first = bool(print_settings.split_first)
        if split_first:
            self.append_log("开始拆分并打印 PDF。")
            self.append_log("已勾选先拆分 DWG 文件：先将 DWG 拆成单张图纸，再按所选方式打印 PDF。")
        else:
            self.append_log("开始批量打印 PDF。")
        total_files = len(files)
        oda_version = self.oda_version_var.get().strip() or "ACAD2018"
        hide_oda_ui = bool(self.hide_oda_ui_var.get())

        def worker() -> None:
            token = activate_job(self._job)
            try:
                pdf_input_paths = files
                source_stems = None
                split_result = None
                if split_first:
                    split_result = run_batch_dwg_split(
                        files,
                        titleblock_settings=titleblock_settings,
                        split_settings=split_settings,
                        oda_exe=oda_exe,
                        oda_version=oda_version,
                        hide_oda_ui=hide_oda_ui,
                        text_settings=text_settings,
                        logger=lambda message: self.root.after(0, self.append_log, message),
                        progress=lambda current, total, message: self.root.after(
                            0, self._update_progress, current, total, message
                        ),
                        stage_progress=lambda current, total, message: self.root.after(
                            0, self._update_stage_progress, current, total, message
                        ),
                    )
                    pdf_input_paths = collect_split_output_paths(split_result)
                    if not pdf_input_paths:
                        self.root.after(
                            0,
                            self.append_log,
                            "!! 拆分未生成任何单张 DWG，跳过 PDF 打印。",
                        )
                        self.root.after(
                            0,
                            self._finish_print_after_split,
                            total_files,
                            split_result,
                            None,
                        )
                        return
                    source_stems = self._map_split_outputs_to_source_stems(split_result)
                    self.root.after(
                        0,
                        self.append_log,
                        f"拆分完成，共 {len(pdf_input_paths)} 张单张 DWG，开始打印 PDF...",
                    )
                    self.root.after(0, self.append_log, "正在打印 PDF...")
                result = run_batch_pdf_print(
                    pdf_input_paths,
                    print_settings=print_settings,
                    split_settings=split_settings,
                    titleblock_settings=titleblock_settings,
                    oda_exe=oda_exe,
                    oda_version=oda_version,
                    hide_oda_ui=hide_oda_ui,
                    source_stems=source_stems,
                    text_settings=text_settings,
                    logger=lambda message: self.root.after(0, self.append_log, message),
                    progress=lambda current, total, message: self.root.after(
                        0, self._update_progress, current, total, message
                    ),
                    stage_progress=lambda current, total, message: self.root.after(
                        0, self._update_stage_progress, current, total, message
                    ),
                )
                if split_result is not None:
                    self.root.after(
                        0,
                        self._finish_print_after_split,
                        total_files,
                        split_result,
                        result,
                    )
                else:
                    self.root.after(0, self._finish_print_success, total_files, result)
            except JobCancelled as extra_exc:
                self.root.after(0, self._finish_job_cancelled, str(extra_exc))
            except Exception as exc:
                self.root.after(0, self._finish_conversion_error, exc)
            finally:
                deactivate_job(token)

        threading.Thread(target=worker, daemon=True).start()

    def browse_output_dir(self) -> None:
        folder = filedialog.askdirectory(title="选择结果文件存放目录")
        if folder:
            self.output_dir_var.set(folder)

    def _sync_output_dir_state(self) -> None:
        if not hasattr(self, "output_dir_entry"):
            return
        same = bool(self.same_as_jww_var.get())
        state = "disabled" if same else "normal"
        self.output_dir_entry.configure(state=state)
        self.output_dir_browse.configure(state=state)

    def browse_oda_exe(self) -> None:
        selected = filedialog.askopenfilename(
            title="选择 ODAFileConverter.exe",
            filetypes=[("可执行文件", "*.exe"), ("所有文件", "*.*")],
        )
        if selected:
            self.oda_exe_var.set(selected)

    def _refresh_scheme_combo(self) -> None:
        names = list_scheme_names(self._scheme_store)
        if hasattr(self, "scheme_combo"):
            self.scheme_combo["values"] = names
        current = normalize_scheme_name(self.scheme_name_var.get())
        if current in names:
            self.scheme_name_var.set(current)
        elif names:
            stored = normalize_scheme_name(str(self._scheme_store.get("current") or ""))
            self.scheme_name_var.set(stored if stored in names else names[0])
        else:
            self.scheme_name_var.set("")

    def _ask_scheme_name(self, *, title: str, initial: str = "") -> str | None:
        name = simpledialog.askstring(title, "方案名称：", initialvalue=initial, parent=self.root)
        if name is None:
            return None
        name = normalize_scheme_name(name)
        if not name:
            messagebox.showwarning(APP_TITLE, "方案名称不能为空。")
            return None
        return name

    def _capture_scheme_settings(self) -> dict[str, Any]:
        self._persist_state()
        return extract_scheme_settings(self.config_manager.data)

    def save_current_scheme(self) -> None:
        if self._is_busy():
            messagebox.showwarning(APP_TITLE, "正在处理其他任务，请稍后再保存方案。")
            return
        name = normalize_scheme_name(self.scheme_name_var.get())
        if not name:
            self.save_scheme_as()
            return
        if get_scheme(self._scheme_store, name) is not None:
            if not messagebox.askyesno(APP_TITLE, f"方案「{name}」已存在，要覆盖保存当前界面参数吗？"):
                return
        self._write_scheme(name)

    def save_scheme_as(self) -> None:
        if self._is_busy():
            messagebox.showwarning(APP_TITLE, "正在处理其他任务，请稍后再保存方案。")
            return
        name = self._ask_scheme_name(title="另存方案", initial=self.scheme_name_var.get())
        if not name:
            return
        if get_scheme(self._scheme_store, name) is not None:
            if not messagebox.askyesno(APP_TITLE, f"方案「{name}」已存在，要覆盖保存吗？"):
                return
        self._write_scheme(name)

    def _write_scheme(self, name: str) -> None:
        if not self._ensure_scheme_store_writable():
            return
        settings = self._capture_scheme_settings()
        self._scheme_store = upsert_scheme(self._scheme_store, name, settings)
        save_scheme_store(SCHEMES_PATH, self._scheme_store)
        self.scheme_name_var.set(name)
        self._refresh_scheme_combo()
        self.append_log(f"已保存参数方案「{name}」。")
        messagebox.showinfo(APP_TITLE, f"已保存方案「{name}」。")

    def load_selected_scheme(self) -> None:
        if self._is_busy():
            messagebox.showwarning(APP_TITLE, "正在处理其他任务，请稍后再加载方案。")
            return
        name = normalize_scheme_name(self.scheme_name_var.get())
        if not name:
            messagebox.showwarning(APP_TITLE, "请先选择要加载的方案，或先保存一套方案。")
            return
        scheme = get_scheme(self._scheme_store, name)
        if scheme is None:
            messagebox.showwarning(APP_TITLE, f"找不到方案「{name}」。")
            self._refresh_scheme_combo()
            return
        if not messagebox.askyesno(
            APP_TITLE,
            f"加载方案「{name}」将覆盖当前界面中的全部用户参数（待处理文件列表和窗口位置除外）。是否继续？",
        ):
            return
        if not self._ensure_scheme_store_writable():
            return
        self._apply_scheme_settings(scheme["settings"])
        self._scheme_store["current"] = name
        save_scheme_store(SCHEMES_PATH, self._scheme_store)
        self.append_log(f"已加载参数方案「{name}」。")
        messagebox.showinfo(APP_TITLE, f"已加载方案「{name}」，参数已还原到各设置页。")

    def delete_selected_scheme(self) -> None:
        if self._is_busy():
            messagebox.showwarning(APP_TITLE, "正在处理其他任务，请稍后再删除方案。")
            return
        name = normalize_scheme_name(self.scheme_name_var.get())
        if not name:
            messagebox.showwarning(APP_TITLE, "请先选择要删除的方案。")
            return
        if get_scheme(self._scheme_store, name) is None:
            self._refresh_scheme_combo()
            return
        if not messagebox.askyesno(APP_TITLE, f"删除方案「{name}」后不能恢复。确定删除吗？"):
            return
        if not self._ensure_scheme_store_writable():
            return
        self._scheme_store = delete_scheme(self._scheme_store, name)
        save_scheme_store(SCHEMES_PATH, self._scheme_store)
        self._refresh_scheme_combo()
        self.append_log(f"已删除参数方案「{name}」。")

    def _apply_scheme_settings(self, settings: dict[str, Any]) -> None:
        self._scheme_applying = True
        try:
            apply_scheme_to_config(self.config_manager.data, settings)
            data = self.config_manager.data
            ui = data.get("ui") if isinstance(data.get("ui"), dict) else {}
            self._apply_ui_options(ui)
            self._apply_line_circle_arc_settings(
                LineCircleArcSettings.from_dict(data.get("line_circle_arc"))
            )
            self._apply_text_settings(TextSettings.from_dict(data.get("text_settings")))
            self._apply_dimension_settings(
                DimensionSettings.from_dict(data.get("dimension_settings"))
            )
            title_raw = data.get("titleblock_settings")
            title_settings = TitleblockSettings.from_dict(
                title_raw if isinstance(title_raw, dict) else None
            )
            self._apply_titleblock_settings(
                title_settings,
                title_raw if isinstance(title_raw, dict) else {},
            )
            self._apply_dwg_split_settings(
                DwgSplitSettings.from_dict(data.get("dwg_split_settings"))
            )
            self._apply_dwg_merge_settings(
                DwgMergeSettings.from_dict(data.get("dwg_merge_settings"))
            )
            self._apply_pdf_print_settings(
                PdfPrintSettings.from_dict(data.get("pdf_print_settings"))
            )
        finally:
            self._scheme_applying = False
        self._persist_state()
        self._sync_action_button()

    def _apply_ui_options(self, ui: dict[str, Any]) -> None:
        self.output_dir_var.set(str(ui.get("output_dir", "") or ""))
        self.same_as_jww_var.set(bool(ui.get("same_as_jww", True)))
        self.oda_exe_var.set(str(ui.get("oda_exe", "") or ""))
        self.oda_version_var.set(str(ui.get("oda_version", "") or "ACAD2018"))
        self.keep_dxf_var.set(bool(ui.get("keep_dxf", True)))
        self.overwrite_same_name_var.set(bool(ui.get("overwrite_same_name", False)))
        self.hide_oda_ui_var.set(bool(ui.get("hide_oda_ui", False)))
        self.convert_name_mode_var.set(
            normalize_convert_name_mode(str(ui.get("convert_name_mode", CONVERT_NAME_SOURCE) or CONVERT_NAME_SOURCE))
        )
        self._sync_output_dir_state()
        self._update_convert_naming_example()

    def _apply_line_circle_arc_settings(self, settings: LineCircleArcSettings) -> None:
        lines = {item.jww_color: item for item in settings.line_color_mappings}
        for row in self.line_mapping_rows:
            item = lines.get(row["jww_color"].get().strip())
            if item is None:
                continue
            row["cad_color"].set(cad_color_label(item.cad_color) or CAD_COLOR_COMBO_VALUES[0])
            row["line_width"].set(str(item.line_width or ""))
            row["aux_line_width"].set(str(item.aux_line_width or ""))
        points = {item.jww_color: item for item in settings.point_diameter_mappings}
        for row in self.point_mapping_rows:
            item = points.get(row["jww_color"].get().strip())
            if item is None:
                continue
            row["diameter"].set(str(item.diameter or ""))

    def _apply_text_settings(self, settings: TextSettings) -> None:
        self.style_name_var.set(settings.style_name or DEFAULT_CAD_STYLE_NAME)
        self.shx_font_var.set(settings.shx_font or DEFAULT_SHX_FONT)
        self.use_big_font_var.set(bool(settings.use_big_font))
        self.big_font_var.set(settings.big_font or DEFAULT_BIG_FONT)
        self.skip_layers_var.set(settings.skip_layers)
        self.skip_layers_enabled_var.set(bool(settings.skip_layers_enabled))
        self._sync_big_font_entry_state()
        self._sync_skip_layers_entry_state()
        mappings = {item.font_id: item for item in settings.text_mappings}
        for row in self.text_mapping_rows:
            item = mappings.get(row["font_id"].get().strip())
            if item is None:
                continue
            row["jww_height"].set(str(item.jww_height or ""))
            row["cad_color"].set(cad_color_label(item.cad_color) or CAD_COLOR_COMBO_VALUES[0])
            row["cad_height"].set(str(item.cad_height or ""))
            row["width_ratio"].set(str(item.width_ratio or ""))
        for row in list(self.text_replace_rows):
            for widget in row.get("widgets") or ():
                try:
                    widget.destroy()
                except tk.TclError:
                    pass
        self.text_replace_rows = []
        self._selected_text_replace_row = None
        for item in settings.text_replacements:
            self._add_text_replace_row(item.to_dict())

    def _apply_dimension_settings(self, settings: DimensionSettings) -> None:
        self.dimension_mode_var.set(settings.mode or MODE_TICK45)
        self.tick_length_var.set(settings.tick_length)
        self.tick_width_var.set(settings.tick_width)
        self.tick_color_var.set(cad_color_label(settings.tick_color) or CAD_COLOR_COMBO_VALUES[0])
        self.arrow_color_var.set(cad_color_label(settings.arrow_color) or CAD_COLOR_COMBO_VALUES[0])
        self.arrow_length_var.set(settings.arrow_length)
        self.arrow_angle_var.set(settings.arrow_angle)
        self.dot_diameter_var.set(settings.dot_diameter)
        self.dot_color_var.set(cad_color_label(settings.dot_color) or CAD_COLOR_COMBO_VALUES[0])
        self.force_angular_arrows_var.set(bool(settings.force_angular_arrows))
        self.dimension_line_ly_var.set(settings.line_ly)
        self.dimension_line_lc_var.set(settings.line_lc)
        self.dimension_line_lt_var.set(settings.line_lt)
        self.dimension_point_pt_var.set(settings.point_pt)
        self.rebuild_as_cad_var.set(bool(settings.rebuild_as_cad))
        self.dimension_text_cn_var.set(settings.text_cn)
        self._sync_dimension_option_state()

    def _apply_titleblock_settings(
        self, settings: TitleblockSettings, saved: dict[str, Any]
    ) -> None:
        self.titleblock_enabled_var.set(bool(settings.enabled))
        self.titleblock_lg_var.set(settings.lg)
        self.titleblock_ly_var.set(settings.ly)
        self.titleblock_lc_var.set(settings.lc)
        self.titleblock_lt_var.set(settings.lt)
        self.titleblock_pn_var.set(getattr(settings, "pn", "") or "")
        self.titleblock_tolerance_var.set(settings.match_tolerance)
        self.titleblock_attrib_tolerance_var.set(settings.attrib_text_tolerance)
        self.titleblock_range_x_var.set(settings.range_x)
        self.titleblock_range_y_var.set(settings.range_y)
        self.stamp_width_var.set(settings.stamp_width or DEFAULT_STAMP_WIDTH)
        self.stamp_height_var.set(settings.stamp_height or DEFAULT_STAMP_HEIGHT)
        self.attrib_fill_mode_var.set(settings.attrib_fill_mode)
        self.wire_tag_show_only_var.set(bool(getattr(settings, "wire_show_only_selected", False)))
        self.attrib_tag_show_only_var.set(bool(settings.show_only_selected_attrib_tags))
        self.titleblock_debug_attrib_var.set(bool(settings.debug_attrib_positions))
        self.select_by_drawing_props_var.set(bool(getattr(settings, "select_by_drawing_props", False)))
        self.skip_outside_frames_var.set(bool(getattr(settings, "skip_outside_frames", False)))
        if hasattr(self, "sheet_table_dwg_page_var"):
            self.sheet_table_dwg_page_var.set(
                str(getattr(settings, "sheet_table_dwg_page", "split") or "split")
            )
        self.update_catalog_date_var.set(bool(getattr(settings, "update_catalog_date", False)))
        if hasattr(self, "unrotate_cw90_frames_var"):
            self.unrotate_cw90_frames_var.set(bool(getattr(settings, "unrotate_cw90_frames", False)))
        self._place_mode_wire_states = {
            FRAME_PLACE_MODE_WIRE: (
                settings.place_mode_wire_states.get(FRAME_PLACE_MODE_WIRE) or PlaceModeWireState()
            ).copy(),
            FRAME_PLACE_MODE_PLAIN: (
                settings.place_mode_wire_states.get(FRAME_PLACE_MODE_PLAIN) or PlaceModeWireState()
            ).copy(),
            STAMP_SOURCE_DWG: (
                settings.place_mode_wire_states.get(STAMP_SOURCE_DWG) or PlaceModeWireState()
            ).copy(),
        }
        self._pending_tag_anchors = dict(settings.tag_anchors)
        self._pending_wire_links = dict(settings.wire_links)
        self._wire_text_count = str(settings.wire_text_count or "")
        self._wire_texts = list(getattr(settings, "wire_stamp_items", []) or [])
        self._wire_stamp_primitives = list(getattr(settings, "wire_stamp_primitives", []) or [])
        self._wire_loaded_tags = normalize_tag_name_list(getattr(settings, "wire_tag_order", []))
        self._preview_frame_file = str(settings.preview_frame_file or "")
        self._stamp_origin_x = str(settings.stamp_origin_x or "").strip()
        self._stamp_origin_y = str(settings.stamp_origin_y or "").strip()
        self._stamp_origin_file = str(settings.stamp_origin_file or "").strip()
        if "anchor_tags" in saved:
            self._anchor_list_tags = normalize_tag_name_list(settings.anchor_tags)
        else:
            self._anchor_list_tags = normalize_tag_name_list(
                settings.anchor_tags or settings.selected_attrib_tags
            )
        self._pending_titleblock_files = list(settings.frame_files)
        self._pending_titleblock_sizes = dict(getattr(settings, "frame_file_sizes", {}) or {})
        self._pending_all_attrib_tags = list(settings.all_attrib_tags)
        self._pending_attrib_tags = list(settings.selected_attrib_tags)
        self._pending_attrib_tag_styles = dict(settings.attrib_tag_styles)
        try:
            self._attrib_table_height = parse_attrib_table_height(settings.attrib_table_height)
        except ValueError:
            self._attrib_table_height = int(MIN_ATTRIB_TABLE_HEIGHT)
        self._pending_sheet_files = list(getattr(settings, "sheet_files", []) or [])
        self._pending_sheet_layout = {
            "column_widths": dict(getattr(settings, "sheet_table_column_widths", {}) or {}),
            "panel_height": str(getattr(settings, "sheet_panel_height", "") or "280"),
            "tree_height": str(getattr(settings, "sheet_tree_height", "") or "8"),
            "panel_scroll": float(getattr(settings, "sheet_panel_scroll", 0.0) or 0.0),
            "sort_column": str(getattr(settings, "sheet_sort_column", "") or "index"),
            "sort_reverse": bool(getattr(settings, "sheet_sort_reverse", False)),
        }
        if hasattr(self, "titleblock_tree"):
            for item in self.titleblock_tree.get_children():
                self.titleblock_tree.delete(item)
            for path in self._pending_titleblock_files:
                size = self._pending_titleblock_sizes.get(path, {})
                self._append_titleblock_path(
                    path,
                    width=str(size.get("width", "") or ""),
                    height=str(size.get("height", "") or ""),
                )
        mode = parse_frame_place_mode(settings.frame_place_mode)
        source = parse_stamp_source_mode(getattr(settings, "stamp_source_mode", STAMP_SOURCE_JWW))
        self._place_mode_switch_lock = True
        try:
            self._active_place_mode = mode
            self._active_stamp_source = source
            self.frame_place_mode_var.set(mode)
            self.stamp_source_mode_var.set(source)
            self._restore_place_mode_wire_state(
                wire_state_key(stamp_source=source, place_mode=mode)
            )
        finally:
            self._place_mode_switch_lock = False
        self._hydrate_wire_texts_from_links()
        self._refresh_wire_text_list()
        self._sync_titleblock_option_state()
        self._sync_place_mode_panels()
        panel = getattr(self, "sheet_select_panel", None)
        if panel is not None:
            panel.configure_layout(
                column_widths=self._pending_sheet_layout.get("column_widths"),
                panel_height=self._pending_sheet_layout.get("panel_height"),
                tree_height=self._pending_sheet_layout.get("tree_height"),
                panel_scroll=self._pending_sheet_layout.get("panel_scroll", 0.0),
                sort_column=str(self._pending_sheet_layout.get("sort_column", "index")),
                sort_reverse=bool(self._pending_sheet_layout.get("sort_reverse", False)),
            )
            paths = self._jww_input_paths() if hasattr(self, "file_listbox") else []
            saved_sheets = list(self._pending_sheet_files)
            if sheet_cache_matches_sources(saved_sheets, paths):
                panel.rebuild(paths, saved_sheets)
            else:
                panel.rebuild(paths, [])
            self._sync_sheet_table_columns()

    def _apply_dwg_split_settings(self, settings: DwgSplitSettings) -> None:
        self.dwg_split_separator_var.set(settings.naming_separator)
        self.dwg_split_overwrite_var.set(bool(settings.overwrite))
        self.dwg_split_after_jww_var.set(bool(settings.split_after_jww_convert))
        self.dwg_split_engine_var.set(settings.normalized_engine())
        self.dwg_split_write_catalog_var.set(bool(settings.write_catalog))
        self._pending_split_naming_tags = list(settings.all_naming_tags)
        self._pending_split_selected_naming_tags = list(settings.selected_naming_tags)
        self._split_naming_tags = list(settings.all_naming_tags)
        self._restore_split_naming_tags_from_config()
        self._rebuild_split_naming_tag_checks(
            list(self._pending_split_naming_tags),
            list(self._pending_split_selected_naming_tags),
        )
        self._sync_split_after_jww_state()
        self._update_split_naming_example()

    def _apply_dwg_merge_settings(self, settings: DwgMergeSettings) -> None:
        self.dwg_merge_layout_var.set(settings.normalized_layout())
        self.dwg_merge_count_var.set(str(settings.frames_per_line))
        self.dwg_merge_gap_var.set(str(settings.gap_mm))
        self.dwg_merge_output_dir_var.set(settings.output_dir)
        self.dwg_merge_output_name_var.set(settings.output_name)
        self.dwg_merge_name_mode_var.set(settings.normalized_name_mode())
        self.dwg_merge_overwrite_var.set(bool(settings.overwrite))
        self.dwg_merge_after_jww_var.set(bool(settings.merge_after_jww_convert))
        self.dwg_merge_engine_var.set(settings.normalized_engine())
        self.dwg_merge_write_catalog_var.set(bool(settings.write_catalog))
        self._sync_merge_layout_labels()
        self._sync_merge_after_jww_state()
        self._sync_merge_name_mode_state()

    def _apply_pdf_print_settings(self, settings: PdfPrintSettings) -> None:
        self.pdf_mode_var.set(settings.normalized_mode())
        self.pdf_paper_var.set(settings.normalized_paper_size())
        self.pdf_orientation_var.set(settings.normalized_orientation())
        self.pdf_print_style_var.set(settings.normalized_print_style())
        self.pdf_print_overwrite_var.set(bool(settings.overwrite))
        self.pdf_print_after_jww_var.set(bool(settings.print_after_jww_convert))
        self.pdf_split_first_var.set(bool(settings.split_first))
        self.pdf_text_stroke_var.set(settings.normalized_pdf_text_stroke())
        self.pdf_renderer_var.set(settings.normalized_renderer())
        self.pdf_cad_application_var.set(settings.normalized_cad_application())
        self.pdf_cad_plot_device_var.set(settings.normalized_cad_plot_device())
        self.pdf_cad_plot_style_var.set(settings.normalized_cad_plot_style())
        self.pdf_combined_name_mode_var.set(settings.normalized_combined_name_mode())
        self.pdf_combined_output_name_var.set(settings.normalized_combined_output_name())
        self._sync_pdf_print_after_jww_state()
        self._sync_pdf_split_first_state()
        self._sync_pdf_renderer_state()
        self._sync_pdf_combined_name_mode_state()

    def _persist_state(self) -> None:
        if getattr(self, "_scheme_applying", False):
            return
        self.config_manager.data["window"] = {
            "width": max(self.root.winfo_width(), 800),
            "height": max(self.root.winfo_height(), 600),
            "x": self.root.winfo_x(),
            "y": self.root.winfo_y(),
        }
        self.config_manager.data["ui"] = {
            "active_tab": self.notebook.index(self.notebook.select()),
            "output_dir": self.output_dir_var.get().strip(),
            "same_as_jww": bool(self.same_as_jww_var.get()),
            "oda_exe": self.oda_exe_var.get().strip(),
            "oda_version": self.oda_version_var.get().strip(),
            "keep_dxf": bool(self.keep_dxf_var.get()),
            "overwrite_same_name": bool(self.overwrite_same_name_var.get()),
            "hide_oda_ui": bool(self.hide_oda_ui_var.get()),
            "convert_name_mode": normalize_convert_name_mode(self.convert_name_mode_var.get()),
            "split_naming_list_height": int(getattr(self, "_split_naming_list_height", SPLIT_NAMING_LIST_DEFAULT_HEIGHT)),
        }
        self.config_manager.data["line_circle_arc"] = self._collect_line_circle_arc_settings().to_dict()
        self.config_manager.data["text_settings"] = self._collect_text_settings().to_dict()
        self.config_manager.data["dimension_settings"] = self._collect_dimension_settings().to_dict()
        self.config_manager.data["titleblock_settings"] = self._collect_titleblock_settings().to_dict()
        self.config_manager.data["dwg_split_settings"] = self._collect_dwg_split_settings().to_dict()
        self.config_manager.data["dwg_merge_settings"] = self._collect_dwg_merge_settings().to_dict()
        self.config_manager.data["pdf_print_settings"] = self._collect_pdf_print_settings().to_dict()
        self.config_manager.data["files"] = list(self.file_listbox.get(0, "end"))
        self.config_manager.data["split_files"] = list(self.split_file_listbox.get(0, "end"))
        self.config_manager.data["merge_files"] = list(self.merge_file_listbox.get(0, "end"))
        self.config_manager.data["print_files"] = list(self.print_file_listbox.get(0, "end"))
        self._save_config_or_log()

    def _save_config_or_log(self) -> bool:
        if self.config_manager.save():
            return True
        error = str(self.config_manager.load_error or "").strip()
        if error and not self._logged_config_save_block:
            self._logged_config_save_block = True
            if hasattr(self, "log_text"):
                self.append_log(f"!! {error} 本次不保存界面，以免覆盖原文件。")
        return False

    def _ensure_scheme_store_writable(self) -> bool:
        error = scheme_store_load_error(self._scheme_store)
        if not error:
            return True
        self.append_log(f"!! {error} 本次不写入方案文件，以免覆盖原文件。")
        messagebox.showerror(APP_TITLE, f"{error}\n本次不写入方案文件，以免覆盖原文件。")
        return False

    def _launch_batch_conversion(self, payload: dict[str, Any]) -> None:
        files = payload["files"]
        options = payload["options"]
        chain_split = bool(payload["chain_split"])
        chain_merge = bool(payload.get("chain_merge", False))
        chain_print = bool(payload["chain_print"])
        split_settings = payload["split_settings"]
        merge_settings = payload.get("merge_settings")
        print_settings = payload["print_settings"]
        titleblock_settings = payload["titleblock_settings"]
        self._reset_progress()
        self._job = JobControl()
        self._set_conversion_running(True)
        self.append_log("开始批量转换。")
        if chain_print:
            self.append_log("已勾选继续打印：JWW 转换完成后将自动拆分并打印 PDF。")
        elif chain_split:
            self.append_log("已勾选继续拆分：JWW 转换完成后将自动拆分生成的 DWG。")
        if chain_merge:
            self.append_log("已勾选继续合成：各 JWW 转换并套框后，将按图号排成一个综合 DWG。")
        total_files = len(files)
        oda_exe = options.oda_exe or find_oda_executable()
        if oda_exe is None:
            messagebox.showwarning(APP_TITLE, "请先指定 ODA File Converter 程序路径。")
            self._set_conversion_running(False)
            return

        def worker() -> None:
            token = activate_job(self._job)
            try:
                result = run_batch_conversion(
                    files,
                    options,
                    logger=lambda message: self.root.after(0, self.append_log, message),
                    progress=lambda current, total, message: self.root.after(
                        0, self._update_progress, current, total, message
                    ),
                    stage_progress=lambda current, total, message: self.root.after(
                        0, self._update_stage_progress, current, total, message
                    ),
                )
                dwg_paths = self._collect_generated_dwg_paths(result)
                source_dxf_by_dwg = self._collect_generated_dwg_dxf_map(result)
                merge_result = None
                if chain_merge:
                    if not dwg_paths:
                        self.root.after(
                            0,
                            self.append_log,
                            "转换完成，未继续合成：没有成功生成的 DWG 文件",
                        )
                    else:
                        self.root.after(0, self._set_merge_file_list, dwg_paths)
                        self.root.after(
                            0,
                            self.append_log,
                            f"已自动填入 {len(dwg_paths)} 个 DWG，开始按图号合成综合图...",
                        )
                        merge_result = run_dwg_merge(
                            dwg_paths,
                            titleblock_settings=titleblock_settings,
                            merge_settings=merge_settings,
                            oda_exe=Path(oda_exe),
                            oda_version=options.oda_version,
                            hide_oda_ui=options.hide_oda_ui,
                            source_dxf_by_dwg=source_dxf_by_dwg,
                            text_settings=options.text_settings,
                            split_settings=split_settings,
                            logger=lambda message: self.root.after(0, self.append_log, message),
                            progress=lambda current, total, message: self.root.after(
                                0, self._update_progress, current, total, message
                            ),
                            stage_progress=lambda current, total, message: self.root.after(
                                0, self._update_stage_progress, current, total, message
                            ),
                        )
                if not chain_split:
                    if chain_merge:
                        self.root.after(
                            0,
                            lambda conv=result, merged=merge_result, paths=dwg_paths: (
                                self._finish_conversion_pipeline(
                                    total_files,
                                    conv,
                                    dwg_paths=paths,
                                    merge_result=merged,
                                )
                            ),
                        )
                    else:
                        self.root.after(0, self._finish_conversion_success, total_files, result)
                    return
                if not dwg_paths:
                    self.root.after(
                        0,
                        lambda conv=result, merged=merge_result: self._finish_conversion_pipeline(
                            total_files,
                            conv,
                            merge_result=merged,
                            skipped="没有成功生成的 DWG 文件，未继续拆分",
                        ),
                    )
                    return
                self.root.after(0, self._set_split_file_list, dwg_paths)
                self.root.after(0, self.append_log, f"已自动填入 {len(dwg_paths)} 个 DWG，开始拆分...")
                self.root.after(0, self.append_log, "正在拆分生成的 DWG...")
                split_result = run_batch_dwg_split(
                    dwg_paths,
                    titleblock_settings=titleblock_settings,
                    split_settings=split_settings,
                    oda_exe=Path(oda_exe),
                    oda_version=options.oda_version,
                    hide_oda_ui=options.hide_oda_ui,
                    source_dxf_by_dwg=source_dxf_by_dwg,
                    text_settings=options.text_settings,
                    logger=lambda message: self.root.after(0, self.append_log, message),
                    progress=lambda current, total, message: self.root.after(
                        0, self._update_progress, current, total, message
                    ),
                    stage_progress=lambda current, total, message: self.root.after(
                        0, self._update_stage_progress, current, total, message
                    ),
                )
                if not chain_print:
                    self.root.after(
                        0,
                        lambda conv=result, split=split_result, merged=merge_result, paths=dwg_paths: (
                            self._finish_conversion_pipeline(
                                total_files,
                                conv,
                                dwg_paths=paths,
                                split_result=split,
                                merge_result=merged,
                            )
                        ),
                    )
                    return
                pdf_input_paths = collect_split_output_paths(split_result)
                if not pdf_input_paths:
                    self.root.after(
                        0,
                        self.append_log,
                        "!! 拆分未生成任何单张 DWG，跳过 PDF 打印。",
                    )
                    self.root.after(
                        0,
                        lambda conv=result, split=split_result, merged=merge_result, paths=dwg_paths: (
                            self._finish_conversion_pipeline(
                                total_files,
                                conv,
                                dwg_paths=paths,
                                split_result=split,
                                merge_result=merged,
                            )
                        ),
                    )
                    return
                self.root.after(0, self._set_print_file_list, pdf_input_paths)
                self.root.after(
                    0,
                    self.append_log,
                    f"已自动填入 {len(pdf_input_paths)} 个拆分 DWG，开始打印 PDF...",
                )
                self.root.after(0, self.append_log, "正在打印 PDF...")
                source_stems = self._map_split_outputs_to_source_stems(split_result)
                print_result = run_batch_pdf_print(
                    pdf_input_paths,
                    print_settings=print_settings,
                    split_settings=split_settings,
                    titleblock_settings=titleblock_settings,
                    oda_exe=Path(oda_exe),
                    oda_version=options.oda_version,
                    hide_oda_ui=options.hide_oda_ui,
                    source_stems=source_stems,
                    text_settings=options.text_settings,
                    logger=lambda message: self.root.after(0, self.append_log, message),
                    progress=lambda current, total, message: self.root.after(
                        0, self._update_progress, current, total, message
                    ),
                    stage_progress=lambda current, total, message: self.root.after(
                        0, self._update_stage_progress, current, total, message
                    ),
                )
                self.root.after(
                    0,
                    lambda conv=result, split=split_result, merged=merge_result, printed=print_result, paths=dwg_paths, pdfs=pdf_input_paths: (
                        self._finish_conversion_pipeline(
                            total_files,
                            conv,
                            dwg_paths=paths,
                            split_result=split,
                            merge_result=merged,
                            print_result=printed,
                            pdf_paths=pdfs,
                        )
                    ),
                )
            except JobCancelled as extra_exc:
                self.root.after(0, self._finish_job_cancelled, str(extra_exc))
            except Exception as extra_exc:
                self.root.after(0, self._finish_conversion_error, extra_exc)
            finally:
                deactivate_job(token)

        threading.Thread(target=worker, daemon=True).start()

    def start_conversion(self) -> None:
        if self._is_busy():
            return
        if stamp_source_is_dwg(self.stamp_source_mode_var.get()):
            messagebox.showwarning(
                APP_TITLE,
                "当前是 DWG 模式：不转换 JWW，不修改图中任何图元或块属性，没有回填。\n"
                "请到「拆分 DWG」「合成 DWG」或「打印 PDF」页处理已有图纸，并可生成图纸目录。",
            )
            return

        cleared_sheets = self._sync_sheet_select_units()
        files = [Path(path) for path in self.file_listbox.get(0, "end")]
        same_as_jww = bool(self.same_as_jww_var.get())
        output_text = self.output_dir_var.get().strip()
        if not files:
            messagebox.showwarning(APP_TITLE, "请先添加至少一个 JWW 文件。")
            return
        if cleared_sheets and bool(self.select_by_drawing_props_var.get()):
            messagebox.showwarning(
                APP_TITLE,
                "待转换 JWW 已更换或文件已改动，图纸属性表已自动清空。\n请先重新读取图纸属性后再转换。",
            )
            return
        if not same_as_jww and not output_text:
            messagebox.showwarning(APP_TITLE, "请指定结果文件存放目录，或勾选「与 JWW 文件相同目录」。")
            return
        if not self.oda_exe_var.get().strip() and find_oda_executable() is None:
            messagebox.showwarning(APP_TITLE, "请先指定 ODA File Converter 程序路径。")
            return

        try:
            geometry_settings = self._collect_line_circle_arc_settings()
            validate_line_circle_arc_settings(geometry_settings)
            text_settings = self._collect_text_settings()
            validate_text_settings(text_settings)
            dimension_settings = self._collect_dimension_settings()
            validate_dimension_settings(dimension_settings)
            titleblock_settings = self._collect_titleblock_settings()
            validate_titleblock_settings(titleblock_settings)
            if titleblock_settings.enabled:
                from dataclasses import replace as _dc_replace
                from jww_to_dwg.jww_reader import load_jww_document
                from jww_to_dwg.titleblock import detect_temp_frame_rects

                found_temp_frame = False
                for path in files:
                    try:
                        document = load_jww_document(path)
                        rects, line_count = detect_temp_frame_rects(
                            document.entities,
                            titleblock_settings,
                            raw_entities=getattr(document, "raw_entities", None),
                        )
                        if rects or line_count:
                            found_temp_frame = True
                            break
                    except Exception:
                        continue
                if not found_temp_frame:
                    if not messagebox.askyesno(
                        APP_TITLE,
                        "勾选了套图框，但未找到指定的 JWW 临时图框线。\n\n"
                        "同意后本批只转图、不套图框。是否继续？",
                    ):
                        return
                    titleblock_settings = _dc_replace(titleblock_settings, enabled=False)
                    self.append_log("未找到临时图框线，已按用户同意改为只转图、不套图框。")
            split_settings = self._collect_dwg_split_settings()
            merge_settings = self._collect_dwg_merge_settings()
            print_settings = self._collect_pdf_print_settings()
            if normalize_convert_name_mode(self.convert_name_mode_var.get()) == CONVERT_NAME_TAGS:
                validate_dwg_split_settings(split_settings)
                frame_files = [
                    str(path).strip()
                    for path in titleblock_settings.frame_files
                    if str(path).strip()
                ]
                if not frame_files:
                    raise ValueError("按图签命名转换后的 DWG 时，请先在「套图框设置」页添加至少一个 CAD 图框文件。")
            if print_settings.print_after_jww_convert:
                self._validate_print_after_jww_prerequisites(
                    titleblock_settings=titleblock_settings,
                    split_settings=split_settings,
                    print_settings=print_settings,
                )
            elif split_settings.split_after_jww_convert:
                self._validate_split_after_jww_prerequisites(
                    titleblock_settings=titleblock_settings,
                    split_settings=split_settings,
                )
            if merge_settings.merge_after_jww_convert:
                self._validate_merge_after_jww_prerequisites(
                    titleblock_settings=titleblock_settings,
                    merge_settings=merge_settings,
                    split_settings=split_settings,
                )
        except ValueError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return

        chain_print = bool(print_settings.print_after_jww_convert)
        chain_split = bool(split_settings.split_after_jww_convert) or chain_print
        chain_merge = bool(merge_settings.merge_after_jww_convert)
        if chain_split:
            self.clear_split_files()
        if chain_merge:
            self.clear_merge_files()
        if chain_print:
            self.clear_print_files()

        options = ConversionOptions(
            output_dir=Path(output_text) if output_text else None,
            same_as_jww=same_as_jww,
            rules_path=None,
            oda_exe=Path(self.oda_exe_var.get().strip()) if self.oda_exe_var.get().strip() else None,
            oda_version=self.oda_version_var.get().strip() or "ACAD2018",
            keep_dxf=bool(self.keep_dxf_var.get()),
            overwrite_same_name=bool(self.overwrite_same_name_var.get()),
            hide_oda_ui=bool(self.hide_oda_ui_var.get()),
            line_circle_arc=geometry_settings,
            text_settings=text_settings,
            dimension_settings=dimension_settings,
            titleblock_settings=titleblock_settings,
            name_mode=normalize_convert_name_mode(self.convert_name_mode_var.get()),
            naming_tags=list(split_settings.selected_naming_tags),
            naming_separator=split_settings.naming_separator,
        )
        payload = {
            "files": files,
            "options": options,
            "chain_split": chain_split,
            "chain_merge": chain_merge,
            "chain_print": chain_print,
            "split_settings": split_settings,
            "merge_settings": merge_settings,
            "print_settings": print_settings,
            "titleblock_settings": titleblock_settings,
        }
        self.clear_log()
        self._launch_batch_conversion(payload)

    def on_exit(self) -> None:
        if self._job is not None:
            self._job.cancel()
        self.disconnect_pdf_cad()
        self._persist_state()
        self._disable_file_drop()
        self._disable_split_file_drop()
        self._disable_merge_file_drop()
        self._disable_print_file_drop()
        self.root.destroy()


def main() -> None:
    root_factory = TkinterDnD.Tk if TkinterDnD is not None else tk.Tk
    root = root_factory()
    JwwToDwgApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
