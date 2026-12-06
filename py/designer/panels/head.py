# -*- coding: utf-8 -*-
"""面板：编辑头标 —— <title> / <meta> / <link> 的可视化编辑。

保存走 app.canvas.apply_head()：JS 侧统一清空 head 里的 meta/link 再按当前
值重建，避免「删一行留一行」这种半吊子状态。整块进一次历史。
"""

from __future__ import annotations

from typing import List, Tuple

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import BasePanel, PanelContext
from .basic import empty_state, note, section_head


class HeadPanel(BasePanel):
    name = "head"
    title = "编辑头标"
    saveable = True
    live_refresh = False        # 有输入框：文档变了不重建，别把正在打的字冲掉

    def build(self, ctx: PanelContext) -> QWidget:
        doc, app = ctx.doc, ctx.app
        if not doc:
            return empty_state("还没有打开的文件。")
        if not doc.ready:
            # 首次渲染是异步的（srcdoc 加载完才有 DOM）
            if not app.canvas.wait_ready(doc, 5.0):
                return empty_state("文档还没渲染完，稍等一下再打开。")

        info = app.canvas.head_info(doc) or {}
        self._app = app

        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        lay.addWidget(section_head("<title> 页面标题"))
        self._title = QLineEdit(str(info.get("title") or ""))
        self._title.setObjectName("attrInput")
        self._title.setPlaceholderText("页面标题")
        lay.addWidget(self._title)

        lay.addWidget(section_head("<meta> 元信息"))
        self._meta_box = QVBoxLayout()
        self._meta_box.setSpacing(4)
        lay.addLayout(self._meta_box)
        self._meta_rows: List[Tuple[QLineEdit, QLineEdit]] = []
        for m in info.get("metas") or []:
            self._add_meta(str(m.get("name") or ""), str(m.get("content") or ""))
        add_meta = QPushButton("＋ 新增 meta")
        add_meta.setObjectName("mini")
        add_meta.clicked.connect(lambda: (self._add_meta("", ""), app.mark_dirty()))
        lay.addWidget(add_meta, 0)

        lay.addWidget(section_head("<link> 引用样式 / 图标"))
        self._link_box = QVBoxLayout()
        self._link_box.setSpacing(4)
        lay.addLayout(self._link_box)
        self._link_rows: List[Tuple[QLineEdit, QLineEdit]] = []
        for l in info.get("links") or []:
            self._add_link(str(l.get("rel") or ""), str(l.get("href") or ""))
        add_link = QPushButton("＋ 新增 link")
        add_link.setObjectName("mini")
        add_link.clicked.connect(lambda: (self._add_link("", ""), app.mark_dirty()))
        lay.addWidget(add_link, 0)

        lay.addWidget(note("保存时 head 里的 meta / link 会按上面的内容整体重建；"
                           "空 name / 空 rel 的行会被丢掉。"))

        self._title.textEdited.connect(lambda _t: self._dirty())
        return box

    # ------------------------------------------------------------ 行
    def _row(self, a: QLineEdit, b: QLineEdit, box: QVBoxLayout) -> QWidget:
        wrap = QWidget()
        h = QHBoxLayout(wrap)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        h.addWidget(a, 1)
        h.addWidget(b, 2)
        kill = QPushButton("✕")
        kill.setObjectName("miniX")
        kill.setFixedWidth(26)
        kill.setToolTip("删除这一行")
        h.addWidget(kill, 0)

        def drop() -> None:
            box.removeWidget(wrap)
            wrap.setParent(None)
            wrap.deleteLater()
            if (a, b) in self._meta_rows:
                self._meta_rows.remove((a, b))
            if (a, b) in self._link_rows:
                self._link_rows.remove((a, b))

        kill.clicked.connect(drop)
        return wrap

    def _add_meta(self, name: str, content: str) -> None:
        a = QLineEdit(name)
        a.setObjectName("attrInput")
        a.setPlaceholderText("name（如 viewport / description）")
        b = QLineEdit(content)
        b.setObjectName("attrInput")
        b.setPlaceholderText("content")
        for w in (a, b):
            w.textEdited.connect(lambda _t: self._dirty())
        self._meta_box.addWidget(self._row(a, b, self._meta_box))
        self._meta_rows.append((a, b))

    def _add_link(self, rel: str, href: str) -> None:
        a = QLineEdit(rel)
        a.setObjectName("attrInput")
        a.setPlaceholderText("rel（如 stylesheet / icon）")
        b = QLineEdit(href)
        b.setObjectName("attrInput")
        b.setPlaceholderText("href")
        for w in (a, b):
            w.textEdited.connect(lambda _t: self._dirty())
        self._link_box.addWidget(self._row(a, b, self._link_box))
        self._link_rows.append((a, b))

    def _dirty(self) -> None:
        app = getattr(self, "_app", None)
        if app is not None:
            app.mark_dirty()

    # ------------------------------------------------------------ 保存
    def on_save(self, ctx: PanelContext) -> None:
        doc, app = ctx.doc, ctx.app
        if doc is None:
            return
        info = {
            "title": self._title.text(),
            "metas": [{"name": a.text().strip(), "content": b.text()}
                      for a, b in self._meta_rows],
            "links": [{"rel": a.text().strip(), "href": b.text()}
                      for a, b in self._link_rows],
        }
        app.canvas.apply_head(doc, info)
        app.commit_dom("编辑头标")
        app.toast("头标已保存")
