from __future__ import annotations

import re
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from typing import Any

# JWW sometimes prefixes a string with a font name and a separator byte.
_FONT_PREFIX_RE = re.compile(r"^(?:\x04)?宋体[\s\S]?")


# ezjww mislabels ANSI fields; mainland JWW stores GBK/GB18030 there.
_MISREAD_CODEC = "cp932"


def _is_private_or_replacement(char: str) -> bool:
    code = ord(char)
    return char == "\ufffd" or 0xE000 <= code <= 0xF8FF


def _looks_like_misread(text: str) -> bool:
    for char in text:
        code = ord(char)
        if _is_private_or_replacement(char):
            return True
        if 0xFF61 <= code <= 0xFF9F:
            return True
        if 0x3040 <= code <= 0x30FF:
            return True
        if 0x30A0 <= code <= 0x30FF:
            return True
    return False


def _chinese_quality(text: str) -> int:
    score = 0
    for char in text:
        code = ord(char)
        if 0x4E00 <= code <= 0x9FFF:
            score += 2
        elif 0x3000 <= code <= 0x303F:
            score += 1
        elif 0xFF61 <= code <= 0xFF9F:
            score -= 4
        elif 0x3040 <= code <= 0x30FF:
            score -= 3
        elif 0xE000 <= code <= 0xF8FF:
            score -= 5
        elif char == "\ufffd":
            score -= 6
    return score


def _misread_signature(text: str) -> str:
    parts: list[str] = []
    for char in text:
        if _is_private_or_replacement(char):
            parts.append("?")
        else:
            parts.append(char)
    return "".join(parts)


def _decode_chinese_bytes(raw: bytes) -> str | None:
    payload = raw.split(b"\x00", 1)[0]
    if not payload:
        return None
    for encoding in ("gb18030", "gbk"):
        try:
            text = payload.decode(encoding)
        except UnicodeDecodeError:
            continue
        if text and "\ufffd" not in text:
            return text
    try:
        return payload.decode("gb18030", errors="replace")
    except UnicodeDecodeError:
        return None


def _misdecode_ansi_bytes(raw: bytes) -> str | None:
    payload = raw.split(b"\x00", 1)[0]
    if not payload:
        return None
    try:
        return payload.decode(_MISREAD_CODEC, errors="replace")
    except UnicodeDecodeError:
        return None


def _utf16_cstring_in_file(text: str, data: bytes) -> bool:
    try:
        raw = text.encode("utf-16le")
    except UnicodeEncodeError:
        return False
    return raw + b"\x00\x00" in data


def _register_repair(
    repairs: dict[str, str],
    wrong: str,
    recovered: str,
) -> None:
    if not wrong or not recovered or wrong == recovered:
        return
    if "\ufffd" in recovered:
        return
    if not (_looks_like_misread(wrong) or _chinese_quality(recovered) > _chinese_quality(wrong)):
        return
    existing = repairs.get(wrong)
    if existing is None or _chinese_quality(recovered) >= _chinese_quality(existing):
        repairs[wrong] = recovered
    signature = _misread_signature(wrong)
    if signature and signature != wrong:
        existing_sig = repairs.get(signature)
        if existing_sig is None or _chinese_quality(recovered) >= _chinese_quality(existing_sig):
            repairs[signature] = recovered


def _register_line_repairs(
    repairs: dict[str, str],
    recovered: str,
    wrong: str,
) -> None:
    _register_repair(repairs, wrong, recovered)
    if "\n" not in recovered and "\n" not in wrong:
        return
    recovered_lines = recovered.split("\n")
    wrong_lines = wrong.split("\n")
    if len(recovered_lines) != len(wrong_lines):
        return
    for gbk_line, wrong_line in zip(recovered_lines, wrong_lines):
        _register_repair(repairs, wrong_line.strip(), gbk_line.strip())


def _roundtrip_gbk_from_misread(text: str) -> str | None:
    try:
        raw = text.encode(_MISREAD_CODEC)
    except UnicodeEncodeError:
        return None
    recovered = _decode_chinese_bytes(raw)
    if recovered and recovered != text and _chinese_quality(recovered) > _chinese_quality(text):
        return recovered
    return None


