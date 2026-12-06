# -*- coding: utf-8 -*-
"""文档模型：一份「打开的文档」的全部状态（HTML 版 doc.js 的 Python 侧）。

注意分工：这份模型只管**文本与历史**，DOM 活在画布（Chromium）那边。
两边的关系是：
  · 任何改动 → 画布改 DOM → 立刻 serialize 回一份干净文本 → 进历史
  · 撤销/重做/编辑代码 → 文本换整份 → 画布就地替换 DOM（不重载 iframe）
所以 `html` 永远是「当前状态」的权威副本（**含 doctype 的完整文本**），
存盘直接用它，不用再问浏览器。
"""

from __future__ import annotations

import time
from typing import Optional

from . import util
from .history import History


class Doc:
    """一个标签页 / 一份文档。"""

    def __init__(self, name: str, html: str, file_name: str = "",
                 disk_path: Optional[str] = None):
        self.id = util.uid("doc")
        self.name = name or "未命名"
        self.file_name = file_name or (self.name + ".html")
        self.disk_path = disk_path          # 已经落在磁盘上的路径（Ctrl+S 原地覆盖）
        # doctype 单独记一份给画布（序列化时要原样补回去）；
        # 但 **html 保留完整文本，含 doctype** —— 存盘、推给渲染器、预览都直接用它，
        # 少一个「记着别忘了补前缀」的坑。
        self.doctype = util.split_doctype(html)[0]
        self.html = html
        self.history = History(200)
        self.history.push(self.html, "打开")
        self.opened_at = time.time()
        #: 选中的元素路径（children 下标链，从 documentElement 起算）
        self.selected_path: Optional[list] = None
        #: 画布那边这份文档的 iframe 是否已经就绪
        self.ready = False

    # ------------------------------------------------------------ 展示
    @property
    def label(self) -> str:
        return self.file_name or (self.name + ".html")

    # ------------------------------------------------------------ 历史
    def commit(self, html: str, label: str = "编辑") -> bool:
        """DOM 已经改完了，把序列化结果入库。"""
        if html == self.history.current():
            return False
        self.history.push(html, label)
        self.html = html
        return True

    def commit_from_dom(self, serialize, label: str = "编辑") -> bool:
        """改完 DOM 后调 serialize(self) 取干净文本再入库。"""
        return self.commit(serialize(self), label)

    def replace_html(self, html: str, label: str = "编辑代码", record: bool = True) -> bool:
        """整份换掉（代码面板保存 / 撤销重做）。需要画布配合重渲染。"""
        if record and html != self.history.current():
            self.history.push(html, label)
        self.html = html
        return True

    def undo(self):
        r = self.history.undo()
        if not r:
            return None
        self.html = r[0]
        return r

    def redo(self):
        r = self.history.redo()
        if not r:
            return None
        self.html = r[0]
        return r

    def clear_history(self) -> None:
        self.history.clear()

    def history_bytes(self) -> int:
        return self.history.total_bytes()

    # ------------------------------------------------------------ 快照
    def snapshot(self) -> dict:
        return {
            "id": self.id, "name": self.name, "file_name": self.file_name,
            "disk_path": self.disk_path, "html": self.html, "doctype": self.doctype,
        }
