from __future__ import annotations

import re

_LOG_FAILURE_COUNT = re.compile(r"失败\s*(\d+)")
_LOG_MISSING_COUNT = re.compile(r"缺少\s*(\d+)\s*项")
_LOG_UNMATCHED_ANCHORS = re.compile(r"未匹配\s*(\d+)\s*处")
_LOG_LEFTOVER_COUNT = re.compile(r"未对应(?:单行)?文字\s*(\d+)\s*条")
_LOG_FRAME_MISMATCH = re.compile(r"框套失败\s*(\d+)\s*个")
_LOG_UNMATCHED_FRAMES = re.compile(r"共有\s*(\d+)\s*个临时图框框套失败")
_LOG_SKIPPED_ENTITIES = re.compile(r"跳过\s*(\d+)\s*个")
_LOG_UNSUPPORTED_TYPES = re.compile(r"暂不支持的图元类型")

_COUNT_ERROR_PATTERNS = (
    _LOG_FAILURE_COUNT,
    _LOG_MISSING_COUNT,
    _LOG_UNMATCHED_ANCHORS,
    _LOG_LEFTOVER_COUNT,
    _LOG_FRAME_MISMATCH,
    _LOG_UNMATCHED_FRAMES,
    _LOG_SKIPPED_ENTITIES,
)

_ERROR_PHRASES = (
    "错误：",
    "异常",
    "中止",
    "未找到位置对应",
    "未继续拆分",
    "未继续合成",
    "合成失败",
    "批量转换失败",
    "拆分失败",
    "打印 PDF 失败",
    "合并 PDF 失败",
    "转换失败",
    "ODA 转换失败",
    "ODA 转换返回码",
    "不中止整批",
    "命名失败",
    "未生成 DWG",
    "图签回写不完整",
    "图签回写异常",
    "图签锚点写字未完成",
    "依赖检查未通过",
    "无法读取",
    "无法打开",
    "未能关闭",
    "未能删除",
    "未能按图签命名",
    "未能从图框读取",
)

_WARNING_PHRASES = (
    "警告",
    "未找到用户指定的 JWW 临时图框线",
    "未找到指定的 JWW 临时图框线",
    "未识别到图框",
    "未找到符合条件的图纸目录",
    "未读到图签",
    "沿用 JWW 文件名",
    "已改连",
    "INSERT 图元未展开",
    "块属性标签与多数不一致",
    "暂不支持",
    "所有文件均因未勾选图纸而跳过",
    "未继续",
    "图框内没有图元",
    "图形仍全部转换",
    "日期未改",
)

_SUCCESS_PREFIXES = (
    "文件：共",
    "套图框：",
    "图签回写：",
    "图签回写汇总：",
    "图签锚点写字：",
    "图签锚点写字汇总：",
    "完成：成功",
)

_KEY_PREFIXES = (
    "程序已启动",
    "开始批量",
    "开始读取",
    "开始合成",
    "开始拆分",
    "调用 ODA",
    "正在读取 CAD 图框文件尺寸",
    "已连接后台 CAD",
    "已读取 CAD 图框尺寸",
    "已读取：",
    "已暂停",
    "已继续",
    "正在取消",
    "已取消",
    "用户已取消",
    "日志已复制",
    "依赖检查完成",
    "-------- 依赖检查完成",
    "各张 DWG 图签构成一致",
)

_KEY_PHRASES = (
    "-> DWG 完成",
    "-> PDF 完成",
    "-> DXF 已生成",
    "图纸目录日期已改为",
    "摆正为横版",
)


def _match_count(pattern: re.Pattern[str], message: str) -> int | None:
    match = pattern.search(message)
    if not match:
        return None
    if not match.lastindex:
        return 1
    return int(match.group(1))


def _body(message: str) -> str:
    return message.strip()


def log_tag_for_message(message: str) -> str | None:
    if "!!" in message:
        return "log_error"
    if any(phrase in message for phrase in _WARNING_PHRASES):
        return "log_warning"
    if _LOG_UNSUPPORTED_TYPES.search(message):
        return "log_warning"

    for pattern in _COUNT_ERROR_PATTERNS:
        count = _match_count(pattern, message)
        if count is not None and count > 0:
            return "log_error"

    if any(phrase in message for phrase in _ERROR_PHRASES):
        return "log_error"

    stripped = _body(message)
    if stripped.startswith("==========") and stripped.endswith("=========="):
        return "log_success"
    if stripped.startswith("--------") and stripped.endswith("--------"):
        return "log_key"

    if any(message.startswith(prefix) for prefix in _SUCCESS_PREFIXES):
        return "log_success"
    if any(stripped.startswith(prefix) for prefix in _KEY_PREFIXES):
        return "log_key"
    if any(phrase in message for phrase in _KEY_PHRASES):
        return "log_key"

    return None
