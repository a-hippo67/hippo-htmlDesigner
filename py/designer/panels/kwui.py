# -*- coding: utf-8 -*-
"""关键词相关的共用小部件：手册列表、词条详情对话框、片段插入。

「编辑代码 / 样式表 / JS 代码」三个面板和「帮助 › 关键词库」都用这一套 ——
免得同一份交互写四遍。
"""

from __future__ import annotations

from typing import Callable, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..content import keywords as KW
from ..content.helptext import kw_detail_html


# ======================================================================
# 片段插入
# ======================================================================
def insert_snippet(area: QPlainTextEdit, ins: str, head_drop: int = 0,
                   replace_from: int = -1) -> int:
    """把片段插进代码框的光标处，`$` 标出插入后光标落点。

    head_drop 吃掉光标前已输入的几个字符（自动补全时用来替换半个词）。
    replace_from >= 0 时按「从该位置到光标」替换。
    返回插入后的光标位置。
    """
    text = ins or ""
    caret_in = text.find("$")
    clean = text.replace("$", "", 1)
    cur = area.textCursor()
    pos = cur.position()
    start = pos - head_drop if head_drop else pos
    if replace_from >= 0:
        start = replace_from
    cur.setPosition(start)
    cur.setPosition(pos, QTextCursor.MoveMode.KeepAnchor)
    cur.insertText(clean)
    new_pos = start + (caret_in if caret_in >= 0 else len(clean))
    cur.setPosition(new_pos)
    area.setTextCursor(cur)
    area.setFocus()
    return new_pos


# ======================================================================
# 词条详情
# ======================================================================
_DETAIL_QSS = """
#kwTitle{font-size:15px;font-weight:700;font-family:Consolas,monospace;color:#1a2230;}
#kwBody{border:1px solid #d8dee9;border-radius:6px;background:#fbfcfe;padding:6px;}
"""


