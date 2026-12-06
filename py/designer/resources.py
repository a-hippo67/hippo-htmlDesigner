# -*- coding: utf-8 -*-
"""资源定位：源码运行与打包（PyInstaller）两条路，一个入口。

打包后 assets 会落在解包目录（``sys._MEIPASS``）下的 ``designer/assets/``；
源码运行就是本文件旁边的 ``assets/``。所有资源取用**必须**走这里，
不许在别处自己 ``os.path.dirname(__file__)`` 拼 —— 打包后纯 Python 模块
被冻进 PYZ，``__file__`` 指向的路径上并没有真实文件，直接拼会静默 404
（现象：样式表不加载、画布包装页打不开）。
"""

from __future__ import annotations

import os
import sys


def assets_dir() -> str:
    """assets 目录的绝对路径（源码 / 打包两态都正确）。"""
    root = getattr(sys, "_MEIPASS", None)
    if root:
        return os.path.join(root, "designer", "assets")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


def asset_path(name: str) -> str:
    """assets 目录下某个文件的绝对路径。"""
    return os.path.join(assets_dir(), name)
