from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MODE_TICK45 = "tick45"
MODE_ARROW = "arrow"
MODE_DOT = "dot"

DIMENSION_MODES = {MODE_TICK45, MODE_ARROW, MODE_DOT}

DEFAULT_TICK_LENGTH = "2"
DEFAULT_TICK_WIDTH = "0.5"
DEFAULT_TICK_COLOR = "4"
DEFAULT_ARROW_COLOR = "4"
DEFAULT_ARROW_LENGTH = "3"
DEFAULT_ARROW_ANGLE = "5"
DEFAULT_DOT_DIAMETER = "1"
DEFAULT_DOT_COLOR = "4"
DEFAULT_TEXT_CN = "3"


@dataclass
class DimensionSettings:
    mode: str = MODE_TICK45
    line_ly: str = ""
    line_lc: str = "1"
    line_lt: str = "1"
    point_pt: str = "5"
    tick_length: str = DEFAULT_TICK_LENGTH
    tick_width: str = DEFAULT_TICK_WIDTH
    tick_color: str = DEFAULT_TICK_COLOR
    arrow_color: str = DEFAULT_ARROW_COLOR
    arrow_length: str = DEFAULT_ARROW_LENGTH
    arrow_angle: str = DEFAULT_ARROW_ANGLE
    dot_diameter: str = DEFAULT_DOT_DIAMETER
    dot_color: str = DEFAULT_DOT_COLOR
    force_angular_arrows: bool = False
    rebuild_as_cad: bool = False
    text_cn: str = DEFAULT_TEXT_CN

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "line_ly": self.line_ly,
            "line_lc": self.line_lc,
            "line_lt": self.line_lt,
            "point_pt": self.point_pt,
            "tick_length": self.tick_length,
            "tick_width": self.tick_width,
            "tick_color": self.tick_color,
            "arrow_color": self.arrow_color,
            "arrow_length": self.arrow_length,
            "arrow_angle": self.arrow_angle,
            "dot_diameter": self.dot_diameter,
            "dot_color": self.dot_color,
            "force_angular_arrows": self.force_angular_arrows,
            "rebuild_as_cad": self.rebuild_as_cad,
            "text_cn": self.text_cn,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "DimensionSettings":
        if not isinstance(data, dict):
            return cls()
        mode = str(data.get("mode", "") or "").strip()
        if mode not in DIMENSION_MODES:
            mode = MODE_TICK45
        return cls(
            mode=mode,
            line_ly=str(data.get("line_ly", "") or "").strip(),
            line_lc=str(data.get("line_lc", "") or "").strip(),
            line_lt=str(data.get("line_lt", "") or "").strip(),
            point_pt=str(
                data.get("point_pt", data.get("point_pen_color", "")) or ""
            ).strip(),
            tick_length=str(data.get("tick_length", "") or DEFAULT_TICK_LENGTH),
            tick_width=str(data.get("tick_width", "") or DEFAULT_TICK_WIDTH),
            tick_color=str(data.get("tick_color", "") or DEFAULT_TICK_COLOR),
            arrow_color=str(data.get("arrow_color", "") or DEFAULT_ARROW_COLOR),
            arrow_length=str(data.get("arrow_length", "") or DEFAULT_ARROW_LENGTH),
            arrow_angle=str(data.get("arrow_angle", "") or DEFAULT_ARROW_ANGLE),
            dot_diameter=str(data.get("dot_diameter", "") or DEFAULT_DOT_DIAMETER),
            dot_color=str(data.get("dot_color", "") or DEFAULT_DOT_COLOR),
            force_angular_arrows=bool(data.get("force_angular_arrows", False)),
            rebuild_as_cad=bool(data.get("rebuild_as_cad", False)),
            text_cn=(
                str(data.get("text_cn", "") or "").strip()
                if "text_cn" in data
                else DEFAULT_TEXT_CN
            ),
        )


def parse_tick_length(value: str) -> float:
    text = str(value or "").strip()
    if not text:
        raise ValueError("小短线长度不能为空。")
    length = float(text)
    if length <= 0:
        raise ValueError("小短线长度必须大于 0。")
    return length


