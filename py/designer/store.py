# -*- coding: utf-8 -*-
"""本地配置存取（HTML 版 store.js 的 Python 替代）。

HTML 版用 localStorage；这里用 QSettings —— 落盘位置由 org/app 决定，
面板宽度、窗口几何这类「记住上次」的东西都走这里。
"""

from __future__ import annotations

import json

from PySide6.QtCore import QSettings

from . import APP_NAME, ORG_NAME


class Store:
    def __init__(self, org: str = ORG_NAME, app: str = APP_NAME):
        self._s = QSettings(org, app)

    def get(self, key: str, dft=None):
        raw = self._s.value(key, None)
        if raw is None:
            return dft
        if isinstance(raw, str):
            try:
                return json.loads(raw)
            except ValueError:
                return raw
        return raw

    def set(self, key: str, value) -> None:
        self._s.setValue(key, json.dumps(value, ensure_ascii=False))

    def remove(self, key: str) -> None:
        self._s.remove(key)

    def sync(self) -> None:
        self._s.sync()

    # 便捷：浮点/整数
    def get_float(self, key: str, dft: float) -> float:
        try:
            return float(self.get(key, dft))
        except (TypeError, ValueError):
            return dft
