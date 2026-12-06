from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any


DEFAULT_LG = "0"
DEFAULT_LY = "0"
DEFAULT_LC = "1"
DEFAULT_LT = "1"
DEFAULT_PN = ""
DEFAULT_MATCH_TOLERANCE = "2"
DEFAULT_ATTRIB_TEXT_TOLERANCE = "8"
DEFAULT_RANGE_X = "180"
DEFAULT_RANGE_Y = "70"
DEFAULT_STAMP_WIDTH = "250"
DEFAULT_STAMP_HEIGHT = "180"
DEFAULT_ATTRIB_FILL_MODE = "auto"
FRAME_PLACE_MODE_ATTRIB = "attrib"
FRAME_PLACE_MODE_ANCHOR = "anchor_text"
FRAME_PLACE_MODE_WIRE = "wire_attrib"
FRAME_PLACE_MODE_PLAIN = "plain_text"
DEFAULT_FRAME_PLACE_MODE = FRAME_PLACE_MODE_WIRE
STAMP_SOURCE_JWW = "jww"
STAMP_SOURCE_DWG = "dwg"
DEFAULT_STAMP_SOURCE_MODE = STAMP_SOURCE_JWW
DEFAULT_PLAIN_STAMP_TAGS = [
    "客户名称",
    "项目名称",
    "子项名称",
    "图名",
    "图号",
    "比例",
    "日期",
    "版本号",
]
DEFAULT_ATTRIB_TABLE_HEIGHT = "160"
MIN_ATTRIB_TABLE_HEIGHT = 80
MAX_ATTRIB_TABLE_HEIGHT = 480
MIN_ATTRIB_HEIGHT = 0.1
MIN_ATTRIB_WIDTH_FACTOR = 0.01
MAX_ATTRIB_WIDTH_FACTOR = 10.0


@dataclass
class TagAnchor:
    x: str = ""
    y: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"x": self.x, "y": self.y}

    @classmethod
    def from_dict(cls, data: Any) -> "TagAnchor":
        if not isinstance(data, dict):
            return cls()
        return cls(
            x=str(data.get("x", "") or ""),
            y=str(data.get("y", "") or ""),
        )


@dataclass
class WireLink:
    """Manual tag→representative stamp text (index for UI; x/y for conversion)."""

    index: str = ""
    text: str = ""
    x: str = ""
    y: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"index": self.index, "text": self.text, "x": self.x, "y": self.y}

    @classmethod
    def from_dict(cls, data: Any) -> "WireLink":
        if not isinstance(data, dict):
            return cls()
        return cls(
            index=str(data.get("index", "") or ""),
            text=str(data.get("text", "") or ""),
            x=str(data.get("x", "") or ""),
            y=str(data.get("y", "") or ""),
        )


@dataclass(frozen=True)
class WireTarget:
    index: int | None
    text: str
    x: float | None
    y: float | None


_SERIAL_SPLIT_RE = re.compile(r"[-_./\s]+")
_DIGIT_RUN_RE = re.compile(r"\d+")
_REVISION_TEXT_RE = re.compile(r"^[A-Za-z]$|^\d{1,2}$")
_SCALE_TEXT_RE = re.compile(r"^\d+\s*[:：]\s*\d+$")
_DATE_DOT_RE = re.compile(r"^(\d{4})\.(\d{1,2})(?:\.(\d{1,2}))?$")
_DATE_CN_RE = re.compile(r"^(\d{4})年(\d{1,2})月(?:(\d{1,2})日?)?$")
_DRAWING_NUMBER_RE = re.compile(r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+$")
_DRAWING_NUMBER_PART_RE = re.compile(r"^[A-Za-z0-9]+$")
_NAME_HINTS = ("图", "目录", "平面", "剖面", "立面", "大样", "系统", "布置", "索引")
FORMAT_DISTANCE_MM = 45.0
NAME_HINT_PENALTY_MM = 12.0
LAYOUT_MIN_GAP_MM = 8.0
LAYOUT_MIN_QUALITY = 2.0


def stamp_field_tokens(text: str) -> list[str]:
    return [part for part in _SERIAL_SPLIT_RE.split(str(text or "").strip()) if part]


def stamp_serial_prefix(text: str) -> tuple[str, ...] | None:
    parts = stamp_field_tokens(text)
    if len(parts) >= 2 and parts[-1].isdigit():
        return tuple(parts[:-1])
    return None


def stamp_text_shape(text: str) -> str:
    return _DIGIT_RUN_RE.sub("#", str(text or "").strip())


def stamp_text_format_score(sample: str, candidate: str) -> float:
    """Lower is better. Exact, serial-prefix, and digit-shape matches score closer."""
    sample_text = str(sample or "").strip()
    candidate_text = str(candidate or "").strip()
    if sample_text == candidate_text:
        return 0.0
    sample_prefix = stamp_serial_prefix(sample_text)
    candidate_prefix = stamp_serial_prefix(candidate_text)
    if sample_prefix and sample_prefix == candidate_prefix:
        return 0.12
    if sample_text and candidate_text and stamp_text_shape(sample_text) == stamp_text_shape(candidate_text):
        return 0.28
    return 1.0


def stamp_tag_kind(tag: str) -> str:
    name = str(tag or "").strip()
    if name in ("版本号", "版本", "版次", "修订"):
        return "revision"
    if name in ("比例", "作图比例", "缩尺", "绘图比例"):
        return "scale"
    if name in ("日期", "出图日期", "编制日期"):
        return "date"
    if name in ("图号", "图纸编号", "编号"):
        return "number"
    if name in ("图纸名称", "图名"):
        return "name"
    if name in ("客户名称", "客户", "建设单位"):
        return "customer"
    if name in ("项目名称", "工程名称", "项目"):
        return "project"
    if name in ("子项名称", "子项"):
        return "subitem"
    return "other"


FILE_IDENTITY_KINDS = ("customer", "project", "subitem")


@dataclass(frozen=True)
class FileStampHints:
    """Same-JWW majority for identity fields and drawing-number prefix."""

    by_kind: dict[str, str] = field(default_factory=dict)
    number_prefix: tuple[str, ...] | None = None

    def empty(self) -> bool:
        return not self.by_kind and self.number_prefix is None


def looks_like_revision_text(text: str) -> bool:
    """A–Z or 1–99, as Ying's 版本号."""
    return _REVISION_TEXT_RE.fullmatch(str(text or "").strip()) is not None


def looks_like_scale_text(text: str) -> bool:
    """Only 1:1, 1:100 and the same digit:digit form."""
    content = re.sub(r"\s+", "", str(text or "").strip())
    return _SCALE_TEXT_RE.fullmatch(content) is not None


def _valid_stamp_ymd(year: str, month: str, day: str | None) -> bool:
    try:
        year_n = int(year)
        month_n = int(month)
        day_n = int(day) if day else 1
    except (TypeError, ValueError):
        return False
    return 1990 <= year_n <= 2099 and 1 <= month_n <= 12 and 1 <= day_n <= 31


def looks_like_date_text(text: str) -> bool:
    """Year.month like 2026.05, or 2026年5月."""
    content = re.sub(r"\s+", "", str(text or "").strip())
    for pattern in (_DATE_DOT_RE, _DATE_CN_RE):
        match = pattern.fullmatch(content)
        if match and _valid_stamp_ymd(match.group(1), match.group(2), match.group(3)):
            return True
    return False


def looks_like_drawing_number_text(text: str) -> bool:
    """Hyphen-joined parts with digits; letters+digits is the usual 图号."""
    content = str(text or "").strip()
    if not content or _has_cjk(content):
        return False
    if looks_like_date_text(content) or looks_like_scale_text(content) or looks_like_revision_text(content):
        return False
    parts = [part for part in content.split("-") if part]
    if len(parts) < 2 or not all(_DRAWING_NUMBER_PART_RE.fullmatch(part) for part in parts):
        return False
    has_digit = any(char.isdigit() for char in content)
    has_letter = any(char.isalpha() for char in content)
    return has_digit and (has_letter or len(parts) >= 3)


def stamp_text_allowed_for_tag(
    tag: str,
    text: str,
    *,
    number_prefix: tuple[str, ...] | None = None,
) -> bool:
    """Reject stamp text that cannot be this wired field."""
    content = str(text or "").strip()
    if not content:
        return False
    kind = stamp_tag_kind(tag)
    if kind == "revision":
        return looks_like_revision_text(content)
    if kind == "scale":
        return looks_like_scale_text(content)
    if kind == "date":
        return looks_like_date_text(content)
    if kind == "number":
        if not looks_like_drawing_number_text(content):
            return False
        if number_prefix is None:
            return True
        return stamp_serial_prefix(content) == number_prefix
    if looks_like_revision_text(content) or looks_like_scale_text(content) or looks_like_date_text(content):
        return False
    if kind == "name" and looks_like_drawing_number_text(content):
        return False
    return True


def stamp_tag_hint_penalty(tag: str, text: str) -> float:
    if stamp_tag_kind(tag) != "name":
        return 0.0
    content = str(text or "").strip()
    if any(hint in content for hint in _NAME_HINTS):
        return 0.0
    return NAME_HINT_PENALTY_MM


def _stamp_item_xy(item: dict[str, Any]) -> tuple[float, float] | None:
    try:
        return (float(item.get("local_x")), float(item.get("local_y")))
    except (TypeError, ValueError):
        return None


def _stamp_item_layout_xy(item: dict[str, Any]) -> tuple[float, float] | None:
    """Bottom-left of the text baseline in stamp-local mm. Falls back to center."""
    try:
        left = item.get("local_left")
        bottom = item.get("local_bottom")
        if left is not None and str(left).strip() != "" and bottom is not None and str(bottom).strip() != "":
            return (float(left), float(bottom))
    except (TypeError, ValueError):
        pass
    return _stamp_item_xy(item)


def stamp_text_signature(
    items: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    *,
    step: float = 2.0,
) -> tuple[int, tuple[tuple[int, int], ...]]:
    """Relative layout of stamp TEXT. Ignores whole-group translation vs the frame."""
    points: list[tuple[float, float]] = []
    for item in items:
        point = _stamp_item_layout_xy(item)
        if point is None:
            continue
        points.append(point)
    count = len(points)
    if count == 0:
        return (0, ())
    min_x = min(x for x, _y in points)
    min_y = min(y for _x, y in points)
    pitch = max(float(step), 0.5)
    cells = tuple(
        sorted(
            (
                int(round((x - min_x) / pitch)),
                int(round((y - min_y) / pitch)),
            )
            for x, y in points
        )
    )
    return (count, cells)


def _group_indices_by_gaps(
    values: list[float],
    min_gap: float,
    *,
    split_ratio: float = 0.4,
) -> list[list[int]]:
    order = sorted(range(len(values)), key=lambda index: values[index])
    if len(order) <= 1:
        return [order]
    gaps = [(values[order[index + 1]] - values[order[index]], index) for index in range(len(order) - 1)]
    max_gap = max(gap for gap, _pos in gaps)
    if max_gap < min_gap:
        return [order]
    # Split only on gaps comparable to the largest one. A short 图名 sits a few
    # millimetres left of 项目/子项; that must not become a third column when the
    # real split is the ~70 mm gap between left and right stamp cells.
    split_after = {
        pos
        for gap, pos in gaps
        if gap >= min_gap and gap >= max_gap * split_ratio
    }
    groups: list[list[int]] = []
    current = [order[0]]
    for index in range(len(order) - 1):
        if index in split_after:
            groups.append(current)
            current = [order[index + 1]]
        else:
            current.append(order[index + 1])
    groups.append(current)
    return groups


def _cluster_quality(values: list[float], groups: list[list[int]]) -> float:
    if len(groups) < 2:
        return 0.0
    means: list[float] = []
    spreads: list[float] = []
    for group in groups:
        points = [values[index] for index in group]
        means.append(sum(points) / len(points))
        spreads.append(max(points) - min(points))
    within = max(max(spreads), 0.75)
    means.sort()
    between = min(means[index + 1] - means[index] for index in range(len(means) - 1))
    return between / within


@dataclass(frozen=True)
class StampTextLayout:
    axis: str
    centers: tuple[float, ...]

    @property
    def groups(self) -> int:
        return len(self.centers)


def detect_stamp_text_layout(items: list[dict[str, Any]]) -> StampTextLayout | None:
    """Detect column-wise or row-wise grouping of stamp texts."""
    coords = [_stamp_item_xy(item) for item in items]
    points = [point for point in coords if point is not None]
    if len(points) < 4:
        return None
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    groups_x = _group_indices_by_gaps(xs, LAYOUT_MIN_GAP_MM)
    groups_y = _group_indices_by_gaps(ys, LAYOUT_MIN_GAP_MM)
    quality_x = _cluster_quality(xs, groups_x)
    quality_y = _cluster_quality(ys, groups_y)
    if quality_x < LAYOUT_MIN_QUALITY and quality_y < LAYOUT_MIN_QUALITY:
        return None
    if quality_x >= quality_y:
        centers = tuple(
            sorted(sum(xs[index] for index in group) / len(group) for group in groups_x)
        )
        return StampTextLayout(axis="x", centers=centers)
    centers = tuple(
        sorted(
            (sum(ys[index] for index in group) / len(group) for group in groups_y),
            reverse=True,
        )
    )
    return StampTextLayout(axis="y", centers=centers)


def stamp_layout_cluster(item: dict[str, Any], layout: StampTextLayout) -> int | None:
    point = _stamp_item_xy(item)
    if point is None or not layout.centers:
        return None
    value = point[0] if layout.axis == "x" else point[1]
    return min(range(len(layout.centers)), key=lambda index: abs(value - layout.centers[index]))


def stamp_layout_slot_indexes(
    items: list[dict[str, Any]],
    layout: StampTextLayout,
) -> list[int]:
    """Item indexes in layout order: columns left→right, each top→bottom; or rows top→bottom, each left→right."""
    keyed: list[tuple[float, float, float, int]] = []
    for index, item in enumerate(items):
        point = _stamp_item_xy(item)
        cluster = stamp_layout_cluster(item, layout)
        if point is None or cluster is None:
            continue
        if layout.axis == "x":
            keyed.append((float(cluster), -point[1], point[0], index))
        else:
            keyed.append((float(cluster), point[0], -point[1], index))
    keyed.sort()
    return [row[3] for row in keyed]


def describe_stamp_text_layout(layout: StampTextLayout | None, count: int) -> str:
    if layout is None:
        return f"图签文字 {count} 条，未检出稳定行列，改按相对位置与格式配对。"
    if layout.axis == "x":
        return (
            f"图签文字 {count} 条，按 {layout.groups} 列配对（左→右，列内上→下）。"
        )
    return f"图签文字 {count} 条，按 {layout.groups} 行配对（上→下，行内左→右）。"


def stamp_layout_brief(layout: StampTextLayout | None) -> str:
    if layout is None:
        return "未检出稳定行列"
    if layout.axis == "x":
        return f"{layout.groups} 列"
    return f"{layout.groups} 行"


def _stamp_item_center_x(item: dict[str, Any]) -> float | None:
    point = _stamp_item_layout_xy(item)
    return None if point is None else point[0]


def _split_two_columns(values: list[float], min_gap: float) -> list[list[int]]:
    """One gutter: keep the right stack (图号/比例/日期) compact, long left titles together."""
    order = sorted(range(len(values)), key=lambda index: values[index])
    if len(order) <= 1:
        return [order]
    best: tuple[tuple[float, float, int], int] | None = None
    for pos in range(len(order) - 1):
        gap = values[order[pos + 1]] - values[order[pos]]
        if gap < min_gap:
            continue
        right = [values[order[index]] for index in range(pos + 1, len(order))]
        right_span = max(right) - min(right)
        score = (-right_span, gap, pos)
        if best is None or score > best[0]:
            best = (score, pos)
    if best is None:
        return [order]
    pos = best[1]
    return [order[: pos + 1], order[pos + 1 :]]


def stamp_grid_slots(items: list[dict[str, Any]]) -> list[tuple[int, int] | None]:
    """Two columns by the stamp gutter; row is top→bottom order inside that column."""
    coords = [_stamp_item_layout_xy(item) for item in items]
    slots: list[tuple[int, int] | None] = [None] * len(items)
    usable = [
        index
        for index, point in enumerate(coords)
        if point is not None and not _is_catalog_stamp_label(items[index])
    ]
    if not usable:
        return slots
    xs = [coords[index][0] for index in usable]
    for column, group in enumerate(_split_two_columns(xs, LAYOUT_MIN_GAP_MM)):
        members = [usable[local] for local in group]
        members.sort(key=lambda index: (-coords[index][1], coords[index][0], index))
        for row, item_index in enumerate(members):
            slots[item_index] = (column, row)
    return slots


def format_stamp_grid_slot(slot: tuple[int, int]) -> str:
    column, row = slot
    return f"第{column + 1}列第{row + 1}行"


def _is_catalog_stamp_label(item: dict[str, Any] | str) -> bool:
    text = _stamp_item_content(item) if isinstance(item, dict) else " ".join(str(item or "").split())
    return text in {"图纸目录", "图纸目錄", "目录", "目錄"}


_STAMP_H_CLEAR_MM = 12.0
_STAMP_V_CLEAR_MM = 6.0
_ROLE_DIR_CN = {"left": "左侧", "right": "右侧", "above": "上侧", "below": "下侧"}


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in str(text or ""))


