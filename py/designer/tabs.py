# -*- coding: utf-8 -*-
"""标签栏：切换 / 关闭 / 拖动排序 / 悬浮信息 / 右键菜单（HTML 版 tabs.js 的 Python 版）。

悬浮信息用原生 QToolTip（支持富文本）——比在页面里自己摆一个 div 更稳：
不会被画布盖住，也不用算坐标。内容由 tip_provider 现算（元素数要问画布）。
"""

from __future__ import annotations

import time
from typing import Callable, List, Optional

from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QTabBar, QToolButton, QWidget

from . import util


class DocTabBar(QTabBar):
    """QTabBar + 懒算的富文本悬浮信息。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tip_provider: Optional[Callable[[int], str]] = None

    def event(self, ev):
        # 悬浮到点上才算，避免每次重建标签都去问画布要统计
        if ev.type() == QEvent.Type.ToolTip:
            if self.tip_provider:
                idx = self.tabAt(ev.pos())
                if idx >= 0:
                    text = self.tip_provider(idx)
                    if text:
                        from PySide6.QtWidgets import QToolTip
                        QToolTip.showText(ev.globalPos(), text, self)
            return True
        return super().event(ev)


class TabStrip(QWidget):
    """一根 QTabBar + 一个「＋」，外加空态提示。"""

    activated = Signal(str)      # doc id
    closed = Signal(str)
    reordered = Signal()
    newRequested = Signal()
    refreshRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.docs: List = []
        self.active_id: Optional[str] = None

        self.bar = DocTabBar(self)
        self.bar.setMovable(True)                 # 拖动排序
        self.bar.setTabsClosable(True)
        self.bar.setExpanding(False)
        self.bar.setUsesScrollButtons(True)
        self.bar.setElideMode(Qt.TextElideMode.ElideRight)
        self.bar.setDrawBase(False)
        self.bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        self.empty = QLabel("没有打开的文件 —— 文件 › 打开，或把 .html 拖进来", self)
        self.empty.setObjectName("tabPlaceholder")

        self.plus = QToolButton(self)
        self.plus.setText("＋")
        self.plus.setToolTip("新建文件 (Ctrl+N)")
        self.plus.setObjectName("tabNew")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(6)
        lay.addWidget(self.bar, 0)
        lay.addWidget(self.plus, 0)
        lay.addWidget(self.empty, 1)

        self.bar.currentChanged.connect(self._on_current_changed)
        self.bar.tabCloseRequested.connect(self._on_close_requested)
        self.bar.tabMoved.connect(self._on_moved)
        self.bar.customContextMenuRequested.connect(self._on_context)
        self.plus.clicked.connect(self.newRequested.emit)

    # ------------------------------------------------------------ 查询
    def get(self, doc_id: str):
        for d in self.docs:
            if d.id == doc_id:
                return d
        return None

    def active_doc(self):
        return self.get(self.active_id) if self.active_id else None

    def index_of(self, doc_id: str) -> int:
        for i, d in enumerate(self.docs):
            if d.id == doc_id:
                return i
        return -1

    # ------------------------------------------------------------ 增删
    def add(self, doc, activate: bool = True) -> None:
        self.docs.append(doc)
        idx = self.bar.addTab(doc.name)
        self.bar.setTabData(idx, doc.id)
        self.bar.setTabToolTip(idx, doc.label)
        self._render()
        if activate:
            self.activate(doc.id)
        else:
            self._render()

    def activate(self, doc_id: str) -> None:
        idx = self.index_of(doc_id)
        if idx < 0 or self.active_id == doc_id:
            return
        self.active_id = doc_id
        self.bar.setCurrentIndex(idx)
        self._render()
        self.activated.emit(doc_id)

    def close(self, doc_id: str) -> None:
        idx = self.index_of(doc_id)
        if idx < 0:
            return
        was_active = self.active_id == doc_id
        self.docs.pop(idx)
        self.bar.blockSignals(True)
        self.bar.removeTab(idx)
        self.bar.blockSignals(False)
        if was_active:
            nxt = None
            if self.docs:
                nxt = self.docs[idx] if idx < len(self.docs) else self.docs[idx - 1]
            self.active_id = nxt.id if nxt else None
            if nxt:
                self.bar.blockSignals(True)
                self.bar.setCurrentIndex(self.index_of(nxt.id))
                self.bar.blockSignals(False)
            self.activated.emit(self.active_id or "")
        self._render()
        self.closed.emit(doc_id)

    def close_all(self) -> None:
        ids = [d.id for d in self.docs]
        self.docs = []
        self.active_id = None
        self.bar.blockSignals(True)
        while self.bar.count():
            self.bar.removeTab(0)
        self.bar.blockSignals(False)
        self._render()
        for i in ids:
            self.closed.emit(i)
        self.activated.emit("")

    # ------------------------------------------------------------ 内部
    def _on_current_changed(self, idx: int) -> None:
        if idx < 0 or idx >= len(self.docs):
            return
        doc_id = self.docs[idx].id
        if doc_id == self.active_id:
            return
        self.active_id = doc_id
        self._render()
        self.activated.emit(doc_id)

    def _on_close_requested(self, idx: int) -> None:
        if 0 <= idx < len(self.docs):
            self.close(self.docs[idx].id)

    def _on_moved(self, from_idx: int, to_idx: int) -> None:
        if 0 <= from_idx < len(self.docs):
            doc = self.docs.pop(from_idx)
            self.docs.insert(to_idx, doc)
            self._render()
            self.reordered.emit()

    def _on_context(self, pos: QPoint) -> None:
        idx = self.bar.tabAt(pos)
        if idx < 0 or idx >= len(self.docs):
            return
        doc = self.docs[idx]
        self.activate(doc.id)
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        menu.addAction("刷新", self.refreshRequested.emit)
        menu.addSeparator()
        menu.addAction("关闭标签", lambda: self.close(doc.id))
        menu.exec(self.bar.mapToGlobal(pos))

    def _render(self) -> None:
        for i, doc in enumerate(self.docs):
            if i < self.bar.count():
                self.bar.setTabText(i, doc.name)
                self.bar.setTabToolTip(i, doc.label)
                self.bar.setTabData(i, doc.id)
        has = bool(self.docs)
        self.bar.setVisible(has)
        self.empty.setVisible(not has)

    def reorder_ids(self) -> List[str]:
        return [d.id for d in self.docs]


def tab_tip_html(doc, elements: int) -> str:
    """标签悬浮信息：元素数 / 历史条数 / 内存占用 / 打开时间。"""
    when = time.strftime("%H:%M:%S", time.localtime(doc.opened_at))
    return (
        "<b>%s</b>"
        "<table cellspacing='0' cellpadding='2'>"
        "<tr><td>元素数</td><td align='right'><b>%d</b></td></tr>"
        "<tr><td>历史记录</td><td align='right'><b>%d 条</b></td></tr>"
        "<tr><td>内存占用（估）</td><td align='right'><b>%s</b></td></tr>"
        "<tr><td><span style='color:#888888'>打开于</span></td>"
        "<td align='right'><span style='color:#888888'>%s</span></td></tr>"
        "</table>"
        % (util.esc(doc.label), elements, doc.history.size(),
           util.fmt_bytes(doc.history_bytes()), when)
    )
