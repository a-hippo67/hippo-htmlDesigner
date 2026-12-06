# -*- coding: utf-8 -*-
"""撤销 / 重做栈 —— 每个文件一份实例（HTML 版 history.js 的 Python 移植）。

快照 = 序列化后的 html 字符串。
"""

from __future__ import annotations

from typing import List, Optional, Tuple


class History:
    def __init__(self, capacity: int = 200):
        self.capacity = capacity
        self.entries: List[str] = []
        self.labels: List[str] = []
        self.index = -1

    # ------------------------------------------------------------ 写入
    def push(self, snapshot: str, label: str = "编辑") -> bool:
        """压入一条新快照；与当前快照相同则忽略。"""
        if self.index >= 0 and self.entries[self.index] == snapshot:
            return False
        # 在历史中间做了新操作 → 砍掉后面的「未来」
        self.entries = self.entries[:self.index + 1]
        self.labels = self.labels[:self.index + 1]
        self.entries.append(snapshot)
        self.labels.append(label or "编辑")
        if len(self.entries) > self.capacity:
            self.entries.pop(0)
            self.labels.pop(0)
        self.index = len(self.entries) - 1
        return True

    # ------------------------------------------------------------ 状态
    def can_undo(self) -> bool:
        return self.index > 0

    def can_redo(self) -> bool:
        return self.index < len(self.entries) - 1

    def current(self) -> Optional[str]:
        return self.entries[self.index] if self.index >= 0 else None

    def current_label(self) -> str:
        return self.labels[self.index] if self.index >= 0 else ""

    def size(self) -> int:
        return len(self.entries)

    def total_bytes(self) -> int:
        from .util import estimate_bytes
        return sum(estimate_bytes(s) for s in self.entries)

    # ------------------------------------------------------------ 前后
    def undo(self) -> Optional[Tuple[str, str]]:
        if not self.can_undo():
            return None
        self.index -= 1
        return self.entries[self.index], self.labels[self.index]

    def redo(self) -> Optional[Tuple[str, str]]:
        if not self.can_redo():
            return None
        self.index += 1
        return self.entries[self.index], self.labels[self.index]

    def clear(self) -> None:
        """清除历史（保留当前状态作为唯一基线）。"""
        cur = self.current()
        self.entries = [] if cur is None else [cur]
        self.labels = ["当前状态"]
        self.index = len(self.entries) - 1