def assign_stamp_field_roles(items: list[dict[str, Any]]) -> dict[str, int]:
    """Map 图号/图名/日期/版本/比例/客户/项目/子项 to item indexes."""
    roles: dict[str, int] = {}
    used: set[int] = set()

    def take(role: str, index: int) -> None:
        if role not in roles and index not in used:
            roles[role] = index
            used.add(index)

    points = [
        (index, _stamp_item_layout_xy(item))
        for index, item in enumerate(items)
        if _stamp_item_layout_xy(item) is not None and not _is_catalog_stamp_label(item)
    ]
    inliers: set[int] | None = None
    if len(points) >= 4:
        mid_y = _median([point[1][1] for point in points])
        inliers = {index for index, point in points if abs(point[1] - mid_y) <= 50.0}
        for index in range(len(items)):
            if index not in inliers:
                used.add(index)

    for index, item in enumerate(items):
        if _is_catalog_stamp_label(item):
            used.add(index)
            continue
        text = _stamp_item_content(item)
        if looks_like_scale_text(text):
            take("比例", index)
        elif looks_like_date_text(text):
            take("日期", index)
        elif looks_like_revision_text(text):
            take("版本", index)
        elif looks_like_drawing_number_text(text):
            take("图号", index)
    for index, item in enumerate(items):
        if index in used:
            continue
        text = _stamp_item_content(item)
        if any(hint in text for hint in _NAME_HINTS) and "目录" not in text:
            take("图名", index)
    rest = [
        index
        for index in range(len(items))
        if index not in used and _stamp_item_layout_xy(items[index]) is not None
    ]
    rest_texts = [(index, _stamp_item_content(items[index])) for index in rest]
    for index, short in rest_texts:
        for other, long in rest_texts:
            if index == other:
                continue
            if long.startswith(short) and len(long) >= len(short) + 4:
                take("客户", index)
                take("项目", other)
    leftover = [
        index
        for index in rest
        if index not in used
    ]
    leftover.sort(
        key=lambda index: (
            -(_stamp_item_layout_xy(items[index]) or (0.0, 0.0))[1],
            (_stamp_item_layout_xy(items[index]) or (0.0, 0.0))[0],
        )
    )
    for index in leftover:
        for role in ("客户", "项目", "子项", "图名"):
            if role not in roles:
                take(role, index)
                break
    return roles


def _stamp_h_dir(first: dict[str, Any], second: dict[str, Any]) -> str:
    left = _stamp_item_layout_xy(first)
    right = _stamp_item_layout_xy(second)
    if left is None or right is None:
        return ""
    if left[0] < right[0] - _STAMP_H_CLEAR_MM:
        return "left"
    if left[0] > right[0] + _STAMP_H_CLEAR_MM:
        return "right"
    return ""


def _stamp_v_dir(first: dict[str, Any], second: dict[str, Any]) -> str:
    top = _stamp_item_layout_xy(first)
    bottom = _stamp_item_layout_xy(second)
    if top is None or bottom is None:
        return ""
    if top[1] > bottom[1] + _STAMP_V_CLEAR_MM:
        return "above"
    if top[1] < bottom[1] - _STAMP_V_CLEAR_MM:
        return "below"
    return ""


def _stamp_role_is_bottom_right(index: int, items: list[dict[str, Any]]) -> bool:
    point = _stamp_item_layout_xy(items[index])
    points = [
        _stamp_item_layout_xy(item)
        for item in items
        if not _is_catalog_stamp_label(item) and _stamp_item_layout_xy(item) is not None
    ]
    if point is None or not points:
        return False
    if len(points) >= 4:
        mid_y = _median([item[1] for item in points])
        points = [item for item in points if abs(item[1] - mid_y) <= 50.0]
        if not points:
            return False
    xs = [item[0] for item in points]
    ys = [item[1] for item in points]
    span_x = max(max(xs) - min(xs), 1.0)
    span_y = max(max(ys) - min(ys), 1.0)
    return point[0] >= max(xs) - 0.35 * span_x and point[1] <= min(ys) + 0.35 * span_y


_CANONICAL_STAMP_RELATIONS = (
    ("图号", "right", "图名"),
    ("图号", "right", "客户"),
    ("图号", "right", "项目"),
    ("图号", "above", "日期"),
    ("比例", "above", "日期"),
    ("日期", "above", "版本"),
    ("版本", "right", "图名"),
    ("客户", "above", "项目"),
    ("项目", "above", "图名"),
    ("子项", "above", "图名"),
)


def collect_stamp_role_relations(
    items: list[dict[str, Any]], roles: dict[str, int]
) -> list[tuple[str, str, str]]:
    relations: list[tuple[str, str, str]] = []
    for role_a, direction, role_b in _CANONICAL_STAMP_RELATIONS:
        if role_a not in roles or role_b not in roles:
            continue
        first, second = items[roles[role_a]], items[roles[role_b]]
        actual = (
            _stamp_h_dir(first, second)
            if direction in {"left", "right"}
            else _stamp_v_dir(first, second)
        )
        if actual == direction:
            relations.append((role_a, direction, role_b))
    return relations


def compare_stamp_field_relations(
    ref_items: list[dict[str, Any]], other_items: list[dict[str, Any]]
) -> list[str]:
    """Keep 图号右-of-图名, 图号上-of-日期, 版本右下角, etc. Ignore tiny in-cell shifts."""
    ref_roles = assign_stamp_field_roles(ref_items)
    other_roles = assign_stamp_field_roles(other_items)
    notes: list[str] = []
    for role_a, direction, role_b in collect_stamp_role_relations(ref_items, ref_roles):
        if role_a not in other_roles or role_b not in other_roles:
            continue
        first, second = other_items[other_roles[role_a]], other_items[other_roles[role_b]]
        actual = (
            _stamp_h_dir(first, second)
            if direction in {"left", "right"}
            else _stamp_v_dir(first, second)
        )
        if actual == direction:
            continue
        expected = _ROLE_DIR_CN[direction]
        got = _ROLE_DIR_CN.get(actual, "同一侧")
        notes.append(f"{role_a}应在{role_b}的{expected}，本张为{got}")
    ref_rev = ref_roles.get("版本")
    other_rev = other_roles.get("版本")
    if (
        ref_rev is not None
        and other_rev is not None
        and _stamp_role_is_bottom_right(ref_rev, ref_items)
        and not _stamp_role_is_bottom_right(other_rev, other_items)
    ):
        notes.append("版本号应在文字群右下角，本张不在右下角")
    return notes[:_STAMP_DIFF_ITEM_LIMIT]


def _relation_gap(values: list[float], *, floor: float) -> float:
    ordered = sorted(values)
    if len(ordered) < 2:
        return floor
    gaps = [ordered[index + 1] - ordered[index] for index in range(len(ordered) - 1)]
    wide = max(gaps)
    return max(floor, wide * 0.3)


def _signed_relation(first: float, second: float, gap: float) -> int:
    if first < second - gap:
        return -1
    if first > second + gap:
        return 1
    return 0


def stamp_relation_flips(
    ref_items: list[dict[str, Any]],
    other_items: list[dict[str, Any]],
    pairs: list[tuple[int, int]],
) -> list[tuple[int, int, tuple[int, int], tuple[int, int]]]:
    """Fields whose left/right or above/below order, using text bottom-left, reversed."""
    if len(pairs) < 2:
        return []
    ref_xy = [_stamp_item_layout_xy(ref_items[index]) for index, _other in pairs]
    other_xy = [_stamp_item_layout_xy(other_items[other]) for _ref, other in pairs]
    ref_x = [None if point is None else point[0] for point in ref_xy]
    other_x = [None if point is None else point[0] for point in other_xy]
    ref_y = [None if point is None else point[1] for point in ref_xy]
    other_y = [None if point is None else point[1] for point in other_xy]
    x_gap = _relation_gap([value for value in ref_x if value is not None], floor=LAYOUT_MIN_GAP_MM)
    y_gap = _relation_gap([value for value in ref_y if value is not None], floor=LAYOUT_MIN_GAP_MM)
    ref_map = _stamp_grid_slot_map(ref_items, [index for index, _other in pairs])
    other_map = _stamp_grid_slot_map(other_items, [other for _index, other in pairs])
    flipped: list[tuple[int, int, tuple[int, int], tuple[int, int]]] = []
    for left, (ref_index, other_index) in enumerate(pairs):
        rx, ry = ref_x[left], ref_y[left]
        ox, oy = other_x[left], other_y[left]
        if rx is None or ry is None or ox is None or oy is None:
            continue
        reversed_h = False
        reversed_v = False
        for right in range(len(pairs)):
            if left == right:
                continue
            other_rx, other_ry = ref_x[right], ref_y[right]
            other_ox, other_oy = other_x[right], other_y[right]
            if None in (other_rx, other_ry, other_ox, other_oy):
                continue
            ref_h = _signed_relation(rx, other_rx, x_gap)
            other_h = _signed_relation(ox, other_ox, x_gap)
            ref_v = _signed_relation(ry, other_ry, y_gap)
            other_v = _signed_relation(oy, other_oy, y_gap)
            if ref_h and ref_h != other_h:
                reversed_h = True
            if ref_v and ref_v != other_v:
                reversed_v = True
        if not reversed_h and not reversed_v:
            continue
        ref_slot = ref_map.get(ref_index) or (0, 0)
        other_slot = other_map.get(other_index) or (0, 0)
        flipped.append((ref_index, other_index, ref_slot, other_slot))
    return flipped


