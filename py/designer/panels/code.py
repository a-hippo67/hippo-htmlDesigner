# -*- coding: utf-8 -*-
"""面板组二：代码类（编辑代码 / 样式表 / JS 代码）。

三个面板长得一样，只是「读什么、写回哪儿」不同 —— 所以抽一个 _CodePanelBase：
  · 顶部：⌨ 手册开关 / 语言标记 / 行数·字符数
  · **下半屏就是查词的地方**：代码在上、手册（筛选框 + 词条表）在下，
    默认各占一半，可拖；收起后代码区独占 —— 关注点 4
  · 输入时按当前位置自动弹候选，按**大键盘 1~9** 插入（不用空格/Tab，避免误选）。
    **候选摆哪儿有三档**（工具条可切、记住选择 —— 关注点 5）：
      `cursor` 跟在光标右下（原来那样，缺点是会盖住正在看的代码）
      `bottom` 交给下半屏的手册区（候选临时接管手册列表，不挡代码）
      `off`    完全不弹，下半屏只留手册
  · HTML 只在 `<...>` 里给候选：标签名位置出元素、属性名位置出属性，
    正文和属性值里不打扰 —— 关注点 3
  · 右键候选词 / 手册词条 → 完整说明
"""

from __future__ import annotations

import re
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..content import keywords as KW
from . import BasePanel, PanelContext, alive
from .basic import empty_state, note
from .kwui import ManualDrawer, insert_snippet, show_kw_detail

#: CSS / JS 的「当前词」：从光标往前吃一段连字字符
_WORD = re.compile(r"[A-Za-z0-9_.<#:@\-]+$")

#: `<` / `</` 之后：标签名 + 余下部分（余下部分用来判断是不是在写属性）
_TAG_SEG = re.compile(r"^</?([A-Za-z][A-Za-z0-9:-]*)?(.*)$", re.S)

#: 属性名允许的字符
_NAME_CH = re.compile(r"[A-Za-z0-9_:.\-]")

#: 候选摆哪儿 —— 值 / 菜单文字 / 提示（顺序即下拉里的顺序）
SUGGEST_CHOICES = (
    ("cursor", "光标处", "候选跟在光标右下（会盖住一点代码）"),
    ("bottom", "底部", "候选显示在下半屏手册区，不挡代码"),
    ("off", "从不", "完全不弹候选，下半屏只留手册"),
)
SUGGEST_VALUES = tuple(v for v, _, _ in SUGGEST_CHOICES)
SUGGEST_DEFAULT = "cursor"
#: 存哪儿（QSettings key）
SUGGEST_STORE_KEY = "suggestMode"


def suggest_pref(app) -> str:
    """读用户的候选位置偏好（认不出就回默认）。"""
    store = getattr(app, "store", None)
    val = store.get(SUGGEST_STORE_KEY, SUGGEST_DEFAULT) if store is not None \
        else SUGGEST_DEFAULT
    return val if val in SUGGEST_VALUES else SUGGEST_DEFAULT


def _scan_attr_part(rest: str) -> Tuple[str, str]:
    """逐个吃掉「标签名之后」的内容，看光标停在哪儿。

    返回 `("attr", 已输入的属性名)` 或 `("none", "")`。要认的形态：

        `<div   `               → 属性名位置（还没敲）
        `<div cl`               → 属性名位置（正在敲 cl）
        `<div class=`           → 该写取值了，不给候选
        `<div class="ab`        → 在引号里，不给
        `<div class="ab"`       → 这个属性写完了，又回到属性名位置
        `<div class="ab" id`    → 属性名位置（id）
    """
    i, n = 0, len(rest)
    while i < n:
        while i < n and rest[i].isspace():
            i += 1
        if i >= n:
            return "attr", ""                     # `<div   ` → 该写属性名了
        ch = rest[i]
        if ch in ("\"", "'"):
            j = rest.find(ch, i + 1)
            if j < 0:
                return "none", ""                 # 引号没闭合 → 在写取值
            i = j + 1
            continue
        if ch == "=":
            i += 1
            while i < n and rest[i].isspace():
                i += 1
            if i >= n:
                return "none", ""                 # `<div class=` → 轮到写取值
            q = rest[i]
            if q in ("\"", "'"):
                j = rest.find(q, i + 1)
                if j < 0:
                    return "none", ""             # `<div class="ab` → 在引号里
                i = j + 1
                continue
            j = i                                 # 无引号取值 `class=abc`
            while j < n and not rest[j].isspace():
                j += 1
            if j >= n:
                return "none", ""                 # 无引号取值还没写完
            i = j
            continue
        j = i                                     # 读一个属性名
        while j < n and _NAME_CH.match(rest[j]):
            j += 1
        if j >= n:
            return "attr", rest[i:]               # `<div cl` → 名字还在输入中
        if j == i:
            return "none", ""                     # 认不出的字符（如 `<br/`）→ 别硬猜
        i = j
    return "attr", ""


