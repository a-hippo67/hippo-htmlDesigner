# -*- coding: utf-8 -*-
"""内容层：关键词库的编译与检索（HTML 版 content/keywords.js 的 Python 移植）。

把 kw_html.py / kw_css.py / kw_js.py 里的紧凑行编译成 Keyword 对象：

    Keyword(lang, kind, k, desc, ins, cat, ...)

  · k       词条名 / 函数签名
  · desc    一句话释义
  · ins     插入模板，$ 表示插入后光标落点
  · vals    取值列表（CSS 属性）
  · params  参数规范（JS）/ 关键属性（HTML 元素）
  · ret     返回值或备注

本模块只做数据变换与检索，**不 import 任何 UI / 逻辑模块** —— 这条约定
（内容层不反向依赖逻辑层）由回归测试强制检查。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .kw_css import KW_RAW_CSS
from .kw_html import KW_RAW_HTML
from .kw_js import KW_RAW_JS

KW_RAW = {"html": KW_RAW_HTML, "css": KW_RAW_CSS, "js": KW_RAW_JS}

LANG_LABEL = {"html": "HTML", "css": "CSS", "js": "JS"}

# 空元素：插入模板不带闭合标签
VOID_TAGS = frozenset((
    "area base br col embed hr img input link meta param source track wbr "
    "command keygen menuitem"
).split())


@dataclass
class Keyword:
    """一条词条。字段与 JS 版一一对应，多出来的都给了默认值。"""

    lang: str
    kind: str
    k: str
    desc: str = ""
    ins: str = ""
    cat: str = ""
    vals: List[str] = field(default_factory=list)
    params: str = ""
    ret: str = ""
    tag: str = ""
    attr: str = ""
    boolean: bool = False

    def haystack(self) -> str:
        parts = [self.k, self.desc, self.params, self.ret]
        if self.vals:
            parts.append(" ".join(self.vals))
        return " ".join(parts).lower()

    def detail(self) -> dict:
        """词条详情（给「右键查看说明」用）：纯数据，不带 UI。"""
        lines = [("释义", self.desc)]
        if self.params:
            lines.append(("参数" if self.lang == "js" else "关键属性", self.params))
        if self.ret:
            lines.append(("返回值" if self.lang == "js" else "取值", self.ret))
        if self.vals:
            lines.append(("常用取值", " · ".join(self.vals)))
        lines.append(("分类", self.cat))
        return {
            "title": self.k,
            "lines": [(a, b) for a, b in lines if b],
            "code": self.ins.replace("$", ""),
        }


# ------------------------------------------------------------------ 编译工具

_CJK = re.compile(r"[\u4e00-\u9fff]")
_RAW_CJK = re.compile(r"^\s*[\u4e00-\u9fff]")
_PROPSHAPE = re.compile(r"^[a-zA-Z-]+$")
_HAS_CODEISH = re.compile(r"[()\[\]'\"]")


def _at(parts: List[str], i: int, dft: str = "") -> str:
    """JS 里 f[i] 越界是 undefined（falsy）；Python 会 IndexError，这里抹平。"""
    return parts[i] if i < len(parts) else dft


def is_category(line: str) -> bool:
    return line[:1] == "#" and "|" not in line


def has_cjk(s: str) -> bool:
    return bool(_CJK.search(s))


def is_raw_cjk(s: str) -> bool:
    return bool(_RAW_CJK.match(s))


def caret_in_parens(sig: str) -> str:
    """把 $ 插到第一个括号里（"arr.map(cb)" → "arr.map($cb)"）。"""
    i = sig.find("(")
    return sig if i < 0 else sig[:i + 1] + "$" + sig[i + 1:]


def first_variant(k: str) -> str:
    """多个写法并列时只取第一个（"el.children / childNodes" → "el.children"）。"""
    return k.split(" / ")[0].strip()


def first_value(raw_values: str) -> str:
    """取第一个取值：逗号分隔只取首段，括号没配平就当没有（如 repeat(3, 1fr)）。"""
    seg = (raw_values or "").split(",")[0].strip()
    return seg if seg.count("(") == seg.count(")") else ""


def _compile_html(raw) -> List[Keyword]:
    out: List[Keyword] = []
    cat = ""
    for line in raw:
        if is_category(line):
            cat = line[1:]
            continue
        f = line.split("|")
        kind = _at(f, 0).strip()
        if kind == "E":
            tag = _at(f, 1)
            tpl = _at(f, 4)
            is_void = tag in VOID_TAGS
            auto = "<%s>" % tag if is_void else "<%s>$</%s>" % (tag, tag)
            out.append(Keyword(
                lang="html", kind="el", k="<%s>" % tag, tag=tag,
                desc=_at(f, 2), params=_at(f, 3).replace(",", "、"),
                ins=tpl or auto, cat=cat))
        elif kind == "A":
            name = _at(f, 1)
            boolean = name.startswith("!")
            if boolean:
                name = name[1:]
            example = _at(f, 3)
            # f[3] 是示例（形如 ` id="$myId"`），它本身就是插入模板：光标落在引号里
            out.append(Keyword(
                lang="html", kind="attr", k=name + " 属性", attr=name,
                boolean=boolean, desc=_at(f, 2),
                params="布尔属性（写上即生效）" if boolean else example,
                ins=example or (" " + name if boolean else ' %s="$"' % name),
                cat=cat))
    return out


def _compile_css(raw) -> List[Keyword]:
    out: List[Keyword] = []
    cat = ""
    for line in raw:
        if is_category(line):
            cat = line[1:]
            continue
        f = line.split("|")
        name = _at(f, 0).strip()
        if not name:
            continue
        raw_vals = _at(f, 2)
        vals = [s.strip() for s in raw_vals.split(",") if s.strip() and s.strip() != "—"]
        tpl = _at(f, 3)
        if tpl:
            ins = tpl
        else:
            first = name.split("/")[0].strip()
            if _PROPSHAPE.match(first):
                # 光标落在取值开头：`color: $#333;` —— 直接敲就把示例值替换掉
                ins = "%s: $%s;" % (first, first_value(raw_vals))
            else:
                ins = caret_in_parens(name)
        out.append(Keyword(
            lang="css", kind="prop" if vals else "syntax", k=name,
            desc=_at(f, 1), vals=vals, ins=ins, cat=cat))
    return out


def _compile_js(raw) -> List[Keyword]:
    out: List[Keyword] = []
    cat = ""
    for line in raw:
        if is_category(line):
            cat = line[1:]
            continue
        f = line.split("|")
        k = _at(f, 0).strip()
        if not k:
            continue
        params = ret = ""
        if len(f) >= 5 and f[4]:
            params, ret, ins = _at(f, 2), _at(f, 3), f[4]
        elif len(f) == 4:
            params, ret = _at(f, 2), _at(f, 3)
            ins = caret_in_parens(first_variant(k))
        else:
            ins = _at(f, 2) or caret_in_parens(first_variant(k))
        # 推导出来只是个裸名字、而第三段本身就是一句可用代码
        # （如 `new FormData(form)`）→ 用它
        if (not _HAS_CODEISH.search(ins) and "(" in params
                and not re.match(r"^[\w$.[\]]+\s*\??:", params)):
            ins = params
        # 概念词条兜底，别把中文当代码插
        if has_cjk(ins) and is_raw_cjk(ins):
            ins = caret_in_parens(first_variant(k))
        out.append(Keyword(
            lang="js", kind="api" if "(" in k else "syntax", k=k,
            desc=_at(f, 1), params=params, ret=ret, ins=ins, cat=cat))
    return out


KEYWORDS: Dict[str, List[Keyword]] = {
    "html": _compile_html(KW_RAW["html"]),
    "css": _compile_css(KW_RAW["css"]),
    "js": _compile_js(KW_RAW["js"]),
}


def _unique_cats(items: List[Keyword]) -> List[str]:
    seen, out = set(), []
    for it in items:
        if not it.cat or it.cat in seen:
            continue
        seen.add(it.cat)
        out.append(it.cat)
    return out


#: 分类顺序表：面板按它分组显示
KW_CATS: Dict[str, List[str]] = {k: _unique_cats(v) for k, v in KEYWORDS.items()}


# ------------------------------------------------------------------ 检索

def search(lang: str, q: Optional[str]) -> List[Keyword]:
    """搜索：词条名 + 释义 + 参数 + 取值都参与匹配。

    排序：以词条名开头的排前面，再看出现位置。
    """
    items = KEYWORDS.get(lang, [])
    q = str("" if q is None else q).strip().lower()
    if not q:
        return list(items)
    hits = []
    for i, it in enumerate(items):
        at = it.k.lower().find(q)
        if at < 0 and it.haystack().find(q) < 0:
            continue
        hits.append(((0 if at == 0 else 1 if at > 0 else 2) * 1000 + i, it))
    hits.sort(key=lambda x: x[0])
    return [it for _, it in hits]


def by_category(lang: str) -> List[dict]:
    """取某语言的分类分层数据：[{"cat": 分类, "items": [...]}, ...]"""
    items = KEYWORDS.get(lang, [])
    order = KW_CATS.get(lang, [])
    bucket: Dict[str, List[Keyword]] = {}
    for it in items:
        bucket.setdefault(it.cat, []).append(it)
    return [{"cat": c, "items": bucket[c]} for c in order if c in bucket]


def count(lang: str) -> int:
    return len(KEYWORDS.get(lang, []))


# ------------------------------------------------------------------ HTML 语境检索
#
# HTML 的候选不能像 CSS/JS 那样「拿着当前词全库模糊搜」：在正文里敲中文、
# 在属性值里敲颜色，都不该弹东西。所以按光标所处的位置分两路取词：
# 写标签名时只出元素，写属性名时只出属性。

def _html_by(field: str, q: Optional[str]) -> List[Keyword]:
    """按 tag / attr 字段做前缀优先的检索（空查询=整类全出）。"""
    items = [it for it in KEYWORDS.get("html", []) if getattr(it, field, "")]
    q = str("" if q is None else q).strip().lower()
    if not q:
        return list(items)
    hits = []
    for i, it in enumerate(items):
        name = str(getattr(it, field) or "").lower()
        at = name.find(q)
        if at < 0:
            continue
        hits.append(((0 if at == 0 else 1) * 1000 + i, it))
    hits.sort(key=lambda x: x[0])
    return [it for _, it in hits]


def html_tags(q: Optional[str] = None) -> List[Keyword]:
    """光标在标签名位置（`<di`）时的候选：只出元素。"""
    return _html_by("tag", q)


def html_attrs(q: Optional[str] = None) -> List[Keyword]:
    """光标在属性名位置（`<div cl`）时的候选：只出属性。

    空查询也照出 —— `<div ` 之后紧接着就是最有用的那批全局属性
    （id / class / style / title …），这也是 `<>` 里该给候选的本意。
    """
    return _html_by("attr", q)


def audit() -> List[str]:
    """自检：找出一看就有问题的词条（开发与回归测试用）。"""
    bad = []
    for lang in ("html", "css", "js"):
        for it in KEYWORDS.get(lang, []):
            ins = str(it.ins or "")
            if not it.k or not it.desc:
                bad.append("%s 缺字段: %s" % (lang, it.k))
            elif not ins.strip():
                bad.append("%s 空模板: %s" % (lang, it.k))
            elif is_raw_cjk(ins):
                bad.append("%s 模板未定制: %s" % (lang, it.k))
    return bad