STAMP_LAYOUT_POS_TOL_MM = 6.0
STAMP_LAYOUT_PAIR_MAX_MM = 40.0
STAMP_CLUSTER_MARGIN_MM = 12.0
_STAMP_DIFF_TEXT_LIMIT = 28
_STAMP_DIFF_ITEM_LIMIT = 4


def drawing_number_from_stamp_items(items: list[dict[str, Any]] | tuple[dict[str, Any], ...]) -> str:
    numbered: list[str] = []
    for item in items:
        content = str(item.get("content", "") or "").strip()
        if looks_like_drawing_number_text(content):
            numbered.append(content)
    if not numbered:
        return ""
    numbered.sort(key=lambda text: (_DRAWING_NUMBER_RE.fullmatch(text) is None, -len(text), text))
    return numbered[0]


def format_stamp_sheet_label(base: str, items: list[dict[str, Any]] | None = None, *, drawing_number: str = "") -> str:
    number = str(drawing_number or "").strip() or drawing_number_from_stamp_items(items or [])
    if number:
        return f"{base}（图号 {number}）"
    return base


def guess_stamp_field_label(content: str) -> str:
    text = str(content or "").strip()
    if not text:
        return ""
    if looks_like_scale_text(text):
        return "比例"
    if looks_like_date_text(text):
        return "日期"
    if looks_like_revision_text(text):
        return "版本"
    if looks_like_drawing_number_text(text):
        return "图号"
    if any(hint in text for hint in _NAME_HINTS):
        return "图名"
    return ""


def _stamp_item_content(item: dict[str, Any]) -> str:
    return " ".join(str(item.get("content", "") or "").split())


def describe_stamp_item_brief(item: dict[str, Any]) -> str:
    content = _stamp_item_content(item)
    if len(content) > _STAMP_DIFF_TEXT_LIMIT:
        content = content[:_STAMP_DIFF_TEXT_LIMIT] + "…"
    label = guess_stamp_field_label(content)
    if label:
        return f"{label}「{content}」"
    return f"「{content}」"


def _stamp_items_origin(items: list[dict[str, Any]]) -> tuple[float, float] | None:
    points = [_stamp_item_layout_xy(item) for item in items]
    valid = [point for point in points if point is not None]
    if not valid:
        return None
    return (min(point[0] for point in valid), min(point[1] for point in valid))


def _stamp_item_rel_xy(
    item: dict[str, Any], origin: tuple[float, float] | None
) -> tuple[float, float] | None:
    point = _stamp_item_layout_xy(item)
    if point is None or origin is None:
        return None
    return (point[0] - origin[0], point[1] - origin[1])


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


@dataclass
class StampLayoutMatch:
    dx: float = 0.0
    dy: float = 0.0
    pairs: list[tuple[int, int]] = field(default_factory=list)
    missing: list[int] = field(default_factory=list)
    extra_in_cluster: list[int] = field(default_factory=list)
    extra_outside: list[int] = field(default_factory=list)
    moved: list[tuple[int, int, tuple[int, int], tuple[int, int]]] = field(default_factory=list)
    layout_notes: list[str] = field(default_factory=list)

    @property
    def aligned(self) -> bool:
        return not self.missing and not self.extra_in_cluster and not self.moved and not self.layout_notes


def _stamp_cluster_bounds(
    items: list[dict[str, Any]], indexes: list[int]
) -> tuple[float, float, float, float] | None:
    points = [_stamp_item_layout_xy(items[index]) for index in indexes if 0 <= index < len(items)]
    valid = [point for point in points if point is not None]
    if not valid:
        return None
    xs = [point[0] for point in valid]
    ys = [point[1] for point in valid]
    margin = STAMP_CLUSTER_MARGIN_MM
    return (min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin)


def _point_in_bounds(point: tuple[float, float], bounds: tuple[float, float, float, float]) -> bool:
    return bounds[0] <= point[0] <= bounds[2] and bounds[1] <= point[1] <= bounds[3]


def _assign_stamp_after_shift(
    ref_xy: list[tuple[float, float] | None],
    other_xy: list[tuple[float, float] | None],
    dx: float,
    dy: float,
    *,
    limit: float,
) -> list[tuple[int, int, float, float]]:
    used_other: set[int] = set()
    pairs: list[tuple[int, int, float, float]] = []
    for ref_index, ref_point in enumerate(ref_xy):
        if ref_point is None:
            continue
        target = (ref_point[0] + dx, ref_point[1] + dy)
        best_index: int | None = None
        best_dist = limit + 1.0
        for other_index, other_point in enumerate(other_xy):
            if other_index in used_other or other_point is None:
                continue
            dist = math.hypot(
                other_point[0] - target[0],
                3.0 * (other_point[1] - target[1]),
            )
            if dist < best_dist:
                best_dist = dist
                best_index = other_index
        if best_index is None or best_dist > limit:
            continue
        other_point = other_xy[best_index]
        assert other_point is not None
        used_other.add(best_index)
        pairs.append(
            (
                ref_index,
                best_index,
                other_point[0] - target[0],
                other_point[1] - target[1],
            )
        )
    return pairs


def match_stamp_layout_rigid(
    ref_items: list[dict[str, Any]],
    other_items: list[dict[str, Any]],
    *,
    move_tol: float = STAMP_LAYOUT_POS_TOL_MM,
    pair_limit: float = STAMP_LAYOUT_PAIR_MAX_MM,
) -> StampLayoutMatch:
    """Match fields allowing one global translation; ignore crop extras outside the cluster."""
    result = StampLayoutMatch()
    if not ref_items:
        result.extra_outside = list(range(len(other_items)))
        return result
    ref_xy = [_stamp_item_layout_xy(item) for item in ref_items]
    other_xy = [
        None if _is_catalog_stamp_label(item) else _stamp_item_layout_xy(item)
        for item in other_items
    ]
    hypotheses: list[tuple[float, float]] = []
    dxs: list[float] = []
    dys: list[float] = []
    ref_by: dict[str, list[int]] = {}
    other_by: dict[str, list[int]] = {}
    for index, item in enumerate(ref_items):
        ref_by.setdefault(_stamp_item_content(item), []).append(index)
    for index, item in enumerate(other_items):
        other_by.setdefault(_stamp_item_content(item), []).append(index)
    for text, refs in ref_by.items():
        others = other_by.get(text) or []
        if len(refs) != 1 or len(others) != 1:
            continue
        ref_point = ref_xy[refs[0]]
        other_point = other_xy[others[0]]
        if ref_point is None or other_point is None:
            continue
        dxs.append(other_point[0] - ref_point[0])
        dys.append(other_point[1] - ref_point[1])
    if dxs:
        hypotheses.append((_median(dxs), _median(dys)))
    else:
        for ref_index, ref_point in enumerate(ref_xy):
            if ref_point is None:
                continue
            for other_index, other_point in enumerate(other_xy):
                if other_point is None:
                    continue
                fmt = stamp_text_format_score(
                    _stamp_item_content(ref_items[ref_index]),
                    _stamp_item_content(other_items[other_index]),
                )
                if fmt > 0.3:
                    continue
                hypotheses.append((other_point[0] - ref_point[0], other_point[1] - ref_point[1]))
    if not hypotheses:
        hypotheses.append((0.0, 0.0))
    locked_pairs: list[tuple[int, int]] = []
    for text, refs in ref_by.items():
        others = other_by.get(text) or []
        if len(refs) != 1 or len(others) != 1:
            continue
        if ref_xy[refs[0]] is None or other_xy[others[0]] is None:
            continue
        locked_pairs.append((refs[0], others[0]))
    best_pairs: list[tuple[int, int, float, float]] = []
    best_key: tuple[int, float] | None = None
    best_shift = (0.0, 0.0)
    seen: set[tuple[int, int]] = set()
    for dx, dy in hypotheses:
        key = (int(round(dx * 10)), int(round(dy * 10)))
        if key in seen:
            continue
        seen.add(key)
        locked_ref = {ref_index for ref_index, _other in locked_pairs}
        locked_other = {other_index for _ref, other_index in locked_pairs}
        masked_ref = [
            None if index in locked_ref else point for index, point in enumerate(ref_xy)
        ]
        masked_other = [
            None if index in locked_other else point for index, point in enumerate(other_xy)
        ]
        pairs = [
            (ref_index, other_index, 0.0, 0.0) for ref_index, other_index in locked_pairs
        ] + _assign_stamp_after_shift(masked_ref, masked_other, dx, dy, limit=pair_limit)
        close = sum(1 for _r, _o, rdx, rdy in pairs if math.hypot(rdx, rdy) <= move_tol)
        score = (close, -sum(math.hypot(rdx, rdy) for _r, _o, rdx, rdy in pairs))
        if best_key is None or score > best_key:
            best_key = score
            best_pairs = pairs
            best_shift = (dx, dy)
    result.dx, result.dy = best_shift
    used_ref = {ref_index for ref_index, _other, _rdx, _rdy in best_pairs}
    used_other = {other_index for _ref, other_index, _rdx, _rdy in best_pairs}
    ref_kinds: dict[str, list[int]] = {}
    other_kinds: dict[str, list[int]] = {}
    for index, item in enumerate(ref_items):
        if index in used_ref:
            continue
        kind = guess_stamp_field_label(_stamp_item_content(item))
        if kind:
            ref_kinds.setdefault(kind, []).append(index)
    for index, item in enumerate(other_items):
        if index in used_other:
            continue
        kind = guess_stamp_field_label(_stamp_item_content(item))
        if kind:
            other_kinds.setdefault(kind, []).append(index)
    for kind, refs in ref_kinds.items():
        others = other_kinds.get(kind) or []
        if len(refs) != 1 or len(others) != 1:
            continue
        used_ref.add(refs[0])
        used_other.add(others[0])
        best_pairs.append((refs[0], others[0], 0.0, 0.0))
    leftover_ref = {
        index for index, point in enumerate(ref_xy) if point is not None and index not in used_ref
    }
    leftover_other = {
        index for index, point in enumerate(other_xy) if point is not None and index not in used_other
    }
    if leftover_ref and leftover_other:
        far_pairs = _assign_stamp_after_shift(
            [point if index in leftover_ref else None for index, point in enumerate(ref_xy)],
            [point if index in leftover_other else None for index, point in enumerate(other_xy)],
            result.dx,
            result.dy,
            limit=max(pair_limit, 160.0),
        )
        for ref_index, other_index, rdx, rdy in far_pairs:
            if ref_index in used_ref or other_index in used_other:
                continue
            used_ref.add(ref_index)
            used_other.add(other_index)
            best_pairs.append((ref_index, other_index, rdx, rdy))
    result.pairs = [(ref_index, other_index) for ref_index, other_index, _rdx, _rdy in best_pairs]
    result.missing = [
        index
        for index, point in enumerate(ref_xy)
        if point is not None and index not in used_ref
    ]
    matched_others = [other_index for _ref, other_index in result.pairs]
    bounds = _stamp_cluster_bounds(other_items, matched_others)
    for index, point in enumerate(other_xy):
        if index in used_other or point is None:
            continue
        if bounds is not None and _point_in_bounds(point, bounds):
            result.extra_in_cluster.append(index)
        else:
            result.extra_outside.append(index)
    result.extra_in_cluster = [
        index
        for index in result.extra_in_cluster
        if not _is_catalog_stamp_label(other_items[index])
    ]
    result.moved = []
    result.layout_notes = compare_stamp_field_relations(ref_items, other_items)
    return result


def _stamp_grid_slot_map(
    items: list[dict[str, Any]], indexes: list[int]
) -> dict[int, tuple[int, int] | None]:
    ordered: list[int] = []
    seen: set[int] = set()
    for index in indexes:
        if index in seen or index < 0 or index >= len(items):
            continue
        seen.add(index)
        ordered.append(index)
    slots = stamp_grid_slots([items[index] for index in ordered])
    return {ordered[index]: slots[index] for index in range(len(ordered))}


