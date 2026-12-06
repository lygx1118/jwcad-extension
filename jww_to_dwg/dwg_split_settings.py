from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_NAMING_SEPARATOR = "-"
DWG_ENGINE_ODA = "oda"
DWG_ENGINE_CAD = "cad"
DWG_ENGINE_LABELS = {
    DWG_ENGINE_ODA: "程序方式（ODA / DXF）",
    DWG_ENGINE_CAD: "CAD 后台（正在运行的 AutoCAD/浩辰）",
}
DWG_OUTPUT_DIRNAME = "Dwg"
DXF_OUTPUT_DIRNAME = "Dxf"
PDF_OUTPUT_DIRNAME = "Pdf"
DWG_SPLIT_OUTPUT_DIRNAME = DWG_OUTPUT_DIRNAME
PDF_SPLIT_OUTPUT_DIRNAME = PDF_OUTPUT_DIRNAME

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WHITESPACE = re.compile(r"\s+")


def output_base_dir_for_jww(jww_path: Path, custom_output: Path | None = None) -> Path:
    return jww_path.parent if custom_output is None else custom_output


def dwg_output_dir_for(base_dir: Path) -> Path:
    if base_dir.name.casefold() == DWG_OUTPUT_DIRNAME.casefold():
        return base_dir
    return base_dir / DWG_OUTPUT_DIRNAME


def dxf_output_dir_for(base_dir: Path) -> Path:
    if base_dir.name.casefold() == DXF_OUTPUT_DIRNAME.casefold():
        return base_dir
    return base_dir / DXF_OUTPUT_DIRNAME


def companion_dxf_path_for_dwg(dwg_path: Path) -> Path | None:
    """Return the sibling DXF in Dxf/ when DWG lives under Dwg/."""
    parent = dwg_path.parent
    if parent.name.casefold() != DWG_OUTPUT_DIRNAME.casefold():
        return None
    candidate = parent.parent / DXF_OUTPUT_DIRNAME / f"{dwg_path.stem}.dxf"
    if candidate.is_file():
        return candidate
    return None


def normalize_dwg_engine(value: str | None) -> str:
    text = str(value or "").strip().lower()
    if text in {DWG_ENGINE_CAD, "cad", "com", "gstarcad", "autocad"}:
        return DWG_ENGINE_CAD
    return DWG_ENGINE_ODA


@dataclass
class DwgSplitSettings:
    all_naming_tags: list[str] = field(default_factory=list)
    selected_naming_tags: list[str] = field(default_factory=list)
    naming_separator: str = DEFAULT_NAMING_SEPARATOR
    overwrite: bool = False
    split_after_jww_convert: bool = False
    engine: str = DWG_ENGINE_ODA
    cad_application: str = "AutoCAD"
    write_catalog: bool = True

    def normalized_engine(self) -> str:
        return normalize_dwg_engine(self.engine)

    def uses_cad_engine(self) -> bool:
        return self.normalized_engine() == DWG_ENGINE_CAD

    def to_dict(self) -> dict[str, Any]:
        return {
            "all_naming_tags": list(self.all_naming_tags),
            "selected_naming_tags": list(self.selected_naming_tags),
            "naming_separator": self.naming_separator,
            "overwrite": bool(self.overwrite),
            "split_after_jww_convert": bool(self.split_after_jww_convert),
            "engine": self.normalized_engine(),
            "cad_application": str(self.cad_application or "AutoCAD").strip() or "AutoCAD",
            "write_catalog": bool(self.write_catalog),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "DwgSplitSettings":
        if not isinstance(data, dict):
            return cls()
        all_tags = [
            str(tag).strip()
            for tag in data.get("all_naming_tags", [])
            if str(tag).strip()
        ]
        selected = [
            str(tag).strip()
            for tag in data.get("selected_naming_tags", [])
            if str(tag).strip()
        ]
        selected = [tag for tag in selected if tag in all_tags]
        if "naming_separator" in data:
            separator = str(data.get("naming_separator", ""))
        else:
            separator = DEFAULT_NAMING_SEPARATOR
        return cls(
            all_naming_tags=all_tags,
            selected_naming_tags=selected,
            naming_separator=separator,
            overwrite=bool(data.get("overwrite", False)),
            split_after_jww_convert=bool(data.get("split_after_jww_convert", False)),
            engine=normalize_dwg_engine(str(data.get("engine", DWG_ENGINE_ODA) or DWG_ENGINE_ODA)),
            cad_application=str(data.get("cad_application", "AutoCAD") or "AutoCAD").strip() or "AutoCAD",
            write_catalog=bool(data.get("write_catalog", True)),
        )


def normalize_naming_tag_order(
    all_tags: list[str] | None,
    selected_tags: list[str] | None,
) -> tuple[list[str], list[str]]:
    normalized_all: list[str] = []
    seen: set[str] = set()
    for tag in all_tags or []:
        text = str(tag).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        normalized_all.append(text)
    normalized_selected: list[str] = []
    selected_seen: set[str] = set()
    for tag in selected_tags or []:
        text = str(tag).strip()
        if not text or text not in seen or text in selected_seen:
            continue
        selected_seen.add(text)
        normalized_selected.append(text)
    return normalized_all, normalized_selected


def sanitize_filename_part(value: str) -> str:
    text = _WHITESPACE.sub(" ", str(value or "").strip())
    text = _INVALID_FILENAME_CHARS.sub("_", text)
    return text.strip(" .")


def build_split_filename(
    selected_tags: list[str],
    attrib_values: dict[str, str],
    separator: str,
    *,
    extension: str = ".dwg",
) -> str:
    if not selected_tags:
        raise ValueError("请至少勾选一个用于命名的图签标签。")
    parts: list[str] = []
    for tag in selected_tags:
        part = sanitize_filename_part(attrib_values.get(tag, ""))
        if part:
            parts.append(part)
    if not parts:
        missing = "、".join(selected_tags)
        raise ValueError(f"图签标签没有可用属性值：{missing}")
    stem = str(separator).join(parts)
    if not stem:
        raise ValueError("命名结果为空，请检查标签属性值或分隔符。")
    ext = str(extension or ".dwg").strip()
    if not ext.startswith("."):
        ext = f".{ext}"
    name = f"{stem}{ext}"
    if _INVALID_FILENAME_CHARS.search(stem):
        raise ValueError(f"命名结果含有非法字符：{name}")
    return name


def validate_dwg_split_settings(settings: DwgSplitSettings) -> None:
    all_tags, selected = normalize_naming_tag_order(
        settings.all_naming_tags,
        settings.selected_naming_tags,
    )
    if not all_tags:
        raise ValueError("请先在「文件命名」页勾选图签标签，或到「套图框设置」页添加 CAD 图框文件后同步标签。")
    if not selected:
        raise ValueError("请至少勾选一个用于拆分文件命名的图签标签。")
    try:
        build_split_filename(
            selected,
            {tag: "示例" for tag in selected},
            settings.naming_separator,
        )
    except ValueError as exc:
        raise ValueError(f"拆分文件命名规则无效：{exc}") from exc
