# -*- coding: utf-8 -*-
"""属性视图 —— 颜色、来源短标、合并规则、渲染，**唯一一处**。

## 为什么会有「同一个 display 出现两次」

因为那本来就是两样东西，浏览器也是分开看的：

  · **标签属性（attr）**：元素标签上直接写的。`display="none"` 写在这儿
    **不生效** —— 浏览器不把 HTML 属性当 CSS 用，它只是一份惰性数据
    （除非脚本自己 `getAttribute('display')` 去读）。
  · **CSS 声明**：浏览器真正拿来渲染的那份。内联(inline) > #id 规则 >
    .class 规则 > 标签选择器(tag)，同名按这个优先级**只留一条**。

## 按浏览器规则显示

`合并后一个名字只出现一行`，留下的是**浏览器实际会用的那个值**：

  · 名字只出现在标签上（`onclick` / `href` …）→ 原样显示，来源「标签」
  · 名字只出现在 CSS 里 → 显示 CSS 值 + 来源色
  · 两边都有（`display="none"` vs `.btn{display:block}`）→ 显示 CSS 那条，
    标签上那条降级成行尾小字「标签上另有 display="none"（浏览器忽略）」

悬浮提示、元素树 AE、格子 AE、属性面板都从这里取配色与渲染 ——
别在各自的地方再调一遍色。
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

from . import util

#: 来源 → 行首色（面板是浅底，取中等亮度）
SRC_COLOR = {
    "attr": "#2f6fed",      # 标签属性
    "inline": "#b26a00",    # 内联 style
    "id": "#8b3fd0",        # #id 规则
    "class": "#0f8a5f",     # .class 规则
    "tag": "#5b6b7f",       # 标签选择器规则
}

#: 悬浮提示是深色气泡，同一套来源要亮一档
SRC_COLOR_TIP = {
    "attr": "#8fb6ff",
    "inline": "#ffd479",
    "id": "#c9a2ff",
    "class": "#9ae6b4",
    "tag": "#9fb3c8",
}

#: 来源 → 短标（跟在值后面）
SRC_TAG = {
    "attr": "标签",
    "inline": "内联",
    "id": "#id",
    "class": ".class",
    "tag": "标签选择器",
}

VALUE_COLOR = "#8a5a00"
NOTE_COLOR = "#8a94a3"

#: CSS 命名空间的层叠优先级（和画布侧 collectProps 的 PROP_RANK 一致）
CSS_RANK = {"inline": 4, "id": 3, "class": 2, "tag": 1}


class Row:
    """合并后的一行：一个名字只有一行。"""

    __slots__ = ("name", "value", "src", "shadow")

    def __init__(self, name: str, value: str, src: str, shadow: str = ""):
        self.name = name
        self.value = value
        self.src = src
        #: 被 CSS 顶掉的标签属性原值（空 = 没有）
        self.shadow = shadow

    def __iter__(self):                      # 方便当元组用（测试里和解包）
        return iter((self.name, self.value, self.src))

    def __repr__(self) -> str:               # pragma: no cover - 调试用
        return "Row(%r, %r, %r, shadow=%r)" % (self.name, self.value, self.src,
                                               self.shadow)


def merge(props: Iterable[Tuple[str, str, str]]) -> List[Row]:
    """把「标签属性 + CSS 声明」合成一张表：**一个名字只留一行**。

    留下的是浏览器真正会用的值（CSS 优先 —— 它不把 HTML 属性当样式用）；
    被顶掉的标签属性收进 `Row.shadow`，渲染时降级成行尾小字。
    顺序：先按标签上的书写顺序，再补上只在 CSS 里出现的。
    """
    rows = [tuple(r)[:3] for r in (props or []) if len(tuple(r)) >= 3]
    css: Dict[str, Tuple[str, str]] = {}
    for name, value, src in rows:
        if src == "attr":
            continue
        cur = css.get(name)
        if cur is None or CSS_RANK.get(src, 0) > CSS_RANK.get(cur[1], 0):
            css[name] = (value, src)

    out: List[Row] = []
    used: set = set()
    for name, value, src in rows:
        if src != "attr":
            continue
        hit = css.get(name)
        if hit is None:
            out.append(Row(name, value, "attr"))
        else:
            out.append(Row(name, hit[0], hit[1], shadow=value))
        used.add(name)
    for name, value, src in rows:
        if src == "attr" or name in used:
            continue
        used.add(name)
        out.append(Row(name, value, src))
    return out


def split(props: Iterable[Tuple[str, str, str]]) -> Tuple[List[tuple], List[tuple]]:
    """拆成（标签属性, CSS 声明）两组，各自保持原顺序。（少数地方还要分栏）"""
    attrs: List[tuple] = []
    css: List[tuple] = []
    for row in props or []:
        row = tuple(row)
        if len(row) < 3:
            continue
        (attrs if row[2] == "attr" else css).append(row[:3])
    return attrs, css


def _esc(s) -> str:
    return util.esc(str(s))


def row_html(row: Row, palette: Optional[dict] = None,
             value_color: str = VALUE_COLOR, tag_color: str = "#98a3b3",
             note_color: str = NOTE_COLOR, quotes: bool = True,
             value_max: int = 120) -> str:
    pal = palette or SRC_COLOR
    # 值走 encode_value：换行 / 制表写成 \n \t，一行显示得下，也和「编辑属性」
    # 里看到的一模一样（那边是单行输入框，本来就只能是这种写法）。
    val = _esc(util.encode_value(str(row.value)[:value_max]))
    if quotes:
        val = '"%s"' % val
    out = ('<span style="color:%s">%s</span> = '
           '<span style="color:%s">%s</span> '
           '<span style="color:%s">[%s]</span>'
           % (pal.get(row.src, "#5b6b7f"), _esc(row.name),
              value_color, val,
              tag_color, _esc(SRC_TAG.get(row.src, row.src))))
    if row.shadow:
        out += (' <span style="color:%s">（标签上另有 %s=&quot;%s&quot;，浏览器忽略）</span>'
                % (note_color, _esc(row.name),
                   _esc(util.encode_value(str(row.shadow)[:60]))))
    return "<div>%s</div>" % out


def rows_html(props: Iterable[Tuple[str, str, str]],
              max_rows: Optional[int] = None,
              max_attr: Optional[int] = None,
              max_css: Optional[int] = None,
              palette: Optional[dict] = None,
              value_color: str = VALUE_COLOR,
              tag_color: str = "#98a3b3",
              note_color: str = NOTE_COLOR,
              quotes: bool = True) -> str:
    """渲染成一段 HTML（RichText）：**一个名字一行**。

    `max_rows` 全局限条数；`max_attr` / `max_css` 是旧的按组限条数（保留兼容，
    同时给就取更小的那个效果 —— 按标签属性 / CSS 各限多少条）。
    """
    rows = merge(props)
    if max_attr is not None or max_css is not None:
        kept: List[Row] = []
        na = nc = 0
        for r in rows:
            if r.src == "attr":
                na += 1
                if max_attr is not None and na > max_attr:
                    continue
            else:
                nc += 1
                if max_css is not None and nc > max_css:
                    continue
            kept.append(r)
        rows = kept
    if max_rows is not None:
        rows = rows[:max_rows]
    return "".join(row_html(r, palette, value_color, tag_color, note_color, quotes)
                   for r in rows)


def legend_html(palette: Optional[dict] = None, tag_color: str = "#98a3b3") -> str:
    """一行图例：哪种颜色 = 哪种来源（AE 顶部用）。"""
    pal = palette or SRC_COLOR
    parts = []
    for src in ("attr", "inline", "id", "class", "tag"):
        parts.append('<span style="color:%s">%s</span>'
                     % (pal.get(src, "#5b6b7f"), _esc(SRC_TAG[src])))
    return '<div><span style="color:%s">来源：</span>%s</div>' % (
        tag_color, " · ".join(parts))


def summary(props: Iterable[Tuple[str, str, str]]) -> str:
    """纯文本摘要，给 toast / SBF 行标题用。"""
    rows = merge(props)
    if not rows:
        return "没有属性"
    return "、".join("%s=%s" % (r.name, r.value) for r in rows[:4])


def plain_rows(props: Iterable[Tuple[str, str, str]]) -> List[Tuple[str, str, str]]:
    """合并后的 (名字, 值, 来源) 列表 —— 测试与非富文本场合用。"""
    return [(r.name, r.value, r.src) for r in merge(props)]
