# -*- coding: utf-8 -*-
"""面板组一：编辑属性 / 编辑文本 / 设置代码。

这三个都是「读一个元素、改它、写回」。写回统一走 ctx.app.commit_dom()：
它负责序列化 + 进历史 + 刷新状态栏，面板自己不碰历史栈。

⚠️ 这一层有个反复踩到的坑：**程序化改表格会触发 itemChanged**，而
itemChanged 的处理函数会提交一次改动 → 外壳重建面板 → QScrollArea 立刻
delete 掉旧的 QTableWidget。于是「填表」这个动作还没做完，手里那张表就没了
（`RuntimeError: Internal C++ object already deleted`，「新建属性」点一下就废）。
所以凡是要连着改好几处表格的地方，一律先用 filling 闸门把信号挡掉。
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QCompleter,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from .. import attrview, util
from ..content import keywords as KW
from . import BasePanel, PanelContext, alive
from .richtext import (RichEditor, apply_format, doc_to_html, rich_safe,
                       rich_toolbar)

TEXT_ROW = "文本内容"

#: 属性名不允许出现的字符（写进 HTML 会直接把标签写坏）
_BAD_NAME = re.compile(r"""[\s"'<>/=]""")


def section_head(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("rpSection")
    return lab


def note(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("rpNote")
    lab.setWordWrap(True)
    return lab


def empty_state(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("rpEmpty")
    lab.setWordWrap(True)
    return lab


# ======================================================================
# 属性名的关键词补全
# ======================================================================
def html_attr_pool() -> List:
    return [it for it in KW.KEYWORDS.get("html", []) if it.kind == "attr"]


def attach_attr_completer(editor: QLineEdit) -> QCompleter:
    """给「属性名」输入框装补全：两列（名字 / 释义），但**只把名字插进去**。

    坑：以前把 "id 属性 — 元素唯一标识" 整串塞进 QStringListModel，
    而 QCompleter 默认插入的就是那串显示文本 —— 结果选中补全后属性名变成
    一整句话。这里用两列的 QStandardItemModel + setCompletionColumn(0)，
    插进去的只有第 0 列的属性名，第 1 列纯展示。
    """
    model = QStandardItemModel(0, 2, editor)
    for it in html_attr_pool():
        model.appendRow([QStandardItem(it.attr), QStandardItem(it.desc or "")])

    comp = QCompleter(model, editor)
    comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    comp.setFilterMode(Qt.MatchFlag.MatchContains)
    comp.setCompletionColumn(0)
    comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)

    # 坑（两处，都在这一小段里踩过）：
    #  1) 这里**不能**写 QTreeView(comp.popup()) —— 那个默认 popup 会被
    #     setPopup 换掉并 deleteLater，子控件跟着一起死，于是 completer 手里
    #     的 popup 指针成了野指针，弹补全时进程直接段错误。必须无父级建，
    #     交给 completer 设成 Qt::Popup 顶层窗口。
    #  2) setPopup 之后这个 view 只剩 Python 侧一份引用，函数返回就可能被 GC，
    #     同样是野指针 —— 把引用挂到 completer 上（它的父级是输入框）。
    view = QTreeView()
    view.setObjectName("attrSuggest")
    view.setRootIsDecorated(False)
    view.setUniformRowHeights(True)
    view.setHeaderHidden(True)
    view.setColumnWidth(0, 138)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    comp.setPopup(view)
    comp.popup_view = view

    editor.setCompleter(comp)
    return comp


class AttrNameDelegate(QStyledItemDelegate):
    """「属性名」那一列的行内编辑器：一开就装上关键词补全。

    坑：以前是在 add_new 里用 `table.findChild(QLineEdit)` 去抓编辑器 ——
    只有「点新建」那一条路能抓到；用户直接点格子进编辑（on_clicked 那条路）
    就没有补全。交给 delegate 的 createEditor，哪条路进来的都装得上，
    也不用再猜「现在到底有没有编辑器」。
    """

    def createEditor(self, parent, option, index):                    # noqa: N802
        ed = super().createEditor(parent, option, index)
        if isinstance(ed, QLineEdit):
            attach_attr_completer(ed)
        return ed


# ======================================================================
# 编辑属性
# ======================================================================
class AttrsPanel(BasePanel):
    name = "attrs"
    title = "编辑属性"
    saveable = False

    def build(self, ctx: PanelContext) -> QWidget:
        doc, app = ctx.doc, ctx.app
        if not doc or not doc.selected_path:
            return empty_state("先在编辑区选中一个元素，再打开属性面板。")

        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(section_head(app.canvas.describe(doc)))

        rows: List[tuple] = []
        for k, v in app.canvas.attrs_of(doc):
            if k == "class":
                v = util.clean_class(v)
                if not v:
                    continue
            rows.append((k, v))
        # 文本内容不再截到 120 字 —— 截了以后再编辑，写回去的就是被截断的文本
        rows.append((TEXT_ROW, app.canvas.text_of(doc).get("text", "").strip()))

        table = QTableWidget(box)
        table.setObjectName("attrTable")
        table.setColumnCount(2)
        table.setHorizontalHeaderLabels(["属性", "值"])
        table.verticalHeader().setVisible(False)
        table.setWordWrap(True)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        # 属性名那一列的编辑器一开就带关键词补全（点新建 / 直接点格子都算）
        table.setItemDelegateForColumn(0, AttrNameDelegate(table))

        #: filling=True 期间屏蔽 itemChanged —— 建表 / 新增行都是「程序在改」，
        #: 不该被当成用户提交（否则会重建面板，把手里的表删掉）。
        state = {"filling": True}
        self._keys: Dict[int, str] = {}
        self._last = [-1, -1]

        def key_of(row: int) -> str:
            if not alive(table):
                return ""
            item = table.item(row, 0)
            return item.text() if item is not None else ""

        def value_of(row: int) -> str:
            """这一行的**真值**（表格里显示的是转义写法，这里解回真字符）。"""
            if not alive(table):
                return ""
            item = table.item(row, 1)
            return util.decode_value(item.text()) if item is not None else ""

        def refresh_later() -> None:
            """把面板重建推到下一轮事件循环。

            坑：`itemChanged` 是**表格自己**发出来的信号，而重建面板会走到
            `QScrollArea.setWidget` —— 它把旧的 inner 控件（连带这张表）**立刻
            delete**（Qt 6 是同步 delete，不是 deleteLater）。信号还没发完就
            把发送者删了，Qt 回头继续摸它就是
            "Internal C++ object (QTableWidget) already deleted"。
            推一轮再重建，信号已经干净地发完了。
            """
            QTimer.singleShot(0, app.refresh_panel)

        def write(row: int, key: str, value: str, via: str) -> None:
            """把一行的值写回 DOM 并提交。

            `value` 是表格里的**转义写法**（`\n` / `\"` / `\\`）——
            这里解回真字符再写，否则写进去的会是两个字面字符。
            """
            real = util.decode_value(value)
            if key == TEXT_ROW:
                app.canvas.set_text(doc, real)
            else:
                app.canvas.set_attr(doc, key, real)
            changed = app.commit_dom("编辑属性：" + key)
            if alive(table):
                self._keys[row] = key
            app.toast("%s 已更新" % (via or key))
            # 只有真改了才重建 —— 值没变也重建的话，会把用户刚打开的编辑器
            # 连同这张表一起删掉（点了半天没反应，就是这个）。
            if changed:
                refresh_later()

        # ---- 值列：提交 ----
        def on_item_changed(item: QTableWidgetItem) -> None:
            if state["filling"] or self.busy or not alive(table):
                return
            row, col = item.row(), item.column()
            old = self._keys.get(row)
            if col == 0:
                new = (item.text() or "").strip()
                if old and old != TEXT_ROW and new and new != old:
                    rename(row, old, new)
                return
            key = old or key_of(row)
            if not key:
                app.toast("先填属性名，再填值", "warn")
                return
            write(row, key, item.text(), key)

        # ---- 属性名：改名 ----
        def rename(row: int, old: str, new: str) -> None:
            if old == TEXT_ROW:
                return
            if _BAD_NAME.search(new):
                app.toast("属性名里有空格或引号之类的字符：%s" % new, "warn")
                refresh_later()
                return
            self.busy = True
            try:
                app.canvas.remove_attr(doc, old)
                app.canvas.set_attr(doc, new, value_of(row))
                app.commit_dom("重命名属性：%s → %s" % (old, new))
            finally:
                self.busy = False
            app.toast("属性 %s 已改名为 %s" % (old, new))
            refresh_later()

        table.itemChanged.connect(on_item_changed)

        table.setRowCount(len(rows))
        for i, (k, v) in enumerate(rows):
            ki = QTableWidgetItem(k)
            if k == TEXT_ROW:
                ki.setFlags(ki.flags() & ~Qt.ItemFlag.ItemIsEditable)
                ki.setToolTip("这一行是元素里的文字，改它等于改 textContent")
            else:
                ki.setToolTip("改这里等于给属性改名")
            # 值列显示**转义写法**（\n 换行 / \" 引号 / \\ 反斜杠）——
            # 单行输入框里真换行根本编不出来，转义写法才是能看见也能改回去的。
            shown = util.encode_value(v)
            vi = QTableWidgetItem(shown)
            vi.setToolTip(shown)
            table.setItem(i, 0, ki)
            table.setItem(i, 1, vi)
            self._keys[i] = k
        state["filling"] = False
        for i in range(len(rows)):
            table.resizeRowToContents(i)

        def on_clicked(row: int, col: int) -> None:
            """点一下选中（蓝标），再点一下直接编辑。

            坑：cellClicked 给的是 (row, col) 两个 int，不是 QModelIndex ——
            以前按 index.row() 用，一按就 AttributeError。
            """
            if not alive(table):
                return
            again = self._last == [row, col]
            self._last = [row, col]
            if not again:
                return
            it = table.item(row, col)
            if it is None or not (it.flags() & Qt.ItemFlag.ItemIsEditable):
                return
            if table.state() != QAbstractItemView.State.NoState:
                # 已经有格子开着编辑器：先把焦点收回表格让它提交收工，
                # 否则 Qt 会拒绝开新编辑器，控制台刷 "edit: editing failed"。
                table.setFocus()
            table.editItem(it)

        table.cellClicked.connect(on_clicked)
        table.setMinimumHeight(220)
        lay.addWidget(table, 1)

        # ---- 只读：浏览器实际生效的 CSS ----
        # 上面那张表只能编「标签属性」（写在标签上的）；元素的样式多半在
        # 样式表里（#id / .class / 标签选择器规则）—— 以前一条都看不见，
        # 用户只能靠算。这里按来源着色列出来，只读。
        lay.addWidget(section_head("浏览器实际生效（CSS · 只读）"))
        css_box = QLabel()
        css_box.setObjectName("attrList")
        css_box.setTextFormat(Qt.TextFormat.RichText)
        css_box.setWordWrap(True)
        css_box.setAlignment(Qt.AlignmentFlag.AlignTop)
        css_rows = [r for r in attrview.merge(app.canvas.props_of(doc))
                    if r.src != "attr"]
        css_box.setText(attrview.legend_html() + (
            "".join(attrview.row_html(r) for r in css_rows)
            or "<i>没有匹配到任何 CSS 规则。</i>"))
        lay.addWidget(css_box, 0)
        lay.addWidget(note("值里写 \\n 是换行、\\t 是制表符、\\\" 是引号、\\\\ 是反斜杠，"
                           "写回时会还原成真字符（源码里换行存成 &amp;#10;，属性不会折行）。"
                           "属性名里不能有空格 / 引号 / &lt; &gt;。"))

        # ---- 新建 / 编辑 / 删除 ----
        def add_new() -> None:
            if not alive(table):
                return
            row = table.rowCount()
            state["filling"] = True
            try:
                table.insertRow(row)
                ki = QTableWidgetItem("")
                ki.setToolTip("填属性名，如 id / class / data-x（会提示词条）")
                vi = QTableWidgetItem("")
                table.setItem(row, 0, ki)
                table.setItem(row, 1, vi)
                self._keys[row] = ""
                table.setCurrentCell(row, 0)
            finally:
                state["filling"] = False
            # 已经在编辑别的格子时再 insertRow + editItem，Qt 会拒绝开新编辑器
            # （控制台刷 "edit: editing failed"，用户点了新建却打不了字）。
            # 那就只把新行选中 —— 补全由 delegate 负责装，点一下就能编辑。
            if table.state() == QAbstractItemView.State.NoState:
                table.editItem(ki)
            app.toast("填属性名 → Tab 到「值」列 → 回车提交")

        def edit_selected() -> None:
            if not alive(table):
                return
            r = table.currentRow()
            if r < 0:
                app.toast("先点选一个属性", "warn")
                return
            it = table.item(r, 1)
            if it is None:
                return
            table.setCurrentCell(r, 1)
            table.editItem(it)

        def delete_selected() -> None:
            if not alive(table):
                return
            r = table.currentRow()
            if r < 0:
                app.toast("先点选一个属性", "warn")
                return
            key = key_of(r)
            if not key:
                # 还没落库的「新建行」：直接从表里撤掉就行
                state["filling"] = True
                try:
                    table.removeRow(r)
                finally:
                    state["filling"] = False
                app.toast("已撤掉这一行")
                return
            self.busy = True
            try:
                if key == TEXT_ROW:
                    app.canvas.set_text(doc, "")
                else:
                    app.canvas.remove_attr(doc, key)
                app.commit_dom("删除属性：" + key)
            finally:
                self.busy = False
            app.toast("已删除 %s" % key)
            refresh_later()

        btns = QHBoxLayout()
        b_new, b_edit, b_del = QPushButton("新建"), QPushButton("编辑"), QPushButton("删除")
        b_del.setObjectName("danger")
        b_new.clicked.connect(add_new)
        b_edit.clicked.connect(edit_selected)
        b_del.clicked.connect(delete_selected)
        for b in (b_new, b_edit, b_del):
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)
        lay.addWidget(note("点一下选中（蓝标），再点一下直接编辑；改属性名那一列等于重命名。" +
                           TEXT_ROW + "是元素里的文字。"))
        self._table = table
        self._css_box = css_box
        return box

    # ------------------------------------------------------------ 给外壳 / 测试
    def table(self) -> Optional[QTableWidget]:
        return getattr(self, "_table", None)

    def css_box(self) -> Optional[QLabel]:
        """只读的「浏览器实际生效（CSS）」那一块（测试与外壳用得到）。"""
        return getattr(self, "_css_box", None)

    def live_editor(self):
        """正在编辑的那个行内输入框（没有就 None）。"""
        tb = self.table()
        if tb is None or not alive(tb):
            return None
        for ed in tb.findChildren(QLineEdit):
            if ed.isVisible():
                return ed
        return None

    def button(self, label: str) -> Optional[QPushButton]:
        """按文字找「新建 / 编辑 / 删除」按钮 —— 测试直接点它，别去猜布局。"""
        root = self.root_widget()
        if root is None:
            return None
        for b in root.findChildren(QPushButton):
            if b.text() == label:
                return b
        return None


# ======================================================================
# 编辑文本
# ======================================================================
#: 三种模式各写各的（保存时按当前模式落库，互不干扰）
MODE_TEXT = "text"      # 纯文本   → textContent
MODE_RICH = "rich"      # 富文本   → 内联格式序列化成 HTML
MODE_HTML = "html"      # 源码 HTML → 原样写 innerHTML

_MODE_LABELS = {
    "bold": "加粗", "italic": "斜体", "underline": "下划线", "strike": "删除线",
    "font": "字体", "size": "字号", "color": "文字颜色", "fill": "填充颜色",
    "clear-format": "清除格式",
}


class TextPanel(BasePanel):
    """编辑元素里的文字。

    「富文本」这一档和细节编辑的格内编辑器是**同一套**（同一个 RichEditor、
    同一个 apply_format、同一个序列化器）：在下面选一段文字再点 B/I/U/颜色/
    字体/字号，格式只落在这一段上 —— 这正是网页版做不到、要重写一份的原因。
    """

    name = "text"
    title = "编辑文本"
    saveable = True
    live_refresh = False

    def build(self, ctx: PanelContext) -> QWidget:
        doc, app = ctx.doc, ctx.app
        self._save_fn = None                     # 每次重建都先清空，免得保存到旧文档
        if not doc or not doc.selected_path:
            return empty_state("先在编辑区选中一个元素。")

        data = app.canvas.text_of(doc)
        plain = str(data.get("text", "") or "")
        raw_html = str(data.get("html", "") or "")
        rich_ok = rich_safe(raw_html)

        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(section_head(app.canvas.describe(doc)))

        seg = QHBoxLayout()
        b_text, b_rich, b_src = (QPushButton("纯文本"), QPushButton("富文本"),
                                 QPushButton("源码 HTML"))
        for b in (b_text, b_rich, b_src):
            b.setCheckable(True)
            b.setObjectName("segBtn")
            seg.addWidget(b)
        seg.addStretch(1)
        lay.addLayout(seg)

        stack = QStackedWidget(box)

        # ---- 0 纯文本 ----
        plain_ed = QPlainTextEdit(box)
        plain_ed.setObjectName("codeArea")
        plain_ed.setPlaceholderText("这里写纯文字，保存后整段替换元素的文字内容")
        plain_ed.setPlainText(plain)
        stack.addWidget(plain_ed)

        # ---- 1 富文本 ----
        rich_box = QWidget(box)
        rl = QVBoxLayout(rich_box)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(5)
        rich_ed = RichEditor(rich_box, object_name="richEdit")
        rich_ed.setPlaceholderText("在这里写；选中一段文字后点下面的按钮，只改这一段")
        rich_ed.setHtml(raw_html)
        rich_ed.document().setModified(False)
        rich_ed.on_act = lambda name, value: do_act(name, {"value": value} if value else None)
        # 回调包一层 lambda：do_act / do_color 定义在这行下面，直接传函数名会 NameError
        rich_bar = rich_toolbar(lambda name, opts: do_act(name, opts),
                                lambda name: do_color(name), rich_box)
        rl.addWidget(rich_bar)
        rl.addWidget(rich_ed, 1)
        rl.addWidget(note("选中一段文字再点按钮 —— 格式只作用于选中的那部分，"
                          "和「细节编辑」格内编辑完全一致。"))
        stack.addWidget(rich_box)

        # ---- 2 源码 HTML ----
        src_ed = QPlainTextEdit(box)
        src_ed.setObjectName("codeArea")
        src_ed.setPlaceholderText("这里写元素内部的 HTML（可以放 <span> / <b> 等）")
        src_ed.setPlainText(raw_html)
        stack.addWidget(src_ed)

        lay.addWidget(stack, 1)

        # ------------------------------------------------------------ 格式
        def do_act(name: str, opts: Optional[dict] = None) -> None:
            value = (opts or {}).get("value")
            if apply_format(rich_ed, name, value):
                app.mark_dirty()
                return
            app.toast("先在编辑器里选中一段文字，再用「%s」——它只作用于选中的部分"
                      % _MODE_LABELS.get(name, name), "warn")

        def do_color(name: str) -> None:
            label = "文字颜色" if name == "color" else "填充颜色"
            picked = app.ask_color(label, "#cc0000" if name == "color" else "#fff3bf")
            if not picked:
                return
            if apply_format(rich_ed, name, picked):
                app.mark_dirty()
            else:
                app.toast("先选中一段文字，%s 只作用于选中的部分" % label, "warn")

        # ------------------------------------------------------------ 模式
        state = {"mode": MODE_RICH if rich_ok else MODE_HTML}
        if not rich_ok:
            b_rich.setEnabled(False)
            b_rich.setToolTip("这段内容里有富文本编辑器装不下的标签（列表 / 链接 / 图片…），\n"
                              "用「源码 HTML」改才不会被拍平。")
        elif not raw_html:
            b_rich.setToolTip("这一段目前是纯文字，可以直接用富文本编辑")

        def set_mode(mode: str, focus: bool = True) -> None:
            state["mode"] = mode
            b_text.setChecked(mode == MODE_TEXT)
            b_rich.setChecked(mode == MODE_RICH)
            b_src.setChecked(mode == MODE_HTML)
            stack.setCurrentIndex({MODE_TEXT: 0, MODE_RICH: 1, MODE_HTML: 2}[mode])
            if focus:
                {MODE_TEXT: plain_ed, MODE_RICH: rich_ed, MODE_HTML: src_ed}[mode].setFocus()

        b_text.clicked.connect(lambda: set_mode(MODE_TEXT))
        b_rich.clicked.connect(lambda: set_mode(MODE_RICH))
        b_src.clicked.connect(lambda: set_mode(MODE_HTML))
        set_mode(state["mode"], focus=False)

        for ed in (plain_ed, rich_ed, src_ed):
            ed.textChanged.connect(lambda: app.mark_dirty())

        # ------------------------------------------------------------ 保存
        def save() -> None:
            mode = state["mode"]
            if mode == MODE_TEXT:
                app.canvas.set_text(doc, plain_ed.toPlainText())
            elif mode == MODE_RICH:
                app.canvas.set_inner_html(doc, doc_to_html(rich_ed.document()))
            else:
                app.canvas.set_inner_html(doc, src_ed.toPlainText())
            app.commit_dom("编辑文本")

        self._save_fn = save
        lay.addWidget(note("三个模式各写各的：保存时按**当前**模式写回"
                           "（纯文本 = 文字 / 富文本 = 带格式的文字 / 源码 = 原样 HTML）。"))
        # 给外壳 / 测试留门：三个编辑器和当前模式
        self._plain, self._rich, self._src = plain_ed, rich_ed, src_ed
        self._state = state
        return box

    # ------------------------------------------------------------ 给外壳 / 测试
    def mode(self) -> str:
        return self._state["mode"] if getattr(self, "_state", None) else ""

    def rich_editor(self) -> Optional[RichEditor]:
        return getattr(self, "_rich", None)

    def plain_editor(self) -> Optional[QPlainTextEdit]:
        return getattr(self, "_plain", None)

    def source_editor(self) -> Optional[QPlainTextEdit]:
        return getattr(self, "_src", None)

    def on_save(self, ctx: PanelContext) -> None:
        if self._save_fn is None:
            return
        self._save_fn()
        host = getattr(ctx.app, "panel", None)
        if host is not None:
            host.mark_dirty(False)
        ctx.app.toast("文本已保存")

    # 兼容旧名字（外壳 / 测试可能按它取当前文本）
    @property
    def value(self) -> str:
        return ""


# ======================================================================
# 设置代码（给元素绑 on* 事件 + class 快捷写入）
# ======================================================================
class SetCodePanel(BasePanel):
    name = "setCode"
    title = "设置代码"
    saveable = False

    EVENTS = ["click", "dblclick", "mouseover", "mouseout", "mouseenter", "mouseleave",
              "mousedown", "mouseup", "mousemove", "keydown", "keyup", "keypress",
              "focus", "blur", "change", "input", "submit", "reset", "contextmenu",
              "load", "error", "scroll", "touchstart", "touchend"]

    def build(self, ctx: PanelContext) -> QWidget:
        doc, app = ctx.doc, ctx.app
        if not doc or not doc.selected_path:
            return empty_state("先在编辑区选中一个元素。")

        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(section_head(app.canvas.describe(doc)))

        # ---- 已绑定的 on* ----
        lay.addWidget(section_head("事件绑定（JS）"))
        bound = [(k, v) for k, v in app.canvas.attrs_of(doc) if k.lower().startswith("on")]
        if not bound:
            lay.addWidget(note("还没有绑定任何事件。"))
        for k, v in bound:
            row = QHBoxLayout()
            ev = QLabel(k.lower())
            ev.setObjectName("setcodeEvent")
            shown = util.encode_value(str(v))
            src = QLabel(shown[:70] + ("…" if len(shown) > 70 else ""))
            src.setObjectName("setcodeSrc")
            src.setToolTip(shown)
            kill = QPushButton("✕")
            kill.setObjectName("miniX")
            kill.setToolTip("解除 " + k)
            kill.setFixedWidth(26)

            def unbind(_=False, name=k):
                app.canvas.remove_attr(doc, name)
                app.commit_dom("设置代码：解除 " + name)
                app.toast("已解除 " + name)
                app.refresh_panel()

            kill.clicked.connect(unbind)
            row.addWidget(ev, 0)
            row.addWidget(src, 1)
            row.addWidget(kill, 0)
            lay.addLayout(row)

        pick = QHBoxLayout()
        sel = QComboBox()
        sel.addItem("选事件…", "")
        for ev in self.EVENTS:
            sel.addItem("on" + ev, ev)
        apply_btn = QPushButton("绑定到元素")
        apply_btn.setObjectName("primary")
        clear_btn = QPushButton("清空该事件")
        pick.addWidget(sel, 1)
        pick.addWidget(apply_btn, 0)
        pick.addWidget(clear_btn, 0)
        lay.addLayout(pick)

        code = QPlainTextEdit()
        code.setObjectName("codeArea")
        code.setPlaceholderText('例如：this.style.background = "#ffec99"')
        code.setFixedHeight(110)
        self._code = code           # 给外壳 / 测试留个把手
        self._event_box = sel

        def on_event_change(_=0) -> None:
            ev = sel.currentData()
            if not ev:
                return
            cur = dict(app.canvas.attrs_of(doc)).get("on" + ev, "")
            code.setPlainText(cur)

        sel.currentIndexChanged.connect(on_event_change)
        # 元素上已经绑了 on* 的，直接把第一个选中 —— 否则「代码框」是空的，
        # 用户以为原来的 onclick（比如 `f("bt1");`）没被读进来。
        for ev_name, _v in bound:
            idx = sel.findData(ev_name[2:].lower())
            if idx > 0:
                sel.setCurrentIndex(idx)      # 触发 on_event_change，代码框填上现有代码
                break

        def do_bind() -> None:
            ev = sel.currentData()
            if not ev:
                app.toast("先选一个事件", "warn")
                return
            body = code.toPlainText().strip()
            if not body:
                app.toast("代码是空的", "warn")
                return
            app.canvas.set_attr(doc, "on" + ev, body)
            app.commit_dom("设置代码：绑定 on" + ev)
            app.toast("已绑定 on%s（在「预览」里触发执行）" % ev)
            app.refresh_panel()

        def do_clear() -> None:
            ev = sel.currentData()
            if not ev:
                app.toast("先选一个事件", "warn")
                return
            if "on" + ev not in dict(app.canvas.attrs_of(doc)):
                app.toast("该元素没有绑定过 on" + ev)
                return
            app.canvas.remove_attr(doc, "on" + ev)
            app.commit_dom("设置代码：解除 on" + ev)
            app.toast("已解除 on" + ev)
            app.refresh_panel()

        apply_btn.clicked.connect(do_bind)
        clear_btn.clicked.connect(do_clear)
        lay.addWidget(code, 1)          # 事件代码框吃掉右栏剩下的高度

        # ---- class 快捷行 ----
        lay.addWidget(section_head("class（配合样式表做触发样式）"))
        cls = QLineEdit(util.clean_class(dict(app.canvas.attrs_of(doc)).get("class", "")))
        cls.setPlaceholderText("空格分隔，如 btn card active")
        cls_btn = QPushButton("写入 class")
        crow = QHBoxLayout()
        crow.addWidget(cls, 1)
        crow.addWidget(cls_btn, 0)
        lay.addLayout(crow)

        def do_class() -> None:
            value = util.clean_class(cls.text())
            if value:
                app.canvas.set_attr(doc, "class", value)
            else:
                app.canvas.remove_attr(doc, "class")
            app.commit_dom("设置代码：设置 class")
            app.toast("class 已写入：%s" % value if value else "class 已清空")

        cls_btn.clicked.connect(do_class)

        lay.addWidget(note(
            "编辑区出于安全不给脚本执行权，绑定的 on* 事件要用「常规代码 › 预览」看效果；"
            "导出文件后就是正常的网页代码。CSS 触发效果（:hover 等）在这里写 class，"
            "规则写到「样式表」里。"))
        return box

    # ------------------------------------------------------------ 给外壳 / 测试
    def code_box(self) -> Optional[QPlainTextEdit]:
        """事件代码框。"""
        return getattr(self, "_code", None)

    def event_box(self) -> Optional[QComboBox]:
        """事件下拉。"""
        return getattr(self, "_event_box", None)
