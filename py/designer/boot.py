# -*- coding: utf-8 -*-
"""启动前的固定动作：渲染开关 + 离屏属性 + 自定义 scheme 注册。

**顺序是硬要求**：QWebEngineUrlScheme.registerScheme() 和
QGuiApplication.setAttribute(AA_ShareOpenGLContexts) 都必须在 QApplication
构造之前，否则静默失效（页面照加载，但 QWebChannel 不出现）。
`main.py` 和所有测试都从这里进，保证只有一份启动逻辑。
"""

from __future__ import annotations

import os
import sys
from typing import Optional

from PySide6.QtCore import Qt, QtMsgType, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication

from . import flags as flags_mod
from .scheme import register_scheme

_done = False

#: Qt 自己吐的、和本程序无关的字体噪声。逐条精确匹配，不做通配 ——
#: 目的是「少两句废话」，不是「把 Qt 的嘴堵上」。
#:   · 点数为 -1：Qt 内部拿像素字号当点数用，只是句提示，页面照渲染
#:   · 找不到字体目录：这台机器的 Qt 没打包字体，中文回退到系统字体
_NOISE = (
    "QFont::setPointSize: Point size <= 0",
    "QFontDatabase: Cannot find font directory",
)


def _qt_filter(mode, context, message: str) -> None:
    """只丢掉上面那两条噪声，其余原样打到 stderr（和 Qt 默认格式一致）。

    qFatal 必须继续致命 —— 默认处理器会 abort，我们接了这活就得自己接住，
    否则等于把「致命」降级成「一句日志」。
    """
    for noise in _NOISE:
        if noise in message:
            return
    try:
        sys.stderr.write("%s\n" % message)
        sys.stderr.flush()
    except Exception:                                                    # noqa: BLE001
        pass
    if mode == QtMsgType.QtFatalMsg:
        os.abort()


def quiet_qt(quiet: bool = True) -> None:
    """装 / 拆 Qt 消息过滤器。HD_KEEP_QT_WARNINGS=1 可以让它闭嘴不干活。"""
    if os.environ.get("HD_KEEP_QT_WARNINGS") == "1":
        quiet = False
    qInstallMessageHandler(_qt_filter if quiet else None)


def _locate_webengine() -> None:
    """打包（PyInstaller）后把 QtWebEngine 内核三件套指到解包目录。

    源码运行时 PySide6 靠包位置就能找到 QtWebEngineProcess.exe / 资源 /
    翻译；打包后 PySide6 冻进了 PYZ，``__file__`` 不再是磁盘真路径，
    Qt 退而搜 exe 同级 —— 找不到就「could not find QtWebEngineProcess」。
    源码运行（非 frozen）这函数什么都不做。
    """
    if not getattr(sys, "frozen", False):
        return
    base = getattr(sys, "_MEIPASS", None) \
        or os.path.dirname(os.path.abspath(sys.executable))
    pyside = os.path.join(base, "PySide6")
    if not os.path.isdir(pyside):
        return
    proc = os.path.join(pyside, "QtWebEngineProcess.exe")
    if os.path.isfile(proc):
        os.environ.setdefault("QTWEBENGINEPROCESS_PATH", proc)
    for var, sub in (
            ("QTWEBENGINE_RESOURCES_PATH", "resources"),
            ("QTWEBENGINE_LOCALES_PATH",
             os.path.join("translations", "qtwebengine_locales"))):
        path = os.path.join(pyside, sub)
        if os.path.isdir(path):
            os.environ.setdefault(var, path)


def bootstrap(offscreen: Optional[bool] = None) -> str:
    """就绪环境；返回实际使用的 Chromium 开关串。重复调用是安全的。"""
    global _done
    if _done:
        return os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")

    _locate_webengine()

    if offscreen is None:
        offscreen = (os.environ.get("HD_OFFSCREEN") == "1"
                     or flags_mod.is_headless())
    if offscreen:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    cmd = flags_mod.apply(software=True if offscreen else None)
    QGuiApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    register_scheme()
    quiet_qt(True)
    _done = True
    return cmd


def pump(ms: int = 60) -> None:
    """让事件循环跑一小会儿（等 Chromium 加载、等信号回来）。"""
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def exit_hard(code: int = 0):
    """退出。

    WebEngine 的 DLL 在解释器正常收尾时会踩到 loader lock，直接崩掉
    （而且会把已经拿到的退出码冲成非零）。所以一律硬退。
    """
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(int(code))
