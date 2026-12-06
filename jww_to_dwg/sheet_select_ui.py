from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk
from typing import Callable

from jww_to_dwg.sheet_select import (
    DEFAULT_EXTRA_COLUMN_WIDTH,
    DEFAULT_SHEET_COLUMN_WIDTHS,
    DEFAULT_SHEET_PANEL_HEIGHT,
    DEFAULT_SHEET_TREE_HEIGHT,
    MAX_SHEET_PANEL_HEIGHT,
    MAX_SHEET_TREE_HEIGHT,
    MIN_SHEET_PANEL_HEIGHT,
    MIN_SHEET_TREE_HEIGHT,
    NUMBER_TAGS,
    SHEET_TABLE_RESERVED_TITLES,
    DrawingSheet,
    SheetFileState,
    attach_source_signature,
    format_sheet_total_summary,
    parse_sheet_panel_height,
    parse_sheet_tree_height,
    sheet_column_value,
    sort_drawing_sheets,
)
from jww_to_dwg.titleblock_settings import stamp_tag_kind


CHECK_ON = "✔"
CHECK_OFF = "□"
SUSPECT_CELL_PREFIX = "⚠ "
COLUMN_TITLES = {
    "sel": "转换",
    "index": "序号",
    "name": "图纸名称",
    "number": "图号",
    "revision": "版本号",
    "a1": "折合A1",
}



def _make_checkbox_image(checked: bool, master: tk.Misc | None = None) -> tk.PhotoImage:
    size = 18
    img = tk.PhotoImage(master=master, width=size, height=size)
    if checked:
        fill, border, mark = "#1f9d55", "#0b6b2b", "#ffffff"
    else:
        fill, border, mark = "#fff7e6", "#c47a12", ""
    for y in range(size):
        for x in range(size):
            edge = x in (0, size - 1) or y in (0, size - 1)
            img.put(border if edge else fill, (x, y))
    if checked:
        check = {
            (4, 9), (5, 10), (6, 11), (7, 12),
            (8, 11), (9, 10), (10, 9), (11, 8), (12, 7), (13, 6),
            (4, 10), (5, 11), (6, 12), (7, 13),
            (8, 12), (9, 11), (10, 10), (11, 9), (12, 8), (13, 7),
        }
        for x, y in check:
            img.put(mark, (x, y))
    return img