def pair_stamp_item_indexes(
    ref_items: list[dict[str, Any]],
    other_items: list[dict[str, Any]],
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Match stamp texts by unique content, then format + relative position."""
    used_ref: set[int] = set()
    used_other: set[int] = set()
    pairs: list[tuple[int, int]] = []
    ref_by: dict[str, list[int]] = {}
    other_by: dict[str, list[int]] = {}
    for index, item in enumerate(ref_items):
        ref_by.setdefault(_stamp_item_content(item), []).append(index)
    for index, item in enumerate(other_items):
        other_by.setdefault(_stamp_item_content(item), []).append(index)
    for text, refs in ref_by.items():
        others = other_by.get(text) or []
        if len(refs) == 1 and len(others) == 1:
            pairs.append((refs[0], others[0]))
            used_ref.add(refs[0])
            used_other.add(others[0])
    ref_origin = _stamp_items_origin(ref_items)
    other_origin = _stamp_items_origin(other_items)
    candidates: list[tuple[float, float, int, int]] = []
    for other_index, other_item in enumerate(other_items):
        if other_index in used_other:
            continue
        other_xy = _stamp_item_rel_xy(other_item, other_origin)
        for ref_index, ref_item in enumerate(ref_items):
            if ref_index in used_ref:
                continue
            fmt = stamp_text_format_score(_stamp_item_content(ref_item), _stamp_item_content(other_item))
            ref_xy = _stamp_item_rel_xy(ref_item, ref_origin)
            if ref_xy is None or other_xy is None:
                dist = 9999.0
            else:
                dist = math.hypot(ref_xy[0] - other_xy[0], ref_xy[1] - other_xy[1])
            candidates.append((fmt, dist, ref_index, other_index))
    candidates.sort()
    for fmt, dist, ref_index, other_index in candidates:
        if ref_index in used_ref or other_index in used_other:
            continue
        if fmt >= 1.0 and dist > 25.0:
            continue
        pairs.append((ref_index, other_index))
        used_ref.add(ref_index)
        used_other.add(other_index)
    unmatched_ref = [index for index in range(len(ref_items)) if index not in used_ref]
    unmatched_other = [index for index in range(len(other_items)) if index not in used_other]
    return pairs, unmatched_ref, unmatched_other


def _offset_phrase(dx: float, dy: float, *, tol: float = STAMP_LAYOUT_POS_TOL_MM) -> str:
    bits: list[str] = []
    if dx > tol:
        bits.append(f"偏右约 {dx:.0f}mm")
    elif dx < -tol:
        bits.append(f"偏左约 {abs(dx):.0f}mm")
    if dy > tol:
        bits.append(f"偏上约 {dy:.0f}mm")
    elif dy < -tol:
        bits.append(f"偏下约 {abs(dy):.0f}mm")
    return "、".join(bits)


def _join_diff_bits(bits: list[str]) -> str:
    if len(bits) <= _STAMP_DIFF_ITEM_LIMIT:
        return "；".join(bits)
    return "；".join(bits[:_STAMP_DIFF_ITEM_LIMIT]) + " 等"


def describe_stamp_text_sheet_diff(
    *,
    label: str,
    items: list[dict[str, Any]],
    ref_items: list[dict[str, Any]],
    count: int,
    majority_count: int,
    layout: StampTextLayout | None,
    majority_layout: StampTextLayout | None,
    signature: tuple[tuple[int, int], ...],
    majority_signature: tuple[tuple[int, int], ...],
) -> str | None:
    """Warn only when field count or relative field positions differ, not whole-group offset."""
    sheet = format_stamp_sheet_label(label, items)
    if ref_items:
        matched = match_stamp_layout_rigid(ref_items, items)
        if matched.aligned:
            return None
        reasons: list[str] = []
        details: list[str] = []
        if matched.missing or matched.extra_in_cluster:
            reasons.append("数量不同")
            details.append(
                f"本张图签字段 {len(matched.pairs) + len(matched.extra_in_cluster)} 个，多数图签 {len(ref_items)} 个"
            )
            if matched.missing:
                details.append(
                    "缺少"
                    + "、".join(
                        describe_stamp_item_brief(ref_items[index])
                        for index in matched.missing[:_STAMP_DIFF_ITEM_LIMIT]
                    )
                )
            if matched.extra_in_cluster:
                details.append(
                    "多了"
                    + "、".join(
                        describe_stamp_item_brief(items[index])
                        for index in matched.extra_in_cluster[:_STAMP_DIFF_ITEM_LIMIT]
                    )
                )
        if matched.layout_notes:
            reasons.append("相对位置不同")
            details.extend(matched.layout_notes[:_STAMP_DIFF_ITEM_LIMIT])
        if not reasons:
            return None
        return f"!! {sheet}：{'、'.join(reasons)}。{_join_diff_bits(details)}。"
    reasons = []
    details = []
    if count != majority_count:
        reasons.append("数量不同")
        details.append(f"本张 {count} 条，多数图签 {majority_count} 条")
    layout_key = (
        layout.axis if layout is not None else "",
        layout.groups if layout is not None else 0,
    )
    majority_key = (
        majority_layout.axis if majority_layout is not None else "",
        majority_layout.groups if majority_layout is not None else 0,
    )
    if count == majority_count and layout_key != majority_key:
        reasons.append("相对位置不同")
        details.append(
            f"本张为{stamp_layout_brief(layout)}，多数图签为{stamp_layout_brief(majority_layout)}"
        )
    if count == majority_count and layout_key == majority_key and signature != majority_signature:
        reasons.append("位置不同")
        details.append("各字段相对位置与多数图签对不上")
    if not reasons:
        return None
    return f"!! {sheet}：{'、'.join(reasons)}。{_join_diff_bits(details)}。"


def sample_items_from_wire_targets(targets: dict[str, WireTarget]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for target in targets.values():
        if target.x is None or target.y is None:
            continue
        items.append(
            {
                "content": str(target.text or "").strip(),
                "local_x": float(target.x),
                "local_y": float(target.y),
            }
        )
    return items


def normalize_wire_stamp_primitives(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    items: list[dict[str, Any]] = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("type", "") or "").strip().lower()
        try:
            if kind == "line":
                items.append(
                    {
                        "type": "line",
                        "x1": float(row["x1"]),
                        "y1": float(row["y1"]),
                        "x2": float(row["x2"]),
                        "y2": float(row["y2"]),
                        "color": str(row.get("color", "") or ""),
                        "width": float(row.get("width", 0.0) or 0.0),
                    }
                )
            elif kind == "circle":
                items.append(
                    {
                        "type": "circle",
                        "x": float(row["x"]),
                        "y": float(row["y"]),
                        "r": float(row["r"]),
                        "color": str(row.get("color", "") or ""),
                    }
                )
            elif kind == "arc":
                items.append(
                    {
                        "type": "arc",
                        "x": float(row["x"]),
                        "y": float(row["y"]),
                        "r": float(row["r"]),
                        "start": float(row.get("start", 0.0)),
                        "end": float(row.get("end", 0.0)),
                        "color": str(row.get("color", "") or ""),
                    }
                )
            elif kind in {"poly", "fill"}:
                points = []
                for point in row.get("points") or []:
                    if isinstance(point, (list, tuple)) and len(point) >= 2:
                        points.append((float(point[0]), float(point[1])))
                    elif isinstance(point, dict) and "x" in point and "y" in point:
                        points.append((float(point["x"]), float(point["y"])))
                if kind == "fill" and len(points) >= 3:
                    items.append(
                        {
                            "type": "fill",
                            "points": points,
                            "color": str(row.get("color", "") or ""),
                        }
                    )
                elif kind == "poly" and len(points) >= 2:
                    items.append(
                        {
                            "type": "poly",
                            "points": points,
                            "color": str(row.get("color", "") or ""),
                        }
                    )
            elif kind == "text":
                content = str(row.get("content", "") or "").strip()
                if content:
                    items.append(
                        {
                            "type": "text",
                            "x": float(row["x"]),
                            "y": float(row["y"]),
                            "content": content,
                            "height": float(row.get("height", 2.5) or 2.5),
                            "rotation": float(row.get("rotation", 0.0) or 0.0),
                            "color": str(row.get("color", "") or ""),
                        }
                    )
        except (KeyError, TypeError, ValueError):
            continue
        if len(items) >= 4000:
            break
    return items


def normalize_wire_stamp_items(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    items: list[dict[str, Any]] = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        point = _stamp_item_xy(row)
        if point is None:
            continue
        items.append(
            {
                "content": str(row.get("content", "") or "").strip(),
                "local_x": point[0],
                "local_y": point[1],
            }
        )
    return items


def _nearest_sample_index(sample: list[dict[str, Any]], target: WireTarget) -> int | None:
    if target.x is not None and target.y is not None:
        best: tuple[float, int] | None = None
        for index, item in enumerate(sample):
            point = _stamp_item_xy(item)
            if point is None:
                continue
            dist = math.hypot(point[0] - target.x, point[1] - target.y)
            key = (dist, index)
            if best is None or key < best:
                best = key
        return None if best is None else best[1]
    index = target.index
    if index is None or index < 0 or index >= len(sample):
        return None
    return index


def _assign_by_stamp_layout(
    items: list[dict[str, Any]],
    targets: dict[str, WireTarget],
    sample: list[dict[str, Any]],
    *,
    skip: set[str] | None = None,
    used: set[int] | None = None,
    number_prefix: tuple[str, ...] | None = None,
) -> dict[str, int]:
    layout = detect_stamp_text_layout(sample)
    if layout is None:
        return {}
    sample_order = stamp_layout_slot_indexes(sample, layout)
    sample_slot = {index: slot for slot, index in enumerate(sample_order)}
    item_order = stamp_layout_slot_indexes(items, layout)
    assigned: dict[str, int] = {}
    taken = set(used or set())
    skipped = set(skip or set())
    pending: list[str] = []
    same_count = len(items) == len(sample)
    for tag, target in targets.items():
        name = str(tag).strip()
        if not name or name in skipped:
            continue
        sample_index = _nearest_sample_index(sample, target)
        if (
            same_count
            and sample_index is not None
            and sample_index in sample_slot
            and sample_slot[sample_index] < len(item_order)
        ):
            candidate = item_order[sample_slot[sample_index]]
            content = str(items[candidate].get("content", "") or "").strip()
            if (
                candidate not in taken
                and stamp_text_allowed_for_tag(name, content, number_prefix=number_prefix)
            ):
                assigned[name] = candidate
                taken.add(candidate)
                continue
        pending.append(name)
    for tag in pending:
        if tag in assigned:
            continue
        target = targets.get(tag)
        if target is None:
            continue
        sample_index = _nearest_sample_index(sample, target)
        sample_item = sample[sample_index] if sample_index is not None else None
        cluster = stamp_layout_cluster(sample_item, layout) if sample_item is not None else None
        ranked: list[tuple[float, float, int]] = []
        for index, item in enumerate(items):
            if index in taken:
                continue
            if cluster is not None and stamp_layout_cluster(item, layout) != cluster:
                continue
            rank = _stamp_item_wire_rank(item, target, tag, number_prefix=number_prefix)
            if rank is None:
                continue
            ranked.append((rank[0], rank[1], index))
        if not ranked:
            continue
        ranked.sort()
        assigned[tag] = ranked[0][2]
        taken.add(ranked[0][2])
    return assigned


def _stamp_item_wire_rank(
    item: dict[str, Any],
    target: WireTarget,
    tag: str = "",
    *,
    number_prefix: tuple[str, ...] | None = None,
) -> tuple[float, float] | None:
    """(cost, format_score); lower is better. None if the item cannot be scored."""
    if target.x is None or target.y is None:
        return None
    try:
        local_x = float(item.get("local_x"))
        local_y = float(item.get("local_y"))
    except (TypeError, ValueError):
        return None
    content = str(item.get("content", "") or "").strip()
    if not content:
        return None
    if tag and not stamp_text_allowed_for_tag(tag, content, number_prefix=number_prefix):
        return None
    distance = math.hypot(local_x - target.x, local_y - target.y)
    format_score = stamp_text_format_score(target.text, content)
    cost = distance + FORMAT_DISTANCE_MM * format_score + stamp_tag_hint_penalty(tag, content)
    return (cost, format_score)


def _majority_value(values: list[Any]) -> Any | None:
    tallies: dict[Any, int] = {}
    for value in values:
        if value is None or value == "":
            continue
        tallies[value] = tallies.get(value, 0) + 1
    if not tallies:
        return None
    ranked = sorted(tallies.items(), key=lambda item: (-item[1], str(item[0])))
    best, count = ranked[0]
    if count < 2:
        return None
    if len(ranked) > 1 and ranked[1][1] == count:
        return None
    return best


def build_file_stamp_hints(value_maps: list[dict[str, str]]) -> FileStampHints | None:
    """Majority customer/project/subitem and drawing-number prefix in one JWW."""
    if len(value_maps) < 2:
        return None
    by_kind: dict[str, str] = {}
    for kind in FILE_IDENTITY_KINDS:
        texts: list[str] = []
        for values in value_maps:
            for tag, text in values.items():
                if stamp_tag_kind(tag) == kind:
                    stripped = str(text or "").strip()
                    if stripped:
                        texts.append(stripped)
                    break
        majority = _majority_value(texts)
        if isinstance(majority, str) and majority:
            by_kind[kind] = majority
    prefixes: list[tuple[str, ...]] = []
    for values in value_maps:
        for tag, text in values.items():
            if stamp_tag_kind(tag) != "number":
                continue
            prefix = stamp_serial_prefix(str(text or "").strip())
            if prefix:
                prefixes.append(prefix)
            break
    prefix = _majority_value(prefixes)
    hints = FileStampHints(
        by_kind=by_kind,
        number_prefix=prefix if isinstance(prefix, tuple) else None,
    )
    return None if hints.empty() else hints


def flag_file_stamp_suspects(value_maps: list[dict[str, str]]) -> list[list[str]]:
    """Tags that still disagree with same-file majority after matching."""
    hints = build_file_stamp_hints(value_maps)
    flagged: list[list[str]] = [[] for _ in value_maps]
    if hints is None:
        return flagged
    kind_label = {
        "customer": "客户名称",
        "project": "项目名称",
        "subitem": "子项名称",
        "number": "图号",
    }
    for index, values in enumerate(value_maps):
        suspects: list[str] = []
        seen: set[str] = set()
        for tag, text in values.items():
            name = str(tag).strip()
            kind = stamp_tag_kind(name)
            content = str(text or "").strip()
            if kind in FILE_IDENTITY_KINDS:
                seen.add(kind)
                expected = hints.by_kind.get(kind)
                if expected and content != expected:
                    suspects.append(name)
            elif kind == "number":
                seen.add(kind)
                if hints.number_prefix and stamp_serial_prefix(content) != hints.number_prefix:
                    suspects.append(name)
        for kind in FILE_IDENTITY_KINDS:
            if kind in seen or kind not in hints.by_kind:
                continue
            suspects.append(kind_label[kind])
        if hints.number_prefix and "number" not in seen:
            suspects.append(kind_label["number"])
        flagged[index] = suspects
    return flagged


def _pin_file_identity(
    items: list[dict[str, Any]],
    targets: dict[str, WireTarget],
    used: set[int],
    hints: FileStampHints,
) -> dict[str, int]:
    assigned: dict[str, int] = {}
    for tag, target in targets.items():
        name = str(tag).strip()
        expected = hints.by_kind.get(stamp_tag_kind(name))
        if not name or not expected or name in assigned:
            continue
        ranked: list[tuple[float, int]] = []
        for index, item in enumerate(items):
            if index in used:
                continue
            content = str(item.get("content", "") or "").strip()
            if content != expected:
                continue
            rank = _stamp_item_wire_rank(item, target, name)
            ranked.append((rank[0] if rank is not None else 0.0, index))
        if not ranked:
            continue
        ranked.sort()
        assigned[name] = ranked[0][1]
        used.add(ranked[0][1])
    return assigned


def _active_number_prefix(
    items: list[dict[str, Any]],
    prefix: tuple[str, ...] | None,
) -> tuple[str, ...] | None:
    if not prefix:
        return None
    for item in items:
        if stamp_serial_prefix(str(item.get("content", "") or "").strip()) == prefix:
            return prefix
    return None


def assign_stamp_indexes_for_wire_targets(
    items: list[dict[str, Any]],
    targets: dict[str, WireTarget],
    *,
    sample_items: list[dict[str, Any]] | None = None,
    file_hints: FileStampHints | None = None,
) -> dict[str, int]:
    """Map each wired tag to one stamp text by representative layout, then format."""
    assigned: dict[str, int] = {}
    used: set[int] = set()
    sample = normalize_wire_stamp_items(sample_items)
    if not sample:
        sample = sample_items_from_wire_targets(targets)
    hints = None if file_hints is None or file_hints.empty() else file_hints
    prefix = _active_number_prefix(items, None if hints is None else hints.number_prefix)
    if hints is not None:
        for tag, index in _pin_file_identity(items, targets, used, hints).items():
            assigned[tag] = index
    if sample:
        for tag, index in _assign_by_stamp_layout(
            items,
            targets,
            sample,
            skip=set(assigned),
            used=set(used),
            number_prefix=prefix,
        ).items():
            assigned[tag] = index
            used.add(index)
    ranked: list[tuple[float, float, str, int]] = []
    index_only: list[str] = []
    for tag, target in targets.items():
        name = str(tag).strip()
        if not name or name in assigned:
            continue
        if target.x is None or target.y is None:
            index_only.append(name)
            continue
        for index, item in enumerate(items):
            if index in used:
                continue
            rank = _stamp_item_wire_rank(item, target, name, number_prefix=prefix)
            if rank is None:
                continue
            ranked.append((rank[0], rank[1], name, index))
    ranked.sort()
    for _cost, _format, tag, index in ranked:
        if tag in assigned or index in used:
            continue
        assigned[tag] = index
        used.add(index)
    for tag in index_only:
        if tag in assigned:
            continue
        target = targets.get(tag)
        if target is None:
            continue
        index = target.index
        if index is None or index < 0 or index >= len(items) or index in used:
            continue
        content = str(items[index].get("content", "") or "").strip()
        if not content:
            continue
        if not stamp_text_allowed_for_tag(tag, content, number_prefix=prefix):
            continue
        assigned[tag] = index
        used.add(index)
    return assigned


def _values_from_assigned(items: list[dict[str, Any]], assigned: dict[str, int]) -> dict[str, str]:
    values: dict[str, str] = {}
    for tag, index in assigned.items():
        if index < 0 or index >= len(items):
            continue
        content = str(items[index].get("content", "") or "").strip()
        if content:
            values[str(tag)] = content
    return values


def assign_stamp_indexes_for_file_sheets(
    item_lists: list[list[dict[str, Any]]],
    targets: dict[str, WireTarget],
    *,
    sample_items: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, int]], list[str]]:
    """Match each sheet, then re-match using same-file majority identity and 图号 prefix."""
    first = [
        assign_stamp_indexes_for_wire_targets(items, targets, sample_items=sample_items)
        for items in item_lists
    ]
    first_values = [_values_from_assigned(items, assigned) for items, assigned in zip(item_lists, first)]
    hints = build_file_stamp_hints(first_values)
    if hints is None:
        return first, []
    second = [
        assign_stamp_indexes_for_wire_targets(
            items, targets, sample_items=sample_items, file_hints=hints
        )
        for items in item_lists
    ]
    logs: list[str] = []
    for index, (before, after, items) in enumerate(zip(first_values, second, item_lists), start=1):
        after_values = _values_from_assigned(items, after)
        changes = [
            f"{tag}「{before.get(tag, '')}」→「{after_values.get(tag, '')}」"
            for tag in sorted(set(before) | set(after_values))
            if before.get(tag, "") != after_values.get(tag, "")
        ]
        if changes:
            logs.append(f"第{index}张图按本文件多数图签校正：" + "；".join(changes))
    return second, logs


def pick_stamp_item_for_wire_target(
    items: list[dict[str, Any]],
    target: WireTarget,
    *,
    used: set[int] | None = None,
    tolerance: float | None = None,
    tag: str = "",
) -> int | None:
    """Pick a stamp text by representative local position, then field format.

    ``tolerance`` is ignored: matching does not use a millimetre window.
    """
    _ = tolerance
    used_indexes = used or set()
    if target.x is None or target.y is None:
        index = target.index
        if index is None or index < 0 or index >= len(items) or index in used_indexes:
            return None
        content = str(items[index].get("content", "") or "").strip()
        if tag and content and not stamp_text_allowed_for_tag(tag, content):
            return None
        return index
    best: tuple[float, float, int] | None = None
    for index, item in enumerate(items):
        if index in used_indexes:
            continue
        rank = _stamp_item_wire_rank(item, target, tag)
        if rank is None:
            continue
        key = (rank[0], rank[1], index)
        if best is None or key < best:
            best = key
    return None if best is None else best[2]


@dataclass
class AttribTagStyle:
    height: str = ""
    width_factor: str = "1.0"

    def to_dict(self) -> dict[str, str]:
        return {
            "height": self.height,
            "width_factor": self.width_factor,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "AttribTagStyle":
        if not isinstance(data, dict):
            return cls()
        return cls(
            height=str(data.get("height", "") or ""),
            width_factor=str(data.get("width_factor", "") or "1.0"),
        )


@dataclass
class PlaceModeWireState:
    """Left-tag list, checks, and stamp wires for one 套图框 place mode."""

    tag_order: list[str] = field(default_factory=list)
    selected_tags: list[str] = field(default_factory=list)
    wire_links: dict[str, WireLink] = field(default_factory=dict)
    attrib_tag_styles: dict[str, AttribTagStyle] = field(default_factory=dict)

    def copy(self) -> "PlaceModeWireState":
        return PlaceModeWireState.from_dict(self.to_dict())

    def to_dict(self) -> dict[str, Any]:
        return {
            "tag_order": normalize_tag_name_list(self.tag_order),
            "selected_tags": normalize_tag_name_list(self.selected_tags),
            "wire_links": {tag: link.to_dict() for tag, link in self.wire_links.items()},
            "attrib_tag_styles": {
                tag: style.to_dict() for tag, style in self.attrib_tag_styles.items()
            },
        }

    @classmethod
    def from_dict(cls, data: Any) -> "PlaceModeWireState":
        if not isinstance(data, dict):
            return cls()
        links: dict[str, WireLink] = {}
        raw_links = data.get("wire_links", {})
        if isinstance(raw_links, dict):
            for key, value in raw_links.items():
                tag = str(key or "").strip()
                if tag:
                    links[tag] = WireLink.from_dict(value)
        styles: dict[str, AttribTagStyle] = {}
        raw_styles = data.get("attrib_tag_styles", {})
        if isinstance(raw_styles, dict):
            for key, value in raw_styles.items():
                tag = str(key or "").strip()
                if tag:
                    styles[tag] = AttribTagStyle.from_dict(value)
        return cls(
            tag_order=normalize_tag_name_list(data.get("tag_order")),
            selected_tags=normalize_tag_name_list(data.get("selected_tags")),
            wire_links=links,
            attrib_tag_styles=styles,
        )


def empty_place_mode_wire_states() -> dict[str, PlaceModeWireState]:
    return {
        FRAME_PLACE_MODE_WIRE: PlaceModeWireState(),
        FRAME_PLACE_MODE_PLAIN: PlaceModeWireState(),
        STAMP_SOURCE_DWG: PlaceModeWireState(),
    }


def parse_place_mode_wire_states(data: Any) -> dict[str, PlaceModeWireState]:
    states = empty_place_mode_wire_states()
    if not isinstance(data, dict):
        return states
    for key in list(states):
        raw = data.get(key)
        if isinstance(raw, dict):
            states[key] = PlaceModeWireState.from_dict(raw)
    return states


def seed_place_mode_wire_states(
    states: dict[str, PlaceModeWireState],
    fallback: PlaceModeWireState,
) -> dict[str, PlaceModeWireState]:
    """Keep the two modes independent. Only copy the old shared list when neither side exists."""
    seeded = empty_place_mode_wire_states()
    incoming = states or {}
    for key in seeded:
        value = incoming.get(key)
        if value is not None:
            seeded[key] = value.copy()
    if not any(item.tag_order or item.wire_links for item in seeded.values()):
        if fallback.tag_order or fallback.wire_links or fallback.selected_tags:
            for key in (FRAME_PLACE_MODE_WIRE, FRAME_PLACE_MODE_PLAIN):
                seeded[key] = fallback.copy()
    return seeded


def parse_attrib_fill_mode(value: str) -> str:
    mode = str(value or "").strip().lower()
    if mode in ("auto", "manual"):
        return mode
    return DEFAULT_ATTRIB_FILL_MODE


def parse_frame_place_mode(value: str) -> str:
    """JWW: block ATTRIB fill, or treat the CAD frame as ordinary graphics."""
    mode = str(value or "").strip().lower()
    if mode in {FRAME_PLACE_MODE_PLAIN, "plain", "keep_text", "ignore_attrib"}:
        return FRAME_PLACE_MODE_PLAIN
    return FRAME_PLACE_MODE_WIRE


def parse_stamp_source_mode(value: str) -> str:
    mode = str(value or "").strip().lower()
    if mode in {STAMP_SOURCE_DWG, "cad", "drawing"}:
        return STAMP_SOURCE_DWG
    return STAMP_SOURCE_JWW


def stamp_source_is_dwg(value: str) -> bool:
    return parse_stamp_source_mode(value) == STAMP_SOURCE_DWG


def dwg_mode_is_read_only(settings: TitleblockSettings | None) -> bool:
    """DWG 模式只读图签：不改源图/拷贝里的图元和 ATTRIB，只拆分、合成、打印、出目录。"""
    if settings is None:
        return False
    return stamp_source_is_dwg(getattr(settings, "stamp_source_mode", ""))


def wire_state_key(*, stamp_source: str, place_mode: str) -> str:
    if stamp_source_is_dwg(stamp_source):
        return STAMP_SOURCE_DWG
    return parse_frame_place_mode(place_mode)


def place_mode_fills_attribs(value: str) -> bool:
    return parse_frame_place_mode(value) == FRAME_PLACE_MODE_WIRE


def place_mode_keeps_stamp_text(value: str) -> bool:
    return parse_frame_place_mode(value) == FRAME_PLACE_MODE_PLAIN


def jww_fills_attribs(settings: TitleblockSettings) -> bool:
    """JWW conversion may fill ATTRIB only in JWW 块参照 mode. DWG mode never writes."""
    if dwg_mode_is_read_only(settings):
        return False
    return place_mode_fills_attribs(getattr(settings, "frame_place_mode", DEFAULT_FRAME_PLACE_MODE))


def parse_attrib_table_height(value: str) -> int:
    text = str(value or "").strip()
    if not text:
        text = DEFAULT_ATTRIB_TABLE_HEIGHT
    number = int(float(text))
    if number < MIN_ATTRIB_TABLE_HEIGHT or number > MAX_ATTRIB_TABLE_HEIGHT:
        raise ValueError(
            f"图签标签表格高度必须在 {MIN_ATTRIB_TABLE_HEIGHT} 到 {MAX_ATTRIB_TABLE_HEIGHT} 像素之间。"
        )
    return number


def parse_attrib_tag_height(value: str, *, label: str) -> float:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label}字高不能为空。")
    number = float(text)
    if number < MIN_ATTRIB_HEIGHT:
        raise ValueError(f"{label}字高必须不小于 {MIN_ATTRIB_HEIGHT:g} mm。")
    return number


def parse_attrib_tag_width_factor(value: str, *, label: str) -> float:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label}宽度因子不能为空。")
    number = float(text)
    if number < MIN_ATTRIB_WIDTH_FACTOR or number > MAX_ATTRIB_WIDTH_FACTOR:
        raise ValueError(
            f"{label}宽度因子必须在 {MIN_ATTRIB_WIDTH_FACTOR:g} 到 {MAX_ATTRIB_WIDTH_FACTOR:g} 之间。"
        )
    return number


def normalize_tag_name_list(values: list[str] | tuple[str, ...] | None) -> list[str]:
    names: list[str] = []
    for item in values or []:
        text = str(item or "").strip()
        if text and text not in names:
            names.append(text)
    return names


def rename_tag_in_list(names: list[str] | tuple[str, ...] | None, old: str, new: str) -> list[str]:
    """Replace one tag name, keeping order; skip if the new name already exists."""
    old_name = str(old or "").strip()
    new_name = str(new or "").strip()
    current = normalize_tag_name_list(names)
    if not old_name or not new_name or old_name == new_name:
        return current
    if new_name in current:
        return current
    return [new_name if item == old_name else item for item in current]


def retarget_tag_key(mapping: dict[str, Any], old: str, new: str) -> None:
    old_name = str(old or "").strip()
    new_name = str(new or "").strip()
    if not old_name or not new_name or old_name == new_name or old_name not in mapping:
        return
    if new_name in mapping:
        mapping.pop(old_name, None)
        return
    mapping[new_name] = mapping.pop(old_name)


def reuse_tag_name_order(previous: list[str] | tuple[str, ...] | None, incoming: list[str] | tuple[str, ...] | None) -> list[str]:
    """Keep the last tag order when the name set is unchanged."""
    incoming_names = normalize_tag_name_list(incoming)
    previous_names = normalize_tag_name_list(previous)
    if previous_names and set(previous_names) == set(incoming_names):
        return previous_names
    return incoming_names


def resolved_anchor_tags(settings: TitleblockSettings) -> list[str]:
    """Ignore-attribute mode tag names; fall back to checked ATTRIB tags if unset."""
    if settings.anchor_tags is not None:
        return normalize_tag_name_list(settings.anchor_tags)
    return normalize_tag_name_list(settings.selected_attrib_tags)


def resolved_tag_anchors(settings: TitleblockSettings) -> dict[str, tuple[float, float]]:
    """Selected tags that already have stamp-local millimetre anchors."""
    anchors: dict[str, tuple[float, float]] = {}
    for tag in resolved_anchor_tags(settings):
        item = settings.tag_anchors.get(tag)
        if item is None:
            continue
        x_text = str(item.x or "").strip()
        y_text = str(item.y or "").strip()
        if not x_text or not y_text:
            continue
        anchors[tag] = (float(x_text), float(y_text))
    return anchors


def resolved_wire_links(settings: TitleblockSettings) -> dict[str, int]:
    """Tag -> 0-based index in the representative stamp text list."""
    links: dict[str, int] = {}
    for name, target in resolved_wire_targets(settings).items():
        if target.index is None:
            continue
        links[name] = target.index
    return links


def resolved_wire_targets(
    settings: TitleblockSettings,
    *,
    job: str | None = None,
) -> dict[str, WireTarget]:
    """Tag -> representative stamp text (index plus stamp-local millimetres)."""
    links = settings.wire_links or {}
    states = settings.place_mode_wire_states or {}
    if job == STAMP_SOURCE_DWG:
        state = states.get(STAMP_SOURCE_DWG)
    else:
        state = states.get(
            parse_frame_place_mode(getattr(settings, "frame_place_mode", DEFAULT_FRAME_PLACE_MODE))
        )
    if state is not None and (state.wire_links or state.tag_order):
        links = state.wire_links
    targets: dict[str, WireTarget] = {}
    for tag, item in (links or {}).items():
        name = str(tag or "").strip()
        if not name:
            continue
        index: int | None = None
        index_text = str(item.index or "").strip()
        if index_text:
            try:
                value = int(index_text)
            except ValueError:
                value = -1
            if value >= 0:
                index = value
        local_x: float | None = None
        local_y: float | None = None
        x_text = str(item.x or "").strip()
        y_text = str(item.y or "").strip()
        if x_text and y_text:
            try:
                local_x = float(x_text)
                local_y = float(y_text)
            except ValueError:
                local_x = None
                local_y = None
        text = str(item.text or "").strip()
        if index is None and (local_x is None or local_y is None):
            continue
        targets[name] = WireTarget(index=index, text=text, x=local_x, y=local_y)
    return targets


def remap_wire_links_to_stamp_items(
    links: dict[str, WireLink],
    items: list[dict[str, Any]],
    *,
    sample_items: list[dict[str, Any]] | None = None,
) -> dict[str, WireLink]:
    """Keep wired tags; retarget index/text onto a new stamp snapshot."""
    if not links:
        return {}
    if not items:
        return {
            str(tag): WireLink(index=link.index, text=link.text, x=link.x, y=link.y)
            for tag, link in links.items()
        }
    targets: dict[str, WireTarget] = {}
    for tag, link in links.items():
        name = str(tag or "").strip()
        if not name:
            continue
        index: int | None = None
        index_text = str(link.index or "").strip()
        if index_text:
            try:
                value = int(index_text)
            except ValueError:
                value = -1
            if value >= 0:
                index = value
        local_x: float | None = None
        local_y: float | None = None
        x_text = str(link.x or "").strip()
        y_text = str(link.y or "").strip()
        if x_text and y_text:
            try:
                local_x = float(x_text)
                local_y = float(y_text)
            except ValueError:
                local_x = None
                local_y = None
        if index is None and (local_x is None or local_y is None):
            continue
        targets[name] = WireTarget(
            index=index,
            text=str(link.text or "").strip(),
            x=local_x,
            y=local_y,
        )
    assigned = assign_stamp_indexes_for_wire_targets(
        items,
        targets,
        sample_items=sample_items,
    )
    remapped: dict[str, WireLink] = {}
    for tag, link in links.items():
        name = str(tag or "").strip()
        index = assigned.get(name)
        if index is None or index < 0 or index >= len(items):
            remapped[name] = WireLink(index=link.index, text=link.text, x=link.x, y=link.y)
            continue
        item = items[index]
        content = str(item.get("content", "") or "").strip()
        remapped[name] = WireLink(
            index=str(index),
            text=content,
            x=link.x,
            y=link.y,
        )
    return remapped


def _normalize_attribute_tag_names(tags: list[str]) -> list[str]:
    return list(dict.fromkeys(str(tag).strip() for tag in tags if str(tag).strip()))


def majority_attribute_tag_list(
    named_tags: list[tuple[str, list[str]]],
) -> tuple[str, list[str]] | None:
    """Most common tag set; ties keep the earlier file's names and order."""
    if not named_tags:
        return None
    groups: dict[frozenset[str], list[int]] = {}
    for index, (_name, tags) in enumerate(named_tags):
        key = frozenset(_normalize_attribute_tag_names(tags))
        groups.setdefault(key, []).append(index)
    best = max(groups.values(), key=lambda indexes: (len(indexes), -indexes[0]))
    name, tags = named_tags[best[0]]
    return name, _normalize_attribute_tag_names(tags)


def collect_attribute_tag_diffs(
    named_tags: list[tuple[str, list[str]]],
) -> list[tuple[str, str, list[str], list[str]]]:
    """(file, ref_file, missing tags, extra tags) for frames that differ."""
    if len(named_tags) < 2:
        return []
    majority = majority_attribute_tag_list(named_tags)
    if majority is None:
        return []
    ref_name, ref_tags = majority
    ref_set = set(ref_tags)
    diffs: list[tuple[str, str, list[str], list[str]]] = []
    for name, tags in named_tags:
        ordered = _normalize_attribute_tag_names(tags)
        other = set(ordered)
        missing = [tag for tag in ref_tags if tag not in other]
        extra = [tag for tag in ordered if tag not in ref_set]
        if missing or extra:
            diffs.append((name, ref_name, missing, extra))
    return diffs


def _format_attribute_tag_diff(
    name: str,
    ref_name: str,
    missing: list[str],
    extra: list[str],
    *,
    ref_count: int,
    other_count: int,
) -> str:
    parts: list[str] = []
    if other_count != ref_count:
        parts.append(f"个数 {other_count}，基准 {ref_count}")
    if missing:
        preview = "、".join(missing[:8])
        if len(missing) > 8:
            preview += "…"
        parts.append(f"缺少「{preview}」")
    if extra:
        preview = "、".join(extra[:8])
        if len(extra) > 8:
            preview += "…"
        parts.append(f"多出「{preview}」")
    return f"!! 图框 {name} 的图签属性标签与 {ref_name} 不一致：{'；'.join(parts)}"


def diff_attribute_tag_lists(named_tags: list[tuple[str, list[str]]]) -> list[str]:
    """Log lines when CAD frame files do not share the same attribute names."""
    majority = majority_attribute_tag_list(named_tags)
    ref_count = len(majority[1]) if majority is not None else 0
    counts = {
        name: len(_normalize_attribute_tag_names(tags))
        for name, tags in named_tags
    }
    lines: list[str] = []
    for name, ref_name, missing, extra in collect_attribute_tag_diffs(named_tags):
        lines.append(
            _format_attribute_tag_diff(
                name,
                ref_name,
                missing,
                extra,
                ref_count=ref_count,
                other_count=counts.get(name, 0),
            )
        )
    return lines


def classify_frame_attribute_tag_diffs(
    named_tags: list[tuple[str, list[str]]],
    writeback: set[str],
) -> tuple[list[str], list[str]]:
    """Return (all mismatch logs, mismatches that affect write-back tags)."""
    wanted = {str(tag).strip() for tag in writeback if str(tag).strip()}
    majority = majority_attribute_tag_list(named_tags)
    ref_count = len(majority[1]) if majority is not None else 0
    counts = {
        name: len(_normalize_attribute_tag_names(tags))
        for name, tags in named_tags
    }
    all_lines: list[str] = []
    blocking: list[str] = []
    for name, ref_name, missing, extra in collect_attribute_tag_diffs(named_tags):
        line = _format_attribute_tag_diff(
            name,
            ref_name,
            missing,
            extra,
            ref_count=ref_count,
            other_count=counts.get(name, 0),
        )
        all_lines.append(line)
        conflicts = [tag for tag in missing + extra if tag in wanted]
        if conflicts:
            preview = "、".join(conflicts[:8])
            if len(conflicts) > 8:
                preview += "…"
            blocking.append(f"{line}；影响回写「{preview}」")
    return all_lines, blocking


def stamp_text_count_mismatch_logs(
    named_counts: list[tuple[str, int]],
    *,
    reference: int | None = None,
) -> list[str]:
    """Log lines when a sheet's stamp text count differs from the reference."""
    if not named_counts:
        return []
    baseline = named_counts[0][1] if reference is None else int(reference)
    lines: list[str] = []
    for name, count in named_counts:
        if int(count) == baseline:
            continue
        lines.append(
            f"!! {name} 图签范围内单行文字 {int(count)} 条，与基准 {baseline} 条不一致。"
        )
    return lines


@dataclass
class JwwStampCheckResult:
    warnings: list[str] = field(default_factory=list)
    sheet_count: int = 0
    majority_count: int = 0
    majority_layout: StampTextLayout | None = None


def compare_jww_stamp_sheets(rows: list[dict[str, Any]]) -> JwwStampCheckResult:
    """Compare stamp TEXT count and relative placement across JWW sheets."""
    result = JwwStampCheckResult(sheet_count=len(rows))
    if not rows:
        result.warnings.append("!! 未在任何 JWW 中找到临时图框，无法检查图签。")
        return result
    counts = [int(row.get("count", len(row.get("items") or []))) for row in rows]
    tallies: dict[int, int] = {}
    for count in counts:
        tallies[count] = tallies.get(count, 0) + 1
    result.majority_count = max(tallies, key=lambda value: (tallies[value], -value))
    layouts: list[StampTextLayout | None] = []
    signatures: list[tuple[tuple[int, int], ...]] = []
    for row in rows:
        items = list(row.get("items") or [])
        layouts.append(detect_stamp_text_layout(items))
        signatures.append(stamp_text_signature(items)[1])
    majority_indexes = [
        index for index, count in enumerate(counts) if count == result.majority_count
    ]
    layout_keys = [
        (
            layouts[index].axis if layouts[index] is not None else "",
            layouts[index].groups if layouts[index] is not None else 0,
        )
        for index in majority_indexes
    ]
    layout_tallies: dict[tuple[str, int], int] = {}
    for key in layout_keys:
        layout_tallies[key] = layout_tallies.get(key, 0) + 1
    majority_layout_key = max(layout_tallies, key=lambda key: (layout_tallies[key], key[0], key[1]))
    if majority_layout_key[0]:
        result.majority_layout = StampTextLayout(
            axis=majority_layout_key[0],
            centers=tuple(float(index) for index in range(majority_layout_key[1])),
        )
    sig_tallies: dict[tuple[tuple[int, int], ...], int] = {}
    for index in majority_indexes:
        sig = signatures[index]
        sig_tallies[sig] = sig_tallies.get(sig, 0) + 1
    majority_signature = max(sig_tallies, key=lambda key: (sig_tallies[key], str(key)))
    ref_items: list[dict[str, Any]] = []
    for index in majority_indexes:
        if signatures[index] == majority_signature:
            ref_items = list(rows[index].get("items") or [])
            break
    if not ref_items and majority_indexes:
        ref_items = list(rows[majority_indexes[0]].get("items") or [])
    for index, row in enumerate(rows):
        label = str(row.get("label", "") or f"第{index + 1}张图")
        warning = describe_stamp_text_sheet_diff(
            label=label,
            items=list(row.get("items") or []),
            ref_items=ref_items,
            count=counts[index],
            majority_count=result.majority_count,
            layout=layouts[index],
            majority_layout=result.majority_layout,
            signature=signatures[index],
            majority_signature=majority_signature,
        )
        if warning:
            result.warnings.append(warning)
    return result


def resolved_attrib_tag_styles(settings: TitleblockSettings) -> dict[str, tuple[float, float]]:
    """Return selected tag -> (height mm, width factor) for manual fill mode."""
    styles: dict[str, tuple[float, float]] = {}
    for tag in settings.selected_attrib_tags:
        style = settings.attrib_tag_styles.get(tag)
        if style is None:
            continue
        height = parse_attrib_tag_height(style.height, label=f"图签「{tag}」")
        width_factor = parse_attrib_tag_width_factor(style.width_factor, label=f"图签「{tag}」")
        styles[tag] = (height, width_factor)
    return styles


@dataclass
class TitleblockSettings:
    enabled: bool = False
    lg: str = DEFAULT_LG
    ly: str = DEFAULT_LY
    lc: str = DEFAULT_LC
    lt: str = DEFAULT_LT
    pn: str = DEFAULT_PN
    match_tolerance: str = DEFAULT_MATCH_TOLERANCE
    attrib_text_tolerance: str = DEFAULT_ATTRIB_TEXT_TOLERANCE
    range_x: str = DEFAULT_RANGE_X
    range_y: str = DEFAULT_RANGE_Y
    frame_files: list[str] = field(default_factory=list)
    frame_file_sizes: dict[str, dict[str, str]] = field(default_factory=dict)
    all_attrib_tags: list[str] = field(default_factory=list)
    selected_attrib_tags: list[str] = field(default_factory=list)
    show_only_selected_attrib_tags: bool = False
    debug_attrib_positions: bool = False
    attrib_fill_mode: str = DEFAULT_ATTRIB_FILL_MODE
    attrib_tag_styles: dict[str, AttribTagStyle] = field(default_factory=dict)
    attrib_table_height: str = DEFAULT_ATTRIB_TABLE_HEIGHT
    frame_place_mode: str = DEFAULT_FRAME_PLACE_MODE
    stamp_source_mode: str = DEFAULT_STAMP_SOURCE_MODE
    stamp_width: str = DEFAULT_STAMP_WIDTH
    stamp_height: str = DEFAULT_STAMP_HEIGHT
    anchor_tags: list[str] | None = None
    tag_anchors: dict[str, TagAnchor] = field(default_factory=dict)
    wire_links: dict[str, WireLink] = field(default_factory=dict)
    wire_tag_order: list[str] = field(default_factory=list)
    place_mode_wire_states: dict[str, PlaceModeWireState] = field(default_factory=empty_place_mode_wire_states)
    wire_show_only_selected: bool = False
    wire_text_count: str = ""
    wire_stamp_items: list[dict[str, Any]] = field(default_factory=list)
    wire_stamp_primitives: list[dict[str, Any]] = field(default_factory=list)
    preview_frame_file: str = ""
    stamp_origin_x: str = ""
    stamp_origin_y: str = ""
    stamp_origin_file: str = ""
    select_by_drawing_props: bool = False
    skip_outside_frames: bool = False
    update_catalog_date: bool = False
    unrotate_cw90_frames: bool = False
    sheet_files: list[Any] = field(default_factory=list)
    sheet_table_column_widths: dict[str, int] = field(default_factory=dict)
    sheet_sort_column: str = "index"
    sheet_sort_reverse: bool = False
    sheet_panel_height: str = "280"
    sheet_panel_scroll: float = 0.0
    sheet_tree_height: str = "8"
    sheet_table_dwg_page: str = "split"

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "lg": self.lg,
            "ly": self.ly,
            "lc": self.lc,
            "lt": self.lt,
            "pn": self.pn,
            "match_tolerance": self.match_tolerance,
            "attrib_text_tolerance": self.attrib_text_tolerance,
            "range_x": self.range_x,
            "range_y": self.range_y,
            "frame_files": list(self.frame_files),
            "frame_file_sizes": {
                path: {"width": str(size.get("width", "")), "height": str(size.get("height", ""))}
                for path, size in self.frame_file_sizes.items()
                if str(path or "").strip() and str(size.get("width", "") or "").strip()
                and str(size.get("height", "") or "").strip()
            },
            "all_attrib_tags": list(self.all_attrib_tags),
            "selected_attrib_tags": list(self.selected_attrib_tags),
            "show_only_selected_attrib_tags": bool(self.show_only_selected_attrib_tags),
            "debug_attrib_positions": bool(self.debug_attrib_positions),
            "attrib_fill_mode": parse_attrib_fill_mode(self.attrib_fill_mode),
            "attrib_tag_styles": {
                tag: style.to_dict()
                for tag, style in self.attrib_tag_styles.items()
            },
            "attrib_table_height": str(self.attrib_table_height or DEFAULT_ATTRIB_TABLE_HEIGHT),
            "frame_place_mode": parse_frame_place_mode(self.frame_place_mode),
            "stamp_source_mode": parse_stamp_source_mode(self.stamp_source_mode),
            "stamp_width": str(self.stamp_width or DEFAULT_STAMP_WIDTH),
            "stamp_height": str(self.stamp_height or DEFAULT_STAMP_HEIGHT),
            "anchor_tags": None if self.anchor_tags is None else normalize_tag_name_list(self.anchor_tags),
            "tag_anchors": {tag: anchor.to_dict() for tag, anchor in self.tag_anchors.items()},
            "wire_links": {tag: link.to_dict() for tag, link in self.wire_links.items()},
            "wire_tag_order": normalize_tag_name_list(self.wire_tag_order),
            "place_mode_wire_states": {
                FRAME_PLACE_MODE_WIRE: (
                    self.place_mode_wire_states.get(FRAME_PLACE_MODE_WIRE) or PlaceModeWireState()
                ).to_dict(),
                FRAME_PLACE_MODE_PLAIN: (
                    self.place_mode_wire_states.get(FRAME_PLACE_MODE_PLAIN) or PlaceModeWireState()
                ).to_dict(),
                STAMP_SOURCE_DWG: (
                    self.place_mode_wire_states.get(STAMP_SOURCE_DWG) or PlaceModeWireState()
                ).to_dict(),
            },
            "wire_show_only_selected": bool(self.wire_show_only_selected),
            "wire_text_count": str(self.wire_text_count or ""),
            "wire_stamp_items": normalize_wire_stamp_items(self.wire_stamp_items),
            "wire_stamp_primitives": normalize_wire_stamp_primitives(self.wire_stamp_primitives),
            "preview_frame_file": str(self.preview_frame_file or ""),
            "stamp_origin_x": str(self.stamp_origin_x or ""),
            "stamp_origin_y": str(self.stamp_origin_y or ""),
            "stamp_origin_file": str(self.stamp_origin_file or ""),
            "select_by_drawing_props": bool(self.select_by_drawing_props),
            "skip_outside_frames": bool(self.skip_outside_frames),
            "update_catalog_date": bool(self.update_catalog_date),
            "unrotate_cw90_frames": bool(self.unrotate_cw90_frames),
            "sheet_files": [
                item.to_dict() if hasattr(item, "to_dict") else item
                for item in self.sheet_files
            ],
            "sheet_table_column_widths": dict(self.sheet_table_column_widths),
            "sheet_sort_column": self.sheet_sort_column,
            "sheet_sort_reverse": bool(self.sheet_sort_reverse),
            "sheet_panel_height": self.sheet_panel_height,
            "sheet_panel_scroll": float(self.sheet_panel_scroll),
            "sheet_tree_height": str(self.sheet_tree_height or "8"),
            "sheet_table_dwg_page": str(self.sheet_table_dwg_page or "split"),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "TitleblockSettings":
        if not isinstance(data, dict):
            return cls()
        files_raw = data.get("frame_files", [])
        files: list[str] = []
        if isinstance(files_raw, list):
            for item in files_raw:
                text = str(item or "").strip()
                if text:
                    files.append(text)
        tags_raw = data.get("selected_attrib_tags", [])
        tags: list[str] = []
        if isinstance(tags_raw, list):
            for item in tags_raw:
                text = str(item or "").strip()
                if text and text not in tags:
                    tags.append(text)
        all_tags_raw = data.get("all_attrib_tags", [])
        all_tags: list[str] = []
        if isinstance(all_tags_raw, list):
            for item in all_tags_raw:
                text = str(item or "").strip()
                if text and text not in all_tags:
                    all_tags.append(text)
        if not all_tags and tags:
            all_tags = list(tags)
        styles_raw = data.get("attrib_tag_styles", {})
        styles: dict[str, AttribTagStyle] = {}
        if isinstance(styles_raw, dict):
            for key, value in styles_raw.items():
                tag = str(key or "").strip()
                if tag:
                    styles[tag] = AttribTagStyle.from_dict(value)
        anchors_raw = data.get("tag_anchors", {})
        anchors: dict[str, TagAnchor] = {}
        if isinstance(anchors_raw, dict):
            for key, value in anchors_raw.items():
                tag = str(key or "").strip()
                if tag:
                    anchors[tag] = TagAnchor.from_dict(value)
        wires_raw = data.get("wire_links", {})
        wires: dict[str, WireLink] = {}
        if isinstance(wires_raw, dict):
            for key, value in wires_raw.items():
                tag = str(key or "").strip()
                if tag:
                    wires[tag] = WireLink.from_dict(value)
        frame_place_mode = parse_frame_place_mode(
            str(data.get("frame_place_mode", "") or DEFAULT_FRAME_PLACE_MODE)
        )
        stamp_source_mode = parse_stamp_source_mode(
            str(data.get("stamp_source_mode", "") or DEFAULT_STAMP_SOURCE_MODE)
        )
        fallback_state = PlaceModeWireState(
            tag_order=normalize_tag_name_list(data.get("wire_tag_order") or all_tags),
            selected_tags=list(tags),
            wire_links=dict(wires),
            attrib_tag_styles=dict(styles),
        )
        place_mode_states = seed_place_mode_wire_states(
            parse_place_mode_wire_states(data.get("place_mode_wire_states")),
            fallback_state,
        )
        active_key = wire_state_key(stamp_source=stamp_source_mode, place_mode=frame_place_mode)
        active_state = place_mode_states.get(active_key) or fallback_state
        if active_state.tag_order or active_state.wire_links or active_state.selected_tags:
            all_tags = list(active_state.tag_order) or all_tags
            tags = list(active_state.selected_tags)
            wires = dict(active_state.wire_links)
            if active_state.attrib_tag_styles:
                styles = dict(active_state.attrib_tag_styles)
        if "anchor_tags" in data:
            anchor_tags_raw = data.get("anchor_tags")
            if anchor_tags_raw is None:
                anchor_tags = None
            elif isinstance(anchor_tags_raw, list):
                anchor_tags = normalize_tag_name_list([str(item or "") for item in anchor_tags_raw])
            else:
                anchor_tags = []
        else:
            anchor_tags = None
        return cls(
            enabled=bool(data.get("enabled", False)),
            lg=str(data.get("lg", "") or DEFAULT_LG),
            ly=str(data.get("ly", "") or DEFAULT_LY),
            lc=str(data.get("lc", "") or DEFAULT_LC),
            lt=str(data.get("lt", "") or DEFAULT_LT),
            pn=str(data.get("pn", data.get("pt", "")) or DEFAULT_PN),
            match_tolerance=str(data.get("match_tolerance", "") or DEFAULT_MATCH_TOLERANCE),
            attrib_text_tolerance=str(
                data.get("attrib_text_tolerance", "") or DEFAULT_ATTRIB_TEXT_TOLERANCE
            ),
            range_x=str(data.get("range_x", "") or DEFAULT_RANGE_X),
            range_y=str(data.get("range_y", "") or DEFAULT_RANGE_Y),
            frame_files=files,
            frame_file_sizes=_parse_frame_file_sizes(data.get("frame_file_sizes")),
            all_attrib_tags=all_tags,
            selected_attrib_tags=tags,
            show_only_selected_attrib_tags=bool(data.get("show_only_selected_attrib_tags", False)),
            debug_attrib_positions=bool(data.get("debug_attrib_positions", False)),
            attrib_fill_mode=parse_attrib_fill_mode(
                str(data.get("attrib_fill_mode", "") or DEFAULT_ATTRIB_FILL_MODE)
            ),
            attrib_tag_styles=styles,
            attrib_table_height=str(
                data.get("attrib_table_height", "") or DEFAULT_ATTRIB_TABLE_HEIGHT
            ),
            frame_place_mode=frame_place_mode,
            stamp_source_mode=stamp_source_mode,
            stamp_width=str(data.get("stamp_width", "") or DEFAULT_STAMP_WIDTH),
            stamp_height=str(data.get("stamp_height", "") or DEFAULT_STAMP_HEIGHT),
            anchor_tags=anchor_tags,
            tag_anchors=anchors,
            wire_links=wires,
            wire_tag_order=normalize_tag_name_list(
                active_state.tag_order or data.get("wire_tag_order")
            ),
            place_mode_wire_states=place_mode_states,
            wire_show_only_selected=bool(data.get("wire_show_only_selected", False)),
            wire_text_count=str(data.get("wire_text_count", "") or ""),
            wire_stamp_items=normalize_wire_stamp_items(data.get("wire_stamp_items")),
            wire_stamp_primitives=normalize_wire_stamp_primitives(data.get("wire_stamp_primitives")),
            preview_frame_file=str(data.get("preview_frame_file", "") or ""),
            stamp_origin_x=str(data.get("stamp_origin_x", "") or ""),
            stamp_origin_y=str(data.get("stamp_origin_y", "") or ""),
            stamp_origin_file=str(data.get("stamp_origin_file", "") or ""),
            select_by_drawing_props=bool(data.get("select_by_drawing_props", False)),
            skip_outside_frames=bool(data.get("skip_outside_frames", False)),
            update_catalog_date=bool(data.get("update_catalog_date", False)),
            unrotate_cw90_frames=bool(data.get("unrotate_cw90_frames", False)),
            sheet_files=_parse_sheet_files(data.get("sheet_files")),
            sheet_table_column_widths=_parse_sheet_column_widths(
                data.get("sheet_table_column_widths")
            ),
            sheet_sort_column=str(data.get("sheet_sort_column", "") or "index"),
            sheet_sort_reverse=bool(data.get("sheet_sort_reverse", False)),
            sheet_panel_height=str(data.get("sheet_panel_height", "") or "280"),
            sheet_panel_scroll=_parse_sheet_scroll(data.get("sheet_panel_scroll", 0.0)),
            sheet_tree_height=str(data.get("sheet_tree_height", "") or "8"),
            sheet_table_dwg_page=str(data.get("sheet_table_dwg_page", "") or "split"),
        )


_JWW_CODE_SPLIT_RE = re.compile(r"[,，;；\s]+")


def _split_jww_codes(value: str, *, label: str) -> list[str]:
    parts = [item.strip() for item in _JWW_CODE_SPLIT_RE.split(str(value or "").strip()) if item.strip()]
    if not parts:
        raise ValueError(f"{label}不能为空。")
    return parts


def parse_jww_index(value: str, *, label: str, maximum: int) -> int:
    text = str(value or "").strip().lower()
    if not text:
        raise ValueError(f"{label}不能为空。")
    if text.startswith("0x"):
        number = int(text, 16)
    elif text.isdecimal():
        number = int(text, 10)
    else:
        number = int(text, 16)
    if number < 0 or number > maximum:
        raise ValueError(f"{label}必须是 0 到 {maximum} 之间的整数。")
    return number


def parse_jww_index_set(value: str, *, label: str, maximum: int) -> frozenset[int]:
    numbers: list[int] = []
    seen: set[int] = set()
    for part in _split_jww_codes(value, label=label):
        number = parse_jww_index(part, label=label, maximum=maximum)
        if number in seen:
            continue
        seen.add(number)
        numbers.append(number)
    return frozenset(numbers)


def parse_jww_pen(value: str, *, label: str) -> int:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label}不能为空。")
    number = int(text)
    if number < 1 or number > 9:
        raise ValueError(f"{label}必须是 1 到 9 的整数（与 JWW 脚本 lc/lt 一致）。")
    return number


