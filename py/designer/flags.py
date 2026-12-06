# -*- coding: utf-8 -*-
"""渲染开关：有 GPU 走硬件加速，无 GPU / 无头环境自动回退软件渲染。

**必须在 QApplication 之前调用 apply()** —— 顺序错了会静默失效：
页面能加载但全部 ok=False，控制台只有 GPU 报错。
"""

from __future__ import annotations

import os
import sys

#: 软件渲染那一套（无头 / 无 GPU 时用）
SOFTWARE = [
    "--no-sandbox",
    "--disable-gpu",
    "--disable-gpu-compositing",
    "--use-angle=swiftshader",
]

#: 硬件加速时的常规开关
HARDWARE = [
    "--enable-gpu-rasterization",
    "--enable-zero-copy",
]


def is_headless() -> bool:
    """当前是不是无界面环境（测试 / CI）。"""
    plat = os.environ.get("QT_QPA_PLATFORM", "")
    if plat in ("offscreen", "minimal"):
        return True
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        return True
    return False


def build(software: bool = None) -> str:
    if software is None:
        software = is_headless()
    flags = list(SOFTWARE if software else HARDWARE)
    return " ".join(flags)


def apply(software: bool = None) -> str:
    """把开关写进环境变量并返回实际使用的命令行。"""
    value = build(software)
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = value
    return value
