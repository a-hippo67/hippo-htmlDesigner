# -*- coding: utf-8 -*-
"""富文本的共用件：最小 HTML 序列化 + 局部格式化 + 编辑器控件 + 工具条。

「细节编辑」的格内编辑器（CellEditor）和「编辑文本」面板里的编辑器用的是
同一套 —— QTextCharFormat 那段逻辑只写一份，两边行为才不会跑偏。

这里有两处**踩过的坑**，写在函数上，改的时候别踩回去：

  · 一律用 `hasProperty()` 判断「有没有显式设置」，**不要**用
    `QTextCharFormat.fontFamily()` —— 那个废弃接口在没设字体的片段上会
    直接把进程打崩（access violation），实测。
  · 字号分两路：px 落在 `font().pixelSize()`，pt 才落在 `fontPointSize()`。
"""

from __future__ import annotations

import re
from typing import Callable, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeySequence,
    QShortcut,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QTextEdit,
    QToolButton,
    QWidget,
)

from ..commands import LocalKeys
from ..content.helptext import local_specs

P = QTextFormat.Property      # 属性枚举的短别名（_frag_to_html 里用得很多）

#: 字体 / 字号候选（工具条下拉用）
FONTS = [
    ("", "字体"),
    ("system-ui, sans-serif", "系统默认"),
    ('"Microsoft YaHei", sans-serif', "微软雅黑"),
    ("SimSun, serif", "宋体"),
    ("SimHei, sans-serif", "黑体"),
    ("KaiTi, serif", "楷体"),
    ("Consolas, monospace", "等宽"),
    ("Arial, sans-serif", "Arial"),
    ("Georgia, serif", "Georgia"),
]

SIZES = ["", "12px", "14px", "16px", "18px", "20px", "24px", "28px", "32px", "40px"]

#: 富文本编辑器能**无损**表达的标签。不在这张表里的标签（a / img / code /
#: 以及各种块级标签）说明这段内容比 TextView 能装下的复杂，别硬塞进来 ——
#: 否则存回去的时候链接、图片、列表结构就没了。
INLINE_OK = frozenset((
    "b", "i", "u", "s", "em", "strong", "span", "br", "small", "mark",
    "sub", "sup", "del", "ins",
))

_TAGNAME = re.compile(r"<\s*/?\s*([a-zA-Z][\w:-]*)")
_PX = re.compile(r"^([\d.]+)px$")