def parse_tick_width(value: str) -> float:
    text = str(value or "").strip()
    if not text:
        raise ValueError("小短线线宽不能为空。")
    width = float(text)
    if width < 0:
        raise ValueError("小短线线宽不能为负数。")
    return width


def parse_aci_color(value: str, *, label: str) -> int:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label}不能为空。")
    color = int(text)
    if color < 0 or color > 256:
        raise ValueError(f"{label}必须是 0 到 256 之间的整数。")
    return color


def parse_tick_color(value: str) -> int:
    return parse_aci_color(value, label="小短线颜色")


def parse_arrow_length(value: str) -> float:
    text = str(value or "").strip()
    if not text:
        raise ValueError("箭头长度不能为空。")
    length = float(text)
    if length <= 0:
        raise ValueError("箭头长度必须大于 0。")
    return length


def parse_arrow_angle(value: str) -> float:
    text = str(value or "").strip()
    if not text:
        raise ValueError("箭头角度不能为空。")
    angle = float(text)
    if angle <= 0 or angle >= 80:
        raise ValueError("箭头角度必须大于 0 且小于 80。")
    return angle


def parse_arrow_color(value: str) -> int:
    return parse_aci_color(value, label="箭头颜色")


def parse_dot_diameter(value: str) -> float:
    text = str(value or "").strip()
    if not text:
        raise ValueError("圆点直径不能为空。")
    diameter = float(text)
    if diameter <= 0:
        raise ValueError("圆点直径必须大于 0。")
    return diameter


def parse_dot_color(value: str) -> int:
    return parse_aci_color(value, label="圆点颜色")


def parse_optional_jww_layer(value: str, *, label: str) -> None:
    text = str(value or "").strip()
    if not text:
        return
    layer = int(text)
    if layer < 0 or layer > 15:
        raise ValueError(f"{label}必须是 0 到 15 之间的整数。")


def parse_optional_jww_pen_color(value: str, *, label: str) -> None:
    text = str(value or "").strip()
    if not text:
        return
    color = int(text)
    if color < 1 or color > 9:
        raise ValueError(f"{label}必须是 1 到 9 之间的整数。")


def parse_optional_jww_pen_style(value: str, *, label: str) -> None:
    text = str(value or "").strip()
    if not text:
        return
    style = int(text)
    if style < 1 or style > 9:
        raise ValueError(f"{label}必须是 1 到 9 之间的整数。")



def parse_optional_jww_text_cn(value: str) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.lower().startswith("cn"):
        text = text[2:].strip()
    try:
        slot = int(text)
    except ValueError as exc:
        raise ValueError("尺寸值字号 cn 必须是 1 到 15 之间的整数。") from exc
    if slot < 1 or slot > 15:
        raise ValueError("尺寸值字号 cn 必须是 1 到 15 之间的整数。")
    return slot


def validate_dimension_settings(settings: DimensionSettings) -> None:
    if settings.mode not in DIMENSION_MODES:
        raise ValueError("请选择尺寸标注形式。")
    parse_optional_jww_layer(settings.line_ly, label="尺寸线 ly")
    parse_optional_jww_pen_color(settings.line_lc, label="尺寸线 lc")
    parse_optional_jww_pen_style(settings.line_lt, label="尺寸线 lt")
    parse_optional_jww_pen_color(settings.point_pt, label="pt")
    parse_optional_jww_text_cn(settings.text_cn)
    if settings.force_angular_arrows or settings.mode == MODE_ARROW:
        parse_arrow_color(settings.arrow_color)
        parse_arrow_length(settings.arrow_length)
        parse_arrow_angle(settings.arrow_angle)
    if settings.mode == MODE_DOT:
        parse_dot_diameter(settings.dot_diameter)
        parse_dot_color(settings.dot_color)
        return
    if settings.mode == MODE_TICK45:
        parse_tick_length(settings.tick_length)
        parse_tick_width(settings.tick_width)
        parse_tick_color(settings.tick_color)
