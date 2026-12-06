"""Shared naming for converted / split / merged DWG and PDF outputs.

Two drawing-number forms:
- sheet: one drawing per file, keep the full number (``136C-8H-5-6``)
- suite: many drawings in one file, drop the last segment (``136C-8H-5``)
"""

from __future__ import annotations

import re
from pathlib import Path

from jww_to_dwg.dwg_merge_settings import values_for_merge_filename
from jww_to_dwg.dwg_split_settings import DEFAULT_NAMING_SEPARATOR, build_split_filename
from jww_to_dwg.titleblock_settings import stamp_tag_kind

_HAS_CJK = re.compile(r"[\u3400-\u9fff]")

SAMPLE_SHEET_NUMBER = "136C-8H-5-6"
SAMPLE_SUITE_NUMBER = "136C-8H-5"
SAMPLE_REVISION = "A"
SAMPLE_SOURCE_STEM = "00"

NAMING_CASE_CONVERT = "convert"
NAMING_CASE_SPLIT = "split"
NAMING_CASE_MERGE = "merge"
NAMING_CASE_PDF_SINGLE = "pdf_single"
NAMING_CASE_PDF_COMBINED = "pdf_combined"


def sample_sheet_values(tags: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for tag in tags:
        name = str(tag or "").strip()
        if not name:
            continue
        kind = stamp_tag_kind(name)
        if kind == "number":
            values[name] = SAMPLE_SHEET_NUMBER
        elif kind == "revision":
            values[name] = SAMPLE_REVISION
        else:
            values[name] = name
    return values


def sample_suite_values(tags: list[str]) -> dict[str, str]:
    return values_for_merge_filename(sample_sheet_values(tags), tags)


def preview_named_file(
    tags: list[str],
    separator: str,
    *,
    suite: bool,
    extension: str,
) -> str:
    selected = [str(tag).strip() for tag in tags if str(tag).strip()]
    if not selected:
        return "（请勾选至少一个用于命名的标签）"
    values = sample_suite_values(selected) if suite else sample_sheet_values(selected)
    try:
        return build_split_filename(
            selected,
            values,
            separator if separator is not None else DEFAULT_NAMING_SEPARATOR,
            extension=extension,
        )
    except ValueError as exc:
        return f"（{exc}）"


def drawing_number_from_named_stem(
    stem: str,
    tags: list[str] | None,
    separator: str,
) -> str:
    """Pick the sheet drawing number out of a tagged filename stem.

    Example: ``中冶北方正门钢结构_11J3-H2-2-2`` with tags 图名/图号 and ``_``
    → ``11J3-H2-2-2``.
    """
    text = str(stem or "").strip()
    if not text:
        return ""
    if "_" in text:
        last = text.rsplit("_", 1)[-1].strip()
        if _looks_like_drawing_number(last):
            return last
    selected = [str(tag).strip() for tag in (tags or []) if str(tag).strip()]
    sep = DEFAULT_NAMING_SEPARATOR if separator is None else str(separator)
    number_indexes = [
        index for index, tag in enumerate(selected) if stamp_tag_kind(tag) == "number"
    ]
    if selected and number_indexes and sep:
        number_i = number_indexes[0]
        if sep in text:
            parts = text.split(sep)
            extra = len(parts) - len(selected)
            if extra >= 0:
                chunks: list[str] = []
                cursor = 0
                leftover = extra
                for index, _tag in enumerate(selected):
                    take = 1 + leftover if index == number_i else 1
                    leftover = 0 if index == number_i else leftover
                    chunks.append(sep.join(parts[cursor : cursor + take]))
                    cursor += take
                parsed = str(chunks[number_i] or "").strip() if cursor == len(parts) else ""
                if parsed and not _HAS_CJK.search(parsed):
                    return parsed
        elif len(selected) == 1:
            return text
    if _looks_like_drawing_number(text):
        return text
    return ""


def _looks_like_drawing_number(text: str) -> bool:
    value = str(text or "").strip()
    if not value or _HAS_CJK.search(value):
        return False
    return "-" in value and any(ch.isdigit() for ch in value)


def numbered_copy_stem(stem: str, index: int) -> str:
    """Same-name copy: ``合成-(1)``, not ``合成-1`` / ``合成-01``."""
    return f"{stem}-({int(index)})"


def numbered_copy_name(filename: str, index: int, *, default_suffix: str = "") -> str:
    path = Path(filename)
    suffix = path.suffix or default_suffix
    return f"{numbered_copy_stem(path.stem or filename, index)}{suffix}"


def describe_overwrite_results(filename: str) -> str:
    """Explain overwrite vs numbered suffix for the same intended name."""
    text = str(filename or "").strip()
    if not text or text.startswith("（"):
        return f"示例：{text}" if text else "示例：（请先确定文件名）"
    return (
        f"覆盖同名：{text}（目录里已有则直接覆盖）；"
        f"不覆盖同名：已有 {text} 时写成 {numbered_copy_name(text, 1)}"
    )
