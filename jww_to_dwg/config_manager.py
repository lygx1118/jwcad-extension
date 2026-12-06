from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any


DEFAULT_CONFIG: dict[str, Any] = {
    "window": {"width": 980, "height": 720, "x": 120, "y": 80},
    "ui": {
        "active_tab": 0,
        "oda_exe": "",
        "oda_version": "ACAD2018",
        "keep_dxf": True,
        "overwrite_same_name": False,
        "hide_oda_ui": False,
        "output_dir": "",
        "same_as_jww": True,
        "convert_name_mode": "source",
    },
    "line_circle_arc": {
        "line_color_mappings": [
            {"jww_color": "1", "cad_color": "4", "line_width": "0.35", "aux_line_width": "0.18"},
            {"jww_color": "2", "cad_color": "7", "line_width": "0.35", "aux_line_width": "0.18"},
            {"jww_color": "3", "cad_color": "3", "line_width": "0.35", "aux_line_width": "0.18"},
            {"jww_color": "4", "cad_color": "2", "line_width": "0.25", "aux_line_width": "0.13"},
            {"jww_color": "5", "cad_color": "6", "line_width": "0.35", "aux_line_width": "0.18"},
            {"jww_color": "6", "cad_color": "5", "line_width": "0.25", "aux_line_width": "0.13"},
            {"jww_color": "7", "cad_color": "4", "line_width": "0.25", "aux_line_width": "0.13"},
            {"jww_color": "8", "cad_color": "1", "line_width": "0.25", "aux_line_width": "0.13"},
            {"jww_color": "9", "cad_color": "9", "line_width": "0.18", "aux_line_width": "0.13"},
        ],
        "point_diameter_mappings": [
            {"jww_color": "1", "diameter": "1"},
            {"jww_color": "2", "diameter": "1"},
            {"jww_color": "3", "diameter": "1"},
            {"jww_color": "4", "diameter": "1"},
            {"jww_color": "5", "diameter": "1"},
            {"jww_color": "6", "diameter": "1"},
            {"jww_color": "7", "diameter": "1"},
            {"jww_color": "8", "diameter": "1"},
            {"jww_color": "9", "diameter": "1"},
        ],
    },
    "text_settings": {
        "style_name": "Standard",
        "shx_font": "romans.shx",
        "use_big_font": True,
        "big_font": "@~!hztxt.shx",
        "skip_layers": "",
        "skip_layers_enabled": False,
        "text_replacements": [],
        "text_mappings": [
            {"font_id": "F1", "jww_height": "1.5", "cad_color": "7", "cad_height": "1.5", "width_ratio": "1"},
            {"font_id": "F2", "jww_height": "2.0", "cad_color": "7", "cad_height": "2.0", "width_ratio": "1"},
            {"font_id": "F3", "jww_height": "2.5", "cad_color": "7", "cad_height": "2.5", "width_ratio": "1"},
            {"font_id": "F4", "jww_height": "3.0", "cad_color": "7", "cad_height": "3.0", "width_ratio": "1"},
            {"font_id": "F5", "jww_height": "3.5", "cad_color": "7", "cad_height": "3.5", "width_ratio": "1"},
            {"font_id": "F6", "jww_height": "4.0", "cad_color": "7", "cad_height": "4.0", "width_ratio": "1"},
            {"font_id": "F7", "jww_height": "5.0", "cad_color": "7", "cad_height": "5.0", "width_ratio": "1"},
            {"font_id": "F8", "jww_height": "6.0", "cad_color": "7", "cad_height": "6.0", "width_ratio": "1"},
            {"font_id": "F9", "jww_height": "8.0", "cad_color": "7", "cad_height": "8.0", "width_ratio": "1"},
            {"font_id": "F10", "jww_height": "10.0", "cad_color": "7", "cad_height": "10.0", "width_ratio": "1"},
            {"font_id": "Free1", "jww_height": "2.5", "cad_color": "7", "cad_height": "2.5", "width_ratio": "1"},
            {"font_id": "Free2", "jww_height": "3.0", "cad_color": "7", "cad_height": "3.0", "width_ratio": "1"},
            {"font_id": "Free3", "jww_height": "3.5", "cad_color": "7", "cad_height": "3.5", "width_ratio": "1"},
            {"font_id": "Free4", "jww_height": "4.0", "cad_color": "7", "cad_height": "4.0", "width_ratio": "1"},
            {"font_id": "Free5", "jww_height": "5.0", "cad_color": "7", "cad_height": "5.0", "width_ratio": "1"},
        ],
    },
    "dimension_settings": {
        "mode": "tick45",
        "line_ly": "",
        "line_lc": "1",
        "line_lt": "1",
        "point_pt": "5",
        "tick_length": "2",
        "tick_width": "0",
        "tick_color": "4",
        "arrow_color": "4",
        "arrow_length": "3",
        "arrow_angle": "5",
        "dot_diameter": "1",
        "dot_color": "4",
        "force_angular_arrows": False,
        "rebuild_as_cad": False,
    },
    "titleblock_settings": {
        "enabled": False,
        "lg": "0",
        "ly": "0",
        "lc": "1",
        "lt": "1",
        "match_tolerance": "2",
        "frame_files": [],
        "all_attrib_tags": [],
        "selected_attrib_tags": [],
        "show_only_selected_attrib_tags": False,
        "range_x": "180",
        "range_y": "70",
        "attrib_fill_mode": "auto",
        "frame_place_mode": "wire_attrib",
        "attrib_tag_styles": {},
        "attrib_table_height": "160",
        "select_by_drawing_props": False,
        "skip_outside_frames": False,
        "sheet_files": [],
        "sheet_table_column_widths": {},
        "sheet_sort_column": "index",
        "sheet_sort_reverse": False,
        "sheet_panel_height": "280",
        "sheet_panel_scroll": 0.0,
        "sheet_tree_height": "8",
        "sheet_table_dwg_page": "split",
    },
    "dwg_split_settings": {
        "all_naming_tags": [],
        "selected_naming_tags": [],
        "naming_separator": "-",
        "overwrite": False,
        "split_after_jww_convert": False,
        "engine": "oda",
        "cad_application": "AutoCAD",
        "write_catalog": True,
    },
    "dwg_merge_settings": {
        "layout_mode": "row",
        "frames_per_line": "4",
        "gap_mm": "10",
        "output_dir": "",
        "output_name": "合成.dwg",
        "name_mode": "fixed",
        "overwrite": False,
        "merge_after_jww_convert": False,
        "engine": "oda",
        "cad_application": "AutoCAD",
        "write_catalog": True,
    },
    "pdf_print_settings": {
        "mode": "single",
        "paper_size": "A3",
        "orientation": "landscape",
        "print_style": "monochrome",
        "print_after_jww_convert": False,
        "overwrite": False,
        "split_first": False,
        "pdf_text_stroke": "细",
        "combined_name_mode": "tags",
        "combined_output_name": "合成.pdf",
    },
    "files": [],
    "split_files": [],
    "merge_files": [],
    "print_files": [],
}


class ConfigManager:
    def __init__(self, config_path: str | Path) -> None:
        self.config_path = Path(config_path)
        self.data: dict[str, Any] = deepcopy(DEFAULT_CONFIG)
        self.load_error: str | None = None
        self.load()

    def load(self) -> None:
        self.load_error = None
        if not self.config_path.is_file():
            return
        try:
            with self.config_path.open("r", encoding="utf-8") as handle:
                loaded = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            self.load_error = (
                f"无法读取配置文件 {self.config_path.name}：{exc}。"
                "本次使用默认设置，不会覆盖原文件。"
            )
            return
        if isinstance(loaded, dict):
            self._merge_dict(self.data, loaded)

    def save(self) -> bool:
        if self.load_error:
            return False
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        with self.config_path.open("w", encoding="utf-8") as handle:
            json.dump(self.data, handle, ensure_ascii=False, indent=2)
        return True

    def _merge_dict(self, base: dict[str, Any], incoming: dict[str, Any]) -> None:
        for key, value in incoming.items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                self._merge_dict(base[key], value)
            else:
                base[key] = value