def build_jww_gbk_string_map(data: bytes) -> dict[str, str]:
    """Map mis-decoded JWW ANSI strings to GBK/GB18030 Simplified Chinese."""
    mapping: dict[str, str] = {}
    if not data:
        return mapping
    for part in data.split(b"\x00"):
        if len(part) < 2 or len(part) > 400:
            continue
        if part.isascii():
            continue
        if any(byte < 0x20 and byte not in (0x09, 0x0A, 0x0D) for byte in part):
            continue
        recovered = _decode_chinese_bytes(part)
        if not recovered or "\ufffd" in recovered:
            continue
        wrong = _misdecode_ansi_bytes(part)
        if not wrong:
            continue
        _register_line_repairs(mapping, recovered, wrong)
    return mapping


def _apply_substring_repairs(text: str, repairs: dict[str, str]) -> str:
    if not text or not repairs:
        return text
    value = text
    keys = sorted((key for key in repairs if len(key) >= 4), key=len, reverse=True)
    for key in keys:
        if not _looks_like_misread(key):
            continue
        recovered = repairs[key]
        if key in value:
            value = value.replace(key, recovered)
            continue
        signature = _misread_signature(value)
        if key == signature:
            value = recovered
        elif _looks_like_misread(value) and key in signature:
            value = signature.replace(key, recovered)
    return value


def _recover_by_file_signature(text: str, data: bytes) -> str | None:
    sig = _misread_signature(text)
    if len(sig) < 4:
        return None
    for part in data.split(b"\x00"):
        if len(part) < 4 or len(part) > 160:
            continue
        if any(byte < 0x20 and byte not in (0x09, 0x0A, 0x0D) for byte in part):
            continue
        wrong = _misdecode_ansi_bytes(part)
        if not wrong or _misread_signature(wrong) != sig:
            continue
        recovered = _decode_chinese_bytes(part)
        if (
            recovered
            and "\ufffd" not in recovered
            and _chinese_quality(recovered) > _chinese_quality(text)
        ):
            return recovered
    return None


@lru_cache(maxsize=8)
def _file_misread_lookup(data: bytes) -> dict[str, str]:
    return build_jww_gbk_string_map(data)


def collect_jww_byte_repairs(
    source_path: str | Path,
    diagnostics: list[dict[str, Any]] | None,
    *,
    data: bytes | None = None,
) -> dict[str, str]:
    """Re-decode JWW ANSI CStrings as GBK/GB18030 Simplified Chinese."""
    if data is None:
        try:
            data = Path(source_path).read_bytes()
        except OSError:
            data = b""
    repairs = dict(_file_misread_lookup(data))
    if not diagnostics:
        return repairs
    for item in diagnostics:
        if not isinstance(item, dict):
            continue
        if str(item.get("code", "") or "") != "CP932_DECODE_REPLACED":
            continue
        details = item.get("details", {})
        if not isinstance(details, dict):
            continue
        try:
            offset = int(details.get("byte_offset", -1))
            length = int(details.get("byte_length", 0))
        except (TypeError, ValueError):
            continue
        if offset < 0 or length <= 0 or offset + length > len(data):
            continue
        raw = data[offset : offset + length]
        recovered = _decode_chinese_bytes(raw)
        if not recovered:
            continue
        wrong = _misdecode_ansi_bytes(raw)
        if not wrong:
            continue
        _register_line_repairs(repairs, recovered, wrong)
    return repairs


def _lookup_repair(
    value: str,
    repairs: dict[str, str] | None,
    file_bytes: bytes | None,
) -> str | None:
    if repairs:
        if value in repairs:
            return repairs[value]
        signature = _misread_signature(value)
        if signature in repairs:
            return repairs[signature]
    if file_bytes:
        indexed = _file_misread_lookup(file_bytes)
        if value in indexed:
            return indexed[value]
        signature = _misread_signature(value)
        if signature in indexed:
            return indexed[signature]
    # Only round-trip CP932→GBK when the string still looks like a Japanese
    # mis-decode. Greek letters such as β/φ exist in both code pages at
    # different bytes; re-encoding a correct Unicode β as CP932 and decoding
    # as GBK turns it into CJK (e.g. 叝), which is worse than leaving it.
    if _looks_like_misread(value):
        return _roundtrip_gbk_from_misread(value)
    return None


