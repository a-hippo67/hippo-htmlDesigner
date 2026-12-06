# -*- coding: utf-8 -*-
"""画布：QtWebEngine（Chromium）里的渲染 + 点选交互。

分工写在脸上：
  · JS 侧（assets/canvas.js）只干「看得见」的活 —— 渲染、悬浮、选中、DOM 读写
  · Python 侧（本文件）管生命周期、同步取值、以及所有需要落地的决定
两条路：JS → Python 走 QWebChannel 信号；Python → JS 走 runJavaScript。

「同步取值」用一个局部事件循环实现（QDialog.exec 同款）。为了让这个操作安全，
`call()` 带重入闸门：嵌套**太深**就直接放行 None，不再往下叠事件循环。

⚠️ 闸门别卡在「深度 1」。局部事件循环会继续派发 JS 事件 —— 一个 JS 发起的槽
完全可能在别的取值过程中被调到，这时它要的值是取得到的（渲染进程只是回到了
「等我们的下一次调用」）。卡在 1 就会静默丢掉这些调用（踩过：细节编辑的高亮
在右键菜单进来时永远不刷）。所以给一个有限深度，超了才放弃并记日志。
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, List, Optional

from PySide6.QtCore import QEventLoop, QObject, QPoint, Qt, QTimer, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from . import attrview
from . import util
from .scheme import CANVAS_URL, AppSchemeHandler, SCHEME

#: 取值最多允许的嵌套层数。正常交互最多到 2；只是给「JS 回调里又要取值」
#: 这类情况留出余量，再深就说明有环，放弃比继续叠事件循环安全。
MAX_CALL_DEPTH = 4

#: Chromium 拦下内容页脚本时的固定说法。画布 iframe 故意不带 allow-scripts，
#: 所以这条「报错」其实是设计在工作，不能算进「未捕获异常」。
BLOCKED_RX = re.compile(
    r"Blocked script execution|sandboxed and the 'allow-scripts'", re.I)


class CanvasBridge(QObject):
    """JS 侧 `bridge.xxx(...)` 调的就是这里的槽。

    ⚠️ 实测事实（PySide6 6.11 / qwebchannel.js）：
      · QWebChannel 暴露给 JS 的 **信号** 只是个 `{connect, disconnect}` 对象，
        JS 调 `bridge.someSignal(x)` 会报 "not a function" —— 信号只能 Python → JS。
      · JS → Python 必须走 **@Slot**；无参槽、或 result 写成字符串的槽，
        JS 侧看不到（见 tests/spike_engine.py 的 Q3b）。
      所以下面这些 `@Slot` 是 JS 的入口，转发到同名的 xxxEvent 信号给 UI 用。
    """

    # Python 侧内部事件（名字统一带 Event 后缀，避免和槽重名）
    readyEvent = Signal(str)
    docReadyEvent = Signal(str)
    hoverEvent = Signal(str, str)
    selectionEvent = Signal(str, str)
    editTextEvent = Signal(str, str)
    contextMenuEvent = Signal(str, str, int, int)
    logEvent = Signal(str, str, int, str)

    # --------------------------------------------------- JS 入口（名字与
    # assets/canvas.js 里的 bridge.xxx 一字不差，改动要两边同步）
    @Slot(str)
    def ready(self, who):
        self.readyEvent.emit(who)

    @Slot(str)
    def docReady(self, doc_id):
        self.docReadyEvent.emit(doc_id)

    @Slot(str, str)
    def hoverChanged(self, doc_id, payload):
        self.hoverEvent.emit(doc_id, payload)

    @Slot(str, str)
    def selectionChanged(self, doc_id, path_json):
        self.selectionEvent.emit(doc_id, path_json)

    @Slot(str, str)
    def requestEditText(self, doc_id, path_json):
        self.editTextEvent.emit(doc_id, path_json)

    @Slot(str, str, int, int)
    def contextMenu(self, doc_id, path_json, x, y):
        self.contextMenuEvent.emit(doc_id, path_json, int(x), int(y))

    @Slot(str, str, int, str)
    def log(self, level, message, line, src):
        self.logEvent.emit(level, message, int(line), src)


class CanvasPage(QWebEnginePage):
    """抓控制台消息 —— 页面侧的异常不该静悄悄消失。"""

    def __init__(self, profile, bridge: CanvasBridge, parent=None):
        super().__init__(profile, parent)
        self._bridge = bridge

    def javaScriptConsoleMessage(self, level, message, line, src):   # noqa: N802
        self._bridge.logEvent.emit(str(level), str(message), int(line), str(src))


class HoverTip(QFrame):
    """悬浮浮层。

    HTML 版是页面里的一个 div；这里做成**原生窗口** —— 好处是不受 WebEngine
    视口裁剪，也不会被后来渲染的内容盖住，还能用 Qt 的排版能力。
    """

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setObjectName("hoverTip")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        self._head = QLabel(self)
        self._head.setObjectName("htTag")
        self._body = QLabel(self)
        self._body.setObjectName("htBody")
        self._body.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self._head)
        lay.addWidget(self._body)
        self.setStyleSheet(
            "#hoverTip{background:#1f2733;border:1px solid #39465a;border-radius:6px;}"
            "#htTag{color:#bcd2ff;font-weight:700;font-family:Consolas,monospace;}"
            "#htBody{color:#d7dee9;font-family:Consolas,monospace;font-size:12px;}")
        self._data = None

    def show_for(self, data: dict, global_pos: QPoint) -> None:
        self._data = data
        self._head.setText("<%s>" % data.get("tag", "?"))
        # 数据只有一种形状：画布侧 collectProps 收的「来源化」属性
        # （[[名字, 值, 来源], ...]）。渲染统一走 attrview —— 合并、配色、
        # 按浏览器规则去掉同名重复，全在那一处定义。
        body = attrview.rows_html(data.get("props") or [],
                                  max_attr=6, max_css=7,
                                  palette=attrview.SRC_COLOR_TIP,
                                  value_color="#ffe08a", tag_color="#7f8da1")
        self._body.setText(body or "<i>没有属性，也没有匹配到样式规则</i>")
        self.adjustSize()
        # 贴光标右下，越界就翻到左上
        x, y = global_pos.x() + 16, global_pos.y() + 18
        scr = self.screen() or (self.parent().screen() if self.parent() else None)
        if scr is not None:
            rect = scr.availableGeometry()
            if x + self.width() > rect.right() - 8:
                x = global_pos.x() - self.width() - 10
            if y + self.height() > rect.bottom() - 8:
                y = global_pos.y() - self.height() - 10
            x = max(rect.left() + 4, x)
            y = max(rect.top() + 4, y)
        self.move(x, y)
        self.show()

    @property
    def data(self) -> Optional[dict]:
        return self._data

    def hide_tip(self) -> None:
        self._data = None
        self.hide()


class Canvas(QWidget):
    """画布控件：一个 QWebEngineView + 一份包装页 + N 个文档 iframe。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.bridge = CanvasBridge()
        self._profile = QWebEngineProfile(self)          # 无参 = off-the-record，天然隔离
        self._profile.installUrlSchemeHandler(SCHEME, AppSchemeHandler(self))
        self._page = CanvasPage(self._profile, self.bridge, self)
        # 通道必须显式挂上，否则页面里的 window.qt 根本不会出现 ——
        # canvas.js 里的 new QWebChannel(qt.webChannelTransport, ...) 会静默不执行。
        self._channel = QWebChannel(self._page)
        self._channel.registerObject("hd", self.bridge)
        self._page.setWebChannel(self._channel)
        self._view = QWebEngineView(self)
        self._view.setPage(self._page)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._view)

        self.tip = HoverTip(None)

        self._booted = False          # 包装页 + QWebChannel 就绪
        self._loaded = False          # 包装页本身加载完了（JS 已可调用）
        self._queue: List[Callable[[], None]] = []
        self._calls = 0
        self._errors: List[dict] = []
        self._console: List[dict] = []
        self._blocked: List[dict] = []    # 被沙箱拦下的页面脚本（预期行为）
        self._call_log: List[str] = []    # 最近发出的脚本（排错时能对上是哪一句炸的）

        self.bridge.readyEvent.connect(self._on_ready)
        self.bridge.logEvent.connect(self._on_log)
        self._page.loadFinished.connect(self._on_load_finished)

    # ------------------------------------------------------------ 启动
    def start(self) -> None:
        self._view.load(_qurl(CANVAS_URL))

    def _on_load_finished(self, ok: bool) -> None:
        self._loaded = bool(ok)
        if not ok:
            print("[canvas] 包装页加载失败", flush=True)

    def _on_ready(self, who: str) -> None:
        self._booted = True
        queue, self._queue = self._queue, []
        for fn in queue:
            fn()

    def when_ready(self, fn: Callable[[], None]) -> None:
        if self._booted:
            fn()
        else:
            self._queue.append(fn)

    def wait_booted(self, timeout: float = 10.0) -> bool:
        """等包装页加载完 + QWebChannel 就位。返回是否就位。"""
        import time
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self._loaded and self._booted:
                return True
            _pump(40)
        return bool(self._loaded and self._booted)

    def _on_log(self, level: str, message: str, line: int, src: str) -> None:
        rec = {"level": level, "message": message, "line": line, "src": src}
        if BLOCKED_RX.search(message):
            # 不是错误：Chromium 拦下内容页脚本正是设计本身 ——
            # 画布的 iframe 不带 allow-scripts，页面里的 <script> 就该被拦。
            # 单独归到 blocked，免得把「按设计工作」记成「出错了」。
            rec["level"] = "blocked"
            rec["rawLevel"] = level
            self._blocked.append(rec)
            self._console.append(rec)
            return
        self._console.append(rec)
        # 页面侧的「Uncaught」也算我们的 bug，单独留档给测试抓
        if "error" in level.lower() or "Uncaught" in message:
            self._errors.append(rec)

    @property
    def errors(self) -> List[dict]:
        return list(self._errors)

    @property
    def blocked(self) -> List[dict]:
        """被沙箱拦下的页面脚本（预期行为，不算错）。"""
        return list(self._blocked)

    @property
    def console(self) -> List[dict]:
        return list(self._console)

    @property
    def call_log(self) -> List[str]:
        """最近发出过的脚本（从旧到新），排 JS 报错时对照使用。"""
        return list(self._call_log)

    @property
    def in_call(self) -> bool:
        """此刻是不是正处在一次同步取值里（嵌套层数 > 0）。"""
        return self._calls > 0

    # ------------------------------------------------------------ 取值
    def call(self, script: str, timeout: int = 6000) -> Any:
        """同步执行 JS 并取回结果。

        重入闸门：嵌套超过 MAX_CALL_DEPTH 层就不再往下叠事件循环，返回 None，
        调用方按「拿不到」处理（其余情况都照常取值，见文件头的说明）。
        包装页还没就位就先等它 —— 否则「启动即打开文件」那一步会静默丢掉。
        """
        if self._calls >= MAX_CALL_DEPTH:
            print("[canvas] 取值嵌套超过 %d 层，放弃：%s"
                  % (MAX_CALL_DEPTH, script[:80]), flush=True)
            return None
        if not (self._loaded and self._booted) and not self.wait_booted(10.0):
            return None
        self._call_log.append(script)
        if len(self._call_log) > 40:
            self._call_log.pop(0)
        self._calls += 1
        box: dict = {}
        loop = QEventLoop()
        try:
            self._page.runJavaScript(script, 0,
                                     lambda v: (box.update(v=v), loop.quit()))
            guard = QTimer()
            guard.setSingleShot(True)
            guard.timeout.connect(loop.quit)
            guard.start(timeout)
            loop.exec()
        finally:
            self._calls -= 1
        return box.get("v")

    def js(self, script: str) -> None:
        """发射后不管的执行。包装页没就位就先排队 —— 顺序不乱、内容不丢。"""
        if not (self._loaded and self._booted):
            self._queue.append(lambda s=script: self._raw_js(s))
            return
        self._raw_js(script)
    def _raw_js(self, script: str) -> None:
        if not self._loaded:
            return
        self._page.runJavaScript(script, 0)

    def js_call(self, fn: str, *args) -> Any:
        return self.call("%s(%s)" % (fn, ",".join(_arg(a) for a in args)))

    def js_fire(self, fn: str, *args) -> None:
        self.js("%s(%s);" % (fn, ",".join(_arg(a) for a in args)))

    # ------------------------------------------------------------ 文档生命周期
    def mount(self, doc) -> None:
        self.js_fire("HDCanvas.mount", doc.id, doc.name, doc.doctype)
        self.js_fire("HDCanvas.setHtml", doc.id, doc.html)
        self.js_fire("HDCanvas.activate", doc.id)

    def unmount(self, doc) -> None:
        self.unmount_id(doc.id)

    def unmount_id(self, doc_id: str) -> None:
        """按 id 卸载。关标签时 Doc 已经从标签栏拿掉了，只能靠 id。"""
        self.js_fire("HDCanvas.unmount", doc_id)

    def activate(self, doc) -> None:
        self.js_fire("HDCanvas.activate", doc.id if doc else "")

    def set_html(self, doc) -> str:
        """把 doc.html 推给画布（就地替换 DOM）。返回 'inplace' / 'srcdoc'。"""
        r = self.js_call("HDCanvas.setHtml", doc.id, doc.html, doc.doctype)
        return r if isinstance(r, str) else ""

    def reload(self, doc) -> None:
        self.js_fire("HDCanvas.reload", doc.id, doc.html, doc.doctype)

    def is_ready(self, doc) -> bool:
        return self.js_call("HDCanvas.isReady", doc.id) == "1"

    def wait_ready(self, doc, timeout: float = 10.0) -> bool:
        """等画布里的这份文档可交互（异步轮询，不阻塞事件循环太久）。"""
        import time
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.is_ready(doc):
                doc.ready = True
                return True
            _pump(40)
        return False

    # ------------------------------------------------------------ 选中
    def select(self, doc, path) -> None:
        doc.selected_path = path
        self.js_fire("HDCanvas.select", doc.id, _json(path))

    def clear_selection(self, doc) -> None:
        doc.selected_path = None
        self.js_fire("HDCanvas.clearSelection", doc.id)

    def click(self, doc, path) -> None:
        """在元素上派发一次真点击（测试 / 自动化）。走完整事件链：
        JS 监听器 → 选中态 → bridge → Python 的 _on_selection。"""
        self.js_fire("HDCanvas.click", doc.id, _json(path))

    def hover(self, doc, path) -> None:
        self.js_fire("HDCanvas.hover", doc.id, _json(path))

    def unhover(self, doc, path) -> None:
        self.js_fire("HDCanvas.unhover", doc.id, _json(path))

    # ------------------------------------------------------------ DOM 读取
    def serialize(self, doc) -> str:
        v = self.js_call("HDCanvas.serialize", doc.id)
        return v if isinstance(v, str) else doc.html

    def element_count(self, doc) -> int:
        v = self.js_call("HDCanvas.stats", doc.id)
        try:
            return int(json.loads(v).get("elements", 0))
        except (TypeError, ValueError):
            return 0

    def describe(self, doc, path=None) -> str:
        path = doc.selected_path if path is None else path
        if not path:
            return ""
        v = self.js_call("HDCanvas.describe", doc.id, _json(path))
        return v if isinstance(v, str) else ""

    def tag_of(self, doc, path=None) -> str:
        path = doc.selected_path if path is None else path
        if not path:
            return ""
        v = self.js_call("HDCanvas.tagOf", doc.id, _json(path))
        return v if isinstance(v, str) else ""

    def child_count(self, doc, path=None) -> int:
        path = doc.selected_path if path is None else path
        if not path:
            return 0
        v = self.js_call("HDCanvas.childCount", doc.id, _json(path))
        try:
            return int(v)
        except (TypeError, ValueError):
            return 0

    def attrs_of(self, doc, path=None):
        path = doc.selected_path if path is None else path
        if not path:
            return []
        return _loads(self.js_call("HDCanvas.attrsOf", doc.id, _json(path)), [])

    def props_of(self, doc, path=None) -> List[tuple]:
        """属性「三来源」：`[(名字, 值, 来源)]`，来源 ∈ attr / inline / id / class / tag。

        attr = 标签上直接写的（浏览器不当 CSS 用）；其余是 CSS 声明，
        按层叠优先级去过重（内联 > #id > .class > 标签选择器）。
        AE 与悬浮提示都以这一份为准 —— 别再自己拼 attrs + 计算样式。
        """
        path = doc.selected_path if path is None else path
        if not path:
            return []
        raw = _loads(self.js_call("HDCanvas.propsOf", doc.id, _json(path)), [])
        out = []
        for row in raw or []:
            if isinstance(row, (list, tuple)) and len(row) >= 3:
                out.append((str(row[0]), str(row[1]), str(row[2])))
        return out

    def text_of(self, doc, path=None) -> dict:
        path = doc.selected_path if path is None else path
        if not path:
            return {"text": "", "html": ""}
        return _loads(self.js_call("HDCanvas.textOf", doc.id, _json(path)),
                      {"text": "", "html": ""}) or {"text": "", "html": ""}

    def tree(self, doc):
        return _loads(self.js_call("HDCanvas.tree", doc.id), [])

    def count_nodes(self, doc, selector: str) -> int:
        """内容文档里匹配该选择器的元素数（-1 = 选择器非法）。"""
        try:
            return int(self.js_call("HDCanvas.countNodes", doc.id, selector))
        except (TypeError, ValueError):
            return -1

    def computed_style(self, doc, prop: str, path=None) -> str:
        """元素在该文档里算出来的样式值（"0, 0, 255" 这种）。"""
        path = doc.selected_path if path is None else path
        v = self.js_call("HDCanvas.computedStyle", doc.id, _json(path), prop)
        return v if isinstance(v, str) else ""

    def get_global(self, doc, name: str) -> str:
        """读内容文档的全局变量。编辑区脚本被沙箱拦着，正常返回 'undefined'。"""
        v = self.js_call("HDCanvas.getGlobal", doc.id, name)
        return v if isinstance(v, str) else "undefined"

    def head_info(self, doc) -> dict:
        return _loads(self.js_call("HDCanvas.headInfo", doc.id), {}) or {}

    def css_text(self, doc) -> str:
        v = self.js_call("HDCanvas.cssText", doc.id)
        return v if isinstance(v, str) else ""

    def js_text(self, doc) -> dict:
        return _loads(self.js_call("HDCanvas.jsText", doc.id), {}) or {}

    def export_json(self, doc) -> str:
        v = self.js_call("HDCanvas.exportJson", doc.id)
        return v if isinstance(v, str) else "null"

    def table_find(self, doc, path=None):
        path = doc.selected_path if path is None else path
        if not path:
            return None
        return _loads(self.js_call("HDCanvas.findTable", doc.id, _json(path)), None)

    def table_read(self, doc, table_path) -> Optional[dict]:
        return _loads(self.js_call("HDCanvas.tableRead", doc.id, _json(table_path)), None)

    def table_write(self, doc, table_path, model: dict):
        return _loads(self.js_call("HDCanvas.tableWrite", doc.id, _json(table_path),
                                   _json(model)), {}) or {}

    # ------------------------------------------------------------ DOM 写入
    def set_attr(self, doc, name: str, value: str, path=None) -> None:
        path = doc.selected_path if path is None else path
        self.js_fire("HDCanvas.setAttr", doc.id, _json(path), name, value)

    def remove_attr(self, doc, name: str, path=None) -> None:
        path = doc.selected_path if path is None else path
        self.js_fire("HDCanvas.removeAttr", doc.id, _json(path), name)

    def set_text(self, doc, text: str, path=None) -> None:
        path = doc.selected_path if path is None else path
        self.js_fire("HDCanvas.setText", doc.id, _json(path), text)

    def set_inner_html(self, doc, html: str, path=None) -> None:
        path = doc.selected_path if path is None else path
        self.js_fire("HDCanvas.setInnerHtml", doc.id, _json(path), html)

    def delete_el(self, doc, path=None) -> None:
        path = doc.selected_path if path is None else path
        self.js_fire("HDCanvas.deleteEl", doc.id, _json(path))

    def insert_html(self, doc, mode: str, html: str, path=None):
        path = doc.selected_path if path is None else path
        return _loads(self.js_call("HDCanvas.insertHtml", doc.id, _json(path), mode, html),
                      {}) or {}

    def apply_head(self, doc, info: dict) -> None:
        self.js_fire("HDCanvas.applyHead", doc.id, _json(info))

    def set_css_text(self, doc, text: str) -> None:
        self.js_fire("HDCanvas.setCssText", doc.id, text)

    def set_js_text(self, doc, text: str) -> None:
        self.js_fire("HDCanvas.setJsText", doc.id, text)

    def to_table(self, doc, path=None):
        path = doc.selected_path if path is None else path
        return _loads(self.js_call("HDCanvas.toTable", doc.id, _json(path)), {}) or {}

    # ------------------------------------------------------------ 悬浮浮层
    def show_hover(self, data: dict) -> None:
        """把 JS 报上来的画布坐标映射成屏幕坐标，交给原生浮层。"""
        tip = self.tip
        gp = self._view.mapToGlobal(QPoint(int(data.get("x", 0)), int(data.get("y", 0))))
        tip.show_for(data, gp)

    def hide_hover(self) -> None:
        self.tip.hide_tip()


# ------------------------------------------------------------------ 小工具

def _qurl(text: str):
    from PySide6.QtCore import QUrl
    return QUrl(text)


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _arg(value) -> str:
    if isinstance(value, str):
        return _json(value)
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return _json(value)
    return str(value)


def _loads(text, dft):
    if not isinstance(text, str) or not text:
        return dft
    try:
        return json.loads(text)
    except ValueError:
        return dft


def _pump(ms: int) -> None:
    """让事件循环跑一会儿（不阻塞 UI 太久的小等待）。"""
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
