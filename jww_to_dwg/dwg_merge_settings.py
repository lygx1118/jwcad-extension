from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jww_to_dwg.dwg_split_settings import (
    DWG_ENGINE_CAD,
    DWG_ENGINE_ODA,
    DwgSplitSettings,
    build_split_filename,
    normalize_dwg_engine,
    sanitize_filename_part,
)
from jww_to_dwg.titleblock_settings import stamp_tag_kind
from jww_to_dwg.titleblock import UNROTATE_GAP_MM

MERGE_LAYOUT_ROW = "row"
MERGE_LAYOUT_COLUMN = "column"
MERGE_LAYOUT_OPTIONS = (MERGE_LAYOUT_ROW, MERGE_LAYOUT_COLUMN)
DEFAULT_MERGE_FRAMES_PER_LINE = 4
DEFAULT_MERGE_GAP_MM = f"{UNROTATE_GAP_MM:.0f}"
DEFAULT_MERGE_OUTPUT_NAME = "合成.dwg"
MERGE_NAME_FIXED = "fixed"
MERGE_NAME_TAGS = "tags"
MERGE_NAME_LABELS = {
    MERGE_NAME_FIXED: "固定文件名",
    MERGE_NAME_TAGS: "按图签命名（整套图号）",
}
_PAGE_SUFFIX_RE = re.compile(r"^(.*?)([-_./]+)(\d+)$")


def normalize_merge_name_mode(value: str | None) -> str:
    text = str(value or "").strip().casefold()
    if text in {MERGE_NAME_TAGS, "tag", "tags", "split", "naming", "规则"}:
        return MERGE_NAME_TAGS
    return MERGE_NAME_FIXED


def strip_drawing_number_page(text: str) -> str:
    """Drop the trailing page token from a drawing number.

    ``231MH10-H2-5-1`` → ``231MH10-H2-5``. Leaves the value unchanged when there
    is no hyphen/underscore/dot plus a final digit run.
    """
    raw = str(text or "").strip()
    match = _PAGE_SUFFIX_RE.match(raw)
    if match is None:
        return raw
    prefix = match.group(1).strip()
    return prefix if prefix else raw


def _most_common_text(values: list[str]) -> str:
    texts = [str(item or "").strip() for item in values if str(item or "").strip()]
    if not texts:
        return ""
    counts = Counter(texts)
    best_count = max(counts.values())
    for item in texts:
        if counts[item] == best_count:
            return item
    return texts[0]