def parse_jww_pen_set(value: str, *, label: str) -> frozenset[int]:
    numbers: list[int] = []
    seen: set[int] = set()
    for part in _split_jww_codes(value, label=label):
        number = parse_jww_pen(part, label=label)
        if number in seen:
            continue
        seen.add(number)
        numbers.append(number)
    return frozenset(numbers)


def parse_optional_jww_pn(value: str, *, label: str = "pn（点色）") -> frozenset[int] | None:
    text = str(value or "").strip()
    if not text:
        return None
    parts = [item.strip() for item in re.split(r"[,，;；\s]+", text) if item.strip()]
    colors: set[int] = set()
    for part in parts:
        number = int(part)
        if number < 1 or number > 9:
            raise ValueError(
                f"{label}必须是 1 到 9 的整数，多个用逗号分隔（如 1,5），留空表示不限点色。"
            )
        colors.add(number)
    if not colors:
        return None
    return frozenset(colors)


def parse_match_tolerance(value: str) -> float:
    text = str(value or "").strip()
    if not text:
        raise ValueError("图框尺寸容差不能为空。")
    number = float(text)
    if number < 0:
        raise ValueError("图框尺寸容差不能为负数。")
    return number


def parse_attrib_text_tolerance(value: str) -> float:
    text = str(value or "").strip()
    if not text:
        raise ValueError("图块标签属性值位置容差不能为空。")
    number = float(text)
    if number < 0:
        raise ValueError("图块标签属性值位置容差不能为负数。")
    return number


