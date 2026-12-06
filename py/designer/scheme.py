# -*- coding: utf-8 -*-
"""自定义 scheme（hdx://）—— 给画布包装页一个「正经 origin」。

为什么不用 setHtml：包装页需要一个不透明不了、且能被 srcdoc iframe 继承的
origin。用自定义 scheme 提供包装页，则 hdx:// 就是它的 origin，沙箱 iframe
（allow-same-origin，不给 allow-scripts）继承它 —— 于是父页读得到子文档
DOM，而子文档里的 <script> 被 Chromium 拦下。

三条路由：
    hdx://canvas/app            → 包装页（assets/canvas.html）
    hdx://canvas/canvas.js      → 画布侧交互脚本（assets/canvas.js，改完不用重打包）
    hdx://qwc/qwebchannel.js    → Python ↔ JS 通道，直接从 Qt 资源里取
"""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QBuffer, QByteArray, QFile, QIODevice
from PySide6.QtWebEngineCore import (
    QWebEngineUrlRequestJob,
    QWebEngineUrlScheme,
    QWebEngineUrlSchemeHandler,
)

from .resources import assets_dir

SCHEME = b"hdx"
ASSETS = assets_dir()

_registered = False


def register_scheme() -> None:
    """**必须在 QApplication 之前调用。**"""
    global _registered
    if _registered:
        return
    scheme = QWebEngineUrlScheme(SCHEME)
    scheme.setFlags(QWebEngineUrlScheme.Flag.SecureScheme
                    | QWebEngineUrlScheme.Flag.LocalAccessAllowed
                    | QWebEngineUrlScheme.Flag.CorsEnabled)
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    scheme.setDefaultPort(-1)
    QWebEngineUrlScheme.registerScheme(scheme)
    _registered = True


def qwebchannel_source():
    """qwebchannel.js 是编进 Qt 资源里的，硬盘上没有这个文件。"""
    f = QFile(":/qtwebchannel/qwebchannel.js")
    if not f.open(QIODevice.OpenModeFlag.ReadOnly):
        return None
    return bytes(f.readAll().data()).decode("utf-8")


def _read_asset(name: str):
    path = os.path.join(ASSETS, name)
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


class AppSchemeHandler(QWebEngineUrlSchemeHandler):
    """只服务 canvas / qwc 两个 host。其它一律 404，免得变成一个隐形服务器。"""

    def requestStarted(self, job: QWebEngineUrlRequestJob):  # noqa: N802
        url = job.requestUrl()
        host = url.host()
        path = url.path()
        try:
            if host == "canvas":
                if path in ("/app", "/", ""):
                    return self._reply(job, _read_asset("canvas.html") or "<html></html>",
                                       "text/html; charset=utf-8")
                if path == "/canvas.js":
                    body = _read_asset("canvas.js")
                    if body is None:
                        return job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
                    return self._reply(job, body, "application/javascript; charset=utf-8")
            if host == "qwc" and path == "/qwebchannel.js":
                src = qwebchannel_source()
                if src is None:
                    return job.fail(QWebEngineUrlRequestJob.Error.CustomError)
                return self._reply(job, src, "application/javascript; charset=utf-8")
        except Exception as exc:                                    # noqa: BLE001
            print("[scheme] 处理 %s 出错: %s" % (url.toString(), exc), file=sys.stderr)
        job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)

    @staticmethod
    def _reply(job, text: str, mime: str):
        buf = QBuffer(job)
        buf.setData(QByteArray(text.encode("utf-8")))
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        job.reply(QByteArray(mime.encode()), buf)


CANVAS_URL = "hdx://canvas/app"
PREVIEW_BASE = "hdx://canvas/preview"