def values_for_merge_filename(raw_values: dict[str, str], tags: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for tag in tags:
        text = str(raw_values.get(tag, "") or "").strip()
        if stamp_tag_kind(tag) == "number":
            text = strip_drawing_number_page(text)
        result[tag] = text
    return result


def aggregate_merge_naming_values(
    frame_values: list[dict[str, str]],
    tags: list[str],
) -> dict[str, str]:
    result: dict[str, str] = {}
    for tag in tags:
        collected: list[str] = []
        for values in frame_values:
            text = str(values.get(tag, "") or "").strip()
            if stamp_tag_kind(tag) == "number":
                text = strip_drawing_number_page(text)
            if text:
                collected.append(text)
        result[tag] = _most_common_text(collected)
    return result


def build_merge_filename(
    selected_tags: list[str],
    attrib_values: dict[str, str],
    separator: str,
) -> str:
    return build_split_filename(
        selected_tags,
        values_for_merge_filename(attrib_values, selected_tags),
        separator,
        extension=".dwg",
    )


def normalize_merge_layout(value: str | None) -> str:
    text = str(value or "").strip().casefold()
    if text in {"column", "col", "列", "按列", "按列排列"}:
        return MERGE_LAYOUT_COLUMN
    return MERGE_LAYOUT_ROW


def parse_frames_per_line(value: str | int | None) -> int:
    text = str(value if value is not None else DEFAULT_MERGE_FRAMES_PER_LINE).strip()
    if not text:
        raise ValueError("每行或每列图框数量不能为空。")
    try:
        count = int(text)
    except ValueError as exc:
        raise ValueError("每行或每列图框数量必须是整数。") from exc
    if count < 1:
        raise ValueError("每行或每列图框数量至少为 1。")
    return count


def parse_merge_gap(value: str | float | None) -> float:
    text = str(value if value is not None else DEFAULT_MERGE_GAP_MM).strip()
    if not text:
        raise ValueError("图框间距不能为空。")
    try:
        number = float(text)
    except ValueError as exc:
        raise ValueError("图框间距必须是数字（毫米）。") from exc
    if number < 0:
        raise ValueError("图框间距不能为负数。")
    return number


def normalize_merge_output_name(value: str | None) -> str:
    text = sanitize_filename_part(str(value or "").strip())
    if not text:
        text = Path(DEFAULT_MERGE_OUTPUT_NAME).stem
    stem = Path(text).stem or Path(DEFAULT_MERGE_OUTPUT_NAME).stem
    return f"{stem}.dwg"


@dataclass
class DwgMergeSettings:
    layout_mode: str = MERGE_LAYOUT_ROW
    frames_per_line: str = str(DEFAULT_MERGE_FRAMES_PER_LINE)
    gap_mm: str = DEFAULT_MERGE_GAP_MM
    output_dir: str = ""
    output_name: str = DEFAULT_MERGE_OUTPUT_NAME
    name_mode: str = MERGE_NAME_FIXED
    overwrite: bool = False
    merge_after_jww_convert: bool = False
    engine: str = DWG_ENGINE_ODA
    cad_application: str = "AutoCAD"
    write_catalog: bool = True

    def normalized_layout(self) -> str:
        return normalize_merge_layout(self.layout_mode)

    def normalized_engine(self) -> str:
        return normalize_dwg_engine(self.engine)

    def uses_cad_engine(self) -> bool:
        return self.normalized_engine() == DWG_ENGINE_CAD

    def normalized_name_mode(self) -> str:
        return normalize_merge_name_mode(self.name_mode)

    def uses_tag_naming(self) -> bool:
        return self.normalized_name_mode() == MERGE_NAME_TAGS

    def to_dict(self) -> dict[str, Any]:
        return {
            "layout_mode": self.normalized_layout(),
            "frames_per_line": str(self.frames_per_line),
            "gap_mm": str(self.gap_mm),
            "output_dir": str(self.output_dir or "").strip(),
            "output_name": normalize_merge_output_name(self.output_name),
            "name_mode": self.normalized_name_mode(),
            "overwrite": bool(self.overwrite),
            "merge_after_jww_convert": bool(self.merge_after_jww_convert),
            "engine": self.normalized_engine(),
            "cad_application": str(self.cad_application or "AutoCAD").strip() or "AutoCAD",
            "write_catalog": bool(self.write_catalog),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "DwgMergeSettings":
        if not isinstance(data, dict):
            return cls()
        return cls(
            layout_mode=normalize_merge_layout(data.get("layout_mode")),
            frames_per_line=str(data.get("frames_per_line", DEFAULT_MERGE_FRAMES_PER_LINE)),
            gap_mm=str(data.get("gap_mm", DEFAULT_MERGE_GAP_MM)),
            output_dir=str(data.get("output_dir", "") or "").strip(),
            output_name=normalize_merge_output_name(data.get("output_name")),
            name_mode=normalize_merge_name_mode(str(data.get("name_mode", MERGE_NAME_FIXED) or MERGE_NAME_FIXED)),
            overwrite=bool(data.get("overwrite", False)),
            merge_after_jww_convert=bool(data.get("merge_after_jww_convert", False)),
            engine=normalize_dwg_engine(str(data.get("engine", DWG_ENGINE_ODA) or DWG_ENGINE_ODA)),
            cad_application=str(data.get("cad_application", "AutoCAD") or "AutoCAD").strip() or "AutoCAD",
            write_catalog=bool(data.get("write_catalog", True)),
        )


def resolve_merge_output_dir(input_files: list[Path], settings: DwgMergeSettings) -> Path:
    if not input_files:
        raise ValueError("请先添加至少一个 DWG 文件。")
    custom = str(settings.output_dir or "").strip()
    return Path(custom) if custom else input_files[0].parent


def resolve_merge_output_path(
    input_files: list[Path],
    settings: DwgMergeSettings,
    *,
    filename: str | None = None,
) -> Path:
    folder = resolve_merge_output_dir(input_files, settings)
    name = str(filename or "").strip()
    if name:
        return folder / normalize_merge_output_name(name)
    return folder / normalize_merge_output_name(settings.output_name)


def resolve_merge_output_filename(
    settings: DwgMergeSettings,
    *,
    split_settings: DwgSplitSettings | None,
    frame_values: list[dict[str, str]] | None = None,
) -> str:
    if not settings.uses_tag_naming():
        return normalize_merge_output_name(settings.output_name)
    if split_settings is None or not split_settings.selected_naming_tags:
        raise ValueError("按图签命名合成文件时，请先在「文件命名」页勾选至少一个命名标签。")
    aggregated = aggregate_merge_naming_values(
        list(frame_values or []),
        split_settings.selected_naming_tags,
    )
    return build_split_filename(
        split_settings.selected_naming_tags,
        aggregated,
        split_settings.naming_separator,
        extension=".dwg",
    )


def validate_dwg_merge_settings(settings: DwgMergeSettings) -> None:
    parse_frames_per_line(settings.frames_per_line)
    parse_merge_gap(settings.gap_mm)
    normalize_merge_output_name(settings.output_name)
    custom = str(settings.output_dir or "").strip()
    if custom:
        folder = Path(custom)
        if folder.exists() and not folder.is_dir():
            raise ValueError(f"合成输出目录不是文件夹：{folder}")