def parse_titleblock_range(value: str, *, label: str) -> float:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label}不能为空。")
    number = float(text)
    if number <= 0:
        raise ValueError(f"{label}必须大于 0。")
    return number


def titleblock_layer_name(lg: int, ly: int) -> str:
    return f"{lg}-{ly}"


def temp_frame_layer_names(settings: TitleblockSettings) -> frozenset[str]:
    lgs = parse_jww_index_set(settings.lg, label="lg（图层组）", maximum=15)
    lys = parse_jww_index_set(settings.ly, label="ly（图层）", maximum=15)
    return frozenset(titleblock_layer_name(lg, ly) for lg in lgs for ly in lys)


def describe_temp_frame_filter(settings: TitleblockSettings) -> str:
    layers = sorted(temp_frame_layer_names(settings))
    lcs = sorted(parse_jww_pen_set(settings.lc, label="lc（线色）"))
    lts = sorted(parse_jww_pen_set(settings.lt, label="lt（线型）"))
    pn = parse_optional_jww_pn(getattr(settings, "pn", "") or "", label="pn（点色）")
    pn_text = f"pn={','.join(str(item) for item in sorted(pn))}" if pn else "pn=不限"
    layer_text = "、".join(layers)
    lc_text = ",".join(str(item) for item in lcs)
    lt_text = ",".join(str(item) for item in lts)
    return (
        f"图层 {layer_text}（lg={str(settings.lg).strip()}，ly={str(settings.ly).strip()}），"
        f"lc={lc_text}，lt={lt_text}，{pn_text}"
    )


