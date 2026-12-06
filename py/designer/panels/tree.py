# -*- coding: utf-8 -*-
"""面板：元素树（左键选中 · 右键/双击开下格 SBF · 默认不自动展开）。

下格区是**右栏共享**的那一块（不归本面板所有）：本面板只造「属性」「元素
文本」两块控件，经 app.panel.sbf 交上去。所以树里开的 SBF 能和细节表的
DE 上下分半同显，页头「SBF」菜单的状态也永远和实际一致。
"""

from __future__ import annotations

from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import attrview, util
from . import BasePanel, PanelContext
from .basic import empty_state, note, section_head


class TreePanel(BasePanel):
    name = "tree"
    title = "元素树"
    saveable = False
    #: 下格区有编辑态（元素文本 SBF）—— commit_dom 触发重建会把面板控件
    #: 连 SBF 一起销毁，写一笔就「关区」没法用。跟文本面板一样关掉自动
    #: 重建；树结构变了重开面板（或切走再切回）就能刷新。
    live_refresh = False
    #: 这个面板能造的 SBF：AE = 元素属性速览、TE = 元素文本编辑
    sbf_kinds = ("AE", "TE")

    def sbf_fit(self, kind: str) -> int:
        """能造 kind —— 前提是主编辑器里选中了元素（AE / TE 都要目标元素）。"""
        if kind not in self.sbf_kinds:
            return 0
        app = getattr(self, "_app", None)
        doc = app.active_doc() if app is not None else None
        if doc is None or not getattr(doc, "selected_path", None):
            return 0
        return 2 if kind == "AE" else 1

    def build(self, ctx: PanelContext) -> QWidget:
        doc, app = ctx.doc, ctx.app
        if not doc:
            return empty_state("还没有打开的文件。")
        # 换了文档才清 SBF 目标（同文档重建要留着给 sbf_restore 用）
        if getattr(self, "_doc", None) is not doc:
            self._attr_path = None
            self._text_path = None
        self._doc = doc
        self._app = app

        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(note("左键：选中并在编辑区高亮 · 右键 / 双击：下格看属性 · "
                           "下格可切「元素文本」直接改文字 · 点箭头展开。"))

        tree = QTreeWidget()
        tree.setObjectName("elTree")
        tree.setHeaderHidden(True)
        tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # 默认不自动展开（关注点 4）：全部折叠，箭头点了才展开
        tree.setItemsExpandable(True)

        nodes = app.canvas.tree(doc)
        index = {}

        def add_nodes(parent_item, items, depth):
            for node in items:
                item = QTreeWidgetItem([node.get("label", "?")])
                item.setData(0, Qt.ItemDataRole.UserRole, node.get("path"))
                item.setToolTip(0, node.get("label", ""))
                if parent_item is None:
                    tree.addTopLevelItem(item)
                else:
                    parent_item.addChild(item)
                index[tuple(node.get("path") or [])] = item
                add_nodes(item, node.get("kids") or [], depth + 1)

        add_nodes(None, nodes, 0)
        tree.collapseAll()

        # ==============================================================
        # 下格区（SBF）：**右栏共享的那块**，本面板只造控件、经总管交上去
        #   · SBF「attrs」：属性速览（右键 / 双击节点）
        #   · SBF「text」 ：元素文本编辑（属性里点「编辑文本」互跳）
        # ==============================================================

        def short_label(path) -> str:
            item = index.get(tuple(path or []))
            label = item.text(0) if item is not None else "元素"
            return label[:12] + ("…" if len(label) > 12 else "")

        def point_of(path) -> str:
            """「SBF」菜单里的指向：这个元素是什么标签（如 <p>）。"""
            try:
                tag = app.canvas.tag_of(doc, path)
            except Exception:                                          # noqa: BLE001
                tag = ""
            return "<%s>" % tag if tag else ""

        # -- SBF「attrs」：属性速览（只读）--
        attr_w = QWidget()
        blay = QVBoxLayout(attr_w)
        blay.setContentsMargins(0, 4, 0, 0)
        blay.setSpacing(4)
        ahead = QHBoxLayout()
        self._attr_title = QLabel("属性")
        self._attr_title.setObjectName("rpSection")
        ahead.addWidget(self._attr_title, 1)
        edit_text_btn = QPushButton("编辑文本")
        edit_text_btn.setToolTip("切到该元素的文本编辑器（SBF 互跳）")
        ahead.addWidget(edit_text_btn, 0)
        blay.addLayout(ahead)
        attr_box = QLabel()
        attr_box.setObjectName("attrList")
        attr_box.setTextFormat(Qt.TextFormat.RichText)
        attr_box.setWordWrap(True)
        attr_box.setAlignment(Qt.AlignmentFlag.AlignTop)
        blay.addWidget(attr_box, 1)
        self._attr_box = attr_box

        def show_attrs(path, via: Optional[str] = None) -> None:
            # 属性速览 = 「标签属性 + CSS 声明」合并视图（一个名字一行），
            # 颜色区分来源 —— 以前只看得到标签上的属性，`.btn` / `#id` 里
            # 定的样式一条都看不见（用户报的「AE 只显示 context」）。
            props = app.canvas.props_of(doc, path)
            html = [attrview.legend_html()]
            html.append(attrview.rows_html(props) or "<i>这个元素没有任何属性。</i>")
            text = app.canvas.text_of(doc, path).get("text", "").strip()
            if text:
                html.append('<div><span style="color:%s">文本内容</span> = '
                            '<span style="color:%s">"%s"</span></div>'
                            % (attrview.SRC_COLOR["attr"], attrview.VALUE_COLOR,
                               util.esc(text[:160])))
            attr_box.setText("".join(html))
            self._attr_title.setText("属性 · %s" % short_label(path))
            self._attr_path = path
            # via = 发起者：主编辑器（右键 / 双击）不带 → 覆盖显示；
            # 文本 SBF 里点「看属性」带 "text" → 总管摆双开（来源在上）。
            mgr = self._sbf()
            if mgr is None:
                return
            mgr.command("open", key="attrs", widget=attr_w,
                        title="属性 · %s" % short_label(path), kind="AE",
                        point=point_of(path), preview=text[:12], owner="tree",
                        origin=via)

        # -- SBF「text」：元素文本编辑（落盘 = canvas.set_text 进历史）--
        text_w = QWidget()
        tlay = QVBoxLayout(text_w)
        tlay.setContentsMargins(0, 4, 0, 0)
        tlay.setSpacing(4)
        thead = QHBoxLayout()
        self._text_title = QLabel("文本")
        self._text_title.setObjectName("rpSection")
        thead.addWidget(self._text_title, 1)
        show_attr_btn = QPushButton("看属性")
        show_attr_btn.setToolTip("切到该元素的属性速览（SBF 互跳）")
        thead.addWidget(show_attr_btn, 0)
        write_btn = QPushButton("写入文本")
        write_btn.setObjectName("primary")
        write_btn.setToolTip("把文本写回该元素（Ctrl+Return 也行）")
        thead.addWidget(write_btn, 0)
        tlay.addLayout(thead)
        text_edit = QPlainTextEdit()
        text_edit.setObjectName("elTextEdit")
        text_edit.setPlaceholderText("这个元素的纯文本：只改文字，格式不动")
        tlay.addWidget(text_edit, 1)
        self._text_edit = text_edit

        def commit_text() -> bool:
            """元素文本落盘。没改过 / 没目标元素就不动。"""
            if not self._live(text_edit) or self._text_path is None:
                return False
            if not text_edit.document().isModified():
                return False
            app.canvas.set_text(doc, text_edit.toPlainText(), self._text_path)
            app.commit_dom("元素树：写入文本")
            if self._live(text_edit):      # commit 可能触发面板重建
                text_edit.document().setModified(False)
            return True

        def show_text(path, via: Optional[str] = None) -> None:
            if path is None:
                return
            mgr = self._sbf()
            if mgr is None:
                return
            self._text_path = path
            text = app.canvas.text_of(doc, path).get("text", "")
            text_edit.setPlainText(text)
            text_edit.document().setModified(False)
            self._text_title.setText("文本 · %s" % short_label(path))
            # 属性 SBF 里点「编辑文本」带 "attrs" → 总管摆双开（属性在上、文本在下）
            mgr.command("open", key="text", widget=text_w,
                        title="文本 · %s" % short_label(path),
                        on_commit=commit_text, kind="TE", point=point_of(path),
                        preview=text.strip()[:12], owner="tree", origin=via)

        def on_dblclick(item, _col) -> None:
            path = item.data(0, Qt.ItemDataRole.UserRole)
            if path is not None:
                show_attrs(path)       # 双击 = 右键同款：快速打开下格

        edit_text_btn.clicked.connect(
            lambda: show_text(self._attr_path, via="attrs"))
        show_attr_btn.clicked.connect(
            lambda: show_attrs(self._text_path, via="text"))
        write_btn.clicked.connect(
            lambda: (commit_text(), self._text_edit.setFocus()))
        tsc = QShortcut(QKeySequence("Ctrl+Return"), text_edit)
        tsc.setContext(Qt.ShortcutContext.WidgetShortcut)
        tsc.activated.connect(
            lambda: (commit_text(), self._text_edit.setFocus()))

        def on_click(item, _col) -> None:
            path = item.data(0, Qt.ItemDataRole.UserRole)
            if path is None:
                return
            app.select_path(path)

        def on_context(pos) -> None:
            item = tree.itemAt(pos)
            if item is None:
                return
            path = item.data(0, Qt.ItemDataRole.UserRole)
            if path is not None:
                show_attrs(path)

        tree.itemClicked.connect(on_click)
        tree.itemDoubleClicked.connect(on_dblclick)
        tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tree.customContextMenuRequested.connect(on_context)

        lay.addWidget(tree, 1)
        self._tree = tree
        self._index = index
        # SBF 打开动作挂到 self（sbf_rebuild 在重建后要靠它们开回来；
        # 闭包里的控件是本次 build 的，重建后这段代码重新执行 = 新闭包）
        self._show_attrs = show_attrs
        self._show_text = show_text
        return box

    def _sbf(self):
        """右栏共享的 SBF 总管（面板不在右栏里 / 还没建好 → None）。"""
        app = getattr(self, "_app", None)
        panel = getattr(app, "panel", None)
        mgr = getattr(panel, "sbf", None)
        return mgr if (mgr is not None and mgr.ready()) else None

    def quick_open(self, kind: str) -> bool:
        """快捷打开（工具篮 / 快捷键 → Ctrl+Alt+A / Ctrl+Alt+T）。

        目标是**当前选中的元素**；主编辑器里没选东西就返回 False，由外壳
        给提示。这是外部入口 —— 不报 origin，总管按「覆盖」摆。
        """
        doc = getattr(self, "_doc", None)
        path = getattr(doc, "selected_path", None) if doc is not None else None
        if path is None:
            return False
        if kind == "AE":
            fn = getattr(self, "_show_attrs", None)
        elif kind == "TE":
            fn = getattr(self, "_show_text", None)
        else:
            return False
        if fn is None:
            return False
        fn(path)
        return True

    def sbf_rebuild(self, keys: list) -> None:
        """面板重建后，把本面板的 SBF 用**新控件**交回给总管（PanelHost 调）。

        目标元素记在 _attr_path / _text_path 上（换文档时会清），没了就不交，
        由 SBFManager.rebuild_end 收尾丢掉。
        """
        for key in keys:
            if key == "attrs" and getattr(self, "_attr_path", None) is not None:
                self._show_attrs(self._attr_path)
            elif key == "text" and getattr(self, "_text_path", None) is not None:
                self._show_text(self._text_path)

    # ------------------------------------------------------------ 工具
    @staticmethod
    def _live(widget) -> bool:
        """控件还活着吗（面板重建后旧引用会失效）。"""
        from . import alive as _alive
        return _alive(widget)

    def highlight(self, path) -> None:
        """画布上选中变化时，把树上对应行也点亮。"""
        tree = getattr(self, "_tree", None)
        if tree is None:
            return
        item = self._index.get(tuple(path or []))
        tree.clearSelection()
        if item is not None:
            tree.setCurrentItem(
                item, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            tree.scrollToItem(item)
