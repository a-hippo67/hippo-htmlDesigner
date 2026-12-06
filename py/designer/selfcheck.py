# -*- coding: utf-8 -*-
"""打包自检：``designer.exe --selfcheck <报告.json>``（源码下也能跑）。

给打包产物一条**能出证据**的验货路。offscreen 起完整主窗口 → 开一个
临时 html → 等 docReady（scheme handler + canvas.html + canvas.js +
QWebChannel 全链路通了它才会来）→ 把结论写成 JSON，退出码 0 = 全过。

窗口版 exe 没有控制台（sys.stdout/stderr 是 None），所以一切结论
只走「落盘的 JSON 报告 + 退出码」，print 一律 try 包住。

    python main.py --selfcheck report.json
    code=final/designer.exe --selfcheck D:/tmp/report.json
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time

#: 自检文档：带标题、正文、表格（覆盖画布渲染的最小面）。
_DEMO = (
    "<!DOCTYPE html>\n<html>\n<head>\n<meta charset=\"utf-8\">\n"
    "<title>selfcheck</title>\n</head>\n<body>\n"
    "<h1>selfcheck</h1>\n<p>你好，打包。</p>\n"
    "<table><tr><td>1</td><td>2</td></tr></table>\n"
    "</body>\n</html>\n"
)

#: 等 docReady 的上限（秒）。冷启动解压慢的机器也要够用。
_TIMEOUT = 30.0


def _emit(text: str) -> None:
    """窗口版 exe 没有 stdout，别让它炸。"""
    try:
        out = getattr(sys, "stdout", None)
        if out is not None:
            out.write(text + "\n")
            out.flush()
    except Exception:                                                    # noqa: BLE001
        pass


def run(report_path: str) -> int:
    from . import boot
    boot.bootstrap(offscreen=True)

    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication

    from . import APP_NAME, APP_TITLE, ORG_NAME, __version__
    from .resources import asset_path
    from .shell import MainWindow

    app = QApplication(["designer", "--selfcheck"])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_TITLE)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationVersion(__version__)

    # ---- 1. 样式表（打包最容易静默 404 的资源）----
    checks = {}
    qss = asset_path("app.qss")
    checks["qss_exists"] = os.path.isfile(qss)
    if checks["qss_exists"]:
        with open(qss, "r", encoding="utf-8") as fh:
            app.setStyleSheet(fh.read())
    checks["qss_applied"] = bool(app.styleSheet().strip())

    # ---- 2. 画布包装页 + 交互脚本（scheme handler 的两份资产）----
    for name in ("canvas.html", "canvas.js"):
        checks["asset_" + name.replace(".", "_")] = os.path.isfile(asset_path(name))

    # ---- 3. 开文档、等 docReady（QWebChannel 全链路）----
    tmpdir = tempfile.mkdtemp(prefix="hd_selfcheck_")
    html_path = os.path.join(tmpdir, "selfcheck.html")
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(_DEMO)

    win = MainWindow()
    doc = win.open_path(html_path)
    checks["doc_opened"] = doc is not None

    state = {"ready": False, "console_errors": []}
    win.canvas.bridge.docReadyEvent.connect(
        lambda *_: state.__setitem__("ready", True))
    win.canvas.bridge.logEvent.connect(
        lambda lvl, msg, line, src:
        state["console_errors"].append(str(msg)) if str(lvl) == "3" else None)

    deadline = time.monotonic() + _TIMEOUT
    loop = QEventLoop()

    def _tick() -> None:
        if state["ready"] or state["console_errors"] or time.monotonic() > deadline:
            loop.quit()

    timer = QTimer()
    timer.setInterval(100)
    timer.timeout.connect(_tick)
    timer.start()
    loop.exec()
    timer.stop()

    checks["canvas_ready"] = state["ready"]
    checks["canvas_errors"] = state["console_errors"][:10]

    ok = (checks["qss_exists"] and checks["qss_applied"]
          and checks["asset_canvas_html"] and checks["asset_canvas_js"]
          and checks["doc_opened"] and checks["canvas_ready"]
          and not checks["canvas_errors"])

    report = {
        "ok": bool(ok),
        "version": __version__,
        "frozen": bool(getattr(sys, "frozen", False)),
        "checks": checks,
    }
    try:
        with open(report_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    except OSError:
        ok = False
    _emit(json.dumps(report, ensure_ascii=False))

    boot.exit_hard(0 if ok else 1)
    return 1 if not ok else 0                                    # pragma: no cover