def _parse_frame_file_sizes(raw: Any) -> dict[str, dict[str, str]]:
    sizes: dict[str, dict[str, str]] = {}
    if not isinstance(raw, dict):
        return sizes
    for key, value in raw.items():
        path = str(key or "").strip()
        if not path or not isinstance(value, dict):
            continue
        width = str(value.get("width", "") or "").strip()
        height = str(value.get("height", "") or "").strip()
        if not width or not height:
            continue
        sizes[path] = {"width": width, "height": height}
    return sizes


def _parse_sheet_files(raw: Any) -> list[Any]:
    from jww_to_dwg.sheet_select import parse_sheet_file_states

    return parse_sheet_file_states(raw)


def _parse_sheet_column_widths(raw: Any) -> dict[str, int]:
    from jww_to_dwg.sheet_select import normalize_sheet_column_widths

    return normalize_sheet_column_widths(raw)


def _parse_sheet_scroll(raw: Any) -> float:
    try:
        value = float(raw or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(value, 1.0))


def writeback_attrib_tags(settings: TitleblockSettings) -> set[str]:
    """Tags that conversion will actually fill: checked and wired, else all wired."""
    if dwg_mode_is_read_only(settings):
        return set()
    wired = {str(tag).strip() for tag in resolved_wire_targets(settings) if str(tag).strip()}
    selected = {str(tag).strip() for tag in settings.selected_attrib_tags if str(tag).strip()}
    if selected:
        return selected & wired if wired else selected
    return wired