class KwDetailDialog(QDialog):
    """词条说明：释义 / 参数 / 返回值 / 取值 / 可直接插入的写法。"""

    def __init__(self, kw, parent=None, on_insert: Optional[Callable] = None):
        super().__init__(parent)
        self.setWindowTitle("词条说明")
        self.resize(520, 420)
        self._kw = kw
        self._on_insert = on_insert

        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)

        title = QLabel(kw.k)
        title.setObjectName("kwTitle")
        box.addWidget(title)

        body = QTextBrowser(self)
        body.setObjectName("kwBody")
        body.setHtml(kw_detail_html(kw))
        box.addWidget(body, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        buttons.rejected.connect(self.reject)
        if on_insert is not None:
            ins_btn = QPushButton("插入到代码框", self)
            ins_btn.setObjectName("primary")
            ins_btn.clicked.connect(self._do_insert)
            buttons.addButton(ins_btn, QDialogButtonBox.ButtonRole.ActionRole)
        box.addWidget(buttons)
        self.setStyleSheet(_DETAIL_QSS)

    def _do_insert(self) -> None:
        if self._on_insert:
            self._on_insert(self._kw)
        self.accept()


def show_kw_detail(kw, parent=None, on_insert: Optional[Callable] = None) -> None:
    KwDetailDialog(kw, parent, on_insert).exec()


# ======================================================================
# 词条列表
# ======================================================================
def _row_text(it) -> str:
    extra = it.params or (" · ".join(it.vals) if it.vals else "")
    return "%s    %s" % (it.k, it.desc) + (("    " + extra) if extra else "")


class KwList(QListWidget):
    """按分类铺开的词条列表：左键取用 · 右键看说明。

    有关键词过滤时不再插分类头（省得把结果切碎），和 HTML 版一致。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("kwList")
        self.setAlternatingRowColors(False)
        self.setUniformItemSizes(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.on_pick: Optional[Callable] = None
        self.itemClicked.connect(self._on_click)
        self.itemDoubleClicked.connect(self._on_click)
        self.customContextMenuRequested.connect(self._on_context)

    def fill(self, items: List, query: str = "") -> None:
        self.clear()
        if not items:
            empty = QListWidgetItem("没有匹配的词条")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.addItem(empty)
            return
        last_cat = None
        for it in items:
            if not query and it.cat != last_cat:
                last_cat = it.cat
                head = QListWidgetItem(it.cat)
                head.setFlags(Qt.ItemFlag.NoItemFlags)
                head.setData(Qt.ItemDataRole.UserRole, None)
                head.setForeground(Qt.GlobalColor.darkGray)
                self.addItem(head)
            row = QListWidgetItem(_row_text(it))
            row.setData(Qt.ItemDataRole.UserRole, it)
            row.setToolTip("%s — %s" % (it.k, it.desc))
            self.addItem(row)

    def _on_click(self, item: QListWidgetItem) -> None:
        kw = item.data(Qt.ItemDataRole.UserRole)
        if kw is not None and self.on_pick:
            self.on_pick(kw)

    def _on_context(self, pos) -> None:
        item = self.itemAt(pos)
        if item is None:
            return
        kw = item.data(Qt.ItemDataRole.UserRole)
        if kw is None:
            return
        show_kw_detail(kw, self, on_insert=self.on_pick)


# ======================================================================
# 手册抽屉（代码面板 + 关键词库共用）
# ======================================================================
class ManualDrawer(QWidget):
    """API 手册：筛选框 + 词条列表。在代码面板里常驻下半屏（可拖 / 可收）。

    还有个「被接管」的用法：候选位置设成**底部**时，代码区把当前候选交给
    这里临时显示（`show_candidates`）—— 好处是候选不再盖住代码。用户在筛选
    框里打字就自动交还，回到正常的手册搜索。
    """

    #: 手册自己的筛选提示语（接管结束后要还原）
    FILTER_HINT = "筛选关键词…（释义、参数、取值都能搜）"

    def __init__(self, lang: str, on_pick: Callable, parent=None):
        super().__init__(parent)
        self.setObjectName("manual")
        self.lang = lang
        self.on_pick = on_pick
        #: 接管期间用哪个回调（插入语义和手册不同：要替换光标前的半个词）
        self.candidate_pick: Optional[Callable] = None
        self._cand: List = []

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)

        head = QHBoxLayout()
        self.filter = QLineEdit(self)
        self.filter.setPlaceholderText(self.FILTER_HINT)
        self.filter.setObjectName("manualFilter")
        self.count = QLabel("", self)
        self.count.setObjectName("rpCount")
        head.addWidget(self.filter, 1)
        head.addWidget(self.count, 0)
        box.addLayout(head)

        self.list = KwList(self)
        self.list.setObjectName("manualList")
        self.list.on_pick = on_pick
        box.addWidget(self.list, 1)

        self.filter.textChanged.connect(self.paint)
        self.paint("")

    def set_lang(self, lang: str) -> None:
        self.lang = lang
        self.paint("")

    def paint(self, query: str) -> None:
        """正常手册模式（筛选框打字 / 初始化 / 接管结束都走这里）。"""
        self._leave_candidates()
        q = query or ""
        hits = KW.search(self.lang, q)
        total = KW.count(self.lang)
        cats = len(KW.KW_CATS.get(self.lang, []))
        self.count.setText(("%d / %d 条" % (len(hits), total)) if q
                           else "%d 条 · %d 个分类" % (total, cats))
        self.list.fill(hits, q)

    # ------------------------------------------------------------ 候选接管
    def is_showing_candidates(self) -> bool:
        return bool(self._cand)

    def show_candidates(self, hits) -> None:
        """把底栏临时变成「输入候选」列表（提示模式 = 底部时由代码区调）。"""
        self._cand = list(hits or [])
        if not self._cand:
            self.clear_candidates()
            return
        self.list.on_pick = self.candidate_pick or self.on_pick
        self.count.setText("输入候选 %d 条 · 按 1~9 或点一下插入" % len(self._cand))
        self.filter.setPlaceholderText("（下面是输入候选；在这里打字即回到手册）")
        self.list.fill(self._cand, "cand")     # query 非空 → 不插分类头

    def clear_candidates(self) -> None:
        if not self._cand:
            return
        self._cand = []
        self.list.on_pick = self.on_pick
        self.filter.setPlaceholderText(self.FILTER_HINT)
        self.paint(self.filter.text())

    def _leave_candidates(self) -> None:
        """paint 进来时收尾（不再有候选，恢复手册语义）。"""
        self._cand = []
        self.list.on_pick = self.on_pick
        if self.filter.placeholderText() != self.FILTER_HINT:
            self.filter.setPlaceholderText(self.FILTER_HINT)
