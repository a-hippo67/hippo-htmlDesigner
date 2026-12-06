# -*- coding: utf-8 -*-
"""面板：帮助（关于 / 功能 / 查询 / 关键词库）。

前三节是静态文案 —— 直接来自 content/helptext.py，外壳只负责排版；
「关键词库」是一份可交互的全库浏览：分语言、可搜、左键插入对应代码面板、
右键看词条详情（关注点 7）。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QHBoxLayout,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..content import keywords as KW
from ..content.helptext import section_html, section_title
from . import BasePanel, PanelContext
from .basic import note
from .kwui import ManualDrawer

#: QTextBrowser 支持的那一小撮 CSS —— 不用花哨，够读就行
DOC_QSS = """
h3 { font-size: 16px; color: #16202e; margin: 4px 0 8px 0; }
h4 { font-size: 14px; color: #16202e; margin: 10px 0 4px 0; }
p  { margin: 4px 0; }
li { margin: 3px 0; }
code { background: #f1f4f9; color: #b03060; }
.rp-note { color: #6b7686; }
.help-h4 { margin-top: 12px; }
.sc-table { border-collapse: collapse; }
.sc-note { color: #6b7686; margin-bottom: 6px; }
/* 「写法」列：快捷键记号（^!e / N1 / F11）—— 用等宽 + 底色，和右边的
   「按键」列（Qt 文本 Ctrl+Alt+E）区分开，一眼能看出谁是用户要敲的。 */
.sc-code { font-family: Consolas, monospace; background: #f1f4f9; color: #16202e;
           padding: 1px 6px; }
.sc-key { color: #2f6fed; font-family: Consolas, monospace; padding-right: 14px; }
td.sc-code { padding-right: 14px; }
/* 按键总表：分组小标题 + 规则分条 */
.sc-group { font-weight: bold; color: #16202e; margin: 8px 0 2px 0; }
.sc-rule { margin: 4px 0; }
.sc-rule code { font-family: Consolas, monospace; }
.kw-big { font-size: 15px; font-weight: bold; font-family: Consolas, monospace; }
.kw-line { margin: 2px 0; }
.kw-ins { background: #f1f4f9; padding: 6px; font-family: Consolas, monospace; }
"""

SECTIONS = ["about", "feature", "search", "keywords"]


class HelpPanel(BasePanel):
    name = "help"
    title = "帮助"
    saveable = False

    # ------------------------------------------------------------ 标题
    def title_of(self, ctx: PanelContext) -> str:
        section = (ctx.opts or {}).get("section") or "about"
        return section_title(section)

    # ------------------------------------------------------------ 构建
    def build(self, ctx: PanelContext) -> QWidget:
        app = ctx.app
        section = (ctx.opts or {}).get("section") or "about"
        self._app = app
        self._section = section

        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # 顶部的节切换（帮助面板内部换页，不用回菜单）
        seg = QHBoxLayout()
        seg.setSpacing(4)
        for key in SECTIONS:
            btn = QPushButton(section_title(key))
            btn.setObjectName("segBtn")
            btn.setCheckable(True)
            btn.setChecked(key == section)
            btn.clicked.connect(lambda _=False, k=key: self._goto(k))
            seg.addWidget(btn)
        seg.addStretch(1)
        lay.addLayout(seg)

        if section == "keywords":
            lay.addWidget(note("左键词条：插入到对应代码面板的光标处 · 右键：看释义、参数、取值"))
            self._drawer = ManualDrawer("html", self._pick_kw, box)
            lang_bar = QHBoxLayout()
            lang_bar.setSpacing(4)
            self._lang_btns = {}
            for lang in ("html", "css", "js"):
                b = QPushButton(KW.LANG_LABEL[lang])
                b.setObjectName("segBtn")
                b.setCheckable(True)
                b.setChecked(lang == "html")
                b.clicked.connect(lambda _=False, l=lang: self._set_lang(l))
                lang_bar.addWidget(b)
                self._lang_btns[lang] = b
            lang_bar.addStretch(1)
            lay.insertLayout(1, lang_bar)
            lay.addWidget(self._drawer, 1)
        else:
            view = QTextBrowser(box)
            view.setObjectName("helpDoc")
            view.setOpenExternalLinks(False)
            view.document().setDefaultStyleSheet(DOC_QSS)
            view.setHtml(section_html(section))
            lay.addWidget(view, 1)

        return box

    # ------------------------------------------------------------ 交互
    def _goto(self, section: str) -> None:
        app = getattr(self, "_app", None)
        if app is None:
            return
        app.open_panel("help", section=section)

    def _set_lang(self, lang: str) -> None:
        for key, btn in self._lang_btns.items():
            btn.setChecked(key == lang)
        self._drawer.set_lang(lang)

    def _pick_kw(self, kw) -> None:
        app = getattr(self, "_app", None)
        if app is not None:
            app.insert_to_code_panel(kw.lang, kw)