def _digit_tokens(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\d+", text))


def _fuzzy_lookup_repair(text: str, repairs: dict[str, str] | None) -> str | None:
    """Match ezjww CP932 replacement text to Python CP932 of the same GBK bytes."""
    if not repairs or not _looks_like_misread(text) or len(text) < 6:
        return None
    digits = _digit_tokens(text)
    best: str | None = None
    best_ratio = 0.0
    for wrong, recovered in repairs.items():
        if len(wrong) < 6:
            continue
        wrong_digits = _digit_tokens(wrong)
        recovered_digits = _digit_tokens(recovered)
        if digits and digits != wrong_digits and digits != recovered_digits:
            continue
        ratio = SequenceMatcher(None, text, wrong).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best = recovered
    if best is not None and best_ratio >= 0.78:
        return best
    return None


def _strip_jww_font_prefix(text: str) -> str:
    stripped = _FONT_PREFIX_RE.sub("", text, count=1)
    return stripped.replace("\x04", "").replace("\x80", "")


def repair_jww_simplified_chinese(
    text: str,
    *,
    byte_repairs: dict[str, str] | None = None,
    file_bytes: bytes | None = None,
) -> str:
    """Interpret JWW text as Simplified Chinese (GBK/GB18030)."""
    value = str(text or "")
    if not value:
        return value
    if value.isascii():
        return _strip_jww_font_prefix(value)
    if file_bytes and _utf16_cstring_in_file(value, file_bytes):
        return _strip_jww_font_prefix(value)
    recovered = _lookup_repair(value, byte_repairs, file_bytes)
    if recovered and recovered != value:
        value = recovered
    elif _looks_like_misread(value):
        roundtrip = _roundtrip_gbk_from_misread(value)
        if roundtrip and roundtrip != value:
            value = roundtrip
    combined: dict[str, str] = {}
    if byte_repairs:
        combined.update(byte_repairs)
    if file_bytes:
        combined.update(_file_misread_lookup(file_bytes))
    if combined and _looks_like_misread(value):
        fuzzy = _fuzzy_lookup_repair(value, combined)
        if fuzzy:
            value = fuzzy
    if combined and _looks_like_misread(value):
        replaced = _apply_substring_repairs(value, combined)
        if _chinese_quality(replaced) > _chinese_quality(value):
            value = replaced
    if file_bytes and _looks_like_misread(value) and any(
        ch == "\ufffd" or 0xE000 <= ord(ch) <= 0xF8FF for ch in value
    ):
        from_file = _recover_by_file_signature(value, file_bytes)
        if from_file:
            value = from_file
    return _strip_jww_font_prefix(value)


def repair_jww_object_strings(
    obj: Any,
    *,
    byte_repairs: dict[str, str] | None = None,
    file_bytes: bytes | None = None,
) -> int:
    """Replace mis-decoded strings in nested dict/list structures."""
    repaired = 0
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(value, str):
                fixed = repair_jww_simplified_chinese(
                    value,
                    byte_repairs=byte_repairs,
                    file_bytes=file_bytes,
                )
                if fixed != value:
                    obj[key] = fixed
                    repaired += 1
            else:
                repaired += repair_jww_object_strings(
                    value,
                    byte_repairs=byte_repairs,
                    file_bytes=file_bytes,
                )
    elif isinstance(obj, list):
        for index, item in enumerate(obj):
            if isinstance(item, str):
                fixed = repair_jww_simplified_chinese(
                    item,
                    byte_repairs=byte_repairs,
                    file_bytes=file_bytes,
                )
                if fixed != item:
                    obj[index] = fixed
                    repaired += 1
            else:
                repaired += repair_jww_object_strings(
                    item,
                    byte_repairs=byte_repairs,
                    file_bytes=file_bytes,
                )
    return repaired


def repair_entity_text_contents(
    entities: list[dict[str, Any]],
    *,
    byte_repairs: dict[str, str] | None = None,
    file_bytes: bytes | None = None,
) -> int:
    """Restore Simplified Chinese on TEXT entity content fields."""
    repaired = 0
    for entity in entities:
        if str(entity.get("type", "")).upper() != "TEXT":
            continue
        content = str(entity.get("content", ""))
        fixed = repair_jww_simplified_chinese(
            content,
            byte_repairs=byte_repairs,
            file_bytes=file_bytes,
        )
        if fixed != content:
            entity["content"] = fixed
            repaired += 1
    return repaired
