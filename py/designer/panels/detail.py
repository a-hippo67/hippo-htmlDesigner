# -*- coding: utf-8 -*-
"""细节编辑面板：表格编辑器（尽量贴近 Excel 的手感）。

和 HTML 版（detail.js）最大的不同，也正是这次重写的理由：

  · **这里的富文本是真的**。在格子里进编辑后，用鼠标拖选或 Shift+方向键选中
    一段文字，再点加粗/斜体/颜色/字体/字号 —— 格式只落在这一段上
    （QTextCharFormat 精确套用），整格格式化与局部格式化可以共存。
  · **矩阵模型在 Python 侧**。JS 版靠改真实 DOM 再重算矩阵；这里把表格读成
    JSON 模型 → 在 Python 里算 rowspan/colspan 的合并与拆分 → 整表写回。
    数学只有一份实现，且可被无头测试直接断言。

DOM 只做两件事：`tableRead` 读成模型、`tableWrite` 整表写回；
画布上的选区高亮走 `tableHighlight`（顺带把 hd-cell-* 临时类交给序列化层剔除）。
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import attrview, util
from . import BasePanel, PanelContext, alive as _alive
from .basic import empty_state, note, section_head
from .richtext import (FONTS, RICH_ACTIONS, SIZES, RichEditor,          # noqa: F401
                       apply_format, doc_to_html, frag_to_html, rich_toolbar)


# 选中用的运行时类（序列化时统一剔除）
CLS_SEL = "hd-cell-sel"
CLS_ANCHOR = "hd-cell-anchor"

# FONTS / SIZES 已挪到 richtext.py（「编辑文本」面板共用同一份候选表）

#: 这些动作要真的有一张表格
TABLE_ONLY = ("row-", "col-", "merge", "split", "cell-delete", "fill-down",
              "fill-right", "fill-selection", "select-row", "select-col", "select-all")

LABELS = {
    "bold": "加粗", "italic": "斜体", "underline": "下划线", "strike": "删除线",
    "align": "对齐", "color": "文字颜色", "fill": "填充颜色", "font": "字体",
    "size": "字号", "clear-format": "清除格式",
    "vertical-top": "内容靠上", "vertical-middle": "内容垂直居中",
    "row-above": "上方插入行", "row-below": "下方插入行", "row-append": "新增行",
    "row-copy": "复制行", "row-delete": "删除行",
    "col-left": "左侧插入列", "col-right": "右侧插入列", "col-append": "新增列",
    "col-copy": "复制列", "col-delete": "删除列",
    "merge-selection": "选中合并", "merge-up": "向上合并", "merge-left": "向左合并",
    "split": "取消合并", "fill-selection": "填充选区", "fill-down": "向下填充",
    "fill-right": "向右填充", "clear": "清空内容", "cell-delete": "删除单元格",
    "copy": "复制选区", "cut": "剪切选区", "paste": "粘贴",
}

# 注：RICH_ACTIONS（编辑态下作用于选中文字的动作）从 richtext.py 导入 ——
# 名单只有一份，「编辑文本」面板与这里共用，加了新动作不会只改一边。


# ======================================================================
# 小工具：HTML ↔ 纯文本、style 声明表
# ======================================================================
_TAG = re.compile(r"<[^>]*>")
_BR = re.compile(r"<br\s*/?>", re.I)
_BLOCKISH = re.compile(r"</(p|div|li|tr|h[1-6])\s*>", re.I)


def strip_tags(html: str) -> str:
    s = _BR.sub("\n", html or "")
    s = _BLOCKISH.sub("\n", s)
    s = _TAG.sub("", s)
    s = (s.replace("&nbsp;", " ").replace("&lt;", "<").replace("&gt;", ">")
         .replace("&quot;", '"').replace("&#39;", "'"))
    return s.replace("&amp;", "&").strip()


def parse_style(text: Optional[str]) -> Dict[str, str]:
    """`a: b; c: d` → {"a": "b", "c": "d"}（保序，顺序即书写顺序）。"""
    out: Dict[str, str] = {}
    for part in str(text or "").split(";"):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        k = k.strip().lower()
        if k:
            out[k] = v.strip()
    return out


def build_style(decl: Dict[str, str]) -> str:
    return "; ".join("%s: %s" % (k, v) for k, v in decl.items() if v)


def esc(text: str) -> str:
    """最小转义（& < >）。和下面的 _escape_text 是同一件事，保留旧名字给外部用。"""
    return _escape_text(text)


def col_name(i: int) -> str:
    """0 → A，25 → Z，26 → AA。"""
    s = ""
    i += 1
    while i > 0:
        rem = (i - 1) % 26
        s = chr(65 + rem) + s
        i = (i - 1) // 26
    return s


# ======================================================================
# QTextDocument → 最小 HTML
# ======================================================================
# 实现已挪到 richtext.py：「编辑文本」面板也要用它，同一份逻辑别写两遍。
# 那边开头写了两个踩过的坑（U+2028 行分隔符、fontFamily() 段错误），改之前先看。
_frag_to_html = frag_to_html


# ======================================================================
# 一、单元格 / 表格模型
# ======================================================================
class Cell:
    """一个 <td>/<th>。`r`/`c` 是矩阵里的原始位置（左上角），矩阵重算时写入。"""

    __slots__ = ("tag", "rs", "cs", "html", "text", "attrs", "r", "c")

    def __init__(self, tag="td", rs=1, cs=1, html="", text="", attrs=None):
        self.tag = tag or "td"
        self.rs = max(1, int(rs or 1))
        self.cs = max(1, int(cs or 1))
        self.html = html if html is not None else ""
        self.text = text if text is not None else ""
        self.attrs = dict(attrs or {})
        self.r = 0
        self.c = 0

    # ---- 样式 ----
    @property
    def style(self) -> Dict[str, str]:
        return parse_style(self.attrs.get("style"))

    def set_style(self, decl: Dict[str, str]) -> None:
        text = build_style(decl)
        if text:
            self.attrs["style"] = text
        else:
            self.attrs.pop("style", None)

    def put_style(self, prop: str, value: Optional[str]) -> None:
        decl = self.style
        if value in (None, ""):
            decl.pop(prop, None)
        else:
            decl[prop] = value
        self.set_style(decl)

    def get_style(self, prop: str) -> str:
        return self.style.get(prop, "")

    def set_content(self, html: str) -> None:
        self.html = html or ""
        self.text = strip_tags(self.html)

    # ---- 序列化 ----
    def to_json(self) -> dict:
        return {"tag": self.tag, "rs": self.rs, "cs": self.cs,
                "html": self.html, "text": self.text, "attrs": dict(self.attrs)}

    @classmethod
    def from_json(cls, data: dict) -> "Cell":
        return cls(data.get("tag", "td"), data.get("rs", 1), data.get("cs", 1),
                   data.get("html", ""), data.get("text", ""), data.get("attrs"))


class TableModel:
    """表格模型：行 → 单元格（只存原始格），矩阵按需现算。

    这套算法和 detail.js 里的 matrix()/insertRow()/… 逐条对齐 —— 换了语言，
    但合并拆分的结果必须一模一样。
    """

    def __init__(self, rows: List[dict], attrs: Optional[dict] = None):
        self.rows: List[dict] = [{"section": r.get("section") or "tbody",
                                  "cells": [c if isinstance(c, Cell) else Cell.from_json(c)
                                            for c in (r.get("cells") or [])]}
                                 for r in (rows or [])]
        self.attrs = dict(attrs or {})

    # ------------------------------------------------------------ 规模
    @property
    def n_rows(self) -> int:
        return len(self.rows)

    @property
    def n_cols(self) -> int:
        return self.matrix()[2]

    # ------------------------------------------------------------ 矩阵
    def matrix(self) -> Tuple[List[List[Optional[Cell]]], int, int]:
        """摊成占位矩阵：被 rowspan/colspan 盖住的格子指向同一个 Cell。"""
        grid: List[List[Optional[Cell]]] = []
        ncols = 0
        nrows = len(self.rows)

        def ensure(idx: int) -> List[Optional[Cell]]:
            while len(grid) <= idx:
                grid.append([])
            return grid[idx]

        for r, row in enumerate(self.rows):
            buf = ensure(r)
            c = 0
            for cell in row["cells"]:
                while c < len(buf) and buf[c] is not None:
                    c += 1
                rs = max(1, min(cell.rs, max(1, nrows - r)))
                cs = max(1, cell.cs)
                for i in range(rs):
                    line = ensure(r + i)
                    while len(line) < c + cs:
                        line.append(None)
                    for j in range(cs):
                        line[c + j] = cell
                cell.r, cell.c = r, c
                c += cs
                ncols = max(ncols, c)
        for line in grid:
            ncols = max(ncols, len(line))
        return grid, nrows, ncols

    @staticmethod
    def cell_at(grid, r: int, c: int) -> Optional[Cell]:
        if r < 0 or r >= len(grid):
            return None
        line = grid[r]
        if c < 0 or c >= len(line):
            return None
        return line[c]

    def origin_cells(self) -> List[Cell]:
        grid, nrows, ncols = self.matrix()
        out = []
        for r in range(nrows):
            for c in range(ncols):
                g = self.cell_at(grid, r, c)
                if g is not None and g.r == r and g.c == c:
                    out.append(g)
        return out

    def cells_in_rect(self, r0, c0, r1, c1) -> List[Cell]:
        """选区里的原始格（去重、按行列顺序）。"""
        grid, _, _ = self.matrix()
        out, seen = [], []
        for r in range(min(r0, r1), max(r0, r1) + 1):
            for c in range(min(c0, c1), max(c0, c1) + 1):
                g = self.cell_at(grid, r, c)
                if g is None or any(g is x for x in seen):
                    continue
                seen.append(g)
                out.append(g)
        return out

    def find_slot(self, cell: Cell) -> Optional[Tuple[int, int]]:
        grid, nrows, ncols = self.matrix()
        for r in range(nrows):
            for c in range(ncols):
                g = self.cell_at(grid, r, c)
                if g is cell and g.r == r and g.c == c:
                    return r, c
        return None

    # ------------------------------------------------------------ 行操作
    def make_cell(self, sample: Optional[Cell]) -> Cell:
        tag = "th" if (sample is not None and sample.tag == "th") else "td"
        return Cell(tag=tag)

    def insert_row(self, at: int) -> None:
        grid, _, ncols = self.matrix()
        at = max(0, min(at, len(self.rows)))
        self.rows.insert(at, {"section": self._section_at(at), "cells": []})
        above = grid[at - 1] if at > 0 and at - 1 < len(grid) else None

        spans: List[Cell] = []
        need: List[int] = []
        for c in range(ncols):
            up = above[c] if (above and c < len(above)) else None
            if up is not None and (up.r + up.rs) > at:
                if not any(up is x for x in spans):
                    spans.append(up)
            else:
                need.append(c)
        for cell in spans:
            cell.rs += 1
        target = self.rows[at]["cells"]
        for c in need:
            sample = None
            for r in range(len(self.rows)):
                g = self.cell_at(grid, r, c)
                if g is not None and g.r == r and g.c == c:
                    sample = g
                    break
            target.append(self.make_cell(sample))

    def _section_at(self, at: int) -> str:
        if at < len(self.rows):
            return self.rows[at].get("section") or "tbody"
        return self.rows[-1].get("section") or "tbody" if self.rows else "tbody"

    def delete_row(self, at: int) -> None:
        grid, _, ncols = self.matrix()
        if at < 0 or at >= len(self.rows):
            return
        handled: List[Cell] = []
        for c in range(ncols):
            g = self.cell_at(grid, at, c)
            if g is None or any(g is x for x in handled):
                continue
            handled.append(g)
            if g.rs > 1:
                g.rs -= 1
            elif g.r == at and g.c == c:
                row_cells = self.rows[at]["cells"]
                for i, x in enumerate(row_cells):
                    if x is g:
                        row_cells.pop(i)
                        break
        if not self.rows[at]["cells"]:
            self.rows.pop(at)
        if not self.rows:
            self.rows.append({"section": "tbody", "cells": [Cell()]})

    # ------------------------------------------------------------ 列操作
    def insert_col(self, at: int) -> None:
        grid, nrows, ncols = self.matrix()
        at = max(0, min(at, ncols))
        for r in range(nrows):
            left = self.cell_at(grid, r, at - 1) if at > 0 else None
            if left is not None and (left.c + left.cs) > at:
                left.cs += 1
                continue
            cur = self.cell_at(grid, r, at)
            row = self.rows[r] if r < len(self.rows) else None
            if row is None:
                continue
            sample = cur if cur is not None else (row["cells"][0] if row["cells"] else None)
            cell = self.make_cell(sample)
            pos = None
            for i, x in enumerate(row["cells"]):
                if x.r == r and x.c >= at:
                    pos = i
                    break
            if pos is None:
                row["cells"].append(cell)
            else:
                row["cells"].insert(pos, cell)

    def delete_col(self, at: int) -> None:
        grid, nrows, ncols = self.matrix()
        if at < 0 or at >= ncols:
            return
        for r in range(nrows):
            g = self.cell_at(grid, r, at)
            if g is None:
                continue
            if g.cs > 1:
                g.cs -= 1
            elif g.r == r and g.c == at:
                row_cells = self.rows[r]["cells"]
                for i, x in enumerate(row_cells):
                    if x is g:
                        row_cells.pop(i)
                        break

    # ------------------------------------------------------------ 合并
    def merge_range(self, r0: int, c0: int, r1: int, c1: int) -> Optional[dict]:
        grid, _, _ = self.matrix()
        g0 = self.cell_at(grid, r0, c0)
        if g0 is None:
            return None
        anchor = g0
        ar, ac = g0.r, g0.c
        kill: List[Cell] = []
        er, ec = max(r0, r1), max(c0, c1)
        r = min(r0, r1)
        while r <= er:
            c = min(c0, c1)
            while c <= ec:
                g = self.cell_at(grid, r, c)
                if g is None or g is anchor:
                    c += 1
                    continue
                if not (g.r == r and g.c == c):
                    # 被别的格子盖住：把它整个范围也吃进来（动态扩边界）
                    er = max(er, g.r + g.rs - 1)
                    ec = max(ec, g.c + g.cs - 1)
                    c += 1
                    continue
                if not any(g is x for x in kill):
                    kill.append(g)
                    er = max(er, g.r + g.rs - 1)
                    ec = max(ec, g.c + g.cs - 1)
                c += 1
            r += 1

        for cell in kill:
            for row in self.rows:
                if any(cell is x for x in row["cells"]):
                    row["cells"] = [x for x in row["cells"] if x is not cell]
                    break
        rs = er - ar + 1
        cs = ec - ac + 1
        anchor.rs = max(1, rs)
        anchor.cs = max(1, cs)
        return {"r": ar, "c": ac, "rs": rs, "cs": cs}

    def split_cell(self, cell: Cell) -> bool:
        """拆开一个合并格：必须在**原来的**矩阵上算列序，否则后面格子左移就找不回空位。"""
        grid, _, ncols = self.matrix()
        slot = self.find_slot(cell)
        if slot is None:
            return False
        r0, c0 = slot
        rs, cs = cell.rs, cell.cs
        cell.rs = 1
        cell.cs = 1
        if rs <= 1 and cs <= 1:
            return True

        for rr in range(r0, min(r0 + rs, len(self.rows))):
            row = self.rows[rr]
            src = grid[rr] if rr < len(grid) else []
            n = max(ncols, len(src))
            want: List[Optional[Cell]] = []
            for cc in range(n):
                g = src[cc] if cc < len(src) else None
                if g is None:
                    want.append(None)
                    continue
                if g is cell:
                    want.append(cell if (rr == r0 and cc == c0) else None)
                elif g.r == rr:
                    if not any(g is x for x in want):
                        want.append(g)
                # 从上面 rowspan 下来的格子不属于这一行，跳过
            final = [x if x is not None else self.make_cell(cell) for x in want]
            now = row["cells"]
            if len(final) == len(now) and all(a is b for a, b in zip(final, now)):
                continue
            row["cells"] = final
        return True

    # ------------------------------------------------------------ 序列化
    def to_json(self) -> dict:
        return {"attrs": dict(self.attrs),
                "rows": [{"section": r["section"],
                          "cells": [c.to_json() for c in r["cells"]]}
                         for r in self.rows]}


# ======================================================================
# 二、富文本格内编辑框
# ======================================================================
class CellEditor(RichEditor):
    """格内编辑器：RichEditor + Excel 式的回车 / Tab 走格。

    富文本那套（Ctrl+B/I/U、只收纯文本粘贴、最小 HTML 序列化）全在
    richtext.py 里，「编辑文本」面板用的也是同一份 —— 这里只多加走格逻辑，
    所以两个面板的格式行为不可能跑偏。
    """

    def __init__(self, parent=None):
        super().__init__(parent, object_name="cellEdit")
        self.setTabChangesFocus(False)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.on_done = None          # fn(commit: bool)
        self.on_move = None          # fn(dr, dc)

    def keyPressEvent(self, ev):                                      # noqa: N802
        key = ev.key()
        if key == Qt.Key.Key_Escape:
            ev.accept()
            if self.on_done:
                self.on_done(False)
            return
        if key == Qt.Key.Key_Return and not (ev.modifiers() & Qt.KeyboardModifier.AltModifier):
            ev.accept()
            if self.on_done:
                self.on_done(True)
            if self.on_move:
                self.on_move(1, 0)
            return
        if key == Qt.Key.Key_Return and (ev.modifiers() & Qt.KeyboardModifier.AltModifier):
            ev.accept()
            self.insertPlainText("\n")
            return
        if key == Qt.Key.Key_Tab:
            # 表格里 Tab 必须留给「走格」，所以这里先拦下来，不落回父类的缩进
            ev.accept()
            delta = -1 if (ev.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 1
            if self.on_done:
                self.on_done(True)
            if self.on_move:
                self.on_move(0, delta)
            return
        super().keyPressEvent(ev)
    # insertFromMimeData（只收纯文本）直接继承 RichEditor 的


# ======================================================================
# 三、网格
# ======================================================================
class GridTable(QTableWidget):
    """QTableWidget + 拖框选择 + Excel 式键盘。

    span 交给 Qt（setSpan），选区由面板自己按 anchor/focus 算 ——
    因为被合并盖住的格子也要算「选区里」，Qt 的默认选区语义不够用。
    """

    def __init__(self, panel: "DetailPanel", parent=None):
        super().__init__(parent)
        self.panel = panel
        self.setObjectName("xlGrid")
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setAlternatingRowColors(False)
        self.setShowGrid(True)
        self.setWordWrap(False)
        self.setMouseTracking(True)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.horizontalHeader().setDefaultSectionSize(104)
        self.verticalHeader().setDefaultSectionSize(30)
        self.verticalHeader().setFixedWidth(44)
        self.horizontalHeader().setFixedHeight(26)
        self._dragging = False

    # ---- 鼠标 ----
    def _slot_at(self, pos) -> Optional[Tuple[int, int]]:
        idx = self.indexAt(pos)
        if not idx.isValid():
            return None
        return idx.row(), idx.column()

    def mousePressEvent(self, ev):                                    # noqa: N802
        slot = self._slot_at(ev.position().toPoint())
        if slot is None:
            super().mousePressEvent(ev)
            return
        ctrl = bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self.panel.commence_edit()
        if ctrl:
            self.panel.set_focus(slot, extend=True)
        elif shift:
            self.panel.set_focus(slot, extend=True, keep_anchor=True)
        else:
            self.panel.set_focus(slot, extend=False)
        self._dragging = True
        self.panel.sync_canvas()
        self.setFocus()

    def mouseMoveEvent(self, ev):                                     # noqa: N802
        if self._dragging:
            slot = self._slot_at(ev.position().toPoint())
            if slot is not None and slot != self.panel.focus:
                self.panel.set_focus(slot, extend=True, keep_anchor=True)
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):                                  # noqa: N802
        self._dragging = False
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev):                              # noqa: N802
        slot = self._slot_at(ev.position().toPoint())
        if slot is not None:
            self.panel.begin_edit(slot[0], slot[1])

    def contextMenuEvent(self, ev):                                   # noqa: N802
        """右键格子 → 右栏下半部打开该格的文本编辑器。

        右键先走 mousePressEvent（选中该格），随后到这里：把光标下的格子
        交给面板。落在空白处（表头外 / 表格外）就什么都不做。
        """
        slot = self._slot_at(ev.pos())
        if slot is None:
            return
        self.panel.open_cell_editor(slot[0], slot[1])

    # ---- 键盘 ----
    def keyPressEvent(self, ev):                                      # noqa: N802
        panel = self.panel
        if panel.editing:
            super().keyPressEvent(ev)
            return
        key = ev.key()
        mod = ev.modifiers()
        ctrl = bool(mod & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mod & Qt.KeyboardModifier.ShiftModifier)

        if ctrl:
            if key == Qt.Key.Key_C:
                panel.act("copy")
                return
            if key == Qt.Key.Key_X:
                panel.act("cut")
                return
            if key == Qt.Key.Key_V:
                panel.paste_clipboard()
                return
            if key == Qt.Key.Key_B:
                panel.act("bold")
                return
            if key == Qt.Key.Key_I:
                panel.act("italic")
                return
            if key == Qt.Key.Key_U:
                panel.act("underline")
                return
            if key == Qt.Key.Key_A:
                panel.act("select-all")
                return
            if key == Qt.Key.Key_E:
                # 兜底：正路是网格上装的局部 Ctrl+E QShortcut（快捷键表在
                # keyPressEvent 之前把它吃掉，真按键根本不走这里）。留一份
                # 是为了「快捷键系统被绕过」时仍能打开（sendEvent 直发就走这）。
                panel.open_cell_editor()
                return
            super().keyPressEvent(ev)
            return

        moves = {
            Qt.Key.Key_Up: (-1, 0), Qt.Key.Key_Down: (1, 0),
            Qt.Key.Key_Left: (0, -1), Qt.Key.Key_Right: (0, 1),
        }
        if key in moves:
            dr, dc = moves[key]
            panel.move_focus(dr, dc, extend=shift)
            return
        if key == Qt.Key.Key_Tab:
            panel.move_focus(0, -1 if shift else 1, extend=False)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_F2):
            panel.begin_edit()
            return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            panel.act("clear")
            return
        if key == Qt.Key.Key_Escape:
            panel.collapse_selection()
            return
        text = ev.text()
        if text and len(text) == 1 and not text.isspace() and not (
                mod & Qt.KeyboardModifier.AltModifier):
            panel.begin_edit(initial=text)


# ======================================================================
# 四、面板
# ======================================================================
class DetailPanel(BasePanel):
    """细节编辑。表格式网格 + 富文本格内编辑 + 行列增删合并。"""

    name = "detail"
    title = "细节编辑"
    saveable = False

    #: 这个面板能造的 SBF：DE = 格子文本编辑、AE = 格子属性速览
    sbf_kinds = ("DE", "AE")

    # 会被外壳读到（它自己改文档时别重建面板）
    busy = False

    def sbf_fit(self, kind: str) -> int:
        """能不能造 kind —— 关键看「现在选中的东西落在表格里吗」。

        选中的是（表格里的）元素 → 这个面板才是 DE / AE 的正当提供者
        （`quick_open` 要的是「当前格子」）。选中的是普通元素（h2 / div…）
        → 返回 0，让总管把命令转给元素树 —— 不然「选中 h2 按 Ctrl+Alt+A」
        会莫名其妙弹出某张老表格的格子属性（目标被错认）。
        """
        if kind not in self.sbf_kinds:
            return 0
        app = getattr(self, "_app", None)
        doc = app.active_doc() if app is not None else None
        path = getattr(doc, "selected_path", None) if doc is not None else None
        if doc is None or app is None or not path:
            return 0
        try:
            if app.canvas.table_find(doc, path) is None:
                return 0
        except Exception:                                              # noqa: BLE001
            return 1
        return 2 if kind == "DE" else 1

    # ------------------------------------------------------------ 标题
    def title_of(self, ctx: PanelContext) -> str:
        m = getattr(self, "model", None)
        if m is not None:
            _, nrows, ncols = m.matrix()
            return "细节编辑 · 表格 %d×%d" % (nrows, ncols)
        return "细节编辑"

    # ------------------------------------------------------------ 构建
    def build(self, ctx: PanelContext) -> QWidget:
        doc, app = ctx.doc, ctx.app
        self._app = app
        # 换了文档才清 SBF 锚点（同文档重建要留着给 sbf_restore 用）
        if getattr(self, "_doc", None) is not doc:
            self._sbf_anchors = {}
        self._doc = doc
        self.editing: Optional[dict] = None
        self._editor: Optional[CellEditor] = None

        if not doc:
            self.model = None
            return empty_state("还没有打开的文件。")
        if not doc.ready and not app.canvas.wait_ready(doc, 5.0):
            self.model = None
            return empty_state("文档还没渲染完，稍等一下再打开。")

        self.table_path = app.canvas.table_find(doc, doc.selected_path)
        if self.table_path is None:
            self.model = None
            self.single_path = doc.selected_path
            return self._build_single(ctx)

        raw = app.canvas.table_read(doc, self.table_path)
        if not raw:
            self.model = None
            return empty_state("没读到表格结构，稍后再试。")
        self.model = TableModel(raw.get("rows") or [], raw.get("attrs") or {})
        self.single_path = None
        return self._build_grid(ctx)

    # ------------------------------------------------------------ 非表格
    def _build_single(self, ctx: PanelContext) -> QWidget:
        doc, app = ctx.doc, ctx.app
        path = getattr(self, "single_path", None)
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        if not path:
            lay.addWidget(section_head("未选中元素"))
            lay.addWidget(note("先在编辑区点一个表格（或表格里的任意格子），再打开细节编辑。"))
            lay.addWidget(self._build_tools(for_table=False))
            return box

        lay.addWidget(section_head(app.canvas.describe(doc)))
        tag = app.canvas.tag_of(doc, path) or "?"
        kids = app.canvas.child_count(doc, path)
        lay.addWidget(note("选中的 <%s> 不是表格。可以先把它的子元素整成一个表格，"
                           "再行列编辑；下面这排格式按钮也能直接作用在它身上。" % tag))
        lay.addWidget(self._build_tools(for_table=False))

        conv = QPushButton("把子元素转成表格（%d 行）" % kids)
        conv.setObjectName("primary")
        conv.setEnabled(kids > 0)

        def do_convert() -> None:
            res = app.canvas.to_table(doc, path)
            if not (res or {}).get("ok"):
                app.toast("这个元素里没有子元素，转不出表格", "warn")
                return
            # 转完就把选中项换成新表格 —— 否则表面板还是拿着旧路径问「表格在哪」，
            # 又会退回单元素模式（转换等于白做）。
            new_path = res.get("path")
            if new_path:
                doc.selected_path = new_path
            app.commit_dom("细节编辑：转为表格")
            app.open_panel("detail")
            app.toast("已转成表格，可以开始行列编辑了")

        conv.clicked.connect(do_convert)
        lay.addWidget(conv)
        lay.addWidget(note("转换会替换该元素的内部内容（子元素的内容各成为一行）。"))
        return box

    # ------------------------------------------------------------ 网格态
    def _build_grid(self, ctx: PanelContext) -> QWidget:
        doc, app = ctx.doc, ctx.app
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        _, nrows, ncols = self.model.matrix()
        head = QHBoxLayout()
        head.addWidget(section_head("表格 %d×%d" % (nrows, ncols)), 1)
        addr = QLabel("A1")
        addr.setObjectName("xlAddr")
        head.addWidget(addr, 0)
        lay.addLayout(head)

        lay.addWidget(self._build_tools(for_table=True))

        # ---- 公式栏 ----
        bar = QHBoxLayout()
        expr = QLineEdit()
        expr.setObjectName("xlExpr")
        expr.setPlaceholderText("单元格内容（回车写入；富文本请双击进格子编辑）")
        bar.addWidget(addr, 0)
        addr2 = addr
        bar.addWidget(expr, 1)
        lay.addLayout(bar)
        self._expr = expr

        # ---- 网格 ----
        self.table = GridTable(self)
        lay.addWidget(self.table, 1)

        # Ctrl+E 快速打开（主编辑器入口）：「编辑属性」原来也是 Ctrl+E，
        # 但 Qt 对**同一按键**的窗口级 QAction 与局部 QShortcut 判定为
        # 「歧义」（QAction::event: Ambiguous shortcut overload）→ 两个都
        # 不触发，真按键等于没反应。现在「编辑属性」让到 Ctrl+Alt+E
        # （见 content/helptext.py 的 SHORTCUTS），Ctrl+E 归网格。
        grid_sc = QShortcut(QKeySequence("Ctrl+E"), self.table)
        grid_sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        grid_sc.activated.connect(lambda: self.open_cell_editor())

        # ---- 状态行 ----
        self._status = QLabel("")
        self._status.setObjectName("xlStatus")
        self._status.setWordWrap(True)
        lay.addWidget(self._status)
        lay.addWidget(note("点格子选中 · 拖框或 Shift+方向键选一片 · 双击（或直接打字）进格编辑 · "
                           "Ctrl+C/V 与 Excel 互通 TSV · Delete 清空。"
                           "进编辑后选中一段文字再点加粗/颜色 —— 只作用于这段。"
                           "右键格子（或 Ctrl+E）：在下半格打开它的文本编辑器。"))

        def commit_expr() -> None:
            self.commence_edit()
            self.act("write-cell", {"text": expr.text()})

        expr.returnPressed.connect(commit_expr)

        # 选中的是某个格子 → 直接定位过去
        el = doc.selected_path
        if el:
            for cell in self.model.origin_cells():
                pass
        self.anchor = (0, 0)
        self.focus = (0, 0)
        self._select_from_doc(doc, keep=True)
        self.repaint()
        self.sync_canvas()                 # 一进来就把初始格子高亮到画布上

        # ============================================================
        # 下格区（SBF）——**不归本面板所有**，是右栏共享的那一块。
        # 本面板只负责造控件，经 app.panel.sbf（总管）交上去：
        #   · SBF「cellText」：格子文本编辑器（右键格子 / Ctrl+E 打开）
        #   · SBF「cellAttr」：格子属性速览（文本编辑器里点「格子属性」跳过来）
        # 好处：DE 和别的面板开的 SBF（比如元素树的 TE）能上下分半同显，
        # 而且状态只有一份 —— 页头「SBF」菜单不会再和实际对不上。
        # ============================================================
        # SBF 锚点（面板对象级，**不在 build 里重置**——重建前记的 (r,c)
        # 要留给 sbf_rebuild 用）
        if getattr(self, "_sbf_anchors", None) is None:
            self._sbf_anchors = {}

        # -- SBF「cellText」：格子文本编辑器（富文本 / 纯文本两档） --
        lower = QWidget()
        ll = QVBoxLayout(lower)
        ll.setContentsMargins(0, 4, 0, 0)
        ll.setSpacing(4)
        lhead = QHBoxLayout()
        self._lower_title = QLabel("单元格")
        self._lower_title.setObjectName("rpSection")
        lhead.addWidget(self._lower_title, 1)
        attr_btn = QPushButton("格子属性")
        attr_btn.setToolTip("切到这一格的属性速览（SBF 互跳）")
        lhead.addWidget(attr_btn, 0)
        write_btn = QPushButton("写入格子")
        write_btn.setObjectName("primary")
        write_btn.setToolTip("把下半格的内容写回单元格（Ctrl+Return 也行）")
        lhead.addWidget(write_btn, 0)
        ll.addLayout(lhead)

        seg = QHBoxLayout()
        self._seg_rich = QPushButton("富文本", lower)
        self._seg_rich.setObjectName("segBtn")
        self._seg_rich.setCheckable(True)
        self._seg_plain = QPushButton("纯文本", lower)
        self._seg_plain.setObjectName("segBtn")
        self._seg_plain.setCheckable(True)
        self._seg_plain.setToolTip("只改文字不改格式：当纯文本编辑，写入时原样转义")
        seg.addWidget(self._seg_rich, 0)
        seg.addWidget(self._seg_plain, 0)
        seg.addStretch(1)
        ll.addLayout(seg)

        # 工具条只对富文本档有意义（纯文本没有格式可言），切档时跟着藏显
        self._lower_bar = rich_toolbar(
            lambda name, opts: self._lower_act(name, (opts or {}).get("value")),
            self._pick_color_lower, lower)
        ll.addWidget(self._lower_bar)

        self._lower_edit = RichEditor(lower, object_name="cellRich")
        self._lower_edit.setPlaceholderText("这一格的富文本：选中一段文字再点格式，只改这一段")
        self._plain_edit = QPlainTextEdit(lower)
        self._plain_edit.setObjectName("cellPlain")
        self._plain_edit.setPlaceholderText("这一格的纯文本：改文字，写入时 & < > 自动转义")
        self._lower_stack = QStackedWidget(lower)
        self._lower_stack.addWidget(self._lower_edit)      # 0 = 富文本
        self._lower_stack.addWidget(self._plain_edit)      # 1 = 纯文本
        ll.addWidget(self._lower_stack, 1)
        ll.addWidget(note("Ctrl+Return = 写入 · Esc = 关闭；去点别的格子时内容会先落下去。"))
        # Ctrl+B/I/U（编辑器内置）也要落在**下格编辑器自己的选区**上
        self._lower_edit.on_act = lambda name, value=None: self._lower_act(name, value)

        self._lower_mode = "rich"
        self._seg_rich.clicked.connect(lambda: self._set_lower_mode("rich"))
        self._seg_plain.clicked.connect(lambda: self._set_lower_mode("plain"))
        self._seg_rich.setChecked(True)

        # Ctrl+Return 写入、Esc 关闭 —— 只在编辑器有焦点时生效（WidgetShortcut）
        for ed in (self._lower_edit, self._plain_edit):
            sc = QShortcut(QKeySequence("Ctrl+Return"), ed)
            sc.setContext(Qt.ShortcutContext.WidgetShortcut)
            sc.activated.connect(self._commit_lower_keep_open)
            esc = QShortcut(QKeySequence("Esc"), ed)
            esc.setContext(Qt.ShortcutContext.WidgetShortcut)
            esc.activated.connect(self.close_lower)
        write_btn.clicked.connect(self._commit_lower_keep_open)
        attr_btn.clicked.connect(lambda: self.open_cell_attrs())

        self._lower = lower

        # -- SBF「cellAttr」：格子属性速览（只读）--
        cellattr = QWidget()
        cal = QVBoxLayout(cellattr)
        cal.setContentsMargins(0, 4, 0, 0)
        cal.setSpacing(4)
        cahead = QHBoxLayout()
        self._cellattr_title = QLabel("单元格")
        self._cellattr_title.setObjectName("rpSection")
        cahead.addWidget(self._cellattr_title, 1)
        jump_btn = QPushButton("编辑文本")
        jump_btn.setObjectName("primary")
        jump_btn.setToolTip("切到这一格的文本编辑器（SBF 互跳）")
        cahead.addWidget(jump_btn, 0)
        cal.addLayout(cahead)
        self._cellattr_box = QLabel()
        self._cellattr_box.setObjectName("attrList")
        self._cellattr_box.setTextFormat(Qt.TextFormat.RichText)
        self._cellattr_box.setWordWrap(True)
        self._cellattr_box.setAlignment(Qt.AlignmentFlag.AlignTop)
        cal.addWidget(self._cellattr_box, 1)
        cal.addWidget(note("这里只看；改内容点「编辑文本」或直接右键格子。"))
        jump_btn.clicked.connect(
            lambda: self.open_cell_editor(via="cellAttr"))
        self._cellattr = cellattr
        self._cellattr_cell: Optional[Cell] = None

        self._lower_cell: Optional[Cell] = None
        return box

    def _select_from_doc(self, doc, keep: bool = False) -> None:
        """画布上选中的是某个格子时，把网格选区跟过去。"""
        if not doc or not doc.selected_path or not self.model:
            return
        # 逐格问画布太重；改用「画布报告的元素路径是否等于表格路径 + 下标」判断
        # 这里走一个轻量近似：如果选中路径的长度 = 表格路径长度 + 2，说明点的是
        # 表 → 行 → 格子，直接取最后两段下标。
        tp = self.table_path or []
        sp = doc.selected_path
        if len(sp) != len(tp) + 2 or sp[:len(tp)] != tp:
            return
        r, c = sp[-2], sp[-1]
        grid, nrows, ncols = self.model.matrix()
        g = self.model.cell_at(grid, r, c)
        if g is None:
            return
        if not keep and self.anchor == (g.r, g.c) and self.focus == (g.r, g.c):
            return
        self.anchor = (g.r, g.c)
        self.focus = (g.r, g.c)

    # ------------------------------------------------------------ 工具条
    def _build_tools(self, for_table: bool) -> QWidget:
        bar = QWidget()
        h = QHBoxLayout(bar)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)

        def add_menu(label: str, entries, enabled=True) -> QToolButton:
            btn = QToolButton()
            btn.setText(label + " ▾")
            btn.setObjectName("xlMenuBtn")
            btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(btn)
            for entry in entries:
                if entry is None:
                    menu.addSeparator()
                    continue
                text, name, opts = entry
                act = menu.addAction(text)
                act.setEnabled(enabled)
                act.triggered.connect(
                    lambda _=False, n=name, o=opts: self.act(n, o))
            btn.setMenu(menu)
            if not enabled:
                # 光把菜单项置灰不够 —— 按钮本身也要灰掉，
                # 否则「行 ▾」看起来能点，点开才发现全是灰的。
                btn.setEnabled(False)
                btn.setToolTip("先选中一个表格（或表格里的格子）")
            return btn

        def color_entry(text: str, name: str):
            act = QToolButton()
            act.setText(text)
            act.setObjectName("xlBtn")
            act.setToolTip(LABELS.get(name, name))
            act.clicked.connect(lambda: self.pick_color(name))
            return act

        text_btn = QToolButton(); text_btn.setText("B"); text_btn.setObjectName("xlBtn")
        text_btn.setToolTip("加粗（Ctrl+B，可只作用于选中文字）")
        text_btn.clicked.connect(lambda: self.act("bold"))
        it_btn = QToolButton(); it_btn.setText("I"); it_btn.setObjectName("xlBtn")
        it_btn.setToolTip("斜体（Ctrl+I）")
        it_btn.clicked.connect(lambda: self.act("italic"))
        u_btn = QToolButton(); u_btn.setText("U"); u_btn.setObjectName("xlBtn")
        u_btn.setToolTip("下划线（Ctrl+U）")
        u_btn.clicked.connect(lambda: self.act("underline"))
        s_btn = QToolButton(); s_btn.setText("S"); s_btn.setObjectName("xlBtn")
        s_btn.setToolTip("删除线")
        s_btn.clicked.connect(lambda: self.act("strike"))
        clr_btn = QToolButton(); clr_btn.setText("清除格式"); clr_btn.setObjectName("xlBtn")
        clr_btn.clicked.connect(lambda: self.act("clear-format"))

        font_combo = QComboBox()
        font_combo.setObjectName("xlSelect")
        for value, label in FONTS:
            font_combo.addItem(label, value)
        font_combo.currentIndexChanged.connect(
            lambda i: self.act("font", {"value": font_combo.itemData(i)}))

        size_combo = QComboBox()
        size_combo.setObjectName("xlSelect")
        for value in SIZES:
            size_combo.addItem(value.replace("px", "") or "字号", value)
        size_combo.currentIndexChanged.connect(
            lambda i: self.act("size", {"value": size_combo.itemData(i)}))

        h.addWidget(add_menu("文字", [
            ("加粗（B）", "bold", {}), ("斜体（I）", "italic", {}),
            ("下划线（U）", "underline", {}), ("删除线（S）", "strike", {}),
            None,
            ("文字颜色…", "color", {}), ("填充颜色…", "fill", {}),
            None,
            ("清除单元格格式", "clear-format", {}),
        ]))
        h.addWidget(text_btn); h.addWidget(it_btn)
        h.addWidget(u_btn); h.addWidget(s_btn)
        h.addWidget(font_combo, 1); h.addWidget(size_combo, 0)
        h.addWidget(clr_btn, 0)
        h.addWidget(add_menu("对齐", [
            ("左对齐", "align", {"value": "left"}),
            ("居中", "align", {"value": "center"}),
            ("右对齐", "align", {"value": "right"}),
            None,
            ("内容靠上", "vertical-top", {}),
            ("内容垂直居中", "vertical-middle", {}),
        ]))
        h.addWidget(add_menu("行", [
            ("在上方插入行", "row-above", {}), ("在下方插入行", "row-below", {}),
            ("在末尾新增一行", "row-append", {}),
            ("复制行（插到下方）", "row-copy", {}), ("删除所选行", "row-delete", {}),
        ], enabled=for_table))
        h.addWidget(add_menu("列", [
            ("在左侧插入列", "col-left", {}), ("在右侧插入列", "col-right", {}),
            ("在末尾新增一列", "col-append", {}),
            ("复制列（插到右侧）", "col-copy", {}), ("删除所选列", "col-delete", {}),
        ], enabled=for_table))
        h.addWidget(add_menu("合并", [
            ("向上合并（并入上一行）", "merge-up", {}),
            ("向左合并（并入左一列）", "merge-left", {}),
            ("合并选中的单元格", "merge-selection", {}),
            ("取消合并（拆成普通格子）", "split", {}),
        ], enabled=for_table))
        h.addWidget(add_menu("单元格", [
            ("复制选区（TSV，可粘进 Excel）", "copy", {}),
            ("从剪贴板粘贴", "paste", {}),
            None,
            ("用首行向下填充", "fill-down", {}),
            ("用首列向右填充", "fill-right", {}),
            ("用锚点值填满选区", "fill-selection", {}),
            None,
            ("清空内容（Delete）", "clear", {}),
            ("删除单元格本身", "cell-delete", {}),
        ], enabled=for_table))
        h.addStretch(1)
        return bar

    # ------------------------------------------------------------ 取色
    def pick_color(self, name: str) -> None:
        """取色器。

        取色对话框会抢焦点，但**不会**碰 QTextEdit 里的光标与选区 ——
        所以关掉对话框后 `format_selection()` 依然能把颜色套到刚才选中的那段字上。
        """
        app = getattr(self, "_app", None)
        if app is None:
            return
        current = "#2f6fed"
        cell = self.anchor_cell()
        if cell is not None:
            prop = "color" if name == "color" else "background-color"
            current = cell.get_style(prop) or current
        value = app.ask_color(LABELS.get(name, name), current)
        if not value:
            return
        self.act(name, {"value": value})

    # ================================================================
    # 选区
    # ================================================================
    @property
    def rect(self) -> Tuple[int, int, int, int]:
        r0, r1 = min(self.anchor[0], self.focus[0]), max(self.anchor[0], self.focus[0])
        c0, c1 = min(self.anchor[1], self.focus[1]), max(self.anchor[1], self.focus[1])
        return r0, c0, r1, c1

    def range_text(self) -> str:
        r0, c0, r1, c1 = self.rect
        a = col_name(c0) + str(r0 + 1)
        b = col_name(c1) + str(r1 + 1)
        return a if a == b else "%s:%s" % (a, b)

    def selected_cells(self) -> List[Cell]:
        if not self.model:
            return []
        r0, c0, r1, c1 = self.rect
        return self.model.cells_in_rect(r0, c0, r1, c1)

    def anchor_cell(self) -> Optional[Cell]:
        if not self.model:
            return None
        grid, _, _ = self.model.matrix()
        return self.model.cell_at(grid, self.anchor[0], self.anchor[1])

    def set_selection(self, r0: int, c0: int, r1: Optional[int] = None,
                      c1: Optional[int] = None) -> None:
        self.anchor = (r0, c0)
        self.focus = (r0 if r1 is None else r1, c0 if c1 is None else c1)
        self.repaint(keep=True)
        self.sync_canvas()

    def set_focus(self, slot, extend: bool = False, keep_anchor: bool = False) -> None:
        if not extend or not keep_anchor:
            if not extend:
                self.anchor = tuple(slot)
        self.focus = tuple(slot)
        self.repaint(keep=True)
        self.sync_canvas()

    def move_focus(self, dr: int, dc: int, extend: bool = False) -> None:
        if not self.model:
            return
        _, nrows, ncols = self.model.matrix()
        r = max(0, min(nrows - 1, self.focus[0] + dr))
        c = max(0, min(ncols - 1, self.focus[1] + dc))
        self.focus = (r, c)
        if not extend:
            self.anchor = (r, c)
        self.repaint(keep=True)
        self.scroll_into_view(r, c)
        self.sync_canvas()

    def collapse_selection(self) -> None:
        self.focus = self.anchor
        self.repaint(keep=True)
        self.sync_canvas()

    def scroll_into_view(self, r: int, c: int) -> None:
        item = self.table.item(r, c)
        if item is not None:
            self.table.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)

    # ================================================================
    # 重绘
    # ================================================================
    def repaint(self, keep: bool = False) -> None:
        table = getattr(self, "table", None)
        # 面板每重建一次，里面那套控件就被 Qt 回收了；持旧的引用再摸就是
        # "Internal C++ object already deleted"。这里先确认它还活着。
        if not self.model or table is None or not _alive(table):
            return
        self.busy = True
        try:
            table.setUpdatesEnabled(False)
            self._paint_grid()
            table.setUpdatesEnabled(True)
            self._paint_status()
            if self.editing:
                self._reopen_editor()
        finally:
            self.busy = False

    def _paint_grid(self) -> None:
        grid, nrows, ncols = self.model.matrix()
        table = self.table
        table.clearSpans()
        table.setRowCount(max(1, nrows))
        table.setColumnCount(max(1, ncols))
        table.setHorizontalHeaderLabels([col_name(c) for c in range(max(1, ncols))])
        table.setVerticalHeaderLabels([str(r + 1) for r in range(max(1, nrows))])

        r0, c0, r1, c1 = self.rect
        for r in range(nrows):
            for c in range(ncols):
                g = self.model.cell_at(grid, r, c)
                if g is not None and not (g.r == r and g.c == c):
                    item = table.item(r, c)
                    if item is not None:
                        item.setText("")
                    continue
                in_sel = r0 <= r <= r1 and c0 <= c <= c1
                anchor = (r == self.anchor[0] and c == self.anchor[1])
                item = QTableWidgetItem("" if g is None else g.text)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self._decorate(item, g, in_sel, anchor)
                table.setItem(r, c, item)
                if g is not None and (g.rs > 1 or g.cs > 1):
                    table.setSpan(r, c, min(g.rs, nrows - r), g.cs)
        self._retint_selection(grid, nrows, ncols)

    def _decorate(self, item: QTableWidgetItem, cell: Optional[Cell],
                  in_sel: bool, anchor: bool) -> None:
        """把单元格样式映射到 Qt 的 item 上 —— 网格里也要看得出格式。"""
        font = QFont()
        font.setPointSize(10)
        if cell is None:
            item.setFont(font)
        else:
            decl = cell.style
            if "700" in decl.get("font-weight", "") or "bold" in decl.get(
                    "font-weight", "").lower():
                font.setBold(True)
            if "italic" in decl.get("font-style", "").lower():
                font.setItalic(True)
            deco = decl.get("text-decoration", "") + " " + decl.get("text-decoration-line", "")
            if "underline" in deco:
                font.setUnderline(True)
            if "line-through" in deco:
                font.setStrikeOut(True)
            family = decl.get("font-family", "").split(",")[0].strip().strip('"')
            if family:
                font.setFamily(family)
            size = decl.get("font-size", "")
            m = re.match(r"^([\d.]+)px$", size)
            if m:
                font.setPointSizeF(max(4.0, float(m.group(1)) * 3.0 / 4.0))
            item.setFont(font)

            color = decl.get("color")
            if color:
                item.setForeground(QColor(color))
            bg = decl.get("background-color")
            if bg:
                item.setBackground(QColor(bg))
            elif cell.tag == "th":
                item.setBackground(QColor("#eef1f6"))

            align = decl.get("text-align", "")
            horizontal = {"left": Qt.AlignmentFlag.AlignLeft,
                          "center": Qt.AlignmentFlag.AlignHCenter,
                          "right": Qt.AlignmentFlag.AlignRight}.get(
                              align, Qt.AlignmentFlag.AlignLeft)
            item.setTextAlignment(horizontal | Qt.AlignmentFlag.AlignVCenter)

        if anchor:
            item.setData(Qt.ItemDataRole.UserRole, "anchor")

    def _retint_selection(self, grid, nrows: int, ncols: int) -> None:
        """Qt 的 NoSelection 模式下自己刷选区底色。"""
        r0, c0, r1, c1 = self.rect
        sel = QColor("#dce7fb")
        anchor_bg = QColor("#c7dbfa")
        for r in range(nrows):
            for c in range(ncols):
                item = self.table.item(r, c)
                if item is None:
                    continue
                if not (r0 <= r <= r1 and c0 <= c <= c1):
                    continue
                base = item.background().color()
                # 有自定义底色（如 th）就别盖掉
                if base.isValid() and base.name() not in ("#000000",) and (
                        "background-color" in (self.model.cell_at(grid, r, c).style
                                              if self.model.cell_at(grid, r, c) else {})):
                    continue
                item.setBackground(anchor_bg if (r == self.anchor[0] and c == self.anchor[1])
                                   else sel)

    def _paint_status(self) -> None:
        if not self.model or not hasattr(self, "_status"):
            return
        _, nrows, ncols = self.model.matrix()
        r0, c0, r1, c1 = self.rect
        count = (r1 - r0 + 1) * (c1 - c0 + 1)
        cell = self.anchor_cell()
        text = (cell.text or "").strip()
        text = (text[:34] + "…") if len(text) > 34 else (text or "（空）")
        mode = "编辑中" if self.editing else "选区"
        self._status.setText("%s %s（%d 格） · 表格 %d 行 × %d 列 · 值：%s"
                             % (mode, self.range_text(), count, nrows, ncols, text))
        if hasattr(self, "_expr") and QApplication.focusWidget() is not self._expr:
            self._expr.setText(cell.html if cell else "")

    # ================================================================
    # 画布高亮
    # ================================================================
    def sync_canvas(self) -> None:
        """把当前选区的格子高亮刷到画布上。

        走 `js_fire`（发出去就不管）而不是 `js_call`（要等返回值）：
        call 会**再泵一层事件循环**去等结果，而这条路径经常是从右键菜单
        （JS 发起的槽）里走下来的 —— 那会儿渲染进程正卡在回调里，等不到值，
        于是撞上重入闸门、这次高亮就被丢掉了（日志里那句
        「忽略嵌套取值调用：HDCanvas.tableHighlight」就是它）。
        高亮本来就不需要返回值，发完就走最省事。
        """
        if not self.model or not self.table_path:
            return
        doc, app = self._doc, self._app
        if doc is None or app is None:
            return
        r0, c0, r1, c1 = self.rect
        payload = {"cells": [], "anchor": [self.anchor[0], self.anchor[1]]}
        grid, nrows, ncols = self.model.matrix()
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                g = self.model.cell_at(grid, r, c)
                if g is not None and g.r == r and g.c == c:
                    payload["cells"].append([r, c])
        app.canvas.js_fire("HDCanvas.tableHighlight", doc.id, self.table_path,
                           _json(payload))

    # ================================================================
    # 格内富文本编辑
    # ================================================================
    def begin_edit(self, r: Optional[int] = None, c: Optional[int] = None,
                   initial: Optional[str] = None) -> None:
        if not self.model:
            return
        if r is None or c is None:
            r, c = self.anchor
        grid, nrows, ncols = self.model.matrix()
        g = self.model.cell_at(grid, r, c)
        if g is None:
            return
        self.commence_edit()
        self.anchor = (g.r, g.c)
        self.focus = (g.r, g.c)
        self.editing = {"r": g.r, "c": g.c, "orig": g.html,
                        "initial": initial, "keep": None}
        self.repaint(keep=True)

    def _reopen_editor(self) -> None:
        """（重新）把格内编辑器摆到该在的位置。

        注意：`_paint_grid` 会 setRowCount —— 格子数变少时 Qt 会**直接销毁**
        cell widget。所以这里从不假设 `self._editor` 还活着：
        · 先看当前格子里的 widget 是不是它，是就只调行高（不重建，保住光标）
        · 需要重建时，先把内容抓成一个字符串再重建，绝不回头碰旧对象
        """
        ed = self.editing
        if not ed:
            return
        cell = self.anchor_cell()
        if cell is None:
            self.editing = None
            self._editor = None
            return

        widget = self.table.cellWidget(ed["r"], ed["c"])
        if widget is not None and widget is self._editor:
            self.table.setRowHeight(ed["r"], max(30, widget.sizeHint().height() + 8))
            return

        keep = ed.get("keep")
        if self._editor is not None:
            keep = _safe_html(self._editor)
            self._editor = None
        ed["keep"] = None

        fresh = CellEditor(self.table)
        fresh.on_done = lambda commit: self.finish_edit(commit)
        fresh.on_move = lambda dr, dc: self.move_after_edit(dr, dc)
        # 格内 Ctrl+B/I/U 走和工具条同一条路：选不中文字就退化成「整格加粗」
        fresh.on_act = lambda name, value=None: self.act(name, {"value": value})
        if keep is not None:
            fresh.setHtml(keep)
        elif ed.get("initial") is not None:
            fresh.setPlainText(ed["initial"])
        else:
            fresh.setHtml(ed.get("orig") or "")
            fresh.selectAll()
        fresh.document().setModified(False)

        self.table.setCellWidget(ed["r"], ed["c"], fresh)
        self.table.setRowHeight(ed["r"], max(30, fresh.sizeHint().height() + 8))
        fresh.setFocus()
        self._editor = fresh

    def _detach_editor(self, ed: dict, widget) -> None:
        widget.hide()
        widget.clearFocus()
        self.table.setFocus()
        self.table.setCellWidget(ed["r"], ed["c"], None)   # 这一步 Qt 会删掉 widget
        self.table.setRowHeight(ed["r"], 30)

    def finish_edit(self, commit: bool = True) -> None:
        ed, widget = self.editing, self._editor
        self.editing = None
        self._editor = None
        if ed is None:
            return

        # 先把要读的都读完，再删 widget —— 反过来说就是 use-after-free
        html = None
        if widget is not None:
            if commit:
                modified = widget.document().isModified()
                # 没动过就原样保留，别让 HTML 解析器来回折腾原文
                html = _safe_html(widget) if modified else (ed.get("orig") or "")
            self._detach_editor(ed, widget)
        else:
            self.table.setRowHeight(ed["r"], 30)

        if not commit or html is None:
            self.repaint(keep=True)
            return
        cell = self.anchor_cell()
        if cell is None:
            self.repaint(keep=True)
            return
        if html != cell.html:
            cell.set_content(html)
            self._flush("细节编辑：写入单元格 " + self.range_text())
        else:
            self.repaint(keep=True)

    def commence_edit(self) -> None:
        """进别的地方之前，先把编辑中的内容落下去。

        两处都要落：格内编辑器（网格里的浮动框）+ 下半格编辑器（右键打开的
        那块）。先落下半格再落格内 —— 同一格两头都改过时，下半格是旧状态，
        让格内编辑器（从最新 html 起步）说了算。
        """
        self._commit_lower()
        if self.editing:
            self.finish_edit(True)

    def move_after_edit(self, dr: int, dc: int) -> None:
        self.move_focus(dr, dc, extend=False)
        self.begin_edit()

    # ================================================================
    # 下格区（SBF）：文本编辑器 + 格子属性
    # ================================================================
    def lower_editor(self):
        """下格「文本编辑」当前档位的编辑器；没开着 / 控件已被回收 → None。

        坑同 `_live_editor`：面板一重建旧控件就被 delete，摸之前先问活着没。
        富文本档返回 RichEditor，纯文本档返回 QPlainTextEdit —— 两者都有
        toPlainText / document().isModified()，提交逻辑共用一套判断。
        """
        lower = getattr(self, "_lower", None)
        if lower is None or not _alive(lower) or not lower.isVisible():
            return None
        if getattr(self, "_lower_mode", "rich") == "plain":
            ed = getattr(self, "_plain_edit", None)
            return ed if ed is not None and _alive(ed) else None
        ed = getattr(self, "_lower_edit", None)
        return ed if ed is not None and _alive(ed) else None

    def _sbf_mgr(self):
        """右栏共享的 SBF 总管（面板不在右栏里 / 还没建好 → None）。

        面板自己**不再持有**下格区：区在右栏上，状态在总管里。面板只造控件。
        """
        app = getattr(self, "_app", None)
        panel = getattr(app, "panel", None)
        mgr = getattr(panel, "sbf", None)
        return mgr if (mgr is not None and mgr.ready()) else None

    def open_cell_editor(self, r: Optional[int] = None, c: Optional[int] = None,
                         via: Optional[str] = None) -> bool:
        """右键格子 / Ctrl+E → 下格区打开该格的「文本编辑」SBF（DE）。

        `via` 只报**发起者**，显示方式归总管判：
          · via=None（主编辑器 / 工具篮入口）→ 覆盖显示；
          · via="cellAttr"（属性速览里点「编辑文本」互跳）→ 双开，
            来源在上、文本编辑在下。
        """
        if not self.model:
            return False
        if r is None or c is None:
            r, c = self.anchor
        grid, _, _ = self.model.matrix()
        g = self.model.cell_at(grid, r, c)
        if g is None:
            return False
        mgr = self._sbf_mgr()
        lower = getattr(self, "_lower", None)
        rich = getattr(self, "_lower_edit", None)
        plain = getattr(self, "_plain_edit", None)
        if mgr is None or lower is None or not (
                _alive(lower) and _alive(rich) and _alive(plain)):
            return False
        self.commence_edit()               # 旧内容先落盘（下格 + 格内编辑器）
        self.anchor = (g.r, g.c)
        self.focus = (g.r, g.c)
        self.repaint(keep=True)
        self.sync_canvas()
        self._lower_cell = g
        addr = col_name(g.c) + str(g.r + 1)
        self._lower_title.setText("单元格 %s · 文本编辑" % addr)
        anchors = getattr(self, "_sbf_anchors", None)
        if anchors is not None:
            anchors["cellText"] = (g.r, g.c)
        rich.setHtml(g.html or "")
        rich.document().setModified(False)
        plain.setPlainText(strip_tags(g.html))
        plain.document().setModified(False)
        # 走总管（工厂 + 显示策略都在它那儿）；owner 让面板重建时能挑回自己那份
        # origin=via：来源是某个 SBF 就双开，否则（主编辑器入口）覆盖。
        # 显示策略由总管判定，这里只报「谁开的」。
        mgr.command("open", key="cellText", widget=lower,
                    title="%s · 文本" % addr, on_commit=self._commit_lower,
                    kind="DE", point=self._table_point(), preview=g.text[:12],
                    owner="detail", origin=via)
        self._paint_status()
        ed = self.lower_editor()
        if ed is not None:
            ed.setFocus()
        return True

    def _table_point(self) -> str:
        """「SBF」菜单里的指向：这张表挂在哪个元素上（如 <h2>）。"""
        doc = getattr(self, "_doc", None)
        app = getattr(self, "_app", None)
        tp = getattr(self, "table_path", None)
        if doc is None or app is None or not tp:
            return ""
        try:
            tag = app.canvas.tag_of(doc, tp)
        except Exception:                                              # noqa: BLE001
            tag = ""
        return "<%s>" % tag if tag else ""

    def _cell_props(self, g) -> list:
        """这一格**活 DOM** 上的属性（带 CSS 来源）；拿不准就返回 []。

        格子路径 = 表格路径 + [行下标, 列下标]。带 rowspan/colspan 时 DOM
        子下标未必等于网格下标，所以取回来先用**文本**比一次 —— 对不上就
        退回模型数据，宁可少显示，也不给用户看错格子的样式。
        """
        doc = getattr(self, "_doc", None)
        app = getattr(self, "_app", None)
        tp = getattr(self, "table_path", None) or []
        if doc is None or app is None or not tp:
            return []
        path = list(tp) + [g.r, g.c]
        try:
            text = (app.canvas.text_of(doc, path) or {}).get("text", "")
            if (text or "").strip() != (g.text or "").strip():
                return []
            return app.canvas.props_of(doc, path)
        except Exception:                                                # noqa: BLE001
            return []

    def open_cell_attrs(self, r: Optional[int] = None, c: Optional[int] = None,
                        via: Optional[str] = "cellText") -> bool:
        """下格区打开该格的「属性」SBF（只读速览）。

        只有一个入口：文本编辑器里点「格子属性」（SBF 内互跳）→ 分半，
        文本编辑在上、属性在下。
        """
        if not self.model:
            return False
        if r is None or c is None:
            r, c = self.anchor
        grid, _, _ = self.model.matrix()
        g = self.model.cell_at(grid, r, c)
        if g is None:
            return False
        mgr = self._sbf_mgr()
        cellattr = getattr(self, "_cellattr", None)
        box = getattr(self, "_cellattr_box", None)
        title = getattr(self, "_cellattr_title", None)
        if mgr is None or cellattr is None or box is None or not (
                _alive(cellattr) and _alive(box)):
            return False
        addr = col_name(g.c) + str(g.r + 1)
        props = self._cell_props(g)
        if props:
            # 活 DOM 拿得到 → 按「标签属性 + CSS 来源」合并显示（一个名字一行）
            rows = [attrview.legend_html(), attrview.rows_html(props)]
        else:
            rows = ["<div><span style='color:%s'>tag</span> = "
                    "<span style='color:%s'>\"%s\"</span></div>"
                    % (attrview.SRC_COLOR["attr"], attrview.VALUE_COLOR,
                       util.esc(g.tag))]
            for k, v in g.attrs.items():
                if k == "style":
                    continue
                rows.append("<div><span style='color:%s'>%s</span> = "
                            "<span style='color:%s'>\"%s\"</span></div>"
                            % (attrview.SRC_COLOR["attr"], util.esc(k),
                               attrview.VALUE_COLOR, util.esc(str(v)[:120])))
            st = g.attrs.get("style") or ""
            for decl in st.split(";"):
                decl = decl.strip()
                if decl:
                    sk, _, sv = decl.partition(":")
                    rows.append("<div><span style='color:%s'>%s</span> = "
                                "<span style='color:%s'>\"%s\"</span></div>"
                                % (attrview.SRC_COLOR["inline"], util.esc(sk.strip()),
                                   attrview.VALUE_COLOR, util.esc(sv.strip()[:120])))
        rows.append("<div><span style='color:%s'>文本</span> = "
                    "<span style='color:%s'>\"%s\"</span></div>"
                    % (attrview.SRC_COLOR["attr"], attrview.VALUE_COLOR,
                       util.esc(g.text[:160])))
        box.setText("".join(rows))
        if title is not None and _alive(title):
            title.setText("单元格 %s · 属性" % addr)
        self._cellattr_cell = g
        anchors = getattr(self, "_sbf_anchors", None)
        if anchors is not None:
            anchors["cellAttr"] = (g.r, g.c)
        mgr.command("open", key="cellAttr", widget=cellattr,
                    title="%s · 属性" % addr, kind="AE",
                    point="<%s>" % (g.tag or "?"), preview=g.text[:12],
                    owner="detail", origin=via)
        return True

    def quick_open(self, kind: str) -> bool:
        """快捷打开（sbf.quick.cellText / sbf.quick.attrs → Ctrl+Alt+Q / +A）。

        目标是**当前格子**（anchor）；没选表格 / 没格子时返回 False，
        由外壳给出提示。
        """
        if kind == "DE":
            return self.open_cell_editor()
        if kind == "AE":
            return self.open_cell_attrs(via=None)
        return False

    def sbf_rebuild(self, keys: list) -> None:
        """面板重建后，把本面板的 SBF 用**新控件**交回给总管（PanelHost 调）。

        keys 是重建前开着的那些；锚点 `_sbf_anchors` 记着它们各自指向哪个
        格子 —— 锚点没了（换文档等）就不交，由 rebuild_end 收尾丢掉。
        """
        anchors = getattr(self, "_sbf_anchors", {}) or {}
        for key in keys:
            rc = anchors.get(key)
            if rc is None:
                continue
            if key == "cellText":
                self.open_cell_editor(rc[0], rc[1])
            elif key == "cellAttr":
                self.open_cell_attrs(rc[0], rc[1], via=None)

    def _set_lower_mode(self, mode: str) -> bool:
        """富文本 / 纯文本两档切换；文本互相搬，改动标记跟着走。

        纯文本档没有格式可言 —— 工具条只对富文本档显示。
        """
        rich = getattr(self, "_lower_edit", None)
        plain = getattr(self, "_plain_edit", None)
        stack = getattr(self, "_lower_stack", None)
        bar = getattr(self, "_lower_bar", None)
        seg_r = getattr(self, "_seg_rich", None)
        seg_p = getattr(self, "_seg_plain", None)
        if None in (rich, plain, stack) or not (
                _alive(rich) and _alive(plain) and _alive(stack)):
            return False
        if mode not in ("rich", "plain"):
            return False
        if mode != getattr(self, "_lower_mode", "rich"):
            changed = rich.document().isModified() or plain.document().isModified()
            if mode == "plain":
                plain.setPlainText(rich.toPlainText())
            else:
                # 纯文本 → 富文本：按字面装回（不猜格式）
                rich.setPlainText(plain.toPlainText())
            rich.document().setModified(changed)
            plain.document().setModified(changed)
            self._lower_mode = mode
        stack.setCurrentIndex(0 if mode == "rich" else 1)
        if bar is not None and _alive(bar):
            bar.setVisible(mode == "rich")
        if seg_r is not None and _alive(seg_r):
            seg_r.setChecked(mode == "rich")
        if seg_p is not None and _alive(seg_p):
            seg_p.setChecked(mode == "plain")
        return True

    def _lower_act(self, name: str, value: Optional[str] = None) -> None:
        """下格工具条 → 作用于**下格编辑器自己的选区**。

        坑（上一版真踩过）：路由进主 act() 会落到「整格 style」或格内编辑器，
        跟下格里选中的那段字完全没关系。下格的格式只走 apply_format。
        """
        app = getattr(self, "_app", None)
        ed = self.lower_editor()
        if ed is None:
            return
        if getattr(self, "_lower_mode", "rich") != "rich":
            if app:
                app.toast("纯文本档没有格式，切回「富文本」再排", "warn")
            return
        if not apply_format(ed, name, value) and app:
            app.toast("先在下格选中一段文字，格式只改这一段", "warn")

    def _pick_color_lower(self, name: str) -> None:
        """下格工具条的取色 → 弹取色器，套到下格编辑器选中的那段字上。"""
        app = getattr(self, "_app", None)
        ed = self.lower_editor()
        if app is None or ed is None:
            return
        value = app.ask_color(LABELS.get(name, name), "#2f6fed")
        if not value:
            return
        if not apply_format(ed, name, value):
            app.toast("先在下格选中一段文字，颜色只改这一段", "warn")

    def _lower_ed_live(self):
        """下格编辑器（**不问显不显示**）—— 落盘专用。

        close 可能发生在 SBF 已经不在显示位的时候（比如从「SBF」菜单删一个
        隐藏着的、双开收成单显后关另一个），那时控件已摘出槽位不可见，
        lower_editor() 会返回 None —— 落盘就不能靠它。
        """
        lower = getattr(self, "_lower", None)
        if lower is None or not _alive(lower):
            return None
        ed = (getattr(self, "_plain_edit", None)
              if getattr(self, "_lower_mode", "rich") == "plain"
              else getattr(self, "_lower_edit", None))
        return ed if ed is not None and _alive(ed) else None

    def _commit_lower(self) -> bool:
        """把下格「文本编辑」的内容写回它的单元格。返回是否真的写了。

        没改过（document 未 modified）不写 —— 免得「看一眼」也进历史；
        格子已被行列删除移出模型也不写（写了没人收）。
        纯文本档：toPlainText 做最小转义（& < >）后整格写入。
        """
        ed = self._lower_ed_live()
        cell = getattr(self, "_lower_cell", None)
        if ed is None or cell is None or self.model is None:
            return False
        if not ed.document().isModified():
            return False
        if not any(c is cell for c in self.model.origin_cells()):
            return False
        if getattr(self, "_lower_mode", "rich") == "plain":
            html = _escape_text(ed.toPlainText())
        else:
            html = doc_to_html(ed.document())
        if html == cell.html:
            ed.document().setModified(False)
            return False
        cell.set_content(html)
        self._flush("细节编辑：写入单元格 " + col_name(cell.c) + str(cell.r + 1))
        if _alive(ed):
            ed.document().setModified(False)
        return True

    def _commit_lower_keep_open(self) -> None:
        """Ctrl+Return / 「写入格子」：落盘，编辑器继续开着改下一笔。"""
        if self._commit_lower():
            self._paint_status()

    def close_lower(self) -> None:
        """关掉「文本编辑」SBF（总管会先落盘），焦点还给网格。"""
        mgr = self._sbf_mgr()
        if mgr is not None and "cellText" in mgr.keys():
            mgr.command("close", key="cellText")
        cell = getattr(self, "_lower_cell", None)
        self._lower_cell = None
        table = getattr(self, "table", None)
        if table is not None and _alive(table):
            table.setFocus()
        if cell is not None:
            self._paint_status()

    # ================================================================
    # 富文本格式：编辑态作用于「选中的那段文字」
    # ================================================================
    def editor_has_selection(self) -> bool:
        ed = self._live_editor()
        return bool(ed is not None and ed.textCursor().hasSelection())

    def _live_editor(self):
        """取当前格内编辑器；已经被 Qt 回收了就顺手清掉引用。"""
        ed = self._editor
        if ed is None:
            return None
        try:
            ed.objectName()
        except RuntimeError:
            self._editor = None
            return None
        return ed

    def format_selection(self, name: str, value: Optional[str] = None) -> bool:
        """把格式套到编辑器里选中的那段文字上。返回是否真的处理了。

        实现在 richtext.apply_format —— 「编辑文本」面板的富文本编辑器用的是
        同一个函数，两边行为必须一模一样。
        """
        ed = self._live_editor()
        if ed is None:
            return False
        return apply_format(ed, name, value)

    def apply_to_cells(self, name: str, value: Optional[str] = None) -> bool:
        """没进编辑（或没选文字）时，格式作用于整个（整片）格子 —— 写进 style。"""
        cells = self.selected_cells()
        if not cells:
            return False
        if name in ("color", "fill", "font", "size", "align"):
            if value in (None, ""):
                return False
        for cell in cells:
            if name == "bold":
                cur = cell.get_style("font-weight")
                cell.put_style("font-weight", "" if cur in ("700", "bold") else "700")
            elif name == "italic":
                cur = cell.get_style("font-style")
                cell.put_style("font-style", "" if cur == "italic" else "italic")
            elif name in ("underline", "strike"):
                part = "underline" if name == "underline" else "line-through"
                deco = (cell.get_style("text-decoration") + " "
                        + cell.get_style("text-decoration-line")).split()
                if part in deco:
                    deco = [x for x in deco if x != part]
                else:
                    deco.append(part)
                cell.put_style("text-decoration", " ".join(deco) or None)
                cell.put_style("text-decoration-line", None)
            elif name == "align":
                cell.put_style("text-align", value)
            elif name == "color":
                cell.put_style("color", value)
            elif name == "fill":
                cell.put_style("background-color", value)
            elif name == "font":
                cell.put_style("font-family", value)
            elif name == "size":
                cell.put_style("font-size", value)
            elif name == "clear-format":
                cell.attrs.pop("style", None)
                cell.attrs.pop("align", None)
                cell.attrs.pop("bgcolor", None)
            elif name == "vertical-top":
                cell.put_style("vertical-align", "top")
            elif name == "vertical-middle":
                cell.put_style("vertical-align", "middle")
            else:
                return False
        return True

    # ================================================================
    # 动作
    # ================================================================
    def act(self, name: str, opts: Optional[dict] = None) -> bool:
        opts = opts or {}
        app = getattr(self, "_app", None)

        if self.model is None and name in TABLE_ONLY:
            if app:
                app.toast("这一组操作需要先把内容变成表格", "warn")
            return False
        if name in TABLE_ONLY and not self.selected_cells():
            if app:
                app.toast("先选中一个单元格", "warn")
            return False

        # 编辑态的文字格式 → 只作用于选中的那段文字
        if name in RICH_ACTIONS and self.editing:
            if self.format_selection(name, opts.get("value")):
                self._paint_status()
                return True

        # 单元素（非表格）模式：格式直接写到那个元素上
        if self.model is None:
            return self._act_single(name, opts)

        label = LABELS.get(name, name)

        if name in ("copy", "cut"):
            self.copy_selection()
            if name == "cut":
                self._mutate(lambda: [c.set_content("") for c in self.selected_cells()],
                             "细节编辑：剪切选区")
            return True
        if name == "paste":
            self.paste_clipboard()
            return True

        if name == "select-all":
            _, nrows, ncols = self.model.matrix()
            self.anchor = (0, 0)
            self.focus = (max(0, nrows - 1), max(0, ncols - 1))
            self.repaint(keep=True)
            self.sync_canvas()
            return True
        if name == "select-row":
            _, nrows, ncols = self.model.matrix()
            self.anchor = (self.anchor[0], 0)
            self.focus = (self.anchor[0], max(0, ncols - 1))
            self.repaint(keep=True)
            self.sync_canvas()
            return True
        if name == "select-col":
            _, nrows, ncols = self.model.matrix()
            self.anchor = (0, self.anchor[1])
            self.focus = (max(0, nrows - 1), self.anchor[1])
            self.repaint(keep=True)
            self.sync_canvas()
            return True
        if name == "select":
            self.repaint(keep=True)
            self.sync_canvas()
            return True

        # --- 纯格式 ---
        if name in ("bold", "italic", "underline", "strike", "align", "color", "fill",
                    "font", "size", "clear-format", "vertical-top", "vertical-middle"):
            if not self.apply_to_cells(name, opts.get("value")):
                return False
            self._flush("细节编辑：" + label)
            return True

        if name == "write-cell":
            cell = self.anchor_cell()
            if cell is None:
                return False
            cell.set_content(_escape_text(opts.get("text", "")))
            self._flush("细节编辑：写入单元格 " + self.range_text())
            return True

        if name == "clear":
            self._mutate(lambda: [c.set_content("") for c in self.selected_cells()],
                         "细节编辑：" + label)
            return True

        if name == "fill-selection":
            cells = self.selected_cells()
            if len(cells) < 2:
                if app:
                    app.toast("选一块区域再填充", "warn")
                return False
            value = cells[0].html
            self._mutate(lambda: [c.set_content(value) for c in cells], "细节编辑：" + label)
            return True

        if name in ("fill-down", "fill-right"):
            r0, c0, r1, c1 = self.rect
            if name == "fill-down" and r1 == r0:
                if app:
                    app.toast("选区至少要两行", "warn")
                return False
            if name == "fill-right" and c1 == c0:
                if app:
                    app.toast("选区至少要两列", "warn")
                return False
            grid, _, _ = self.model.matrix()

            def do_fill() -> None:
                if name == "fill-down":
                    for c in range(c0, c1 + 1):
                        src = self.model.cell_at(grid, r0, c)
                        if src is None:
                            continue
                        for r in range(r0 + 1, r1 + 1):
                            g = self.model.cell_at(grid, r, c)
                            if g is not None and g is not src:
                                g.set_content(src.html)
                else:
                    for r in range(r0, r1 + 1):
                        src = self.model.cell_at(grid, r, c0)
                        if src is None:
                            continue
                        for c in range(c0 + 1, c1 + 1):
                            g = self.model.cell_at(grid, r, c)
                            if g is not None and g is not src:
                                g.set_content(src.html)

            self._mutate(do_fill, "细节编辑：" + label)
            return True

        # --- 行 / 列 ---
        if name in ("row-above", "row-below", "row-append"):
            at = {"row-above": self.rect[0], "row-below": self.rect[2] + 1,
                  "row-append": self.model.n_rows}[name]
            self._mutate(lambda: self.model.insert_row(at), "细节编辑：" + label)
            return True
        if name == "row-copy":
            r0, _, r1, _ = self.rect

            def do_copy_row() -> None:
                for r in range(r1, r0 - 1, -1):
                    values = [x.html for x in self.model.rows[r]["cells"]]
                    self.model.insert_row(r + 1)
                    for cell, html in zip(self.model.rows[r + 1]["cells"], values):
                        cell.set_content(html)

            self._mutate(do_copy_row, "细节编辑：" + label)
            return True
        if name == "row-delete":
            r0, _, r1, _ = self.rect

            def do_del_row() -> None:
                for r in range(r1, r0 - 1, -1):
                    self.model.delete_row(r)
                self.anchor = (max(0, r0 - 1), self.anchor[1])
                self.focus = self.anchor

            self._mutate(do_del_row, "细节编辑：" + label)
            return True
        if name in ("col-left", "col-right", "col-append"):
            at = {"col-left": self.rect[1], "col-right": self.rect[3] + 1,
                  "col-append": self.model.n_cols}[name]
            self._mutate(lambda: self.model.insert_col(at), "细节编辑：" + label)
            return True
        if name == "col-copy":
            _, c0, _, c1 = self.rect

            def do_copy_col() -> None:
                for c in range(c1, c0 - 1, -1):
                    grid, nrows, _ = self.model.matrix()
                    values = []
                    for r in range(nrows):
                        g = self.model.cell_at(grid, r, c)
                        values.append(g.html if g else "")
                    self.model.insert_col(c + 1)
                    grid2, nrows2, _ = self.model.matrix()
                    for r in range(nrows2):
                        g = self.model.cell_at(grid2, r, c + 1)
                        if g is not None and g.r == r and g.c == c + 1 and r < len(values):
                            g.set_content(values[r])

            self._mutate(do_copy_col, "细节编辑：" + label)
            return True
        if name == "col-delete":
            _, c0, _, c1 = self.rect

            def do_del_col() -> None:
                for c in range(c1, c0 - 1, -1):
                    self.model.delete_col(c)
                self.anchor = (self.anchor[0], max(0, c0 - 1))
                self.focus = self.anchor

            self._mutate(do_del_col, "细节编辑：" + label)
            return True

        # --- 合并 ---
        if name == "merge-selection":
            r0, c0, r1, c1 = self.rect
            if r0 == r1 and c0 == c1:
                if app:
                    app.toast("选一块区域再合并", "warn")
                return False
            res = self.model.merge_range(r0, c0, r1, c1)
            if not res:
                return False
            self.anchor = (res["r"], res["c"])
            self.focus = self.anchor
            self._flush("细节编辑：" + label)
            return True
        if name in ("merge-up", "merge-left"):
            r0, c0, r1, c1 = self.rect
            if name == "merge-up" and r0 == 0:
                if app:
                    app.toast("已经是最上面一行了", "warn")
                return False
            if name == "merge-left" and c0 == 0:
                if app:
                    app.toast("已经是最左一列了", "warn")
                return False
            res = self.model.merge_range(r0 - 1 if name == "merge-up" else r0,
                                        c0 - 1 if name == "merge-left" else c0,
                                        r1, c1)
            if not res:
                return False
            self.anchor = (res["r"], res["c"])
            self.focus = (r1, c1)
            self._flush("细节编辑：" + label)
            return True
        if name == "split":
            targets = [c for c in self.selected_cells() if c.rs > 1 or c.cs > 1]
            if not targets:
                if app:
                    app.toast("选区里没有合并单元格", "warn")
                return False
            self._mutate(lambda: [self.model.split_cell(c) for c in targets],
                         "细节编辑：" + label)
            return True

        if name == "cell-delete":
            r0, c0, r1, c1 = self.rect

            def do_del_cells() -> None:
                grid, _, _ = self.model.matrix()
                victims = []
                for r in range(r0, r1 + 1):
                    for c in range(c0, c1 + 1):
                        g = self.model.cell_at(grid, r, c)
                        if g is not None and g.r == r and g.c == c:
                            if not any(g is x for x in victims):
                                victims.append(g)
                for cell in victims:
                    for row in self.model.rows:
                        if any(cell is x for x in row["cells"]):
                            row["cells"] = [x for x in row["cells"] if x is not cell]
                            break
                self.model.rows = [r for r in self.model.rows if r["cells"]]
                if not self.model.rows:
                    self.model.rows.append({"section": "tbody", "cells": [Cell()]})

            self._mutate(do_del_cells, "细节编辑：" + label)
            return True

        if app:
            app.toast("未知操作：%s" % name, "warn")
        return False

    # ------------------------------------------------------------ 单元素模式
    def _act_single(self, name: str, opts: dict) -> bool:
        doc, app = self._doc, getattr(self, "_app", None)
        path = getattr(self, "single_path", None)
        if doc is None or path is None:
            if app:
                app.toast("先在编辑区选中一个元素", "warn")
            return False
        decl = parse_style(dict(app.canvas.attrs_of(doc, path)).get("style", ""))
        mapping = {"color": "color", "fill": "background-color",
                   "font": "font-family", "size": "font-size", "align": "text-align",
                   "vertical-top": ("vertical-align", "top"),
                   "vertical-middle": ("vertical-align", "middle")}
        if name == "bold":
            decl["font-weight"] = "" if decl.get("font-weight") in ("700", "bold") else "700"
        elif name == "italic":
            decl["font-style"] = "" if decl.get("font-style") == "italic" else "italic"
        elif name in ("underline", "strike"):
            part = "underline" if name == "underline" else "line-through"
            deco = decl.get("text-decoration", "").split()
            deco = [x for x in deco if x != part] if part in deco else deco + [part]
            decl["text-decoration"] = " ".join(deco)
        elif name == "clear-format":
            decl = {}
            app.canvas.remove_attr(doc, "align", path)
            app.canvas.remove_attr(doc, "bgcolor", path)
        elif name in ("vertical-top", "vertical-middle"):
            decl["vertical-align"] = mapping[name][1]
        elif name in mapping:
            value = opts.get("value")
            if value in (None, ""):
                return False
            decl[mapping[name]] = value
        else:
            if app:
                app.toast("这一组操作需要先把内容变成表格", "warn")
            return False
        text = build_style({k: v for k, v in decl.items() if v})
        if text:
            app.canvas.set_attr(doc, "style", text, path)
        else:
            app.canvas.remove_attr(doc, "style", path)
        app.commit_dom("细节编辑：" + LABELS.get(name, name))
        app.open_panel("detail")
        return True

    # ------------------------------------------------------------ 剪贴板
    def selection_tsv(self) -> str:
        if not self.model:
            return ""
        r0, c0, r1, c1 = self.rect
        grid, _, _ = self.model.matrix()
        lines = []
        for r in range(r0, r1 + 1):
            row = []
            for c in range(c0, c1 + 1):
                g = self.model.cell_at(grid, r, c)
                text = (g.text if g else "") or ""
                row.append(text.replace("\t", " ").replace("\r", " ").replace("\n", " "))
            lines.append("\t".join(row))
        return "\n".join(lines)

    def copy_selection(self) -> str:
        text = self.selection_tsv()
        QApplication.clipboard().setText(text)
        app = getattr(self, "_app", None)
        if app:
            app.toast("已复制 %s（TSV，可直接粘进 Excel）" % self.range_text())
        return text

    def paste_text(self, text: str, r0: Optional[int] = None,
                   c0: Optional[int] = None) -> int:
        if not self.model or not text:
            return 0
        rows = [line.split("\t") for line in text.replace("\r\n", "\n")
                .replace("\r", "\n").rstrip("\n").split("\n")]
        start_r = self.rect[0] if r0 is None else r0
        start_c = self.rect[1] if c0 is None else c0
        max_r = len(rows)
        max_c = max((len(r) for r in rows), default=0)
        if max_r == 0 or max_c == 0:
            return 0

        # 行列不够就自动补 —— 像 Excel 一样不丢数据
        while self.model.n_rows < start_r + max_r:
            self.model.insert_row(self.model.n_rows)
        while self.model.n_cols < start_c + max_c:
            self.model.insert_col(self.model.n_cols)

        grid, _, _ = self.model.matrix()
        n = 0
        for i, cols in enumerate(rows):
            for j, value in enumerate(cols):
                g = self.model.cell_at(grid, start_r + i, start_c + j)
                if g is None:
                    continue
                g.set_content(_escape_text(value))
                n += 1
        self.anchor = (start_r, start_c)
        self.focus = (start_r + max_r - 1, start_c + max_c - 1)
        self._flush("细节编辑：粘贴 %d×%d" % (max_r, max_c))
        return n

    def paste_clipboard(self) -> None:
        board = QApplication.clipboard()
        text = board.text()
        if not text:
            app = getattr(self, "_app", None)
            if app:
                app.toast("剪贴板是空的", "warn")
            return
        self.commence_edit()
        self.paste_text(text)

    # ------------------------------------------------------------ 落盘
    def _mutate(self, fn, label: str) -> None:
        """改结构 → 提交历史 → 重绘。"""
        self.commence_edit()
        try:
            fn()
        except Exception as exc:                                     # noqa: BLE001
            app = getattr(self, "_app", None)
            if app:
                app.toast("操作失败：%s" % exc, "warn")
            return
        self._flush(label)

    def _flush(self, label: str) -> None:
        doc, app = self._doc, getattr(self, "_app", None)
        if doc is None or app is None or self.model is None:
            return
        res = app.canvas.table_write(doc, self.table_path, self.model.to_json())
        if isinstance(res, dict) and res.get("path"):
            self.table_path = res["path"]
        app.commit_dom(label)
        self.busy = True
        try:
            self.repaint(keep=True)
            self.sync_canvas()
        finally:
            self.busy = False

    # ------------------------------------------------------------ 对外
    def sync_from_doc(self, doc) -> None:
        if self.model is None or doc is None:
            return
        before = (self.anchor, self.focus)
        self._select_from_doc(doc, keep=False)
        if (self.anchor, self.focus) != before:
            # 画布上换了选中：下格区先落盘再收起 —— 免得接着写到别的格子上
            mgr = self._sbf_mgr()
            if mgr is not None and mgr.keys("detail"):
                mgr.command("close_all", owner="detail")   # cellText 落盘；cellAttr 只是看
            else:
                self.close_lower()
            self.repaint(keep=True)
            self.sync_canvas()

    def state(self) -> Optional[dict]:
        if self.model is None:
            return None
        _, nrows, ncols = self.model.matrix()
        lower_cell = getattr(self, "_lower_cell", None)
        return {
            "hasTable": True, "rows": nrows, "cols": ncols,
            "range": self.range_text(), "anchor": list(self.anchor),
            "focus": list(self.focus), "editing": bool(self.editing),
            "lowerCell": ([lower_cell.r, lower_cell.c]
                          if lower_cell is not None and self.lower_editor() is not None
                          else None),
        }

    def texts(self) -> List[str]:
        return [c.text for c in self.selected_cells()]

    def dump(self) -> List[List[Optional[str]]]:
        if self.model is None:
            return []
        grid, nrows, ncols = self.model.matrix()
        return [[(self.model.cell_at(grid, r, c).text
                  if self.model.cell_at(grid, r, c) else None)
                 for c in range(ncols)] for r in range(nrows)]

    def dump_html(self) -> List[List[Optional[str]]]:
        if self.model is None:
            return []
        grid, nrows, ncols = self.model.matrix()
        return [[(self.model.cell_at(grid, r, c).html
                  if self.model.cell_at(grid, r, c) else None)
                 for c in range(ncols)] for r in range(nrows)]

    def header_of(self) -> str:
        if not self.model:
            return ""
        _, nrows, ncols = self.model.matrix()
        return "%d×%d" % (nrows, ncols)


# ------------------------------------------------------------------ 杂项
def _escape_text(text: str) -> str:
    """纯文本写进单元格时做最小转义（& < >），保留可读性。"""
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _json(value) -> str:
    import json
    return json.dumps(value, ensure_ascii=False)


def _safe_html(widget) -> Optional[str]:
    """读编辑器的内容；对象已经被 Qt 删掉时返回 None（不抛、不崩）。"""
    try:
        return doc_to_html(widget.document())
    except RuntimeError:
        return None
