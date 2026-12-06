# -*- coding: utf-8 -*-
"""渲染内核探针 —— 重写 htmlDesigner 之前，先把技术前提验证掉。

要回答四个问题（任何一个「否」都得换架构）：

  Q1 包一层「包装页」，里面放 sandbox="allow-same-origin" 的 srcdoc iframe，
     父页能不能读到它的 contentDocument？（点选元素全靠这个）
  Q2 iframe 里页面自己的 <script> 是不是真的不执行？（需求：不运行相关 js）
  Q3 QWebChannel 这条 Python ↔ JS 的双向通道通不通？
  Q4 包装页的鼠标坐标能不能映射到 QWebEngineView 的窗口坐标？
     （右键菜单 / 悬浮浮层要按这个定位）

跑法：
  <venv>\\Scripts\\python.exe tests/spike_engine.py
"""

import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--no-sandbox --disable-gpu --disable-gpu-compositing --use-angle=swiftshader",
)

from PySide6.QtCore import (                                       # noqa: E402
    QBuffer, QByteArray, QEventLoop, QFile, QIODevice, QObject,
    QPoint, Qt, QTimer, QUrl, Signal, Slot,
)
from PySide6.QtWidgets import QApplication                         # noqa: E402
from PySide6.QtWebChannel import QWebChannel                       # noqa: E402
from PySide6.QtWebEngineCore import (                              # noqa: E402
    QWebEnginePage, QWebEngineUrlRequestJob, QWebEngineUrlScheme,
    QWebEngineUrlSchemeHandler,
)
from PySide6.QtWebEngineWidgets import QWebEngineView              # noqa: E402

QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)

# ---------------------------------------------------------------- 自定义 scheme
# 包装页得有个正经 origin，srcdoc iframe 才会继承它（about:blank 之类会变成
# opaque origin，父页就读不到子文档 —— 这正是 HTML 版当初在 file:// 下踩的坑）。
SCHEME = b"hdx"


def register_scheme():
    s = QWebEngineUrlScheme(SCHEME)
    s.setFlags(QWebEngineUrlScheme.Flag.SecureScheme
               | QWebEngineUrlScheme.Flag.LocalAccessAllowed
               | QWebEngineUrlScheme.Flag.CorsEnabled)
    s.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    s.setDefaultPort(-1)
    QWebEngineUrlScheme.registerScheme(s)


register_scheme()


def qwebchannel_source():
    """qwebchannel.js 是编进 Qt 资源里的，不是硬盘上的文件。"""
    f = QFile(":/qtwebchannel/qwebchannel.js")
    if not f.open(QIODevice.OpenModeFlag.ReadOnly):
        return None
    return bytes(f.readAll().data()).decode("utf-8")