def html_context(before: str) -> Tuple[str, str, int]:
    """光标落在 HTML 标签里的哪儿？

    返回 `(mode, word, start)`：

      · `mode == "tag"`  正在写标签名（`<` / `</` / `<di`），word 是已输入的部分
      · `mode == "attr"` 正在写属性名（`<div cl`），word 是已输入的部分
      · `mode == ""`     不该给候选（正文、属性值里、注释里、标签之外）

    `start` 是这段 word 的起点（tag 模式**指向 `<`**）—— 补全时要把
    `<di` 整段换成 `<div>$</div>`，不是只换 `di`，否则会留下一个多余的 `<`。
    """
    lt = before.rfind("<")
    if lt < 0 or lt < before.rfind(">"):
        return "", "", 0                       # 最后一次 < 已经被 > 关掉了 → 在标签外
    seg = before[lt:]
    m = _TAG_SEG.match(seg)
    if m is None:
        return "", "", 0
    name = m.group(1) or ""
    rest = m.group(2)
    if not rest:
        return "tag", name, lt                 # `<` / `</` / `<di`
    if rest[:1] in ("!", "?"):
        return "", "", 0                       # <!-- 注释 --> / <!doctype> / <?pi?>
    mode, word = _scan_attr_part(rest)
    if mode != "attr":
        return "", "", 0
    return "attr", word, (before.rfind(word) if word else len(before))