def esc(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def tag_names(html: str) -> List[str]:
    return [m.group(1).lower() for m in _TAGNAME.finditer(html or "")]


def rich_safe(html: str) -> bool:
    """这段 HTML 交给富文本编辑器来回折腾，会不会丢东西？

    只认内联格式标签 + 纯文本；出现别的标签（列表、链接、图片、表格…）
    就返回 False，调用方应该让用户走源码模式。
    """
    return all(name in INLINE_OK for name in tag_names(html))


# ======================================================================
# QTextDocument → 最小 HTML（不用 Qt 的 toHtml，那会带一整篇 CSS）
# ======================================================================
def doc_to_html(doc: QTextDocument) -> str:
    """QTextDocument → 最小 HTML。

    两个坑都在这儿踩过了：
      · Qt 把同一段落里的换行存成 U+2028（行分隔符），不是新段落 ——
        不翻回 <br>，单元格里换的行会凭空消失。
      · 段落之间（block）才用 <br> 连接。
    """
    out: List[str] = []
    block = doc.begin()
    first = True
    while block.isValid():
        if not first:
            out.append("<br>")
        first = False
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            if frag.isValid():
                out.append(frag_to_html(frag))
            it += 1
        block = block.next()
    return "".join(out)


def frag_to_html(frag) -> str:
    """一个文本片段 → 带最小内联格式的 HTML。"""
    fmt: QTextCharFormat = frag.charFormat()
    inner = esc(frag.text()).replace("\u2028", "<br>")

    style = []
    if fmt.hasProperty(P.ForegroundBrush):
        style.append("color: %s" % fmt.foreground().color().name())
    if fmt.hasProperty(P.BackgroundBrush):
        style.append("background-color: %s" % fmt.background().color().name())
    families = fmt.fontFamilies() if fmt.hasProperty(P.FontFamilies) else None
    if families:
        first_family = families[0] if isinstance(families, (list, tuple)) else str(families)
        if first_family:
            style.append("font-family: %s" % first_family)

    sized = False
    if fmt.hasProperty(P.FontPixelSize):
        px = fmt.font().pixelSize()
        if px and px > 0:
            style.append("font-size: %dpx" % px)
            sized = True
    if not sized and fmt.hasProperty(P.FontPointSize):
        pt = fmt.fontPointSize() or fmt.font().pointSizeF()
        if pt and pt > 0:
            style.append("font-size: %gpx" % round(pt * 4.0 / 3.0, 2))

    deco = []
    if fmt.fontUnderline():
        deco.append("underline")
    if fmt.fontStrikeOut():
        deco.append("line-through")
    if deco:
        style.append("text-decoration: %s" % " ".join(deco))

    if style:
        inner = '<span style="%s">%s</span>' % ("; ".join(style), inner)
    if fmt.fontWeight() >= int(QFont.Weight.Bold):
        inner = "<b>%s</b>" % inner
    if fmt.fontItalic():
        inner = "<i>%s</i>" % inner
    return inner


# ======================================================================
# 局部格式化
# ======================================================================
#: 开关型动作：选区**全都**带着这个格式时，动作 = 去掉；否则 = 加上。
_TOGGLES = {
    "bold":      (lambda f: f.fontWeight() >= int(QFont.Weight.Bold),
                  lambda fmt, on: fmt.setFontWeight(
                      QFont.Weight.Bold if on else QFont.Weight.Normal)),
    "italic":    (lambda f: f.fontItalic(),
                  lambda fmt, on: fmt.setFontItalic(on)),
    "underline": (lambda f: f.fontUnderline(),
                  lambda fmt, on: fmt.setFontUnderline(on)),
    "strike":    (lambda f: f.fontStrikeOut(),
                  lambda fmt, on: fmt.setFontStrikeOut(on)),
}


def _selection_formats(editor: QTextEdit) -> List[QTextCharFormat]:
    """选区里**每个字符**各自的字符格式（段落分隔符不算字）。

    坑：别用 `editor.fontWeight()` / `editor.fontItalic()` 判断「现在是不是
    加粗」—— 那俩返回的是**光标处**的输入格式，跟选区里发生了什么没关系
    （选区全加粗、光标落在未加粗的后一个字上 → 判成「没加粗」→ 再点一下
    又叠一层，永远取不掉）。要看选区，就一个字一个字地摸。
    """
    cur = editor.textCursor()
    if not cur.hasSelection():
        return []
    walker = QTextCursor(editor.document())
    walker.setPosition(cur.selectionStart())
    end = cur.selectionEnd()
    out: List[QTextCharFormat] = []
    while walker.position() < end:
        walker.setPosition(walker.position() + 1)
        # charFormat() = 光标**前**那个字符的格式 —— 刚好就是我们要摸的那个字
        ch = editor.document().characterAt(walker.position() - 1)
        if ch != "\u2029" and ch != "\u2028":      # 段落/行分隔符不算字
            out.append(walker.charFormat())
    return out


def apply_format(editor: QTextEdit, name: str, value: Optional[str] = None) -> bool:
    """把格式套到编辑器里**选中的那段文字**上。返回是否真的处理了。

    没选中就不处理 —— 调用方应当退回到「整元素格式化」那条路（写 style）。

    开关型动作（加粗 / 斜体 / 下划线 / 删除线）看**整个选区**的状态：
      · 全都带着 → 去掉（unbold / unitalic …）
      · 有一个不带 → 全部加上
    """
    if editor is None:
        return False
    cur = editor.textCursor()
    if not cur.hasSelection():
        return False

    if name in _TOGGLES:
        is_on, set_on = _TOGGLES[name]
        fmts = _selection_formats(editor)
        turn_on = not (fmts and all(is_on(f) for f in fmts))
        fmt = QTextCharFormat()
        set_on(fmt, turn_on)
        cur.mergeCharFormat(fmt)
        editor.document().setModified(True)
        return True

    fmt = QTextCharFormat()
    if name == "color":
        if not value:
            return False
        fmt.setForeground(QColor(value))
    elif name == "fill":
        if not value:
            return False
        fmt.setBackground(QColor(value))
    elif name == "font":
        if not value:
            return False
        fmt.setFontFamilies([value.split(",")[0].strip().strip('"')])
    elif name == "size":
        if not value:
            return False
        m = _PX.match(value)
        if not m:
            return False
        fmt.setFontPointSize(max(4.0, float(m.group(1)) * 3.0 / 4.0))
    elif name == "clear-format":
        plain = QTextCharFormat()
        cur.setCharFormat(plain)
        editor.mergeCurrentCharFormat(plain)
        editor.document().setModified(True)
        return True
    else:
        return False

    cur.mergeCharFormat(fmt)
    # 顺手把「继续输入」的当前格式也带上，接着敲的字保持同样样式
    editor.mergeCurrentCharFormat(QTextCharFormat())
    editor.document().setModified(True)
    return True


#: 这些动作是「局部格式」，选中文字时才作用于选区
RICH_ACTIONS = frozenset((
    "bold", "italic", "underline", "strike", "color", "fill", "font", "size",
))


# ======================================================================
# 编辑器控件
# ======================================================================
class RichEditor(QTextEdit):
    """带富文本格式的编辑框：只收纯文本粘贴，B/I/U/S 有局部快捷键。

    `keys_group` 是**局部键组名**（content/helptext 里 `sbfkey.<组>.<动作>`
    那几行）—— 这就是「给某个 SBF 配专用键」的机制：表里加一行、控件这里
    用 :meth:`reload_keys` 装上，设置对话框里能改，帮助表里能查到。
    默认 `RICH`（富文本通用：格内编辑 / 格子文本 SBF / 编辑文本面板共用）。
    """

    def __init__(self, parent=None, object_name: str = "richEdit",
                 keys_group: str = "RICH"):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setAcceptRichText(True)
        self.on_act: Optional[Callable] = None        # fn(name, value=None)
        self.keys_group = keys_group
        self._local: Optional[LocalKeys] = None
        self.reload_keys()

    def reload_keys(self) -> None:
        """（重新）按当前配置装局部格式键。

        用户改过键位后由外壳重建面板 → 这个控件重建 → 这里再取一次表，
        所以改键立刻生效，不用重启。
        """
        bindings = []
        for spec, cmd in local_specs(self.keys_group):
            action = cmd.rsplit(".", 1)[-1]
            bindings.append((spec, (lambda a=action: self._act(a)), cmd))
        if self._local is None:
            self._local = LocalKeys(self)
        self._local.install(bindings)

    def local_codes(self) -> List[str]:
        """装上的局部键（紧凑记号；确认 / 测试用）。"""
        return self._local.codes() if self._local is not None else []

    def _act(self, name: str) -> None:
        if self.on_act is not None:
            self.on_act(name, None)

    def keyPressEvent(self, ev):                                      # noqa: N802
        if ev.key() == Qt.Key.Key_Tab and not (
                ev.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.insertPlainText("  ")
            ev.accept()
            return
        super().keyPressEvent(ev)

    def insertFromMimeData(self, source):                             # noqa: N802
        """只收纯文本 —— 别把外部 HTML 带进用户文档（和格内编辑同款）。"""
        self.insertPlainText(source.text())


# ======================================================================
# 工具条（和「细节编辑」同一套按钮）
# ======================================================================
_BTN_SPECS = (("B", "bold", "加粗（Ctrl+B）· 可只作用于选中文字"),
              ("I", "italic", "斜体（Ctrl+I）· 可只作用于选中文字"),
              ("U", "underline", "下划线（Ctrl+U）"),
              ("S", "strike", "删除线"))


def rich_toolbar(on_act: Callable, on_color: Callable,
                 parent: Optional[QWidget] = None) -> QWidget:
    """B/I/U/S + 字体 + 字号 + 文字颜色 + 填充颜色 + 清除格式。

    `on_act(name, opts)` 收格式动作，`on_color(name)` 负责弹取色器
    （取色是外壳的事，面板这层不碰对话框）。
    """
    bar = QWidget(parent)
    h = QHBoxLayout(bar)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(4)

    for text, name, tip in _BTN_SPECS:
        btn = QToolButton(bar)
        btn.setText(text)
        btn.setObjectName("xlBtn")
        btn.setToolTip(tip)
        btn.clicked.connect(lambda _=False, n=name: on_act(n, None))
        h.addWidget(btn)

    font_combo = QComboBox(bar)
    font_combo.setObjectName("xlSelect")
    for value, label in FONTS:
        font_combo.addItem(label, value)
    font_combo.currentIndexChanged.connect(
        lambda i: on_act("font", {"value": font_combo.itemData(i)}))
    h.addWidget(font_combo, 1)

    size_combo = QComboBox(bar)
    size_combo.setObjectName("xlSelect")
    for value in SIZES:
        size_combo.addItem(value.replace("px", "") or "字号", value)
    size_combo.currentIndexChanged.connect(
        lambda i: on_act("size", {"value": size_combo.itemData(i)}))
    h.addWidget(size_combo, 0)

    for text, name, tip in (("A", "color", "文字颜色…"), ("▨", "fill", "填充颜色…")):
        btn = QToolButton(bar)
        btn.setText(text)
        btn.setObjectName("xlBtn")
        btn.setToolTip(tip + "（作用于选中的文字）")
        btn.clicked.connect(lambda _=False, n=name: on_color(n))
        h.addWidget(btn)

    clr = QToolButton(bar)
    clr.setText("清除格式")
    clr.setObjectName("xlBtn")
    clr.setToolTip("清掉选中文字的内联格式")
    clr.clicked.connect(lambda: on_act("clear-format", None))
    h.addWidget(clr)
    h.addStretch(1)
    return bar