class SheetSelectPanel:
    def __init__(
        self,
        parent: ttk.Frame,
        *,
        enabled_var: tk.BooleanVar,
        skip_outside_var: tk.BooleanVar,
        on_read: Callable[[], None],
        on_change: Callable[[], None] | None = None,
        on_clear: Callable[[], None] | None = None,
    ) -> None:
        self.enabled_var = enabled_var
        self.skip_outside_var = skip_outside_var
        self._on_read = on_read
        self._on_change = on_change
        self._on_clear = on_clear
        self._states: dict[str, SheetFileState] = {}
        self._units: dict[str, dict[str, object]] = {}
        self._column_widths = dict(DEFAULT_SHEET_COLUMN_WIDTHS)
        self._property_tags: list[str] = []
        self._panel_height = int(DEFAULT_SHEET_PANEL_HEIGHT)
        self._tree_height = int(DEFAULT_SHEET_TREE_HEIGHT)
        self._panel_scroll = 0.0
        self._sort_column = "index"
        self._sort_reverse = False
        self._reading = False
        self._resize_start_y = 0
        self._resize_start_height = self._panel_height
        self._resize_start_tree_height = self._tree_height
        self._tree_row_pixels = 22

        self.frame = ttk.LabelFrame(parent, text="按图纸属性选择性转换", padding=8)
        self.frame.columnconfigure(0, weight=1)
        self._check_images = {
            True: _make_checkbox_image(True, master=self.frame),
            False: _make_checkbox_image(False, master=self.frame),
        }
        try:
            self._suspect_font = tkfont.Font(family="Microsoft YaHei", size=9, weight="bold")
        except tk.TclError:
            self._suspect_font = ("Microsoft YaHei", 9, "bold")

        header = ttk.Frame(self.frame)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.enabled_check = ttk.Checkbutton(
            header,
            text="按照图纸属性转换",
            variable=self.enabled_var,
            command=self._notify_change,
        )
        self.enabled_check.pack(side="left")
        self.skip_outside_check = ttk.Checkbutton(
            header,
            text="图框外边的图形不转换",
            variable=self.skip_outside_var,
            command=self._notify_change,
        )
        self.skip_outside_check.pack(side="left", padx=(16, 0))
        self.read_button = ttk.Button(header, text="读取图纸属性", command=self._on_read)
        self.read_button.pack(side="left", padx=(16, 8))
        ttk.Button(header, text="全选图纸", command=lambda: self.set_all_checked(True)).pack(
            side="left", padx=(0, 8)
        )
        ttk.Button(header, text="全不选图纸", command=lambda: self.set_all_checked(False)).pack(
            side="left"
        )
        self.clear_button = ttk.Button(header, text="清空图纸", command=self._handle_clear)
        self.clear_button.pack(side="left", padx=(8, 0))
        ttk.Button(header, text="自动列宽", command=self.autofit_columns).pack(side="left", padx=(8, 0))
        self.status_var = tk.StringVar(value="从「文件与输出」页的 JWW 列表读取各文件中的图纸。")
        ttk.Label(header, textvariable=self.status_var).pack(side="left", padx=(16, 0))

        self.source_frame = ttk.Frame(self.frame)
        self.source_frame.grid(row=1, column=0, sticky="w", pady=(0, 6))
        self.source_frame.grid_remove()
        ttk.Label(self.source_frame, text="显示哪页的 DWG：").pack(side="left")
        self._source_radios: dict[str, ttk.Radiobutton] = {}
        self._source_enabled: set[str] = set()
        self._source_var: tk.StringVar | None = None
        self._source_callback: Callable[[], None] | None = None

        host = ttk.Frame(self.frame)
        host.grid(row=2, column=0, sticky="nsew")
        host.columnconfigure(0, weight=1)
        host.rowconfigure(0, weight=1)
        self.text = tk.Text(
            host,
            wrap="none",
            height=12,
            relief="sunken",
            bd=1,
            cursor="arrow",
            font=("Microsoft YaHei", 9),
        )
        self.scroll_y = ttk.Scrollbar(host, orient="vertical", command=self.text.yview)
        self.scroll_x = ttk.Scrollbar(host, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=self.scroll_y.set, xscrollcommand=self.scroll_x.set)
        self.text.grid(row=0, column=0, sticky="nsew")
        self.scroll_y.grid(row=0, column=1, sticky="ns")
        self.scroll_x.grid(row=1, column=0, sticky="ew")
        self.text.bind("<Key>", self._block_keys)
        self._apply_panel_height(self._panel_height)

        self.sash = tk.Frame(
            self.frame,
            height=6,
            bg="#c0c0c0",
            cursor="sb_v_double_arrow",
            relief="raised",
            bd=1,
        )
        self.sash.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self.sash.bind("<Button-1>", self._on_sash_press)
        self.sash.bind("<B1-Motion>", self._on_sash_drag)
        self.sash.bind("<ButtonRelease-1>", self._on_sash_release)

    def _notify_change(self) -> None:
        if self._on_change:
            self._on_change()

    def _block_keys(self, event: tk.Event) -> str | None:
        if event.keysym in {"Up", "Down", "Prior", "Next", "Home", "End", "Left", "Right"}:
            return None
        return "break"

    def _apply_panel_height(self, height: int) -> None:
        clamped = max(MIN_SHEET_PANEL_HEIGHT, min(MAX_SHEET_PANEL_HEIGHT, int(height)))
        self._panel_height = clamped
        line_height = 18
        self.text.configure(height=max(6, clamped // line_height))

    def _clamp_tree_height(self, height: int) -> int:
        return max(MIN_SHEET_TREE_HEIGHT, min(MAX_SHEET_TREE_HEIGHT, int(height)))

    def _apply_tree_height(self, height: int) -> None:
        self._tree_height = self._clamp_tree_height(height)
        for unit in self._units.values():
            tree = unit.get("tree")
            if isinstance(tree, ttk.Treeview):
                tree.configure(height=self._tree_height)

    def _measure_tree_row_pixels(self) -> int:
        for unit in self._units.values():
            tree = unit.get("tree")
            if not isinstance(tree, ttk.Treeview):
                continue
            try:
                children = tree.get_children()
                if children:
                    bbox = tree.bbox(children[0])
                    if bbox and int(bbox[3]) > 8:
                        return int(bbox[3])
            except tk.TclError:
                continue
        return 22

    def _on_sash_press(self, event: tk.Event) -> None:
        self._resize_start_y = int(event.y_root)
        self._resize_start_height = int(self._panel_height)
        self._resize_start_tree_height = int(self._tree_height)
        self._tree_row_pixels = self._measure_tree_row_pixels()

    def _on_sash_drag(self, event: tk.Event) -> None:
        delta = int(event.y_root) - self._resize_start_y
        self._apply_panel_height(self._resize_start_height + delta)
        row_px = max(12, int(self._tree_row_pixels or 22))
        self._apply_tree_height(self._resize_start_tree_height + int(round(delta / row_px)))

    def _on_sash_release(self, _event: tk.Event) -> None:
        self._notify_change()

    def set_reading(self, reading: bool) -> None:
        self._reading = reading
        state = "disabled" if reading else "normal"
        self.read_button.configure(state=state)
        self.clear_button.configure(state=state)
        self._apply_source_radio_states()
        if reading:
            self.status_var.set("正在读取图纸属性...")

    def set_status(self, message: str) -> None:
        self.status_var.set(message)

    def configure_dwg_source_radios(
        self,
        pages: list[tuple[str, str]],
        *,
        variable: tk.StringVar,
        selected: str,
        visible: bool,
        enabled_pages: list[str] | None = None,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        self._source_var = variable
        self._source_callback = on_change
        self._source_enabled = {str(item).strip() for item in (enabled_pages or []) if str(item).strip()}
        if not visible:
            self.source_frame.grid_remove()
            return
        self.source_frame.grid()
        if not self._source_radios:
            for page_id, label in pages:
                radio = ttk.Radiobutton(
                    self.source_frame,
                    text=label,
                    value=page_id,
                    variable=variable,
                    command=self._on_source_radio,
                )
                radio.pack(side="left", padx=(8, 0))
                self._source_radios[page_id] = radio
        self._apply_source_radio_states()
        if selected and str(variable.get() or "") != selected:
            variable.set(selected)

    def _apply_source_radio_states(self) -> None:
        for page_id, radio in self._source_radios.items():
            if self._reading or page_id not in self._source_enabled:
                radio.configure(state="disabled")
            else:
                radio.configure(state="normal")

    def _on_source_radio(self) -> None:
        if self._source_callback:
            self._source_callback()

    def configure_layout(
        self,
        *,
        column_widths: dict[str, int] | None = None,
        panel_height: str | int | None = None,
        tree_height: str | int | None = None,
        panel_scroll: float = 0.0,
        sort_column: str = "index",
        sort_reverse: bool = False,
    ) -> None:
        if column_widths:
            self._column_widths.update(column_widths)
        if panel_height is not None:
            try:
                height = parse_sheet_panel_height(str(panel_height))
            except ValueError:
                height = int(DEFAULT_SHEET_PANEL_HEIGHT)
            self._apply_panel_height(height)
        if tree_height is not None:
            try:
                rows = parse_sheet_tree_height(tree_height)
            except ValueError:
                rows = int(DEFAULT_SHEET_TREE_HEIGHT)
            self._apply_tree_height(rows)
        self._panel_scroll = max(0.0, min(float(panel_scroll or 0.0), 1.0))
        if sort_column:
            self._sort_column = str(sort_column)
        self._sort_reverse = bool(sort_reverse)

    def _data_columns(self) -> tuple[str, ...]:
        return ("index",) + tuple(self._property_tags) + ("a1",)

    def _column_is_suspect(self, sheet: DrawingSheet, column: str) -> bool:
        suspects = {str(tag).strip() for tag in sheet.suspect_tags if str(tag).strip()}
        if not suspects:
            return False
        if stamp_tag_kind(column) == "number" or column == "number" or column in NUMBER_TAGS:
            return bool(suspects.intersection(NUMBER_TAGS) or "图号" in suspects)
        return column in suspects

    def _cell_text(self, value: str, suspect: bool) -> str:
        text = str(value or "")
        if not suspect:
            return text
        if text.startswith(SUSPECT_CELL_PREFIX):
            return text
        return SUSPECT_CELL_PREFIX + (text if text else "（空）")

    def set_property_tags(self, tags: list[str] | tuple[str, ...] | None) -> None:
        names: list[str] = []
        seen: set[str] = set()
        for tag in tags or []:
            name = str(tag or "").strip()
            if not name or name in seen or name in SHEET_TABLE_RESERVED_TITLES:
                continue
            names.append(name)
            seen.add(name)
        if names == list(self._property_tags):
            return
        self._property_tags = names
        if self._units:
            paths = list(self._units.keys())
            saved = self.collect_states()
            self.rebuild(paths, saved)

    def collect_states(self) -> list[SheetFileState]:
        self._capture_ui_state()
        return [self._states[key] for key in self._units]

    def layout_dict(self) -> dict[str, object]:
        self._capture_ui_state()
        return {
            "sheet_table_column_widths": dict(self._column_widths),
            "sheet_panel_height": str(self._panel_height),
            "sheet_tree_height": str(self._tree_height),
            "sheet_panel_scroll": float(self._panel_scroll),
            "sheet_sort_column": self._sort_column,
            "sheet_sort_reverse": bool(self._sort_reverse),
        }

    def rebuild(
        self,
        paths: list[str],
        saved: list[SheetFileState] | None = None,
        *,
        restore_scroll: bool = True,
    ) -> None:
        self._capture_ui_state()
        saved_map: dict[str, SheetFileState] = {}
        for item in saved or []:
            if not item.path:
                continue
            normalized = str(Path(item.path))
            saved_map[normalized] = item
            saved_map[normalized.casefold()] = item
        for unit in self._units.values():
            frame = unit.get("frame")
            if isinstance(frame, tk.Misc):
                try:
                    frame.destroy()
                except tk.TclError:
                    pass
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self._units.clear()
        ordered: dict[str, SheetFileState] = {}
        for path in paths:
            normalized = str(Path(path))
            previous = saved_map.get(normalized) or saved_map.get(normalized.casefold())
            if previous is None:
                previous = SheetFileState(path=normalized, message="尚未读取图纸属性。")
            else:
                previous.path = normalized
            ordered[normalized] = previous
            self._insert_unit(previous)
        self._states = ordered
        self.text.configure(state="disabled")
        if restore_scroll:
            self.text.update_idletasks()
            self.text.yview_moveto(self._panel_scroll)

    def apply_parsed(
        self,
        path: str,
        sheets: list[DrawingSheet],
        message: str,
    ) -> None:
        normalized = str(Path(path))
        previous = self._states.get(normalized)
        saved_sheets = previous.sheets if previous is not None else []
        from jww_to_dwg.sheet_select import restore_checked_state

        restored = restore_checked_state(sheets, saved_sheets)
        state = SheetFileState(
            path=normalized,
            sheets=sort_drawing_sheets(restored, self._sort_column, self._sort_reverse),
            scroll=previous.scroll if previous is not None else 0.0,
            sort_column=self._sort_column,
            sort_reverse=self._sort_reverse,
            message=message,
        )
        attach_source_signature(state)
        self._states[normalized] = state
        unit = self._units.get(normalized)
        if unit is None:
            return
        self._fill_tree(unit, state)

    def set_all_checked(self, checked: bool) -> None:
        for state in self._states.values():
            for sheet in state.sheets:
                sheet.checked = bool(checked)
        for path, unit in self._units.items():
            state = self._states.get(path)
            if state is not None:
                self._fill_tree(unit, state)
        self._notify_change()

    def _handle_clear(self) -> None:
        if self._on_clear is not None:
            self._on_clear()
            return
        self.clear_table()

    def clear_table(self) -> None:
        if self._reading:
            return
        paths = list(self._units.keys())
        self.rebuild(paths, [])
        self.set_status("已清空图纸属性表，请重新读取图纸属性。")
        self._notify_change()

    def _insert_unit(self, state: SheetFileState) -> None:
        unit_frame = ttk.Frame(self.text, padding=(0, 4, 8, 8))
        unit_frame.columnconfigure(0, weight=1)
        ttk.Label(
            unit_frame,
            text=state.path,
            font=("Microsoft YaHei", 9, "bold"),
        ).grid(row=0, column=0, sticky="w", pady=(0, 4))

        table_host = ttk.Frame(unit_frame)
        table_host.grid(row=1, column=0, sticky="nsew")
        table_host.columnconfigure(0, weight=1)
        data_columns = self._data_columns()
        tree = ttk.Treeview(
            table_host,
            columns=data_columns,
            show="tree headings",
            height=self._tree_height,
            selectmode="browse",
        )
        tree_scroll = ttk.Scrollbar(table_host, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=tree_scroll.set)
        tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll.grid(row=0, column=1, sticky="ns")
        tree.tag_configure("even", background="#ffffff")
        tree.tag_configure("odd", background="#eef4fb")
        tree.tag_configure("checked", background="#c8efd0", foreground="#085c2a")
        tree.tag_configure("unchecked", foreground="#8a4b12")
        tree.tag_configure(
            "suspect",
            background="#ffcc33",
            foreground="#7a1200",
            font=self._suspect_font,
        )
        tree.heading(
            "#0",
            text=COLUMN_TITLES["sel"],
            command=lambda path=state.path: self._on_heading(path, "sel"),
            anchor="center",
        )
        tree.column(
            "#0",
            width=self._column_widths.get("sel", DEFAULT_SHEET_COLUMN_WIDTHS["sel"]),
            minwidth=56,
            stretch=False,
            anchor="center",
        )
        for column in data_columns:
            title = COLUMN_TITLES.get(column, column)
            tree.heading(
                column,
                text=title,
                command=lambda col=column, path=state.path: self._on_heading(path, col),
            )
            stretch_name = stamp_tag_kind(column) in {"name", "customer", "project", "subitem"}
            anchor = "w" if stretch_name else "center"
            default_width = DEFAULT_SHEET_COLUMN_WIDTHS.get(
                column,
                240 if stretch_name else DEFAULT_EXTRA_COLUMN_WIDTH,
            )
            tree.column(
                column,
                width=self._column_widths.get(column, default_width),
                minwidth=36,
                stretch=stretch_name,
                anchor=anchor,
            )
        tree.bind("<Button-1>", lambda event, path=state.path: self._on_tree_click(event, path), add="+")
        tree.bind(
            "<ButtonRelease-1>",
            lambda _event, path=state.path: self._capture_column_widths(path),
            add="+",
        )
        total_var = tk.StringVar()
        ttk.Label(unit_frame, textvariable=total_var).grid(row=2, column=0, sticky="w", pady=(4, 0))
        unit = {"frame": unit_frame, "tree": tree, "total_var": total_var}
        self._units[state.path] = unit
        self._fill_tree(unit, state)
        self.text.window_create("end", window=unit_frame)
        self.text.insert("end", "\n")

    def _fill_tree(self, unit: dict[str, object], state: SheetFileState) -> None:
        tree = unit["tree"]
        assert isinstance(tree, ttk.Treeview)
        for item in tree.get_children():
            tree.delete(item)
        sheets = sort_drawing_sheets(state.sheets, state.sort_column, state.sort_reverse)
        state.sheets = sheets
        for row_index, sheet in enumerate(sheets):
            parity = "odd" if row_index % 2 else "even"
            state_tag = "checked" if sheet.checked else "unchecked"
            values = [
                self._cell_text(
                    sheet_column_value(sheet, column),
                    self._column_is_suspect(sheet, column),
                )
                for column in self._data_columns()
            ]
            tags = [parity, state_tag]
            if sheet.suspect_tags:
                tags.insert(0, "suspect")
            tree.insert(
                "",
                "end",
                iid=str(sheet.index),
                text="",
                image=self._check_images[bool(sheet.checked)],
                values=tuple(values),
                tags=tuple(tags),
            )
        tree.configure(height=self._tree_height)
        self._update_total(unit, state)
        if state.scroll:
            tree.yview_moveto(state.scroll)

    def _update_total(self, unit: dict[str, object], state: SheetFileState) -> None:
        total_var = unit["total_var"]
        assert isinstance(total_var, tk.StringVar)
        total_var.set(format_sheet_total_summary(state))

    def _on_heading(self, path: str, column: str) -> None:
        state = self._states.get(path)
        unit = self._units.get(path)
        if state is None or unit is None:
            return
        if column == "sel":
            all_checked = bool(state.sheets) and all(item.checked for item in state.sheets)
            for item in state.sheets:
                item.checked = not all_checked
        else:
            if state.sort_column == column:
                state.sort_reverse = not state.sort_reverse
            else:
                state.sort_column = column
                state.sort_reverse = False
            self._sort_column = state.sort_column
            self._sort_reverse = state.sort_reverse
        self._fill_tree(unit, state)
        self._notify_change()

    def _on_tree_click(self, event: tk.Event, path: str) -> str | None:
        tree = event.widget
        if not isinstance(tree, ttk.Treeview):
            return None
        region = tree.identify_region(event.x, event.y)
        if region not in {"cell", "tree"}:
            return None
        if tree.identify_column(event.x) != "#0":
            return None
        item = tree.identify_row(event.y)
        if not item:
            return None
        state = self._states.get(path)
        if state is None:
            return "break"
        for sheet in state.sheets:
            if str(sheet.index) == str(item):
                sheet.checked = not sheet.checked
                break
        unit = self._units.get(path)
        if unit is not None:
            self._fill_tree(unit, state)
        self._notify_change()
        return "break"

    def _capture_column_widths(self, path: str) -> None:
        unit = self._units.get(path)
        if unit is None:
            return
        tree = unit["tree"]
        if not isinstance(tree, ttk.Treeview):
            return
        try:
            self._column_widths["sel"] = int(tree.column("#0", "width"))
        except (tk.TclError, TypeError, ValueError):
            pass
        for column in self._data_columns():
            try:
                self._column_widths[column] = int(tree.column(column, "width"))
            except (tk.TclError, TypeError, ValueError):
                continue
        self._apply_shared_column_widths()

    def _apply_shared_column_widths(self, *, freeze_stretch: bool = False) -> None:
        for unit in self._units.values():
            other_tree = unit["tree"]
            if not isinstance(other_tree, ttk.Treeview):
                continue
            try:
                options = {"width": int(self._column_widths["sel"])}
                if freeze_stretch:
                    options["stretch"] = False
                other_tree.column("#0", **options)
            except (tk.TclError, TypeError, ValueError, KeyError):
                pass
            for column in self._data_columns():
                try:
                    options = {"width": int(self._column_widths[column])}
                    if freeze_stretch:
                        options["stretch"] = False
                    other_tree.column(column, **options)
                except (tk.TclError, TypeError, ValueError, KeyError):
                    continue

    def _treeview_fonts(self, tree: ttk.Treeview) -> tuple[tkfont.Font, tkfont.Font]:
        style = ttk.Style(tree)

        def resolve(style_name: str, fallback: str) -> tkfont.Font:
            spec = style.lookup(style_name, "font")
            if spec:
                try:
                    return tkfont.Font(font=spec)
                except tk.TclError:
                    pass
            try:
                return tkfont.nametofont(fallback)
            except tk.TclError:
                return tkfont.Font(family="Microsoft YaHei", size=9)

        return resolve("Treeview", "TkDefaultFont"), resolve("Treeview.Heading", "TkHeadingFont")

    def autofit_columns(self) -> None:
        """Widen every column so its heading and cell text are fully visible."""
        sample = None
        for unit in self._units.values():
            tree = unit.get("tree")
            if isinstance(tree, ttk.Treeview):
                sample = tree
                break
        if sample is None:
            return
        cell_font, heading_font = self._treeview_fonts(sample)
        try:
            cjk_font = tkfont.Font(family="Microsoft YaHei", size=9)
        except tk.TclError:
            cjk_font = cell_font
        heading_pad = 28
        cell_pad = 24

        def text_width(text: str, *, heading: bool = False) -> int:
            fonts = (heading_font, cjk_font) if heading else (cell_font, cjk_font)
            pad = heading_pad if heading else cell_pad
            return max(font.measure(text) for font in fonts) + pad

        widths: dict[str, int] = {}
        sel_title = COLUMN_TITLES["sel"]
        widths["sel"] = max(
            text_width(sel_title, heading=True),
            18 + cell_pad,
            int(DEFAULT_SHEET_COLUMN_WIDTHS["sel"]),
        )
        for column in self._data_columns():
            title = COLUMN_TITLES.get(column, column)
            needed = text_width(str(title), heading=True)
            for unit in self._units.values():
                tree = unit.get("tree")
                if not isinstance(tree, ttk.Treeview):
                    continue
                for iid in tree.get_children(""):
                    try:
                        text = tree.set(iid, column)
                    except tk.TclError:
                        text = ""
                    needed = max(needed, text_width(str(text or "")))
            widths[column] = max(36, int(needed))
        self._column_widths.update(widths)
        self._apply_shared_column_widths(freeze_stretch=True)
        self._notify_change()

    def _capture_ui_state(self) -> None:
        try:
            self._panel_scroll = float(self.text.yview()[0])
        except (tk.TclError, TypeError, ValueError):
            self._panel_scroll = 0.0
        for path, unit in self._units.items():
            state = self._states.get(path)
            if state is None:
                continue
            tree = unit["tree"]
            if isinstance(tree, ttk.Treeview):
                try:
                    state.scroll = float(tree.yview()[0])
                except (tk.TclError, TypeError, ValueError):
                    state.scroll = 0.0