class CodeArea(QPlainTextEdit):
    """代码输入框：Tab 缩进、1~9 选词、Esc 收候选、右键查词条。"""

    def __init__(self, lang: str, parent=None):
        super().__init__(parent)
        self.setObjectName("codeArea")
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setTabChangesFocus(False)
        self.lang = lang
        self.on_input: Optional[Callable] = None
        self.suggest_enabled = True
        #: 候选摆哪儿：cursor / bottom / off（见 SUGGEST_CHOICES）
        self.suggest_mode = SUGGEST_DEFAULT
        #: 候选变了通知外面（bottom 档用它把候选交给下半屏的手册区）
        self.on_suggest: Optional[Callable] = None
        self._loading = False

        self._popup = QListWidget(self.viewport())
        self._popup.setObjectName("suggest")
        self._popup.setVisible(False)
        self._popup.setMouseTracking(True)
        self._popup.itemClicked.connect(self._pick_from_popup)
        self._popup.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._popup.customContextMenuRequested.connect(self._popup_detail)
        self._hits: List = []

        self.textChanged.connect(self._changed)
        self.cursorPositionChanged.connect(self._reposition)

    # ------------------------------------------------------------ 文本
    def load(self, text: str) -> None:
        self._loading = True
        self.setPlainText(text)
        self._loading = False

    def _changed(self) -> None:
        if self._loading:
            return
        self.refresh_suggest()
        if self.on_input:
            self.on_input()

    # ------------------------------------------------------------ 当前词
    def _before(self) -> str:
        """光标之前的全部文本。"""
        return self.toPlainText()[:self.textCursor().position()]

    def html_ctx(self) -> Tuple[str, str, int]:
        return html_context(self._before())

    def current_word(self) -> str:
        """光标前的「当前词」（HTML 走标签语境）。"""
        if self.lang == "html":
            return self.html_ctx()[1]
        m = _WORD.search(self._before())
        return m.group(0) if m else ""

    def word_start(self) -> int:
        """当前词在文档里的起点 —— 补全时从这里替换到光标。"""
        if self.lang == "html":
            return self.html_ctx()[2]
        return self.textCursor().position() - len(self.current_word())

    def insert_pos(self) -> int:
        """插入片段时**光标前要先吃掉**几个字符（HTML 里由语境决定）。"""
        pos = self.textCursor().position()
        return pos - self.word_start()

    # ------------------------------------------------------------ 候选
    def candidates(self) -> List:
        """当前位置该给的候选词。

        HTML 只在 `<...>` 里给（关注点 3）：
          · 标签名位置 → 元素词条（`<div>`）
          · 属性名位置 → 属性词条（`class`）
          · 正文 / 属性值 / 标签之外 → 一条都不给
        CSS / JS 还是老样子：拿光标前的当前词全库模糊搜。
        """
        if self.lang != "html":
            word = self.current_word()
            return KW.search(self.lang, word) if word else []
        mode, word, _start = self.html_ctx()
        if mode == "tag":
            return KW.html_tags(word)
        if mode == "attr":
            return KW.html_attrs(word)
        return []

    @staticmethod
    def _is_exact(kw, word: str) -> bool:
        """候选唯一、且这词已经写全了 → 不用再弹（凑个整也不算打扰）。"""
        if not word:
            return False
        if str(kw.k).lower() == word.lower():
            return True
        # HTML 词条的 k 是 `<div>` / `class 属性`，得拿真名比
        return str(kw.tag or kw.attr or "").lower() == word.lower()

    def refresh_suggest(self) -> None:
        self._hide()
        if not self.suggest_enabled or self.suggest_mode == "off":
            return
        hits = self.candidates()
        if not hits:
            return
        if len(hits) == 1 and self._is_exact(hits[0], self.current_word()):
            return
        self._hits = hits[:9]
        if self.suggest_mode == "bottom":
            # 交给下半屏手册区：不盖代码，1~9 照样能插（_hits 记着）
            self._notify_suggest(self._hits)
            return
        self._popup.clear()
        for i, it in enumerate(self._hits):
            extra = it.params or (" · ".join(it.vals) if it.vals else "")
            text = "%d  %s    %s" % (i + 1, it.k, it.desc)
            if extra:
                text += "    " + extra
            row = QListWidgetItem(text)
            row.setData(Qt.ItemDataRole.UserRole, it)
            self._popup.addItem(row)
        self._resize_popup()
        self._popup.setVisible(True)
        self._popup.raise_()

    def set_suggest_mode(self, mode: str) -> None:
        """换候选位置（光标处 / 底部 / 从不），顺手按新位置重摆一遍。"""
        self.suggest_mode = mode if mode in SUGGEST_VALUES else SUGGEST_DEFAULT
        self.refresh_suggest()

    def _notify_suggest(self, hits) -> None:
        if self.on_suggest:
            self.on_suggest(list(hits or []))

    def _resize_popup(self) -> None:
        rows = min(len(self._hits), 9)
        h = 0
        for i in range(rows):
            h += self._popup.sizeHintForRow(i) or 20
        self._popup.resize(min(self.viewport().width() - 8, 560), h + 6)
        self._reposition()

    def _reposition(self) -> None:
        if not self._popup.isVisible():
            return
        rect = self.cursorRect()
        vp = self.viewport()
        x = max(0, min(rect.left(), vp.width() - self._popup.width()))
        y = rect.bottom() + 2
        if y + self._popup.height() > vp.height():
            y = max(0, rect.top() - self._popup.height() - 2)
        self._popup.move(x, y)

    def _hide(self) -> None:
        self._popup.setVisible(False)
        self._hits = []
        self._notify_suggest([])

    def _pick_from_popup(self, item: QListWidgetItem) -> None:
        kw = item.data(Qt.ItemDataRole.UserRole)
        if kw is None:
            return
        self.apply_suggestion(kw)

    def _popup_detail(self, pos) -> None:
        item = self._popup.itemAt(pos)
        if item is None:
            return
        kw = item.data(Qt.ItemDataRole.UserRole)
        if kw is None:
            return
        self._hide()
        show_kw_detail(kw, self, on_insert=self.apply_suggestion)

    def apply_suggestion(self, kw) -> None:
        start = self.word_start()
        # 吃掉光标前那几个字符：HTML 里是 `<di` 或 `cl`，CSS/JS 里是半个词
        insert_snippet(self, self._squeeze(kw.ins, start), self.insert_pos())
        if self.suggest_mode == "bottom":
            # 底栏那一路插完要继续跟着新上下文更新（插完就清空会很怪）
            self.refresh_suggest()
        else:
            self._hide()
        if self.on_input:
            self.on_input()

    def _squeeze(self, ins: str, at: int) -> str:
        """HTML 属性模板自带前导空格（` class="$"`），
        但 `cl` 前面本来就有个空格了 —— 不去掉就变成 `<div  class=`。"""
        text = ins or ""
        if text[:1] in (" ", "\t") and at > 0 and self.toPlainText()[at - 1:at].isspace():
            return text[1:]
        return text

    def suggest_at(self, index: int) -> bool:
        """按下数字键时调用；越界就什么都不做。

        判据是 `_hits` 而不是浮层可见性 —— 底部档根本不弹浮层，但候选在，
        1~9 就该照插。
        """
        if not self._hits or index < 0 or index >= len(self._hits):
            return False
        self.apply_suggestion(self._hits[index])
        return True

    # ------------------------------------------------------------ 明细
    def insert_kw(self, kw) -> None:
        pos = self.textCursor().position()
        insert_snippet(self, self._squeeze(kw.ins, pos), 0)
        if self.on_input:
            self.on_input()

    # ------------------------------------------------------------ 键盘
    def keyPressEvent(self, ev):                                      # noqa: N802
        key = ev.key()
        text = ev.text()
        # 坑：方向键 / F5 这类按键的 ev.text() 是空串，而 Python 里
        # `"" in "123456789"` 是 **True**（空串是任何字符串的子串），
        # 于是 int("") 直接抛 ValueError。必须先卡长度。
        # 判据用 `_hits` 而不是弹窗可见性 —— 底部档不弹窗，但 1~9 照样该能插。
        if (self._hits and len(text) == 1 and text in "123456789"
                and not (ev.modifiers() & (Qt.KeyboardModifier.ControlModifier
                                           | Qt.KeyboardModifier.AltModifier))):
            if self.suggest_at(int(text) - 1):
                ev.accept()
                return
        if key == Qt.Key.Key_Escape and self._hits:
            self._hide()
            ev.accept()
            return
        if key == Qt.Key.Key_Tab and not (ev.modifiers() & Qt.KeyboardModifier.ControlModifier):
            cur = self.textCursor()
            cur.insertText("  ")
            self.setTextCursor(cur)
            ev.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._popup.isVisible():
            # 回车不选词（避免误触），只收起候选
            self._hide()
        super().keyPressEvent(ev)

    def focusOutEvent(self, ev):                                      # noqa: N802
        # 底部档：鼠标去点下半屏的候选列表会让这里失焦 —— 此刻**不能**把候选
        # 清掉，否则还没松开列表就空了，点了个寂寞。只把浮层收起来。
        if self.suggest_mode == "bottom":
            self._popup.setVisible(False)
        else:
            self._hide()
        super().focusOutEvent(ev)


