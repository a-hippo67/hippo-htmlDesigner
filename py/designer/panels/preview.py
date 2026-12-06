# -*- coding: utf-8 -*-
"""面板：预览（**会执行 js**）。

这是唯一一个真的把用户文档当网页跑的窗口 —— 用独立的 QWebEngineView，
和画布完全分开：画布那边沙箱里跑不了脚本，要验证脚本效果就来这里。
"""

from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtWebEngineCore import QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from ..scheme import PREVIEW_BASE
from . import BasePanel, PanelContext
from .basic import empty_state, note


class PreviewPanel(BasePanel):
    name = "preview"
    title = "预览"
    saveable = False
    live_refresh = False

    def build(self, ctx: PanelContext) -> QWidget:
        doc, app = ctx.doc, ctx.app
        if not doc:
            return empty_state("还没有打开的文件。")

        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        bar = QHBoxLayout()
        bar.addWidget(note("此面板会执行 js。"), 1)
        reload_btn = QPushButton("刷新")
        bar.addWidget(reload_btn, 0)
        lay.addLayout(bar)

        view = QWebEngineView(box)
        view.setObjectName("previewCanvas")
        if app.preview_profile is None:
            app.preview_profile = QWebEngineProfile(app)     # 独立 off-the-record
        from PySide6.QtWebEngineCore import QWebEnginePage
        page = QWebEnginePage(app.preview_profile, view)
        view.setPage(page)

        def load() -> None:
            view.setHtml(doc.html, QUrl(PREVIEW_BASE))

        reload_btn.clicked.connect(load)
        load()
        lay.addWidget(view, 1)
        self.view = view
        return box