def validate_titleblock_settings(settings: TitleblockSettings) -> None:
    if (
        not settings.enabled
        and not bool(getattr(settings, "select_by_drawing_props", False))
    ):
        return
    parse_jww_index_set(settings.lg, label="lg（图层组）", maximum=15)
    parse_jww_index_set(settings.ly, label="ly（图层）", maximum=15)
    parse_jww_pen_set(settings.lc, label="lc（线色）")
    parse_jww_pen_set(settings.lt, label="lt（线型）")
    parse_optional_jww_pn(getattr(settings, "pn", "") or "", label="pn（点色）")
    if not settings.enabled:
        return
    parse_match_tolerance(settings.match_tolerance)
    parse_titleblock_range(settings.range_x, label="图签范围 X")
    parse_titleblock_range(settings.range_y, label="图签范围 Y")
    parse_attrib_table_height(settings.attrib_table_height)
    files = [str(path).strip() for path in settings.frame_files if str(path).strip()]
    if not files:
        raise ValueError("已启用套图框，请至少指定一个 CAD 图框文件。")
    mode = parse_attrib_fill_mode(settings.attrib_fill_mode)
    wired = set(resolved_wire_targets(settings))
    style_tags = [tag for tag in settings.selected_attrib_tags if tag in wired]
    if place_mode_fills_attribs(settings.frame_place_mode) and mode == "manual" and style_tags:
        missing = [
            tag
            for tag in style_tags
            if tag not in settings.attrib_tag_styles
            or not str(settings.attrib_tag_styles[tag].height or "").strip()
            or not str(settings.attrib_tag_styles[tag].width_factor or "").strip()
        ]
        if missing:
            preview = "、".join(missing[:6])
            if len(missing) > 6:
                preview += "…"
            raise ValueError(
                f"手动填写标签属性时，已连线的图签须填写字高和宽度因子：{preview}"
            )
        for tag in style_tags:
            style = settings.attrib_tag_styles.get(tag)
            if style is None:
                continue
            parse_attrib_tag_height(style.height, label=f"图签「{tag}」")
            parse_attrib_tag_width_factor(style.width_factor, label=f"图签「{tag}」")