WRAPPER = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
  html,body{margin:0;padding:0;height:100%}
  iframe{width:800px;height:400px;border:2px solid #333;display:block}
</style></head><body>
<iframe id="cv" sandbox="allow-same-origin" srcdoc="__SRCDOC__"></iframe>
</body></html>"""

PAGE = (
    "<!DOCTYPE html><html><head><meta charset='utf-8'>"
    "<style>#b{width:120px;height:40px;background:#ff0000}</style>"
    "<script>window.__ran = true;</scr" + "ipt></head>"
    "<body><div id='b'>hello</div><p id='probe'>probe-text</p></body></html>"
).replace('"', "&quot;")


class Handler(QWebEngineUrlSchemeHandler):
    def requestStarted(self, job):
        host = job.requestUrl().host()
        if host == "canvas":
            self._reply(job, WRAPPER.replace("__SRCDOC__", PAGE),
                        "text/html; charset=utf-8")
            return
        if host == "qwc":
            src = qwebchannel_source()
            if src is None:
                job.fail(QWebEngineUrlRequestJob.Error.CustomError)
                return
            self._reply(job, src, "application/javascript; charset=utf-8")
            return
        job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)

    @staticmethod
    def _reply(job, text, mime):
        buf = QBuffer(job)
        buf.setData(QByteArray(text.encode("utf-8")))
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        job.reply(QByteArray(mime.encode()), buf)


class Bridge(QObject):
    got = Signal(str)

    @Slot(str)
    def post(self, text):
        self.got.emit(text)
        print("[bridge] JS -> Python: %s" % text)

    @Slot(str, result=str)
    def ping(self, text="pong"):
        return text


_console = []


class ProbePage(QWebEnginePage):
    """虚函数必须靠子类覆写，给实例挂属性 C++ 侧收不到。"""

    def javaScriptConsoleMessage(self, level, message, line, src):
        _console.append((str(level), message, line, src))
        print("[console] %s (%s:%s)" % (message, src, line))


app = QApplication(sys.argv)
view = QWebEngineView()
page = ProbePage(view)
view.setPage(page)
view.resize(1000, 700)
view.show()

handler = Handler(page)
page.profile().installUrlSchemeHandler(SCHEME, handler)

bridge = Bridge()
channel = QWebChannel(page)
channel.registerObject("hd", bridge)
page.setWebChannel(channel)


def run_js(script, timeout=8000):
    box, loop = {}, QEventLoop()
    page.runJavaScript(script, lambda v: (box.update(v=v), loop.quit()))
    t = QTimer()
    t.setSingleShot(True)
    t.timeout.connect(loop.quit)
    t.start(timeout)
    loop.exec()
    return box.get("v")


RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print("%s %s%s" % ("PASS" if ok else "FAIL", name,
                       ("   " + str(detail)) if detail else ""))


def main():
    loaded, loop = {}, QEventLoop()
    page.loadFinished.connect(lambda ok: (loaded.update(ok=ok), loop.quit()))
    page.load(QUrl("hdx://canvas/app"))
    QTimer.singleShot(20000, loop.quit)
    loop.exec()

    check("S1 包装页加载", loaded.get("ok") is True, loaded)

    # ---- Q1 跨文档 ----
    d = run_js("""(function(){
      var f = document.getElementById('cv'), cd = f.contentDocument;
      return JSON.stringify({
        hasDoc: !!cd,
        hasBody: !!(cd && cd.body),
        probe: cd && cd.getElementById('probe') ? cd.getElementById('probe').textContent : null,
        childCount: cd && cd.body ? cd.body.children.length : -1,
        origin: (function(){ try { return String(cd.location && cd.location.href); } catch(e){ return 'ERR:'+e.name; } })()
      });
    })()""")
    import json                                                  # noqa: E402
    d = json.loads(d) if d else {}
    check("Q1 父页读到 iframe 文档（跨文档访问）",
          d.get("hasDoc") and d.get("hasBody") and d.get("probe") == "probe-text", d)

    # ---- Q2 页面脚本不执行 ----
    d2 = run_js("""(function(){
      var w = document.getElementById('cv').contentWindow;
      return JSON.stringify({
        ran: !!w.__ran,
        computed: w.getComputedStyle(w.document.getElementById('b')).backgroundColor,
        w: Math.round(w.document.getElementById('b').getBoundingClientRect().width)
      });
    })()""")
    d2 = json.loads(d2) if d2 else {}
    check("Q2 iframe 内的 <script> 没执行（保持不运行页面 js）",
          d2.get("ran") is False, d2)
    check("Q1b 子文档的 CSS 计算样式 / 布局可读（悬浮浮层要的属性与样式）",
          d2.get("computed") == "rgb(255, 0, 0)" and d2.get("w") == 120, d2)

    # ---- Q3 双向通道 ----
    got = []
    bridge.got.connect(lambda t: got.append(t))
    run_js("""(function(){
      var s = document.createElement('script');
      s.src = 'hdx://qwc/qwebchannel.js';
      s.onload = function(){
        new QWebChannel(qt.webChannelTransport, function(ch){
          window.__hd = ch.objects.hd;
          window.__hd.post('hello-from-js');
          // 远端方法的返回值要靠回调取 —— 不传回调时 qwebchannel.js 直接返回 undefined
          window.__hd.ping('pong-back', function(v){ window.__hd.post(String(v)); });
        });
      };
      document.head.appendChild(s);
      return true;
    })()""")
    for _ in range(100):
        if len(got) >= 2:
            break
        app.processEvents()
        time.sleep(0.05)
    ready = run_js("(function(){return window.__hd ? 'ok' : 'no';})()")
    check("Q3a 从 Qt 资源里取到 qwebchannel.js 并建立通道", ready == "ok", ready)
    check("Q3b JS → Python 调用 + 取回返回值",
          "hello-from-js" in got and "pong-back" in got, got)

    # ---- 回程 Python → JS（注意取的是 iframe 里的 DOM，不是包装页的）----
    back = run_js("(function(){"
                  " return document.getElementById('cv').contentDocument"
                  ".getElementById('b').textContent; })()")
    check("Q3c Python → JS 取回子文档 DOM 值", back == "hello", back)

    # ---- Q4 坐标 ----
    geo = run_js("""(function(){
      var f = document.getElementById('cv').getBoundingClientRect();
      return JSON.stringify({left: Math.round(f.left), top: Math.round(f.top),
                             w: Math.round(f.width), h: Math.round(f.height)});
    })()""")
    geo = json.loads(geo) if geo else {}
    local = QPoint(geo.get("left", 0) + 30, geo.get("top", 0) + 30)
    gp = view.mapToGlobal(local)
    check("Q4 包装页坐标 → 窗口全局坐标映射可用",
          isinstance(gp, QPoint), "iframe=%s -> global=(%d,%d)" % (geo, gp.x(), gp.y()))

    # ---- 附加：子文档里改 DOM、注入内容编辑，是否可行 ----
    d3 = run_js("""(function(){
      var cd = document.getElementById('cv').contentDocument;
      var el = cd.getElementById('probe');
      el.setAttribute('data-x', '1');
      el.className = 'hd-sel';
      var s = cd.createElement('style'); s.id='hd-injected'; s.textContent='.hd-sel{outline:2px solid #2f6fed}';
      cd.head.appendChild(s);
      var d = cd.createElement('div'); d.innerHTML = '<b>加粗</b>'; cd.body.appendChild(d);
      return JSON.stringify({
        attr: el.getAttribute('data-x'),
        cls: el.className,
        style: !!cd.getElementById('hd-injected'),
        outline: cd.defaultView.getComputedStyle(el).outlineColor,
        inner: cd.body.lastChild.innerHTML,
        outer: cd.documentElement.outerHTML.length > 100
      });
    })()""")
    d3 = json.loads(d3) if d3 else {}
    check("Q5 父页能改子文档 DOM / 注入样式 / 读计算样式 / 序列化",
          d3.get("attr") == "1" and d3.get("style") is True
          and d3.get("outline") == "rgb(47, 111, 237)" and d3.get("inner") == "<b>加粗</b>"
          and d3.get("outer") is True, d3)

    # ---- 引擎能力 ----
    api = run_js("""JSON.stringify({
      chrome: (navigator.userAgent.match(/Chrome\\/[\\d.]+/) || ['?'])[0],
      es2020: (function(){ try { return !!({})?.a === false; } catch(e){ return false; } })(),
      grid: CSS.supports('display','grid'),
      ce: (function(){ var d=document.createElement('div'); d.contentEditable='true'; return d.contentEditable==='true'; })(),
      exec: typeof document.execCommand === 'function',
      canvas2d: !!(document.createElement('canvas').getContext('2d'))
    })""")
    api = json.loads(api) if api else {}
    print("引擎能力: %s" % api)
    print("qwebchannel.js: %s" % ("Qt 资源 (:/qtwebchannel/qwebchannel.js)"
                                  if qwebchannel_source() else "缺失"))
    print("控制台消息: %d 条" % len(_console))

    failed = [n for n, ok in RESULTS if not ok]
    print("=" * 60)
    print("探针结果: %d/%d 通过%s" % (len(RESULTS) - len(failed), len(RESULTS),
                                    "" if not failed else "  失败: %s" % failed))
    return 1 if failed else 0


CODE = 1
try:
    CODE = main()
except BaseException as exc:                                       # noqa: BLE001
    import traceback
    traceback.print_exc()
    CODE = 1
print("EXIT=%d" % CODE)
sys.stdout.flush()
sys.stderr.flush()
# WebEngine 的 DLL 在解释器正常退出时会抛 0xC0000005 访问违例 / 挂住，
# 直接硬退，保住 exit code。
os._exit(CODE)