# ======================================================================
# 三个代码面板的公共骨架
# ======================================================================
class _CodePanelBase(BasePanel):
    """子类只要给出 lang / title / 取值 / 写回 四件事。"""

    lang = "html"
    saveable = True
    live_refresh = False         # 带编辑框，文档变了不重建（否则吃掉正在输入的内容）

    # ---- 子类实现 ----
    def read_value(self, app, doc) -> str:
        raise NotImplementedError

    def write_value(self, app, doc, text: str) -> None:
        raise NotImplementedError

    def extra_note(self, app, doc) -> str:
        return ""

    # ---- 骨架 ----
    def build(self, ctx: PanelContext) -> QWidget:
        doc, app = ctx.doc, ctx.app
        if not doc:
            return empty_state("还没有打开的文件。")
        self._app = app

        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        hint = self.extra_note(app, doc)
        if hint:
            lay.addWidget(note(hint))

        # 代码在上、手册在下 —— 下半屏就是「查词 / 搜词条」的地方（关注点 4）。
        # 两半默认各占一半，中间那道分割条能拖；点工具条上的「⌨ 手册」收起。
        split = QSplitter(Qt.Orientation.Vertical, box)
        split.setObjectName("manualSplit")
        split.setChildrenCollapsible(False)

        self._area = CodeArea(self.lang, box)
        self._area.setMinimumHeight(110)
        self._manual = ManualDrawer(self.lang, self._insert_from_manual, box)
        self._manual.setMinimumHeight(150)
        split.addWidget(self._area)
        split.addWidget(self._manual)
        split.setSizes([1, 1])

        # ---- 工具条 ----
        bar = QHBoxLayout()
        toggle = QToolButton(box)
        toggle.setText("⌨ 手册")
        toggle.setObjectName("manualToggle")
        toggle.setCheckable(True)
        toggle.setChecked(True)          # 默认摊开在下半屏
        toggle.setToolTip("手册就在下半屏（和代码各占一半，可拖）—— 点这里收起 / 展开")
        toggle.clicked.connect(lambda: self._toggle_manual(split, toggle))
        lang_tag = QLabel(self.lang.upper(), box)
        lang_tag.setObjectName("codeLang")
        mode_label = QLabel("提示：", box)
        mode_label.setObjectName("codeModeLabel")
        mode_box = QComboBox(box)
        mode_box.setObjectName("suggestMode")
        for value, label, tip in SUGGEST_CHOICES:
            mode_box.addItem(label, value)
            mode_box.setItemData(mode_box.count() - 1, tip,
                                 Qt.ItemDataRole.ToolTipRole)
        mode_box.setToolTip("输入候选摆哪儿：光标处（原来那样）/ 底部（不挡代码）/ 从不")
        stat = QLabel("", box)
        stat.setObjectName("codeStat")
        bar.addWidget(toggle, 0)
        bar.addWidget(lang_tag, 0)
        bar.addSpacing(10)
        bar.addWidget(mode_label, 0)
        bar.addWidget(mode_box, 0)
        bar.addStretch(1)
        bar.addWidget(stat, 0)
        lay.addLayout(bar)

        lay.addWidget(split, 1)
        self._hint = note("点手册里的词条插入光标处 · 右键看说明；"
                          "输入时会弹候选，按大键盘 1~9 插入"
                          "（HTML 只在 <…> 里弹）。")
        lay.addWidget(self._hint)

        self._stat = stat
        self._split = split
        self._toggle = toggle
        self._mode_box = mode_box
        self._area.load(self.read_value(app, doc))
        self._area.on_input = self._on_input
        self._area.on_suggest = self._on_suggest
        # 底部档点候选 = 和按数字键一样（替换光标前的半个词），不是手册那种纯插入
        self._manual.candidate_pick = self._area.apply_suggestion
        mode = suggest_pref(app)
        mode_box.setCurrentIndex(max(0, mode_box.findData(mode)))
        self._area.set_suggest_mode(mode)
        mode_box.currentIndexChanged.connect(
            lambda _i=0, b=mode_box: self._apply_suggest_mode(app, b))
        self._refresh_stat()
        return box

    # ------------------------------------------------------------ 候选位置
    def suggest_mode_box(self) -> Optional[QComboBox]:
        """工具条上的「提示：」下拉（测试与外壳用得到）。"""
        return getattr(self, "_mode_box", None)

    def _apply_suggest_mode(self, app, box) -> None:
        mode = box.currentData() or SUGGEST_DEFAULT
        store = getattr(app, "store", None)
        if store is not None:
            store.set(SUGGEST_STORE_KEY, mode)
        self._area.set_suggest_mode(mode)
        if mode != "bottom":
            self._manual.clear_candidates()

    def _on_suggest(self, hits) -> None:
        """候选来了（底部档）：交给下半屏的手册区显示。"""
        manual = getattr(self, "_manual", None)
        if manual is None or not alive(manual):
            return
        if not hits:
            manual.clear_candidates()
            return
        if not manual.isVisible():
            # 收起了手册就把它摊开 —— 不抢焦点（焦点得留在代码区，用户还在打字）
            self._toggle.setChecked(True)
            manual.setVisible(True)
            total = max(2, self._split.height() or 600)
            self._split.setSizes([total // 2, total - total // 2])
        manual.show_candidates(hits)

    # ------------------------------------------------------------ 内部
    def _on_input(self) -> None:
        self._refresh_stat()
        app = getattr(self, "_app", None)
        if app is not None:
            app.mark_dirty()

    def _refresh_stat(self) -> None:
        text = self._area.toPlainText()
        self._stat.setText("%d 行 · %d 字符" % (text.count("\n") + 1, len(text)))

    def _toggle_manual(self, split: QSplitter, btn: QToolButton) -> None:
        on = btn.isChecked()
        self._manual.setVisible(on)
        if on:
            total = max(2, split.height() or 600)
            split.setSizes([total // 2, total - total // 2])
            self._manual.filter.setFocus()
        else:
            split.setSizes([1000, 1])
            self._area.setFocus()

    #: 手册面板（测试和外壳用得到）
    def manual_drawer(self):
        return getattr(self, "_manual", None)

    def _insert_from_manual(self, kw) -> None:
        self._area.insert_kw(kw)
        self._refresh_stat()

    # ------------------------------------------------------------ 保存
    def on_save(self, ctx: PanelContext) -> None:
        doc, app = ctx.doc, ctx.app
        if doc is None:
            return
        self.write_value(app, doc, self._area.toPlainText())
        # 保存成功就把右栏的脏标记清掉。面板自己报，比让外壳猜准 ——
        # 直接调 on_save（测试、命令分发）时也要清，不能只依赖「点保存按钮」那条路。
        host = getattr(app, "panel", None)
        if host is not None:
            host.mark_dirty(False)
        app.toast(self.saved_message())

    def saved_message(self) -> str:
        return "已保存并重新渲染"

    def value(self) -> str:
        return self._area.toPlainText()

    # ------------------------------------------------------------ 给外壳 / 测试
    def code_area(self) -> Optional[CodeArea]:
        return getattr(self, "_area", None)

    def manual_toggle(self) -> Optional[QToolButton]:
        return getattr(self, "_toggle", None)

    def manual_split(self) -> Optional[QSplitter]:
        return getattr(self, "_split", None)


# ======================================================================
# 编辑代码（整份 HTML）
# ======================================================================
class EditCodePanel(_CodePanelBase):
    name = "code"
    title = "编辑代码"
    lang = "html"

    def read_value(self, app, doc) -> str:
        return app.canvas.serialize(doc)

    def write_value(self, app, doc, text: str) -> None:
        doc.replace_html(text, "编辑代码")
        app.canvas.set_html(doc)
        app.sync_chrome()

    def extra_note(self, app, doc) -> str:
        return "这里是整份 HTML 源码，保存后按新源码重新渲染。注意编辑器不会执行页面里的 js。"


# ======================================================================
# 样式表
# ======================================================================
class CssPanel(_CodePanelBase):
    name = "css"
    title = "样式表"
    lang = "css"

    def read_value(self, app, doc) -> str:
        return app.canvas.css_text(doc) or "/* 这里写主体样式 */\n"

    def write_value(self, app, doc, text: str) -> None:
        app.canvas.set_css_text(doc, text)
        app.commit_dom("编辑样式表")

    def saved_message(self) -> str:
        return "样式表已保存"

    def extra_note(self, app, doc) -> str:
        return "写的是文档里第一个 <style>（不含编辑器注入的高亮样式），保存即生效。"


# ======================================================================
# JS 代码
# ======================================================================
class JsPanel(_CodePanelBase):
    name = "js"
    title = "JS 代码"
    lang = "js"

    def read_value(self, app, doc) -> str:
        data = app.canvas.js_text(doc) or {}
        return str(data.get("text") or "") or "// 这里写主体脚本\n"

    def write_value(self, app, doc, text: str) -> None:
        app.canvas.set_js_text(doc, text)
        app.commit_dom("编辑 JS")

    def saved_message(self) -> str:
        return "JS 已保存（多段内联脚本会合并进第一段）"

    def extra_note(self, app, doc) -> str:
        data = app.canvas.js_text(doc) or {}
        count = int(data.get("count") or 0)
        if count > 1:
            return "文档里有 %d 段内联脚本，保存后会合并进第一段。" % count
        return "编辑区不执行脚本；要验证效果请用「常规代码 › 预览」。"
