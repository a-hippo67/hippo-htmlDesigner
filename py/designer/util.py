# -*- coding: utf-8 -*-
"""小工具：临时类清洗、字节估算、编码识别、doctype 切分。

「临时类清洗」是条硬约定：编辑器自己用的高亮类（hd-sel / hd-hover /
hd-cell-sel / hd-cell-anchor）绝不能写进用户文件，所有序列化/导出都要过这里。
"""

from __future__ import annotations

import itertools
import re
from typing import Optional, Tuple

#: 编辑器临时类（只服务即时高亮）
_RUNTIME_CLASS = re.compile(r"^hd-(sel|hover|cell-sel|cell-anchor)$")

_COUNT = itertools.count(1)


def uid(prefix: str = "id") -> str:
    return "%s_%d" % (prefix, next(_COUNT))


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def is_runtime_class(name: str) -> bool:
    return bool(_RUNTIME_CLASS.match(str(name or "")))


def clean_class(value: Optional[str]) -> str:
    """把一串 class 里编辑器自己的临时类全部剔除。"""
    parts = str("" if value is None else value).split()
    return " ".join(p for p in parts if p and not _RUNTIME_CLASS.match(p))


def esc(s) -> str:
    return (str("" if s is None else s)
            .replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


# ---------------------------------------------------------------- 值的写法
#: 属性值在**单行输入框**里怎么显示：控制字符写成看得见的转义序列。
#: 光靠浏览器的转义不够 —— `"` 会被序列化成 `&quot;`（对，但看不出原样），
#: 而换行是**真的换行**，在单行框里根本编不出来。所以统一一套写法：
#:
#:     \n 换行    \r 回车    \t 制表符    \\ 反斜杠    \" 双引号
#:
#: 存盘时再换回真字符（`canvas.serialize` 会把属性值里的换行写成 `&#10;`，
#: 免得源码里出现「折行的属性」）。
_VALUE_ESC = (("\\", "\\\\"), ("\n", "\\n"), ("\r", "\\r"), ("\t", "\\t"))


def encode_value(value) -> str:
    """真值 → 单行输入框里的写法（控制字符转义）。"""
    out = str("" if value is None else value)
    for raw, shown in _VALUE_ESC:
        out = out.replace(raw, shown)
    return out


#: 认得的转义。不认识的（如正则里的 `\\d`）原样留着 —— 别把用户写的东西吃掉。
_UNESCAPE = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", '"': '"', "'": "'"}


def decode_value(text) -> str:
    """单行输入框里的写法 → 真值。"""
    s = str("" if text is None else text)
    out, i, n = [], 0, len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n and s[i + 1] in _UNESCAPE:
            out.append(_UNESCAPE[s[i + 1]])
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def fmt_bytes(n: int) -> str:
    """字节数 → 人类可读。"""
    if not n:
        return "0 B"
    units = ["B", "KB", "MB", "GB"]
    i = 0
    v = float(n)
    while v >= 1024 and i < len(units) - 1:
        v /= 1024
        i += 1
    return ("%d %s" % (v, units[i])) if i == 0 else \
           ("%.1f %s" % (v, units[i]) if v < 10 else "%.0f %s" % (v, units[i]))


def estimate_bytes(s: Optional[str]) -> int:
    """估算字符串在内存里的占用（UTF-16 粗估）。"""
    if not s:
        return 0
    return sum(2 if ord(c) > 0xFF else 1 for c in s)


# ------------------------------------------------------------------ 编码

_CHARSET = re.compile(rb"charset\s*=\s*[\"']?([\w-]+)", re.I)

#: 这些名字一律按 GBK 解（gb18030 是 gbk 的超集，Python 的 gbk 编解码器
#: 处理常见中文够用）
_GBK_ALIASES = {"gbk", "gb2312", "gb18030", "gb-2312", "cp936", "ms936"}


def decode_bytes(data: bytes) -> Tuple[str, str]:
    """解出文本并返回它实际用的编码名。

    顺序：先看文档头里的 meta charset（GBK 系就走 GBK），否则 UTF-8 严格解，
    失败再退回 GBK，最后兜底 UTF-8（替换非法字节）。和 HTML 版行为一致。
    """
    m = _CHARSET.search(data[:4096])
    declared = m.group(1).decode("ascii", "ignore").lower() if m else ""
    if declared in _GBK_ALIASES:
        try:
            return data.decode("gbk"), "gbk"
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("gbk"), "gbk"
    except UnicodeDecodeError:
        return data.decode("utf-8", "replace"), "utf-8"


#: GBK 系编码写出时统一转 UTF-8，免得出现「文件是 UTF-8、声明却是 gbk」
_META_TAG = re.compile(r"<meta[^>]*charset[^>]*>", re.I)


def ensure_utf8_meta(html: str) -> str:
    """确保文档声明了 utf-8 编码（我们磁盘上写的就是 UTF-8）。"""
    if not _META_TAG.search(html[:4096]):
        return html
    return _META_TAG.sub('<meta charset="utf-8">', html, count=1)


# ------------------------------------------------------------------ doctype

_DOCTYPE = re.compile(r"^\s*(<!doctype[^>]*>)", re.I)


def split_doctype(html: str) -> Tuple[str, str]:
    """拆出 doctype 与正文，便于「就地替换 DOM」时保留原始 doctype。"""
    m = _DOCTYPE.match(html)
    if not m:
        return "<!DOCTYPE html>", html
    return m.group(1), html[m.end():]


def read_text(path: str) -> Tuple[str, str]:
    with open(path, "rb") as fh:
        data = fh.read()
    return decode_bytes(data)


def write_text(path: str, text: str) -> int:
    """统一落 UTF-8，并把 doc 里的 charset 声明同步成 utf-8。

    末尾保证有一个换行：画布序列化出来的文本（`serialize`）结尾不带换行 ——
    带了反而会被 HTML 解析器塞进 <body> 变成多余空行，越刷新越长。
    """
    body = text if text.endswith("\n") else text + "\n"
    data = ensure_utf8_meta(body).encode("utf-8")
    with open(path, "wb") as fh:
        fh.write(data)
    return len(data)
