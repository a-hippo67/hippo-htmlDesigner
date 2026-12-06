# -*- coding: utf-8 -*-
"""
htmlDesigner 无头回归测试
=========================
用 QtWebEngine（就是 Chromium）真加载 index.html，真派发鼠标事件，真读 DOM 断言。
不是"打开了窗口就算过"——每一条都取回可证伪的数据。

跑法：
  <venv>\\Scripts\\python.exe tests/headless_test.py
"""
import os
import sys
import json
import time
import functools
import threading
import http.server
import socketserver

# ---- 无头渲染：必须在 QApplication 之前 ----
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    # 刻意**不加** --allow-file-access-from-files：真实浏览器没有这个旗标，
    # 测试环境必须和用户环境一致，否则等于自己骗自己。
    "--no-sandbox --disable-gpu --disable-gpu-compositing --use-angle=swiftshader",
)

from PySide6.QtCore import Qt, QUrl, QEventLoop, QTimer          # noqa: E402
from PySide6.QtWidgets import QApplication                       # noqa: E402
from PySide6.QtWebEngineCore import QWebEnginePage               # noqa: E402
from PySide6.QtWebEngineWidgets import QWebEngineView            # noqa: E402

QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "index.html")
TMP = os.path.join(ROOT, "temporary")
os.makedirs(TMP, exist_ok=True)
LOGPATH = os.path.join(TMP, "headless_test.log")

# 起本地 HTTP 服务来跑测试。
# 为什么不用 file://：sandbox 的预览 iframe 在 file:// 下是 opaque origin，
# 父页面读不到它的内部状态，验证不了「预览真的执行了 js」。
_handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=ROOT)
_httpd = socketserver.TCPServer(("127.0.0.1", 0), _handler)
PORT = _httpd.server_address[1]
threading.Thread(target=_httpd.serve_forever, daemon=True).start()
BASE_URL = "http://127.0.0.1:%d" % PORT

_logf = open(LOGPATH, "w", encoding="utf-8")     # 自己写文件，别走 shell 管道（编码必乱）


def log(msg):
    _logf.write(msg + "\n")
    _logf.flush()


RESULTS = []
_console_seen = [0]


def check(name, ok, detail=""):
    """断言 + 顺便把「这一步期间到达的控制台消息」认领下来（否则异步消息会错位归因）"""
    time.sleep(0.12)
    app.processEvents()
    fresh = page.console[_console_seen[0]:]
    _console_seen[0] = len(page.console)

    RESULTS.append((name, bool(ok), detail))
    line = ("PASS  " if ok else "FAIL  ") + name + (("   " + str(detail)) if detail else "")
    if fresh:
        line += "   ⟵ 期间 %d 条控制台消息" % len(fresh)
    print(line)
    log(line)
    for c in fresh:
        extra = "      [during %s] %s  @%s:%s" % (
            name, one_line(c["msg"]), str(c["src"] or "?").split("/")[-1], c["line"])
        print(extra)
        log(extra)


def info(name, detail=""):
    line = "INFO  " + name + (("   " + str(detail)) if detail else "")
    print(line)
    log(line)


# ======================================================================
# WebEngine 外壳
# ======================================================================
class TestPage(QWebEnginePage):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.console = []

    def javaScriptConsoleMessage(self, level, message, lineNumber, sourceID):
        self.console.append({"level": str(level), "msg": message, "line": lineNumber, "src": sourceID})
        log("      [console] %s  (%s:%s)" % (message, sourceID, lineNumber))


def one_line(msg, limit=400):
    """控制台消息压成一行：多行（例如 Error.stack）用 ` | ` 接起来，别让断言详情只剩第一行"""
    s = " | ".join(str(msg).splitlines())
    return s if len(s) <= limit else s[:limit] + "…"


app = QApplication(sys.argv)
view = QWebEngineView()
page = TestPage(view)
view.setPage(page)
view.resize(1440, 900)
view.show()


def run_js(script, timeout=8000):
    box = {}
    loop = QEventLoop()

    def cb(v):
        box["v"] = v
        loop.quit()

    page.runJavaScript(script, cb)
    t = QTimer()
    t.setSingleShot(True)
    t.timeout.connect(loop.quit)
    t.start(timeout)
    loop.exec()
    return box.get("v")


def jsj(script, timeout=8000):
    """执行 JS 并解析 JSON 结果"""
    v = run_js(script, timeout)
    if v is None:
        return {}
    try:
        return json.loads(v)
    except Exception:
        return {"_raw": v}


def wait_until(expr, timeout=5000, label=""):
    t0 = time.time()
    while (time.time() - t0) * 1000 < timeout:
        if run_js("!!(" + expr + ")", timeout=3000) is True:
            return True
        time.sleep(0.04)
    log("      [wait timeout] %s" % (label or expr))
    return False


# ======================================================================
# 开跑
# ======================================================================
log("=" * 68)
log("htmlDesigner headless regression  @ %s" % time.strftime("%Y-%m-%d %H:%M:%S"))
log("=" * 68)

loaded = {}
loop = QEventLoop()
page.loadFinished.connect(lambda ok: (loaded.update(ok=ok), loop.quit()))
page.load(QUrl(BASE_URL + "/index.html"))
QTimer.singleShot(20000, loop.quit)
loop.exec()

check("T00 加载 index.html", loaded.get("ok") is True,
      "ok=%s  url=%s" % (loaded.get("ok"), BASE_URL))
if not loaded.get("ok"):
    log("加载失败，后面的测试没有意义。")
    _logf.close()
    sys.stdout.flush()
    os._exit(1)

# 装个未捕获异常收集器（后面 T22 要拿堆栈定位）
run_js("""(function(){
  window.__errs = [];
  window.addEventListener('error', function (e) {
    window.__errs.push({msg: e.message, line: e.lineno, col: e.colno,
                        stack: (e.error && e.error.stack) || ''});
  });
  return 1;
})()""")

# 清掉会跨轮次泄漏的偏好（上次跑留下的档位会让本轮默认值断言红掉）
run_js("HD.store.del('suggestMode'); 1")

# ---------------------------------------------------------------- T01 初始态
d = jsj("""JSON.stringify({
  title: document.title,
  menus: document.querySelectorAll('.menu-btn').length,
  menuLabels: Array.from(document.querySelectorAll('.menu-btn')).map(function(b){return b.textContent;}).join('/'),
  welcomeVisible: !document.getElementById('welcome').hidden,
  rightHidden: document.getElementById('rightPanel').hidden,
  tabs: document.querySelectorAll('.tab').length,
  globals: ['HD','HD.app','HD.Tabs','HD.Panel','HD.Menubar','HD.KEYWORDS'].filter(function(k){
      return !k.split('.').reduce(function(o,p){return o&&o[p];}, window); }).join(','),
  viewport: document.documentElement.clientWidth + 'x' + document.documentElement.clientHeight
})""")
check("T01 初始化：菜单/欢迎页/右栏隐藏", d.get("menus") == 5 and d.get("welcomeVisible") is True
      and d.get("rightHidden") is True and d.get("tabs") == 0 and d.get("globals") == "",
      "menus=%s welcome=%s rightHidden=%s tabs=%s 缺失全局=%s viewport=%s"
      % (d.get("menus"), d.get("welcomeVisible"), d.get("rightHidden"), d.get("tabs"),
         d.get("globals") or "无", d.get("viewport")))
check("T01b 菜单五项齐全（前四项 + 动态的「SBF」）",
      d.get("menuLabels") == "文件/编辑/常规代码/帮助/SBF", d.get("menuLabels"))

js_errors_at_start = [c for c in page.console if "JS" in c["level"] or "Error" in c["level"]]
check("T01c 启动无 JS 报错", len(js_errors_at_start) == 0,
      "%d 条" % len(js_errors_at_start))

# ---------------------------------------------------------------- T02 新建文档
jsj("document.getElementById('btnNew').click(); 1")
ok = wait_until("(function(){var d=HD.app.activeDoc();return d&&d.contentDoc()&&d.contentDoc().querySelector('h1');})()",
                6000, "新建文档 & iframe 渲染")
d = jsj("""JSON.stringify({
  tabs: document.querySelectorAll('.tab').length,
  name: document.querySelector('.tab .tab-name') ? document.querySelector('.tab .tab-name').textContent : '',
  frames: document.querySelectorAll('#canvasWrap iframe').length,
  welcomeHidden: document.getElementById('welcome').hidden,
  h1: HD.app.activeDoc().contentDoc().querySelector('h1').textContent,
  sandbox: document.querySelector('#canvasWrap iframe').getAttribute('sandbox'),
  iframeWritable: (function(){try{return !!HD.app.activeDoc().contentDoc().body;}catch(e){return 'ERR:'+e.message;}})()
})""")
check("T02 新建 → 标签/画布/欢迎页切换", ok and d.get("tabs") == 1 and d.get("frames") == 1
      and d.get("welcomeHidden") is True and d.get("h1") == "新页面",
      "tabs=%s frames=%s h1=%s" % (d.get("tabs"), d.get("frames"), d.get("h1")))
check("T02b iframe 禁脚本且父页可访问其 DOM（跨文档访问是通的）",
      d.get("sandbox") == "allow-same-origin" and d.get("iframeWritable") is True,
      "sandbox=%s contentDoc.body=%s" % (d.get("sandbox"), d.get("iframeWritable")))

# ---------------------------------------------------------------- T03 悬浮
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), h1=cd.querySelector('h1');
  h1.setAttribute('data-probe','p1');
  h1.dispatchEvent(new MouseEvent('mouseover',{bubbles:true,clientX:60,clientY:60}));
  var tip=document.getElementById('hoverTip');
  return JSON.stringify({
    hover: h1.classList.contains('hd-hover'),
    tipShown: !tip.hidden,
    tipHasAttr: tip.textContent.indexOf('data-probe') >= 0,
    tipHasTag: tip.textContent.indexOf('<h1>') >= 0
  });
})()""")
check("T03 悬浮：元素高亮 + 属性/样式浮层", d.get("hover") and d.get("tipShown")
      and d.get("tipHasAttr") and d.get("tipHasTag"),
      "hover=%s tip=%s 含属性名=%s 含标签=%s" % (d.get("hover"), d.get("tipShown"),
                                              d.get("tipHasAttr"), d.get("tipHasTag")))

# ---------------------------------------------------------------- T04 点击选中
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), h1=cd.querySelector('h1');
  h1.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,clientX:60,clientY:60}));
  var selCount = cd.querySelectorAll('.hd-sel').length;
  return JSON.stringify({
    sel: h1.classList.contains('hd-sel'),
    selCount: selCount,
    status: document.getElementById('status').textContent,
    path: JSON.stringify(doc.selectedPath)
  });
})()""")
check("T04 点击选中：唯一蓝框 + 状态栏跟随", d.get("sel") is True and d.get("selCount") == 1
      and "选中" in (d.get("status") or ""),
      "sel=%s 蓝框数=%s status=%s" % (d.get("sel"), d.get("selCount"), d.get("status")))

# 选中第二个元素后，第一个自动取消
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  var p = cd.querySelector('p');
  p.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,clientX:60,clientY:120}));
  return JSON.stringify({
    selCount: cd.querySelectorAll('.hd-sel').length,
    isH1: cd.querySelector('h1').classList.contains('hd-sel'),
    isP: p.classList.contains('hd-sel')
  });
})()""")
check("T04b 单选互斥：选新元素自动取消旧的",
      d.get("selCount") == 1 and d.get("isH1") is False and d.get("isP") is True,
      "蓝框数=%s h1=%s p=%s" % (d.get("selCount"), d.get("isH1"), d.get("isP")))

# 点空白 → 不取消选中（关注点 1）
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  cd.body.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,clientX:5,clientY:5}));
  return JSON.stringify({ stillSelected: !!doc.getSelected(),
                          selCount: cd.querySelectorAll('.hd-sel').length });
})()""")
check("T04c 点空白不取消已选中元素（关注点 1）",
      d.get("stillSelected") is True and d.get("selCount") == 1,
      "stillSelected=%s" % d.get("stillSelected"))

# 再点同一元素 → 进文本编辑面板
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), p=cd.querySelector('p');
  p.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,clientX:60,clientY:120}));
  return JSON.stringify({ panel: HD.Panel.current(),
                          rpVisible: !document.getElementById('rightPanel').hidden,
                          title: document.getElementById('rpTitle').textContent });
})()""")
check("T04d 再点同一元素 → 打开编辑文本", d.get("panel") == "text" and d.get("rpVisible") is True,
      "panel=%s title=%s" % (d.get("panel"), d.get("title")))

# ---------------------------------------------------------------- T05 属性面板
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  var h1 = cd.querySelector('h1');
  doc.select(HD.pathOf(h1, cd.documentElement));
  HD.Panel.open('attrs');
  var rows = Array.from(document.querySelectorAll('#rpBody .attr-row'));
  return JSON.stringify({
    rows: rows.length,
    keys: rows.map(function(r){return r.dataset.key;}).join(','),
    width: document.getElementById('rightPanel').style.flexBasis
  });
})()""")
check("T05 属性面板：列出属性 + 文本内容行", d.get("rows") >= 2
      and "data-probe" in (d.get("keys") or "") and "文本内容" in (d.get("keys") or ""),
      "rows=%s keys=%s" % (d.get("rows"), d.get("keys")))
check("T05b 右栏默认宽度 40%", d.get("width") == "40%", d.get("width"))

# 点一下选中（蓝标）→ 再点一下进入编辑 → 改值 → 回车提交
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  function row(){ return document.querySelector('#rpBody .attr-row[data-key="data-probe"]'); }
  row().click();                                  // 第一次：选中
  var activeAfterFirst = row().classList.contains('is-active');
  row().click();                                  // 第二次：进入编辑
  var inp = document.querySelector('#rpBody .attr-row[data-key="data-probe"] .attr-input');
  var editable = !!inp;
  if (inp) {
    inp.value = 'p2';
    inp.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  }
  return JSON.stringify({ activeAfterFirst: activeAfterFirst, editable: editable });
})()""")
wait_until("(function(){var d=HD.app.activeDoc();return d.contentDoc().querySelector('h1').getAttribute('data-probe')==='p2';})()",
           4000, "属性改值回写")
d2 = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  return JSON.stringify({
    value: cd.querySelector('h1').getAttribute('data-probe'),
    historyIndex: doc.history.index,
    historySize: doc.history.size(),
    lastLabel: doc.history.currentLabel()
  });
})()""")
check("T05c 点选→再点编辑→Enter 提交，写回文档并进历史",
      d.get("activeAfterFirst") is True and d.get("editable") is True
      and d2.get("value") == "p2" and d2.get("historySize") >= 2,
      "选中=%s 可编辑=%s 新值=%s 历史=%s条/%s"
      % (d.get("activeAfterFirst"), d.get("editable"), d2.get("value"),
         d2.get("historySize"), d2.get("lastLabel")))

# ---------------------------------------------------------------- T06 撤销 / 重做
d = jsj("""(function(){
  var doc=HD.app.activeDoc();
  doc.undo();
  return JSON.stringify({ idx: doc.history.index });
})()""")
wait_until("(function(){var d=HD.app.activeDoc();var cd=d.contentDoc();"
           "var h=cd&&cd.querySelector('h1');return h&&h.getAttribute('data-probe')===null;})()",
           4000, "撤销生效")
d = jsj("""(function(){
  var cd = HD.app.activeDoc().contentDoc();
  var h = cd.querySelector('h1');
  return JSON.stringify({ afterUndo: h ? h.getAttribute('data-probe') : '(还没渲染)' });
})()""")
d2 = jsj("""(function(){
  var doc=HD.app.activeDoc();
  doc.redo();
  return JSON.stringify({ idx: doc.history.index });
})()""")
wait_until("(function(){var d=HD.app.activeDoc();var cd=d.contentDoc();"
           "var h=cd&&cd.querySelector('h1');return h&&h.getAttribute('data-probe')==='p2';})()",
           4000, "重做生效")
d3 = jsj("""(function(){
  var cd = HD.app.activeDoc().contentDoc();
  var h = cd.querySelector('h1');
  return JSON.stringify({ afterRedo: h ? h.getAttribute('data-probe') : '(还没渲染)' });
})()""")
check("T06 撤销 / 重做恢复到正确状态",
      d.get("afterUndo") is None and d3.get("afterRedo") == "p2",
      "撤销后=%s 重做后=%s" % (d.get("afterUndo"), d3.get("afterRedo")))

# 就地替换的硬证据：撤销/重做期间 iframe 一次都没重载
d = jsj("""(function(){
  var doc = HD.app.activeDoc();
  var f = document.querySelector('#canvasWrap iframe');
  var before = doc.contentDoc();
  f.__loads = 0;
  f.addEventListener('load', function () { f.__loads = (f.__loads || 0) + 1; });
  doc.undo();
  doc.redo();
  return JSON.stringify({ sameDocumentObject: doc.contentDoc() === before });
})()""")
time.sleep(0.4)
d2 = jsj("""(function(){
  var f = document.querySelector('#canvasWrap iframe');
  var cd = HD.app.activeDoc().contentDoc();
  var h = cd.querySelector('h1');
  return JSON.stringify({ loads: f.__loads || 0, value: h ? h.getAttribute('data-probe') : null });
})()""")
check("T06b 撤销/重做走就地替换：iframe 零重载、内容正确",
      d.get("sameDocumentObject") is True and d2.get("loads") == 0 and d2.get("value") == "p2",
      "同一 document=%s 重载次数=%s 还原值=%s"
      % (d.get("sameDocumentObject"), d2.get("loads"), d2.get("value")))

# ---------------------------------------------------------------- T07 序列化干净
d = jsj("""(function(){
  var h = HD.app.activeDoc().serialize();
  return JSON.stringify({
    hasInjected: h.indexOf('hd-injected') >= 0,
    hasHdSel: h.indexOf('hd-sel') >= 0,
    hasHover: h.indexOf('hd-hover') >= 0,
    doctype: h.slice(0, 15),
    hasH1: h.indexOf('<h1') >= 0,
    len: h.length
  });
})()""")
check("T07 序列化：剔除注入样式与临时类，保留 doctype",
      d.get("hasInjected") is False and d.get("hasHdSel") is False and d.get("hasHover") is False
      and (d.get("doctype") or "").lower().startswith("<!doctype") and d.get("hasH1") is True,
      "注入残留=%s/%s/%s doctype=%s len=%s"
      % (d.get("hasInjected"), d.get("hasHdSel"), d.get("hasHover"), d.get("doctype"), d.get("len")))

# ---------------------------------------------------------------- T08 元素树
d = jsj("""(function(){
  HD.Panel.open('tree');
  var rows = document.querySelectorAll('#rpBody .tree-row');
  var before = rows.length;
  rows[0].dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));
  var zone = document.getElementById('sbfZone');
  var slot = document.querySelector('#sbfSlot0 .sbf-slot-body');
  return JSON.stringify({
    rows: before,
    defaultCollapsed: document.querySelector('#rpBody .tree-kids').hidden,
    zoneShown: !zone.hidden,
    zoneKey: HD.SBF.current(),
    bottomAttrRows: slot ? slot.querySelectorAll('.attr-row, .av-row').length : 0,
    hasKill: !!document.querySelector('#sbfSlot0 .sbf-kill')
  });
})()""")
check("T08 元素树：渲染 + 默认不展开 + 右键把下格区拉出来（SBF「属性」）",
      d.get("rows", 0) > 2 and d.get("defaultCollapsed") is True
      and d.get("zoneShown") is True and d.get("zoneKey") == "attrs"
      and d.get("bottomAttrRows", 0) > 0 and d.get("hasKill") is True,
      "行数=%s 默认收起=%s 下格区=%s 目标=%s 下格属性=%s"
      % (d.get("rows"), d.get("defaultCollapsed"), d.get("zoneShown"),
         d.get("zoneKey"), d.get("bottomAttrRows")))

# 左键点树 → 编辑区蓝框
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  var rows = document.querySelectorAll('#rpBody .tree-row');
  var target = rows[rows.length-1];       // 展开 body 里的某个叶子
  target.click();
  HD.SBF.closeAll();                      // 收掉下格区，别把状态带进后面的用例
  return JSON.stringify({
    blueFrames: cd.querySelectorAll('.hd-sel').length,
    selectedText: doc.getSelected() ? doc.getSelected().tagName.toLowerCase() : ''
  });
})()""")
check("T08b 树左键 → 编辑区立即蓝框", d.get("blueFrames") == 1 and d.get("selectedText") == "p",
      "蓝框=%s 选中=%s" % (d.get("blueFrames"), d.get("selectedText")))

# ---------------------------------------------------------------- T09 代码面板保存
d = jsj("""(function(){
  HD.Panel.open('code');
  var ta = document.querySelector('#rpBody .code-area');
  var had = ta.value.length;
  ta.value = '<!DOCTYPE html>\\n<html><head><meta charset="utf-8"><title>改过的</title></head>'
           + '<body><h1 id="only">唯一标题</h1></body></html>';
  ta.dispatchEvent(new Event('input',{bubbles:true}));
  var saveBtn = document.getElementById('rpSave');
  var dirtyShown = saveBtn.hidden === false && saveBtn.classList.contains('is-dirty');
  saveBtn.click();
  return JSON.stringify({ had: had, dirtyShown: dirtyShown });
})()""")
wait_until("(function(){var d=HD.app.activeDoc();return d.contentDoc()&&d.contentDoc().querySelector('#only');})()",
           5000, "代码保存后重渲染")
d2 = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  return JSON.stringify({
    title: cd.title,
    hasOnly: !!cd.querySelector('#only'),
    tabsKeep: doc.history.size(),
    codeIsClean: doc.serialize().indexOf('hd-injected') < 0
  });
})()""")
check("T09 编辑代码 → 保存 → 重新渲染", d.get("dirtyShown") is True and d2.get("hasOnly") is True
      and d2.get("title") == "改过的" and d2.get("codeIsClean") is True,
      "脏标记=%s h1#only=%s title=%s 历史=%s条"
      % (d.get("dirtyShown"), d2.get("hasOnly"), d2.get("title"), d2.get("tabsKeep")))

# ---------------------------------------------------------------- T10 关键词插入
d = jsj("""(function(){
  HD.Panel.open('code');
  var ed = HD.Panel.getEditor('code');
  var before = ed.getValue().length;
  HD.app.insertToCodePanel('html', '<a href="$">链接</a>');
  var after = ed.getValue();
  return JSON.stringify({ grew: after.length > before, hasAnchor: after.indexOf('<a href="">') >= 0
                          || after.indexOf('<a href="') >= 0 });
})()""")
check("T10 关键词库 → 插入到代码面板光标处", d.get("grew") is True,
      "变长了=%s 含片段=%s" % (d.get("grew"), d.get("hasAnchor")))

# 手册抽屉 + 建议下拉
d = jsj("""(function(){
  var chip = document.querySelector('#rpBody .chip');
  chip.click();
  var manual = document.querySelector('#rpBody .manual');
  var items = document.querySelectorAll('#rpBody .manual-item').length;
  var ta = document.querySelector('#rpBody .code-area');
  ta.value = '<di';
  ta.selectionStart = ta.selectionEnd = 3;
  ta.dispatchEvent(new Event('input',{bubbles:true}));
  var sug = document.querySelector('#rpBody .suggest');
  var sugCount = document.querySelectorAll('#rpBody .sug-item').length;
  var sugShownBefore = !sug.hidden;                 // 必须在按键之前读
  var firstKw = document.querySelector('#rpBody .sug-item .sug-k').textContent;
  // 这一条候选「应该插进去什么」——从词条库按同一个查询取，别在测试里写死模板
  var hit = HD.searchKeywords('html', '<di')[0];
  var expect = hit.ins.replace('$', '');
  ta.dispatchEvent(new KeyboardEvent('keydown',{key:'1',bubbles:true}));
  return JSON.stringify({
    manualOpen: !manual.hidden, manualItems: items,
    sugShown: sugShownBefore, sugCount: sugCount,
    firstKw: firstKw, expect: expect, afterPick: ta.value
  });
})()""")
check("T10b 手册抽屉 + 输入 1~9 选词（1 号候选 = <div>，按 1 把已输入的 <di 换成它的模板）",
      d.get("manualOpen") is True and d.get("manualItems", 0) > 20
      and d.get("sugShown") is True and d.get("sugCount", 0) >= 1
      and d.get("afterPick") == d.get("expect")
      and (d.get("afterPick") or "").startswith("<div")
      and "</div>" in (d.get("afterPick") or ""),
      "手册=%s条 建议=%s条 候选1=%s 插入后=%s（应=%s）"
      % (d.get("manualItems"), d.get("sugCount"), d.get("firstKw"),
         d.get("afterPick"), d.get("expect")))

# ---------------------------------------------------------------- T11 预览执行 js
d = jsj("""(function(){
  var doc = HD.app.activeDoc();
  doc.setHtml('<!DOCTYPE html><html><head><meta charset="utf-8"><title>pre</title></head>'
    + '<body><h1>pre</h1><script>document.title="EXEC_OK";<\\/script></body></html>',
    {label:'test'});
  return '1';
})()""")
time.sleep(0.4)
jsj("HD.Panel.open('preview'); 1")
# srcdoc 是异步加载的，等它把 title 改出来 —— 这一步同时证明脚本真的跑起来了
wait_until("(function(){var f=document.querySelector('#rpBody .preview-canvas');"
           "return f&&f.contentDocument&&f.contentDocument.title==='EXEC_OK';})()",
           6000, "预览面板执行 js")
d = jsj("""(function(){
  var f = document.querySelector('#rpBody .preview-canvas');
  if (!f) return JSON.stringify({missing:true});
  return JSON.stringify({
    sandbox: f.getAttribute('sandbox'),
    previewTitle: f.contentDocument ? f.contentDocument.title : '(无法访问)',
    editorTitle: HD.app.activeDoc().contentDoc().title
  });
})()""")
check("T11 预览面板执行 js，而编辑区不执行",
      d.get("previewTitle") == "EXEC_OK" and d.get("editorTitle") == "pre",
      "预览 title=%s 编辑区 title=%s sandbox=%s"
      % (d.get("previewTitle"), d.get("editorTitle"), d.get("sandbox")))

# ---------------------------------------------------------------- T12 右栏宽度独立
d = jsj("""(function(){
  function drag(){
    var main = document.getElementById('main').getBoundingClientRect();
    var sp = document.getElementById('splitter');
    sp.dispatchEvent(new MouseEvent('mousedown',{bubbles:true,cancelable:true}));
    window.dispatchEvent(new MouseEvent('mousemove',{bubbles:true,
      clientX: main.left + main.width*0.5, clientY: main.top + 100}));
    window.dispatchEvent(new MouseEvent('mouseup',{bubbles:true}));
    return document.getElementById('rightPanel').style.flexBasis;
  }
  HD.Panel.open('tree');
  var treeW = drag();
  HD.Panel.open('preview');
  var previewW = document.getElementById('rightPanel').style.flexBasis;
  return JSON.stringify({
    treeW: treeW, previewW: previewW,
    storedTree: localStorage.getItem('hd.panelWidth.tree'),
    hasPreviewKey: localStorage.getItem('hd.panelWidth.preview') !== null
  });
})()""")
check("T12 右栏宽度按面板类型各自存储（元素树 ≠ 预览）",
      d.get("previewW") == "40%" and d.get("treeW") != "40%" and d.get("storedTree") is not None,
      "tree=%s preview=%s localStorage.tree=%s"
      % (d.get("treeW"), d.get("previewW"), d.get("storedTree")))

# 关掉自动保存的脏面板
jsj("HD.Panel.close(true); 1")

# ---------------------------------------------------------------- T13 标签悬浮信息
jsj("""
(function(){
  var tab = document.querySelector('.tab');
  tab.dispatchEvent(new MouseEvent('mouseenter'));
  return 1;
})()""")
time.sleep(0.75)
d = jsj("""(function(){
  var tip = document.getElementById('tabTip');
  return JSON.stringify({ shown: !tip.hidden, text: tip.textContent });
})()""")
ok = d.get("shown") is True and ("元素数" in (d.get("text") or "")) \
    and ("历史记录" in (d.get("text") or "")) and ("内存占用" in (d.get("text") or ""))
check("T13 标签悬浮：元素数 / 历史条数 / 内存占用", ok, (d.get("text") or "")[:60])

# ---------------------------------------------------------------- T14 标签拖动排序
d = jsj("""(function(){
  HD.app.openHtml('b.html', '<!DOCTYPE html><html><body><h1>B</h1></body></html>');
  var tabs = document.querySelectorAll('.tab');
  var orderBefore = Array.from(tabs).map(function(t){return t.querySelector('.tab-name').textContent;}).join(',');
  var dt = new DataTransfer();
  tabs[0].dispatchEvent(new DragEvent('dragstart',{bubbles:true,dataTransfer:dt}));
  tabs[1].dispatchEvent(new DragEvent('dragover',{bubbles:true,cancelable:true,dataTransfer:dt}));
  tabs[1].dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:dt}));
  var orderAfter = Array.from(document.querySelectorAll('.tab')).map(function(t){
    return t.querySelector('.tab-name').textContent;}).join(',');
  return JSON.stringify({ before: orderBefore, after: orderAfter,
                          tabs: document.querySelectorAll('.tab').length,
                          activeIsB: HD.app.activeDoc().name });
})()""")
check("T14 多标签 + 拖动排序换位", d.get("tabs") == 2 and d.get("before") != d.get("after")
      and d.get("activeIsB") == "b",
      "前=%s 后=%s 活动=%s" % (d.get("before"), d.get("after"), d.get("activeIsB")))

# 关标签
d = jsj("""(function(){
  var closeBtn = document.querySelector('.tab .tab-close');
  closeBtn.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));
  return JSON.stringify({ tabs: document.querySelectorAll('.tab').length,
                          frames: document.querySelectorAll('#canvasWrap iframe').length,
                          active: HD.app.activeDoc() ? HD.app.activeDoc().name : null });
})()""")
check("T14b 关闭标签：iframe 也卸载", d.get("tabs") == 1 and d.get("frames") == 1,
      "tabs=%s frames=%s active=%s" % (d.get("tabs"), d.get("frames"), d.get("active")))

# ---------------------------------------------------------------- T15 添加元素
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  var h1 = cd.querySelector('h1');
  doc.select(HD.pathOf(h1, cd.documentElement));
  var before = cd.getElementsByTagName('*').length;
  HD.app.cmd('edit.addInside');
  var modal = document.querySelector('.modal-mask');
  var items = document.querySelectorAll('.pick-item').length;
  var groups = document.querySelectorAll('.pick-group').length;
  return JSON.stringify({ modal: !!modal, items: items, groups: groups, before: before });
})()""")
check("T15 添加在内部：动画对话框 + 元素库分组", d.get("modal") is True
      and d.get("items", 0) > 20 and d.get("groups", 0) >= 5,
      "弹窗=%s 元素=%s 分组=%s" % (d.get("modal"), d.get("items"), d.get("groups")))

d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  var before = cd.getElementsByTagName('*').length;
  var a = Array.from(document.querySelectorAll('.pick-item')).filter(function(x){
    return x.textContent.indexOf('<ul>') >= 0; })[0];
  a.click();
  var after = cd.getElementsByTagName('*').length;
  return JSON.stringify({
    modalGone: !document.querySelector('.modal-mask'),
    added: after - before,
    hasUl: !!cd.querySelector('ul'),
    selectedIsUl: doc.getSelected() ? doc.getSelected().tagName.toLowerCase() : '',
    panel: HD.Panel.current()
  });
})()""")
check("T15b 选中 <ul> → 插入到内部 → 自动选中新元素并开属性面板",
      d.get("added", 0) >= 3 and d.get("hasUl") is True and d.get("selectedIsUl") == "ul"
      and d.get("panel") == "attrs",
      "新增节点=%s ul=%s 选中=%s 面板=%s"
      % (d.get("added"), d.get("hasUl"), d.get("selectedIsUl"), d.get("panel")))

# ---------------------------------------------------------------- T16 删除（含子元素确认）
time.sleep(0.5)                                  # 等上一个模态框的淡出动画真正收尾
wait_until("!document.querySelector('.modal-mask')", 2000, "对话框收起")
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  doc.select(HD.pathOf(cd.querySelector('ul'), cd.documentElement));
  HD.app.cmd('edit.delete');
  var modal = document.querySelector('.modal-mask');
  return JSON.stringify({ confirmShown: !!modal,
                          btns: modal ? Array.from(modal.querySelectorAll('.modal-foot .btn'))
                                          .map(function(b){return b.textContent;}).join('/') : '',
                          text: modal ? modal.textContent.slice(0,40) : '' });
})()""")
check("T16 删除有子元素的元素 → 先确认", d.get("confirmShown") is True
      and "一并删除" in (d.get("btns") or ""),
      "按钮=%s" % d.get("btns"))

d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  var masks = document.querySelectorAll('.modal-mask');
  var m = masks[masks.length-1];                       // 取最新那个对话框
  var btns = Array.from(m.querySelectorAll('.modal-foot .btn'));
  var ok = btns.filter(function(b){return b.textContent.indexOf('一并删除') >= 0;})[0];
  if (!ok) return JSON.stringify({ error: '没找到确认按钮', btns: btns.map(function(b){return b.textContent;}).join('/') });
  ok.click();
  return JSON.stringify({ modalGone: !document.querySelector('.modal-mask'),
                          ulGone: !cd.querySelector('ul'),
                          selCleared: doc.getSelected() === null });
})()""")
check("T16b 确认后整棵子树被删除、选中被清", d.get("ulGone") is True and d.get("selCleared") is True,
      "ul没了=%s 选中清空=%s %s" % (d.get("ulGone"), d.get("selCleared"), d.get("error", "")))

# ---------------------------------------------------------------- T17 导出对象
d = jsj("""(function(){
  var captured = null, orig = URL.createObjectURL;
  URL.createObjectURL = function(b){ captured = b; return 'blob:probe'; };
  var clickStub = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function(){ /* 无头下不真触发下载 */ };
  try { HD.app.exportObject(); } finally {
    URL.createObjectURL = orig;
    HTMLAnchorElement.prototype.click = clickStub;
  }
  return JSON.stringify({ blobSize: captured ? captured.size : -1,
                          blobType: captured ? captured.type : '' });
})()""")
check("T17 导出对象：真生成了 JSON blob", d.get("blobSize", -1) > 20
      and "json" in (d.get("blobType") or ""),
      "size=%s type=%s" % (d.get("blobSize"), d.get("blobType")))

# ---------------------------------------------------------------- T18 帮助 / 关键词库
d = jsj("""(function(){
  HD.app.cmd('help.keywords');
  var items = document.querySelectorAll('#rpBody .manual-item').length;
  var segs = document.querySelectorAll('#rpBody .seg-btn').length;
  var jsBtn = Array.from(document.querySelectorAll('#rpBody .seg-btn')).filter(function(b){
    return b.textContent === 'JS'; })[0];
  jsBtn.click();
  var jsItems = document.querySelectorAll('#rpBody .manual-item').length;
  return JSON.stringify({ htmlItems: items, segs: segs, jsItems: jsItems,
                          sample: document.querySelector('#rpBody .manual-item').textContent });
})()""")
check("T18 关键词库：HTML/CSS/JS 三类可切，词条带释义",
      d.get("htmlItems", 0) >= 40 and d.get("jsItems", 0) >= 30 and d.get("segs") == 3,
      "HTML=%s条 JS=%s条 首条=%s" % (d.get("htmlItems"), d.get("jsItems"), (d.get("sample") or "")[:24]))

for sec in ["about", "feature", "search"]:
    dd = run_js("HD.app.cmd('help.%s'); document.getElementById('rpBody').textContent.length" % sec)
    check("T18b 帮助·%s 有内容" % sec, isinstance(dd, (int, float)) and dd > 40, "字符数=%s" % dd)

# 「关于」里要带快捷键表（关注点 5）
d = jsj("""(function(){
  HD.app.cmd('help.about');
  var rows = document.querySelectorAll('#rpBody .sc-table tr');
  return JSON.stringify({ rows: rows.length,
                          sample: rows.length ? rows[0].textContent : '' });
})()""")
check("T18c 关于页内嵌快捷键表", d.get("rows", 0) >= 10,
      "%s 行，首行=%s" % (d.get("rows"), d.get("sample")))

# ---------------------------------------------------------------- T19 样式表 / JS / 头标面板
d = jsj("""(function(){
  HD.Panel.open('css');
  var ta = document.querySelector('#rpBody .code-area');
  ta.value = 'h1 { color: rgb(1, 2, 3); }';
  ta.dispatchEvent(new Event('input',{bubbles:true}));
  document.getElementById('rpSave').click();
  return '1';
})()""")
time.sleep(0.5)
d = jsj("""(function(){
  var doc = HD.app.activeDoc();
  var cd = doc.contentDoc();
  var st = cd.querySelector('style:not([data-hd="injected"])');
  var cs = st ? cd.defaultView.getComputedStyle(cd.querySelector('h1')).color : '';
  return JSON.stringify({ hasStyle: !!st, color: cs,
                          dirtInFile: doc.serialize().indexOf('rgb(1, 2, 3)') >= 0 });
})()""")
check("T19 样式表面板：保存后真生效（计算样式变化）",
      d.get("hasStyle") is True and d.get("color") == "rgb(1, 2, 3)" and d.get("dirtInFile") is True,
      "style标签=%s 计算色=%s" % (d.get("hasStyle"), d.get("color")))

d = jsj("""(function(){
  HD.Panel.open('js');
  var ta = document.querySelector('#rpBody .code-area');
  ta.value = 'window.__probe = 42;';
  ta.dispatchEvent(new Event('input',{bubbles:true}));
  document.getElementById('rpSave').click();
  return '1';
})()""")
time.sleep(0.5)
d = jsj("""(function(){
  var cd = HD.app.activeDoc().contentDoc();
  var s = cd.querySelector('script:not([src])');
  return JSON.stringify({ hasScript: !!s, ran: typeof cd.defaultView.__probe === 'number',
                          text: s ? s.textContent : '' });
})()""")
check("T19b JS 面板：保存进文档，但编辑区确认没执行",
      d.get("hasScript") is True and d.get("ran") is False and "__probe" in (d.get("text") or ""),
      "script标签=%s 执行了=%s" % (d.get("hasScript"), d.get("ran")))

d = jsj("""(function(){
  HD.Panel.open('head');
  var inp = document.querySelector('#rpBody .attr-input.wide');
  var before = inp.value;
  inp.value = '头标改过了';
  inp.dispatchEvent(new Event('input',{bubbles:true}));
  document.getElementById('rpSave').click();
  return JSON.stringify({ before: before });
})()""")
time.sleep(0.5)
d = jsj("""JSON.stringify({ title: HD.app.activeDoc().contentDoc().title })""")
check("T19c 头标面板：改 <title> 生效", d.get("title") == "头标改过了", d.get("title"))

# ---------------------------------------------------------------- T20 清除历史
d = jsj("""(function(){
  var doc = HD.app.activeDoc();
  var before = doc.history.size();
  HD.app.cmd('edit.clearHistory');
  return JSON.stringify({ before: before, after: doc.history.size(),
                          canUndo: doc.history.canUndo() });
})()""")
check("T20 清除历史：只留当前状态一条", d.get("before", 0) > 3 and d.get("after") == 1
      and d.get("canUndo") is False,
      "清前=%s条 清后=%s条" % (d.get("before"), d.get("after")))

# ---------------------------------------------------------------- T21 悬浮放大效果
d = jsj("""(function(){
  var doc = HD.app.activeDoc(), cd = doc.contentDoc();
  var t = cd.querySelector('h1') || cd.body.firstElementChild;
  if (!t) return JSON.stringify({ error: '文档里没有可用元素' });
  doc.clearSelection();
  t.dispatchEvent(new MouseEvent('mouseover',{bubbles:true,clientX:80,clientY:200}));
  var cs = cd.defaultView.getComputedStyle(t);
  var selfScale = cs.transform;
  // 选中态与悬浮态互不干扰：再选中它，悬浮样式仍在
  doc.select(HD.pathOf(t, cd.documentElement));
  var cs2 = cd.defaultView.getComputedStyle(t);
  return JSON.stringify({ transform: selfScale, outlineStyle: cs.outlineStyle,
                          outlineWidth: cs.outlineWidth,
                          hasHoverClass: t.classList.contains('hd-hover'),
                          selCount: cd.querySelectorAll('.hd-sel').length,
                          transformWhenSelected: cs2.transform,
                          tag: t.tagName.toLowerCase() });
})()""")
check("T21 悬浮：真的放大了（transform 生效）且与选中态互不干扰",
      d.get("hasHoverClass") is True and "matrix" in (d.get("transform") or "")
      and d.get("selCount") == 1 and "matrix" in (d.get("transformWhenSelected") or ""),
      "<%s> transform=%s outline=%s 选中数=%s" % (d.get("tag"), d.get("transform"),
                                                d.get("outlineStyle"), d.get("selCount")))

# ---------------------------------------------------------------- T22 全量 JS 报错检查
# 这两条是设计使然，不算缺陷：
#   · 编辑区故意不给 allow-scripts → 文档里的 <script> 被沙箱拦下（T11 就是在验这个）
#   · 预览面板需要脚本，同时给两个权限时 Chromium 固定会提示一句
EXPECTED_MSGS = [
    "Blocked script execution in 'about:srcdoc'",
    "allow-scripts and allow-same-origin",
]
uncaught = [c for c in page.console if "Uncaught" in c["msg"]]
hooked = run_js("JSON.stringify(window.__errs || [])")
try:
    hooked_errs = json.loads(hooked) if isinstance(hooked, str) else []
except Exception:
    hooked_errs = []

# 事件守卫（doc.js guard）里捕获到的异常 —— 这里能看到真实堆栈
guarded_raw = run_js("JSON.stringify(window.__hdErrors || [])")
try:
    guarded = json.loads(guarded_raw) if isinstance(guarded_raw, str) else []
except Exception:
    guarded = []
for g in guarded[:6]:
    log("      [guarded] %s → %s" % (g.get("label"), g.get("msg")))
    for ln in (g.get("stack") or "").split("\n")[:4]:
        log("          " + ln.strip())

for e_ in hooked_errs[:4]:
    log("      [uncaught] %s  @%s:%s" % (e_.get("msg"), e_.get("line"), e_.get("col")))

expected_hits = [c for c in page.console if any(k in c["msg"] for k in EXPECTED_MSGS)]
detail = "; ".join(("%s @%s:%s" % (c["msg"][:60], str(c["src"] or "?").split("/")[-1], c["line"]))
                   for c in uncaught[:5])
check("T22 全流程无未捕获 JS 异常（含事件守卫）",
      len(uncaught) == 0 and len(hooked_errs) == 0 and len(guarded) == 0,
      "未捕获=%d hook=%d 守卫=%d %s" % (len(uncaught), len(hooked_errs), len(guarded), detail))
info("T22b 沙箱拦截等预期提示", "%d 条（不计为失败）" % len(expected_hits))

# ---------------------------------------------------------------- T23 真截图
shot = os.path.join(TMP, "screenshot_ui.png")
try:
    pix = view.grab()
    pix.save(shot)
    ok_shot = pix.width() > 200 and pix.height() > 200
    info("T23 界面截图", "%dx%d → %s" % (pix.width(), pix.height(), shot))
except Exception as exc:                                        # offscreen 下可能拿不到画面
    ok_shot = False
    info("T23 界面截图（环境相关，不判失败）", repr(exc))

# ---------------------------------------------------------------- T24 目录弱耦合
content_dir = os.path.join(ROOT, "assets", "content")
js_dir = os.path.join(ROOT, "assets", "js")
content_files = sorted(os.listdir(content_dir))
js_files = sorted(os.listdir(js_dir))

want_content = {"keywords.js", "help.js", "elements.js",
                "kw-html.js", "kw-css.js", "kw-js.js"}
coupled = []
for fn in content_files:
    txt = open(os.path.join(content_dir, fn), encoding="utf-8").read()
    for mod in ("HD.app", "HD.Panel", "HD.Tabs", "HD.Doc", "HD.Menubar", "HD.store", "HD.History"):
        if mod in txt:
            coupled.append("%s 依赖 %s" % (fn, mod))

html_src = open(INDEX, encoding="utf-8").read()
load_order_ok = html_src.find("content/elements.js") > 0 and \
    html_src.find("content/elements.js") < html_src.find("js/app.js")
# 三个词条数据文件都必须在逻辑层之前加载（内容先于逻辑）
kw_before_logic = all(
    html_src.find("content/" + f) > 0 and
    html_src.find("content/" + f) < html_src.find("js/app.js")
    for f in ("kw-html.js", "kw-css.js", "kw-js.js"))
# detail.js（逻辑层）必须在 content 之后、且面板注册前加载
detail_order_ok = html_src.find("js/detail.js") > html_src.find("content/keywords.js") and \
    html_src.find("js/detail.js") > html_src.find("js/panels.js")

check("T24 内容层/逻辑层分离（assets/content 只放数据、不反向依赖逻辑）",
      want_content <= set(content_files) and not coupled and load_order_ok
      and kw_before_logic and detail_order_ok,
      "content=%s | 反向依赖=%s | 加载顺序=%s | kw前置=%s | detail位置=%s"
      % (",".join(content_files), ";".join(coupled) or "无", "OK" if load_order_ok else "错",
         "OK" if kw_before_logic else "错", "OK" if detail_order_ok else "错"))

# 关键词库与帮助文案确实来自 content 层
d = jsj("""JSON.stringify({
  kw: Object.keys(HD.KEYWORDS).join(','),
  help: Object.keys(HD.HELP).join(','),
  shortcuts: HD.SHORTCUTS.length,
  elements: HD.ELEMENT_LIB.length
})""")
check("T24b 数据从 content 层注入到 HD 命名空间",
      d.get("kw") == "html,css,js" and d.get("shortcuts", 0) >= 10 and d.get("elements", 0) >= 40,
      "关键词=%s 快捷键=%s条 元素=%s条" % (d.get("kw"), d.get("shortcuts"), d.get("elements")))

# ======================================================================
# T25~T36 细节编辑（表格）—— 参照 Excel 的那套操作
# ======================================================================

# 常用夹具：3 行 × 3 列，首行是 <th>
XL3 = [["!H1", "!H2", "!H3"], ["一", "二", "三"], ["四", "五", "六"]]


def xl_helpers():
    """装两个测试辅助函数：重置文档成指定表格 / 打开细节编辑并定位到某格"""
    run_js("""(function () {
      window.__resetTable = function (rows) {
        var L = ['<!DOCTYPE html>',
          '<html><head><meta charset="utf-8"><title>xl</title></head><body>',
          '<table border="1" id="t">'];
        rows.forEach(function (row) {
          L.push('<tr>' + row.map(function (v) {
            v = String(v);
            return v.charAt(0) === '!' ? '<th>' + v.slice(1) + '</th>' : '<td>' + v + '</td>';
          }).join('') + '</tr>');
        });
        L.push('</table></body></html>');
        HD.app.activeDoc().setHtml(L.join('\\n'));
        return 1;
      };
      window.__openDetailAt = function (r, c) {
        var doc = HD.app.activeDoc(), cd = doc.contentDoc();
        var tr = cd.querySelectorAll('#t tr')[r];
        doc.select(HD.pathOf(tr.cells[c], cd.documentElement));
        HD.Panel.open('detail');
        return 1;
      };
      window.__td = function (r, c) {
        var cd = HD.app.activeDoc().contentDoc();
        return cd.querySelectorAll('#t tr')[r].cells[c];
      };
      window.__tr = function (r) {
        return HD.app.activeDoc().contentDoc().querySelectorAll('#t tr')[r];
      };
      window.__trs = function () {
        return HD.app.activeDoc().contentDoc().querySelectorAll('#t tr');
      };
      return 1;
    })()""")


def xl_reset(rows, at=(0, 0)):
    """重置成指定矩阵的表格，并打开细节编辑面板定位到 (r,c)"""
    js_rows = json.dumps(rows, ensure_ascii=False)
    jsj("""(function(){ window.__resetTable(%s); window.__openDetailAt(%d, %d); return 'ok'; })()"""
        % (js_rows, at[0], at[1]))


xl_helpers()

# ---------------------------------------------------------------- T25 渲染
xl_reset(XL3, (1, 1))
d = jsj("""(function(){
  var grid = document.querySelector('#rpBody .xl-grid');
  var wrap = document.querySelector('#rpBody .xl-wrap');
  var head = document.querySelector('#rpBody .xl-colhead');
  var st = HD.Detail.state();
  return JSON.stringify({
    panel: HD.Panel.current(),
    title: document.getElementById('rpTitle').textContent,
    gridDisplay: grid ? getComputedStyle(grid).display : '',
    wrapOverflow: wrap ? getComputedStyle(wrap).overflowY : '',
    headSticky: head ? getComputedStyle(head).position : '',
    colheads: document.querySelectorAll('#rpBody .xl-colhead').length,
    rowheads: document.querySelectorAll('#rpBody .xl-rowhead').length,
    cells: document.querySelectorAll('#rpBody .xl-cell').length,
    th: document.querySelectorAll('#rpBody .xl-cell.is-th').length,
    menus: document.querySelectorAll('#rpBody .xl-menu').length,
    names: Array.prototype.map.call(document.querySelectorAll('#rpBody .xl-menu-btn span:first-child'),
      function(n){return n.textContent;}).join('/'),
    btns: document.querySelectorAll('#rpBody .xl-btn').length,
    selects: document.querySelectorAll('#rpBody .xl-select').length,
    addr: (document.querySelector('#rpBody .xl-addr')||{}).textContent,
    expr: (document.querySelector('#rpBody .xl-expr')||{}).value,
    status: (document.querySelector('#rpBody .xl-status')||{}).textContent,
    rows: st.rows, cols: st.cols, range: st.range, a: st.anchor
  });
})()""")
check("T25 细节编辑：表格摊成网格（3 列表头 + 3 行号 + 9 格子 + 3 个表头格）",
      d.get("panel") == "detail" and d.get("colheads") == 3 and d.get("rowheads") == 3
      and d.get("cells") == 9 and d.get("th") == 3
      and d.get("rows") == 3 and d.get("cols") == 3,
      "panel=%s 列头=%s 行号=%s 格子=%s 表头格=%s 尺寸=%sx%s"
      % (d.get("panel"), d.get("colheads"), d.get("rowheads"), d.get("cells"),
         d.get("th"), d.get("rows"), d.get("cols")))
check("T25b 打开即定位到画布上选中的那格（B2）：标题 / 地址栏=地址 / 公式栏=内容 / 状态行跟上",
      d.get("range") == "B2" and "3×3" in (d.get("title") or "")
      and d.get("addr") == "B2"          # 地址框：格子坐标
      and d.get("expr") == "二"          # 公式栏：格子里的内容（B2 格装着「二」）
      and "选区 B2" in (d.get("status") or "")
      and "3 行 × 3 列" in (d.get("status") or "")
      and "值：二" in (d.get("status") or ""),
      "range=%s title=%s addr=%s expr=%s status=%s"
      % (d.get("range"), d.get("title"), d.get("addr"), d.get("expr"), d.get("status")))
check("T25c 工具条收成六个下拉菜单（文字/对齐/行/列/合并/单元格）+ 字体字号下拉藏在里面",
      d.get("menus") == 6 and d.get("names") == "文字/对齐/行/列/合并/单元格"
      and (d.get("btns") or 0) >= 30 and d.get("selects") == 2,
      "菜单=%s 名称=%s 按钮=%s 下拉=%s"
      % (d.get("menus"), d.get("names"), d.get("btns"), d.get("selects")))
check("T25d 网格样式真的生效（grid 布局 / 滚动容器 / 表头吸顶）",
      d.get("gridDisplay") == "grid" and d.get("wrapOverflow") == "auto"
      and d.get("headSticky") == "sticky",
      "grid=%s overflow=%s 表头=%s"
      % (d.get("gridDisplay"), d.get("wrapOverflow"), d.get("headSticky")))

# 一张真截图，留着肉眼复核网格长什么样
d = jsj("""(function(){
  var grid = document.querySelector('#rpBody .xl-grid');
  var cells = document.querySelectorAll('#rpBody .xl-cell');
  var box = grid.getBoundingClientRect();
  var c0 = cells[0].getBoundingClientRect();
  var ch = document.querySelector('#rpBody .xl-colhead').getBoundingClientRect();
  return JSON.stringify({
    gridW: Math.round(box.width), gridH: Math.round(box.height),
    cellW: Math.round(c0.width), cellH: Math.round(c0.height),
    headH: Math.round(ch.height),
    panelW: Math.round(document.getElementById('rightPanel').getBoundingClientRect().width)
  });
})()""")
shot_detail = os.path.join(TMP, "screenshot_detail.png")
try:
    # 让 WebEngine 完成一次重绘再抓；否则异步绘制可能抓到上一帧
    app.processEvents()
    time.sleep(0.35)
    app.processEvents()
    pix2 = view.grab()
    pix2.save(shot_detail)
    shot_ok = pix2.width() > 200 and pix2.height() > 200
except Exception as exc:
    shot_ok = False
    info("T25e 细节编辑截图（环境相关）", repr(exc))
check("T25e 网格真的排开了版（格子有宽高、表头有高度）并留了截图",
      (d.get("cellW") or 0) > 40 and (d.get("cellH") or 0) >= 20
      and (d.get("headH") or 0) >= 20 and (d.get("gridH") or 0) > 60
      and (d.get("panelW") or 0) > 200 and shot_ok is True,
      "网格=%sx%s 格子=%sx%s 表头高=%s 右栏宽=%s → %s"
      % (d.get("gridW"), d.get("gridH"), d.get("cellW"), d.get("cellH"),
         d.get("headH"), d.get("panelW"), shot_detail))

# ---------------------------------------------------------------- T26 选中
d = jsj("""(function(){
  HD.Detail.setSelection(0,0,1,1);
  var st = HD.Detail.state();
  return JSON.stringify({
    sel: document.querySelectorAll('#rpBody .xl-cell.is-sel').length,
    anchor: document.querySelectorAll('#rpBody .xl-cell.is-anchor').length,
    hiCols: document.querySelectorAll('#rpBody .xl-colhead.is-hi').length,
    hiRows: document.querySelectorAll('#rpBody .xl-rowhead.is-hi').length,
    range: st.range,
    addr: (document.querySelector('#rpBody .xl-addr')||{}).textContent,
    status: (document.querySelector('#rpBody .xl-status')||{}).textContent
  });
})()""")
check("T26 框选 A1:B2：4 格高亮 + 唯一锚点 + 行列头联动高亮 2×2",
      d.get("sel") == 4 and d.get("anchor") == 1 and d.get("hiCols") == 2
      and d.get("hiRows") == 2 and d.get("range") == "A1:B2" and d.get("addr") == "A1:B2",
      "选区格=%s 锚点=%s 列头=%s 行头=%s range=%s addr=%s"
      % (d.get("sel"), d.get("anchor"), d.get("hiCols"), d.get("hiRows"),
         d.get("range"), d.get("addr")))

d = jsj("""(function(){
  HD.Detail.setSelection(0,0,0,0);
  var g = document.querySelector('#rpBody .xl-grid');
  g.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}));
  var afterDown = HD.Detail.state().range;
  document.querySelector('#rpBody .xl-grid')
    .dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',shiftKey:true,bubbles:true}));
  var st = HD.Detail.state();
  return JSON.stringify({ afterDown: afterDown, range: st.range, focus: st.focus,
    sel: document.querySelectorAll('#rpBody .xl-cell.is-sel').length });
})()""")
check("T26b 方向键移动 + Shift+方向键扩选（A2 → A2:A3，2 格）",
      d.get("afterDown") == "A2" and d.get("range") == "A2:A3"
      and d.get("focus") == {"r": 2, "c": 0} and d.get("sel") == 2,
      "↓后=%s Shift↓后=%s focus=%s 格=%s"
      % (d.get("afterDown"), d.get("range"), d.get("focus"), d.get("sel")))

# ---------------------------------------------------------------- T27 就地编辑
d = jsj("""(function(){
  HD.Detail.setSelection(1,0,1,0);
  var cell = document.querySelector('#rpBody .xl-cell[data-r="1"][data-c="0"]');
  cell.dispatchEvent(new MouseEvent('dblclick',{bubbles:true,cancelable:true}));
  var inp = document.querySelector('#rpBody .xl-edit');
  var opened = !!inp, editable = inp ? (inp.getAttribute('contenteditable') === 'true') : null,
      before = inp ? inp.textContent : null;
  if (inp) {
    inp.textContent = '改过了';
    inp.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  }
  return JSON.stringify({
    opened: opened, editable: editable, before: before,
    val: window.__td(1,0).textContent,
    editGone: !document.querySelector('#rpBody .xl-edit')
  });
})()""")
d2 = jsj("""(function(){ var doc = HD.app.activeDoc();
  return JSON.stringify({ n: doc.history.size(), label: doc.history.currentLabel() }); })()""")
check("T27 双击进编辑：contenteditable 带原值 → Enter 写回文档 DOM 并进历史（编辑框关闭）",
      d.get("opened") is True and d.get("editable") is True
      and d.get("before") == "一" and d.get("val") == "改过了"
      and d.get("editGone") is True and "写入单元格" in (d2.get("label") or ""),
      "打开=%s 富文本=%s 原值=%s 新值=%s 编辑框关闭=%s 历史='%s'"
      % (d.get("opened"), d.get("editable"), d.get("before"), d.get("val"), d.get("editGone"), d2.get("label")))

d = jsj("""(function(){
  HD.Detail.setSelection(2,1,2,1);
  document.querySelector('#rpBody .xl-grid')
    .dispatchEvent(new KeyboardEvent('keydown',{key:'Z',bubbles:true}));
  var inp = document.querySelector('#rpBody .xl-edit');
  var val = inp ? inp.textContent : null;
  if (inp) inp.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
  return JSON.stringify({ opened: !!inp, val: val, kept: window.__td(2,1).textContent });
})()""")
check("T27b 直接打字符即开始重写（Excel 行为），Esc 取消不改内容",
      d.get("opened") is True and d.get("val") == "Z" and d.get("kept") == "五",
      "打开=%s 预填=%s 原文=%s" % (d.get("opened"), d.get("val"), d.get("kept")))

# ---------------------------------------------------------------- T28 格式
d = jsj("""(function(){
  HD.Detail.setSelection(2,0,2,2);
  HD.Detail.act('bold');
  HD.Detail.act('italic');
  HD.Detail.act('underline');
  HD.Detail.act('strike');
  HD.Detail.act('align',{value:'center'});
  HD.Detail.act('color',{value:'#ff0000'});
  HD.Detail.act('fill',{value:'#eeeeee'});
  HD.Detail.act('font',{value:'SimSun, serif'});
  HD.Detail.act('size',{value:'20px'});
  var c = [window.__td(2,0), window.__td(2,1), window.__td(2,2)];
  var s = c[0].style;
  return JSON.stringify({
    n: c.length,
    all: c.filter(function(x){return x.style.fontWeight==='700'}).length,
    weight: s.fontWeight, style: s.fontStyle,
    hasU: (s.textDecorationLine||'').indexOf('underline') >= 0,
    hasS: (s.textDecorationLine||'').indexOf('line-through') >= 0,
    align: s.textAlign, color: s.color, bg: s.backgroundColor,
    family: s.fontFamily, size: s.fontSize
  });
})()""")
check("T28 文字格式：加粗/斜体/下划线/删除线/对齐/字色/填充色/字体/字号 全部落到真单元格上",
      d.get("n") == 3 and d.get("all") == 3
      and d.get("weight") == "700" and d.get("style") == "italic"
      and d.get("hasU") is True and d.get("hasS") is True
      and d.get("align") == "center" and d.get("color") == "rgb(255, 0, 0)"
      and d.get("bg") == "rgb(238, 238, 238)"
      and "SimSun" in (d.get("family") or "") and d.get("size") == "20px",
      "加粗格=%s/%s 字重=%s 斜体=%s 下划线=%s 删除线=%s 对齐=%s 字色=%s 填充=%s 字体=%s 字号=%s"
      % (d.get("all"), d.get("n"), d.get("weight"), d.get("style"), d.get("hasU"),
         d.get("hasS"), d.get("align"), d.get("color"), d.get("bg"),
         d.get("family"), d.get("size")))

d = jsj("""(function(){
  HD.Detail.setSelection(2,0,2,2);
  HD.Detail.act('clear-format');
  var c = window.__td(2,0);
  return JSON.stringify({ attr: c.getAttribute('style'), weight: c.style.fontWeight || '' });
})()""")
check("T28b 清除格式：style 属性被整个摘掉",
      d.get("attr") is None and d.get("weight") == "",
      "style=%s 字重=%s" % (d.get("attr"), d.get("weight")))

# ---------------------------------------------------------------- T29 行列编辑
xl_reset(XL3, (0, 0))
d = jsj("""(function(){
  var out = { r0: HD.Detail.state().rows };
  HD.Detail.setSelection(1,1,1,1);
  HD.Detail.act('row-below');  out.r1 = HD.Detail.state().rows;
  HD.Detail.act('row-append'); out.r2 = HD.Detail.state().rows;
  HD.Detail.act('row-above');  out.r3 = HD.Detail.state().rows;
  HD.Detail.act('row-delete'); out.r4 = HD.Detail.state().rows;
  return JSON.stringify(out);
})()""")
check("T29 行编辑：下插 / 末尾追加 / 上插 / 删除（3→4→5→6→5）",
      d.get("r0") == 3 and d.get("r1") == 4 and d.get("r2") == 5
      and d.get("r3") == 6 and d.get("r4") == 5,
      "行数链=%s→%s→%s→%s→%s"
      % (d.get("r0"), d.get("r1"), d.get("r2"), d.get("r3"), d.get("r4")))

xl_reset(XL3, (0, 0))
d = jsj("""(function(){
  HD.Detail.setSelection(0,0,0,0);
  HD.Detail.act('row-copy');
  var dup = HD.Detail.dump();
  return JSON.stringify({ rows: HD.Detail.state().rows,
    r0: dup[0].join(','), r1: dup[1].join(','), r2: dup[2].join(',') });
})()""")
check("T29b 复制行：插到下方且真把值抄了一份",
      d.get("rows") == 4 and d.get("r0") == "H1,H2,H3"
      and d.get("r1") == "H1,H2,H3" and d.get("r2") == "一,二,三",
      "行数=%s 第1行=%s 第2行=%s 第3行=%s"
      % (d.get("rows"), d.get("r0"), d.get("r1"), d.get("r2")))

xl_reset(XL3, (0, 0))
d = jsj("""(function(){
  var out = { c0: HD.Detail.state().cols };
  HD.Detail.setSelection(1,1,1,1);
  HD.Detail.act('col-right'); out.c1 = HD.Detail.state().cols;
  HD.Detail.act('col-append'); out.c2 = HD.Detail.state().cols;
  HD.Detail.act('col-left'); out.c3 = HD.Detail.state().cols;
  HD.Detail.act('col-delete'); out.c4 = HD.Detail.state().cols;
  return JSON.stringify(out);
})()""")
check("T29c 列编辑：右插 / 末尾追加 / 左插 / 删除（3→4→5→6→5）",
      d.get("c0") == 3 and d.get("c1") == 4 and d.get("c2") == 5
      and d.get("c3") == 6 and d.get("c4") == 5,
      "列数链=%s→%s→%s→%s→%s"
      % (d.get("c0"), d.get("c1"), d.get("c2"), d.get("c3"), d.get("c4")))

xl_reset(XL3, (0, 0))
d = jsj("""(function(){
  HD.Detail.setSelection(0,0,0,0);
  HD.Detail.act('col-copy');
  var dup = HD.Detail.dump();
  return JSON.stringify({ cols: HD.Detail.state().cols, row0: dup[0].join(','),
    row1: dup[1].join(',') });
})()""")
check("T29d 复制列：插到右侧且真把值抄了一份",
      d.get("cols") == 4 and d.get("row0") == "H1,H1,H2,H3"
      and d.get("row1") == "一,一,二,三",
      "列数=%s 第1行=%s 第2行=%s" % (d.get("cols"), d.get("row0"), d.get("row1")))

# ---------------------------------------------------------------- T30 合并 / 取消合并
xl_reset(XL3, (0, 0))
d = jsj("""(function(){
  HD.Detail.setSelection(0,0,0,1);
  HD.Detail.act('merge-selection');
  var a = window.__td(0,0);
  return JSON.stringify({
    colspan: a.getAttribute('colspan'),
    cells: window.__tr(0).cells.length,
    rows: HD.Detail.state().rows, cols: HD.Detail.state().cols,
    placeholder: HD.Detail.dump()[0].join(','),
    anchor: HD.Detail.state().range
  });
})()""")
check("T30 选中合并：colspan=2 写成真属性，被吃的格子从 DOM 移除",
      d.get("colspan") == "2" and d.get("cells") == 2
      and d.get("rows") == 3 and d.get("cols") == 3
      and d.get("placeholder") == "H1,H1,H3",
      "colspan=%s 首行格数=%s 尺寸=%sx%s 矩阵首行=%s"
      % (d.get("colspan"), d.get("cells"), d.get("rows"), d.get("cols"),
         d.get("placeholder")))

d = jsj("""(function(){
  HD.Detail.setSelection(0,0,0,0);
  HD.Detail.act('split');
  var a = window.__td(0,0);
  return JSON.stringify({
    colspan: a.getAttribute('colspan'), cells: window.__tr(0).cells.length,
    cols: HD.Detail.state().cols, row0: HD.Detail.dump()[0].join(','),
    canvas: HD.app.activeDoc().contentDoc().querySelectorAll('#t [colspan]').length
  });
})()""")
check("T30b 取消合并：拆回普通格子，空缺补回来，画布上也没了 colspan",
      d.get("colspan") is None and d.get("cells") == 3 and d.get("cols") == 3
      and d.get("row0") == "H1,,H3" and d.get("canvas") == 0,
      "colspan=%s 首行格数=%s 列=%s 矩阵=%s 残留colspan=%s"
      % (d.get("colspan"), d.get("cells"), d.get("cols"), d.get("row0"), d.get("canvas")))

xl_reset(XL3, (0, 0))
d = jsj("""(function(){
  HD.Detail.setSelection(1,1,1,1);
  HD.Detail.act('merge-left');
  return JSON.stringify({
    leftSpan: window.__td(1,0).getAttribute('colspan'),
    cellsRow1: window.__tr(1).cells.length,
    dump: HD.Detail.dump().map(function(x){return x.join(',');}).join(' | ')
  });
})()""")
check("T30c 向左合并：并入左边那格，并到的那格写 colspan=2",
      d.get("leftSpan") == "2" and d.get("cellsRow1") == 2
      and d.get("dump") == "H1,H2,H3 | 一,一,三 | 四,五,六",
      "colspan=%s 第2行格数=%s 矩阵=%s"
      % (d.get("leftSpan"), d.get("cellsRow1"), d.get("dump")))

xl_reset(XL3, (0, 0))
d = jsj("""(function(){
  HD.Detail.setSelection(2,1,2,1);
  HD.Detail.act('merge-up');
  return JSON.stringify({
    upSpan: window.__td(1,1).getAttribute('rowspan'),
    reverse: window.__td(0,1).getAttribute('rowspan'),
    dump: HD.Detail.dump().map(function(x){return x.join(',');}).join(' | ')
  });
})()""")
check("T30d 向上合并：并入上一行那格，并到的那格写 rowspan=2",
      d.get("upSpan") == "2" and d.get("reverse") is None
      and d.get("dump") == "H1,H2,H3 | 一,二,三 | 四,二,六",
      "rowspan=%s 第1行那格=%s 矩阵=%s"
      % (d.get("upSpan"), d.get("reverse"), d.get("dump")))

# ---------------------------------------------------------------- T31 剪贴板 TSV
xl_reset(XL3, (0, 0))
d = jsj("""(function(){
  HD.Detail.setSelection(0,0,1,1);
  HD.Detail.act('copy');
  var tsv = HD.Detail.state().clip;
  HD.Detail.setSelection(1,0,1,0);
  HD.Detail.act('paste',{text:'X\\tY\\nZ\\tW'});
  var d1 = HD.Detail.dump();
  return JSON.stringify({ tsv: tsv,
    dump: d1.map(function(x){return x.join(',');}).join(' | '),
    rows: HD.Detail.state().rows, cols: HD.Detail.state().cols });
})()""")
check("T31 复制出 TSV（可直接粘进 Excel），粘贴 TSV 从锚点铺开（只盖住 2×2）",
      d.get("tsv") == "H1\tH2\n一\t二"
      and d.get("dump") == "H1,H2,H3 | X,Y,三 | Z,W,六",
      "TSV=%r 矩阵=%s" % (d.get("tsv"), d.get("dump")))

d = jsj("""(function(){
  HD.Detail.setSelection(0,0,0,0);
  HD.Detail.act('paste',{text:'1\\t2\\t3\\t4\\t5\\n6\\t7\\t8\\t9\\t10\\n11\\t12\\t13\\t14\\t15\\n16\\t17\\t18\\t19\\t20'});
  var st = HD.Detail.state();
  var dup = HD.Detail.dump();
  return JSON.stringify({ rows: st.rows, cols: st.cols,
    last: dup[3].join(','), first: dup[0].join(',') });
})()""")
check("T31b 粘贴超出边界自动补行列（4×5 贴进 3×3 → 4×5，最后一个值 20）",
      d.get("rows") == 4 and d.get("cols") == 5
      and d.get("first") == "1,2,3,4,5" and d.get("last") == "16,17,18,19,20",
      "尺寸=%sx%s 首行=%s 末行=%s"
      % (d.get("rows"), d.get("cols"), d.get("first"), d.get("last")))

# ---------------------------------------------------------------- T32 填充 / 清空 / 删格
xl_reset(XL3, (0, 0))
d = jsj("""(function(){
  window.__td(1,0).textContent = 'V';
  HD.Detail.setSelection(1,0,2,0);
  HD.Detail.act('fill-down');
  var down = HD.Detail.dump().map(function(x){return x.join(',');}).join(' | ');
  HD.Detail.setSelection(0,0,0,2);
  HD.Detail.act('fill-right');
  var right = HD.Detail.dump().map(function(x){return x.join(',');}).join(' | ');
  HD.Detail.setSelection(0,0,0,1);
  HD.Detail.act('fill-selection');
  var fill = HD.Detail.dump().map(function(x){return x.join(',');}).join(' | ');
  return JSON.stringify({ down: down, right: right, fill: fill });
})()""")
check("T32 向下填充 / 向右填充 / 填充选区",
      d.get("down") == "H1,H2,H3 | V,二,三 | V,五,六"
      and d.get("right") == "H1,H1,H1 | V,二,三 | V,五,六"
      and d.get("fill") == "H1,H1,H1 | V,二,三 | V,五,六",
      "向下=%s | 向右=%s | 填充=%s" % (d.get("down"), d.get("right"), d.get("fill")))

d = jsj("""(function(){
  HD.Detail.setSelection(0,0,0,2);
  HD.Detail.act('clear');
  var cleared = HD.Detail.dump().map(function(x){return x.join(',');}).join(' | ');
  HD.Detail.setSelection(1,0,1,1);
  HD.Detail.act('cell-delete');
  var cd = HD.app.activeDoc().contentDoc();
  return JSON.stringify({ cleared: cleared, cells: window.__tr(1).cells.length,
    canvas: cd.querySelectorAll('#t td, #t th').length });
})()""")
check("T32b 清空内容（留格子） / 删除单元格（格子也没了）",
      d.get("cleared") == ",, | V,二,三 | V,五,六"
      and d.get("cells") == 1 and d.get("canvas") == 7,
      "清空后=%s 第2行格数=%s 全表格数=%s"
      % (d.get("cleared"), d.get("cells"), d.get("canvas")))

# ---------------------------------------------------------------- T33 序列化不留编辑器痕迹
xl_reset(XL3, (0, 0))
d = jsj("""(function(){
  var doc = HD.app.activeDoc();
  HD.Detail.setSelection(0,0,0,1);
  HD.Detail.act('merge-selection');
  HD.Detail.setSelection(0,0,1,1);
  HD.Detail.act('bold');
  HD.Detail.act('fill',{value:'#eeeeee'});
  HD.Detail.setSelection(2,0,2,2);
  HD.Detail.act('italic');
  var html = doc.serialize();
  return JSON.stringify({
    runtime: ['hd-cell-sel','hd-cell-anchor','hd-hover','hd-sel','hd-injected']
      .filter(function(k){ return html.indexOf(k) >= 0; }).join(','),
    canvasSel: doc.contentDoc().querySelectorAll('.hd-cell-sel').length,
    canvasAnchor: doc.contentDoc().querySelectorAll('.hd-cell-anchor').length,
    colspan: html.indexOf('colspan="2"') >= 0,
    weight: html.indexOf('font-weight: 700') >= 0,
    bg: html.indexOf('background-color: rgb(238, 238, 238)') >= 0,
    italic: html.indexOf('font-style: italic') >= 0,
    table: html.indexOf('<table') >= 0
  });
})()""")
check("T33 序列化：网格/画布的临时类一个都不写进文件，格式与合并照常保留",
      d.get("runtime") == "" and d.get("canvasSel") == 3 and d.get("canvasAnchor") == 1
      and d.get("colspan") is True and d.get("weight") is True and d.get("bg") is True
      and d.get("italic") is True and d.get("table") is True,
      "残留=%s | 画布高亮=%s/%s colspan=%s 加粗=%s 底色=%s 斜体=%s"
      % (d.get("runtime") or "无", d.get("canvasSel"), d.get("canvasAnchor"),
         d.get("colspan"), d.get("weight"), d.get("bg"), d.get("italic")))

# ---------------------------------------------------------------- T34 撤销 / 重做
xl_reset(XL3, (0, 0))
d = jsj("""(function(){
  var doc = HD.app.activeDoc();
  var before = doc.history.size();
  HD.Detail.setSelection(0,0,0,0);
  HD.Detail.act('row-append');
  var rows = HD.Detail.state().rows;
  var label = doc.history.currentLabel();
  doc.undo();
  return JSON.stringify({ before: before, rows: rows, label: label, size: doc.history.size() });
})()""")
d2 = jsj("""(function(){ window.__openDetailAt(0,0);
  return JSON.stringify({ rows: HD.Detail.state().rows, cols: HD.Detail.state().cols }); })()""")
d3 = jsj("""(function(){ var doc = HD.app.activeDoc(); doc.redo(); return 'ok'; })()""")
d4 = jsj("""(function(){ window.__openDetailAt(0,0);
  return JSON.stringify({ rows: HD.Detail.state().rows }); })()""")
check("T34 细节编辑的结构改动可撤销 / 可重做（历史条目名也认得出）",
      d.get("label") == "细节编辑：新增行" and d.get("rows") == 4
      and d2.get("rows") == 3 and d4.get("rows") == 4,
      "标签='%s' 追加后=%s 撤销后=%s 重做后=%s"
      % (d.get("label"), d.get("rows"), d2.get("rows"), d4.get("rows")))

# ---------------------------------------------------------------- T35 非表格元素
jsj("""(function(){
  HD.app.activeDoc().setHtml(
    '<!DOCTYPE html>\\n<html><head><meta charset="utf-8"><title>ul</title></head><body>' +
    '<ul id="u"><li>甲</li><li>乙</li><li>丙</li></ul></body></html>');
  var doc = HD.app.activeDoc(), cd = doc.contentDoc();
  doc.select(HD.pathOf(cd.querySelector('#u'), cd.documentElement));
  HD.Panel.open('detail');
  return 'ok';
})()""")
d = jsj("""(function(){
  var btn = document.querySelector('#rpBody .rp-actions .btn-primary');
  return JSON.stringify({
    hasGrid: !!document.querySelector('#rpBody .xl-grid'),
    off: document.querySelectorAll('#rpBody .xl-menu.is-off').length,
    label: btn ? btn.textContent : '',
    hint: (document.querySelector('#rpBody .rp-note')||{}).textContent || ''
  });
})()""")
check("T35 选中非表格元素：给通用格式工具 + 行列/合并/单元格四个菜单置灰 + 转换入口",
      d.get("hasGrid") is False and d.get("off") == 4
      and "转成表格" in (d.get("label") or "")
      and "不是表格" in (d.get("hint") or ""),
      "网格=%s 置灰组=%s 按钮='%s'" % (d.get("hasGrid"), d.get("off"), d.get("label")))

d = jsj("""(function(){
  document.querySelector('#rpBody .rp-actions .btn-primary').click();
  return JSON.stringify({
    isTable: !!HD.app.activeDoc().contentDoc().querySelector('#u > table'),
    rows: HD.Detail.state() ? HD.Detail.state().rows : -1,
    cols: HD.Detail.state() ? HD.Detail.state().cols : -1,
    hasGrid: !!document.querySelector('#rpBody .xl-grid')
  });
})()""")
check("T35b 一键把子元素整成表格：<ul> 的 3 个 <li> → 3 行 × 1 列",
      d.get("isTable") is True and d.get("rows") == 3 and d.get("cols") == 1
      and d.get("hasGrid") is True,
      "转成表格=%s 尺寸=%sx%s 网格=%s"
      % (d.get("isTable"), d.get("rows"), d.get("cols"), d.get("hasGrid")))

# ---------------------------------------------------------------- T36 关键词库规模
d = jsj("""JSON.stringify({
  html: HD.kwCount('html'), css: HD.kwCount('css'), js: HD.kwCount('js'),
  cats: (HD.KW_CATS.html.length + HD.KW_CATS.css.length + HD.KW_CATS.js.length),
  audit: HD.kwAudit(),
  searchZh: HD.searchKeywords('css','背景').length,
  searchEn: HD.searchKeywords('js','addEventListener').length
})""")
check("T36 关键词库：HTML/CSS/JS 三类共 1000+ 条、分类 ≥ 30、自检 0 缺陷",
      (d.get("html") or 0) >= 250 and (d.get("css") or 0) >= 300 and (d.get("js") or 0) >= 350
      and (d.get("cats") or 0) >= 30 and (d.get("audit") or []) == []
      and (d.get("searchZh") or 0) >= 1 and (d.get("searchEn") or 0) >= 1,
      "条数 HTML=%s CSS=%s JS=%s 合计=%s | 分类=%s | 自检=%s | 中文搜=%s 英文搜=%s"
      % (d.get("html"), d.get("css"), d.get("js"),
         (d.get("html") or 0) + (d.get("css") or 0) + (d.get("js") or 0),
         d.get("cats"), d.get("audit"), d.get("searchZh"), d.get("searchEn")))

# ---------------------------------------------------------------- T37 细节编辑全程无 JS 异常
errs = jsj("JSON.stringify(window.__errs || [])")
errs = errs if isinstance(errs, list) else []
hard = [e for e in errs if 'allow-scripts' not in (e.get('msg') or '')
        and 'sandbox' not in (e.get('msg') or '').lower()]
check("T37 细节编辑全流程无未捕获 JS 异常", len(hard) == 0,
      "%d 条%s" % (len(hard), ("：" + json.dumps(hard[:3], ensure_ascii=False)[:220]) if hard else ""))

# ======================================================================
# T38~T44 工具条下拉菜单 / 富文本选中格式化 / 设置代码 / 保存 / 刷新
# ======================================================================

# ---------------------------------------------------------------- T38 下拉菜单
xl_reset(XL3, (1, 1))
d = jsj("""(function(){
  var trig = document.querySelectorAll('#rpBody .xl-menu-btn');
  var before = trig.length ? document.querySelectorAll('#rpBody .xl-drop.open').length : -1;
  var rowTrig = Array.prototype.filter.call(trig,
    function(b){ return b.textContent.indexOf('行') >= 0; })[0];
  rowTrig.click();                                    // 打开「行」菜单
  var openedLabels = Array.prototype.map.call(
    document.querySelectorAll('#rpBody .xl-drop.open .xl-btn'),
    function(b){ return b.dataset.act; });
  var rows0 = HD.Detail.state().rows;
  var btn = document.querySelector('#rpBody .xl-drop.open .xl-btn[data-act="row-append"]');
  btn.click();                                       // 菜单里点「新增行」
  var closedAfterAct = document.querySelectorAll('#rpBody .xl-drop.open').length;
  trig[0].click(); rowTrig.click();                   // 换开另一个
  var onlyOne = document.querySelectorAll('#rpBody .xl-drop.open').length;
  return JSON.stringify({
    before: before, hasRow: openedLabels.indexOf('row-append') >= 0,
    rows: rows0, rowsAfter: HD.Detail.state().rows,
    closedAfterAct: closedAfterAct, onlyOne: onlyOne
  });
})()""")
check("T38 工具条是下拉菜单：点开有项、点项执行并收起、同时只开一个",
      d.get("before") == 0 and d.get("hasRow") is True
      and d.get("rows") == 3 and d.get("rowsAfter") == 4
      and d.get("closedAfterAct") == 0 and d.get("onlyOne") == 1,
      "初始开=%s 菜单含row-append=%s 行数=%s→%s 动作后开=%s 只开一个=%s"
      % (d.get("before"), d.get("hasRow"), d.get("rows"), d.get("rowsAfter"),
         d.get("closedAfterAct"), d.get("onlyOne")))

# ---------------------------------------------------------------- T39 选中部分文字加粗
xl_reset([["!H1", "!H2", "!H3"], ["123456", "二", "三"], ["四", "五", "六"]], (1, 0))
d = jsj("""(function(){
  /* 双击 B2（第 1 行第 0 列）进编辑 */
  var cell = document.querySelector('#rpBody .xl-cell[data-r="1"][data-c="0"]');
  cell.dispatchEvent(new MouseEvent('dblclick',{bubbles:true,cancelable:true}));
  var inp = document.querySelector('#rpBody .xl-edit');
  var textNode = inp.firstChild;                    // 编辑器里唯一文本节点「123456」
  /* 用鼠标/Shift+方向键选中的等效表达：Range 圈住「45」（offset 3..5） */
  var sel = window.getSelection();
  sel.removeAllRanges();
  var rg = document.createRange();
  rg.setStart(textNode, 3); rg.setEnd(textNode, 5);
  sel.addRange(rg);
  HD.Detail.act('bold');                            // 只加粗「45」
  var htmlMid = inp.innerHTML;
  /* 再选一次「45」点加粗 → 拆掉 */
  var tn = inp.querySelector('b') ? inp.querySelector('b').firstChild : inp.firstChild;
  var rg2 = document.createRange();
  rg2.setStart(tn, 0); rg2.setEnd(tn, 2);
  sel.removeAllRanges(); sel.addRange(rg2);
  HD.Detail.act('bold');
  return JSON.stringify({
    stillOpen: !!document.querySelector('#rpBody .xl-edit'),
    still123456: document.querySelector('#rpBody .xl-edit').textContent,
    htmlMid: htmlMid,
    htmlNow: document.querySelector('#rpBody .xl-edit').innerHTML
  });
})()""")
check("T39 编辑器里选中「45」加粗只影响这两个字，再选一次就是拆掉（编辑不中断）",
      d.get("stillOpen") is True and d.get("still123456") == "123456"
      and d.get("htmlMid") == "123<b>45</b>6"
      and "<b" not in (d.get("htmlNow") or ""),
      "还开着=%s 文本=%s 加粗后=%r 拆掉后=%r"
      % (d.get("stillOpen"), d.get("still123456"), d.get("htmlMid"), d.get("htmlNow")))

d = jsj("""(function(){
  /* Enter 提交 → 富标签真的写进文档 DOM 并进历史 */
  var inp = document.querySelector('#rpBody .xl-edit');
  if (!inp) return '{"miss":1}';
  var sel = window.getSelection(); var tn = inp.firstChild;
  var rg = document.createRange(); rg.setStart(tn, 1); rg.setEnd(tn, 3);
  sel.removeAllRanges(); sel.addRange(rg);
  HD.Detail.act('bold');
  HD.Detail.act('color', { value: '#ff0000' });       /* 选区还在，接着套字色 */
  inp.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  var td = window.__td(1,0);
  return JSON.stringify({
    html: td.innerHTML, text: td.textContent,
    hasColor: /color:\\s*rgb\\(255, 0, 0\\)|color:\\s*#ff0000/i.test(td.innerHTML)
  });
})()""")
d2 = jsj("""(function(){ var doc = HD.app.activeDoc();
  return JSON.stringify({ label: doc.history.currentLabel() }); })()""")
check("T39b 提交把富标签写进文档：HTML 带 <b> 和字色，纯文本不变，历史可撤销",
      d.get("html") and "<b" in (d.get("html") or "") and d.get("text") == "123456"
      and d.get("hasColor") is True and "写入单元格" in (d2.get("label") or ""),
      "HTML=%r 文本=%s 有字色=%s 历史='%s'"
      % (d.get("html"), d.get("text"), d.get("hasColor"), d2.get("label")))

# ---------------------------------------------------------------- T40 已有 <em>/<b> 的单元格
xl_reset([["!H1", "!H2", "!H3"], ["甲<em>乙</em>丙", "二", "三"], ["四", "五", "六"]], (1, 0))
d = jsj("""(function(){
  var cell = document.querySelector('#rpBody .xl-cell[data-r="1"][data-c="0"]');
  cell.dispatchEvent(new MouseEvent('dblclick',{bubbles:true,cancelable:true}));
  var inp = document.querySelector('#rpBody .xl-edit');
  var rich = inp ? inp.innerHTML : null;              /* 进编辑时 em 必须还在 */
  var em = inp ? inp.querySelector('em') : null;
  var sel = window.getSelection(); var tn = em.firstChild;
  var rg = document.createRange(); rg.setStart(tn, 0); rg.setEnd(tn, 1);
  sel.removeAllRanges(); sel.addRange(rg);
  HD.Detail.act('bold');                              /* em 里再叠一个 b */
  var nested = inp.innerHTML;
  HD.Detail.act('italic');                            /* 选中同一处拆掉 em */
  var unnested = inp.innerHTML;
  return JSON.stringify({ rich: rich, nested: nested, unnested: unnested,
    text: inp.textContent });
})()""")
check("T40 已有 <em>/<b> 的格子：进编辑保留富文本，选中「乙」加粗得到嵌套，再点斜体拆掉",
      d.get("rich") == "甲<em>乙</em>丙" and d.get("nested") == "甲<em><b>乙</b></em>丙"
      and d.get("text") == "甲乙丙"
      and "乙</b>" in (d.get("unnested") or "")
      and "<em" not in (d.get("unnested") or ""),
      "进编辑=%r 叠加粗=%r 拆斜体=%r 文本=%s"
      % (d.get("rich"), d.get("nested"), d.get("unnested"), d.get("text")))

# ---------------------------------------------------------------- T41 设置代码（事件绑定）
d = jsj("""(function(){
  var doc = HD.app.activeDoc(), cd = doc.contentDoc();
  doc.select(HD.pathOf(cd.querySelector('#t'), cd.documentElement));
  HD.Panel.open('setCode');
  var sel = document.querySelector('#rpBody .setcode-evsel');
  sel.value = 'click';
  sel.dispatchEvent(new Event('change',{bubbles:true}));
  var ta = document.querySelector('#rpBody .setcode-code');
  ta.value = "alert(1)";
  document.querySelector('#rpBody .setcode-pick .btn-primary').click();
  var t = window.__td ? window.__td(1,0) : null; /* 面板刷新后拿画布元素 */
  var cd2 = HD.app.activeDoc().contentDoc();
  var table = cd2.querySelector('#t');
  return JSON.stringify({
    panel: HD.Panel.current(),
    bound: table.getAttribute('onclick'),
    rows: document.querySelectorAll('#rpBody .setcode-row').length,
    ev: (document.querySelector('#rpBody .setcode-row .setcode-ev')||{}).textContent
  });
})()""")
check("T41 设置代码：选事件写代码 → on* 属性真的写到元素上，面板列出已绑定",
      d.get("panel") == "setCode" and d.get("bound") == "alert(1)"
      and d.get("rows") == 1 and d.get("ev") == "onclick",
      "panel=%s onclick=%r 已绑定行=%s 事件=%s"
      % (d.get("panel"), d.get("bound"), d.get("rows"), d.get("ev")))

d = jsj("""(function(){
  var doc = HD.app.activeDoc(), cd = doc.contentDoc();
  /* class 快捷行 */
  var clsIn = document.querySelector('#rpBody .setcode-cls');
  clsIn.value = 'btn hd-sel card';
  var btns = document.querySelectorAll('#rpBody .setcode-pick .btn');
  btns[btns.length - 1].click();                       /* 「写入 class」 */
  var table = cd.querySelector('#t');
  var cls = table.getAttribute('class');
  /* 解除绑定 */
  var del = document.querySelector('#rpBody .setcode-row .mini-x');
  del.click();
  return JSON.stringify({
    cls: cls, noRuntimeLeak: cls.indexOf('hd-sel') < 0,
    afterDel: (cd.querySelector('#t').getAttribute('onclick') || '')
  });
})()""")
check("T41b class 快捷行会剔除运行时类；解除绑定清空 on*",
      d.get("cls") == "btn card" and d.get("noRuntimeLeak") is True
      and d.get("afterDel") == "",
      "class=%r 无运行时类=%s 解除后onclick=%r"
      % (d.get("cls"), d.get("noRuntimeLeak"), d.get("afterDel")))

# ---------------------------------------------------------------- T42 标签右键刷新
d = jsj("""(function(){
  var doc = HD.app.activeDoc();
  var hasReload = typeof doc.reload === 'function';
  var html0 = doc.html;
  doc.reload();
  return JSON.stringify({ hasReload: hasReload, same: doc.html === html0 });
})()""")
ok = wait_until("(function(){var d=HD.app.activeDoc();return d&&d.isStable()&&d.contentDoc().querySelector('#t');})()",
                6000, "reload 后重新就绪")
d2 = jsj("""(function(){
  var doc = HD.app.activeDoc();
  var cd = doc.contentDoc();
  return JSON.stringify({
    stable: doc.isStable(),
    hasTable: !!cd.querySelector('#t'),
    cells: cd.querySelectorAll('#t td, #t th').length
  });
})()""")
check("T42 标签右键 › 刷新：整页重载，文档内容还在、交互重新可用",
      d.get("hasReload") is True and d.get("same") is True and ok
      and d2.get("stable") is True and (d2.get("cells") or 0) >= 6,
      "有reload=%s 源码不变=%s 就绪=%s 格子=%s"
      % (d.get("hasReload"), d.get("same"), d2.get("stable"), d2.get("cells")))

# ---------------------------------------------------------------- T43 保存命令
d = jsj("""(function(){
  /* 模拟不支持的浏览器（不真弹保存对话框）：给提示而不是崩溃 */
  var had = typeof window.showSaveFilePicker === 'function';
  var saved = window.showSaveFilePicker;
  window.showSaveFilePicker = undefined;
  try { HD.app.cmd('file.save'); } finally {
    if (had) window.showSaveFilePicker = saved;
  }
  var toast = (document.querySelector('.toast')||{}).textContent || '';
  return JSON.stringify({ stubbed: true, toast: toast });
})()""")
check("T43 保存命令：不支持写盘的环境给提示不崩溃（模拟无 File System Access API）",
      d.get("stubbed") is True and ("另存为" in (d.get("toast") or "")),
      "提示='%s'" % (d.get("toast")))

# ---------------------------------------------------------------- T44 序列化无残留 + 菜单样式
xl_reset([["!H1", "!H2", "!H3"], ["123456", "二", "三"], ["四", "五", "六"]], (1, 0))
d = jsj("""(function(){
  var cell = document.querySelector('#rpBody .xl-cell[data-r="1"][data-c="0"]');
  cell.dispatchEvent(new MouseEvent('dblclick',{bubbles:true,cancelable:true}));
  var inp = document.querySelector('#rpBody .xl-edit');
  var sel = window.getSelection(); var tn = inp.firstChild;
  var rg = document.createRange(); rg.setStart(tn, 1); rg.setEnd(tn, 4);
  sel.removeAllRanges(); sel.addRange(rg);
  HD.Detail.act('bold');
  inp.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  var ser = HD.app.activeDoc().serialize();
  var drop = document.querySelector('#rpBody .xl-drop');
  var disp = drop ? getComputedStyle(drop).display : '';
  var trig = document.querySelector('#rpBody .xl-menu-btn');
  trig.click();
  var dispOpen = getComputedStyle(document.querySelector('#rpBody .xl-drop')).display;
  document.body.dispatchEvent(new MouseEvent('mousedown',{bubbles:true}));
  return JSON.stringify({
    ser: ser, noResidue: ser.indexOf('hd-cell-sel') < 0 && ser.indexOf('hd-cell-anchor') < 0,
    boldKept: ser.indexOf('<b>234</b>') >= 0,
    dispClosed: disp, dispOpen: dispOpen
  });
})()""")
check("T44 序列化无运行时类残留、富标签保留；下拉菜单 display 关/开切换正确",
      d.get("noResidue") is True and d.get("boldKept") is True
      and d.get("dispClosed") == "none" and (d.get("dispOpen") or "") != "none",
      "无残留=%s 富标签保留=%s 关=%s 开=%s"
      % (d.get("noResidue"), d.get("boldKept"), d.get("dispClosed"), d.get("dispOpen")))


# ======================================================================
# T45 属性三来源：标签属性 / 内联 style / #id / .class / 标签选择器
#     —— 按浏览器规则：一个名字只留一行，颜色区分来源
# ======================================================================
T45_DOC = (
    '<!DOCTYPE html><html><head><style>\n'
    '.btn{display:block;color:#111;padding:2px;}\n'
    '#bt1{display:inline-block;}\n'
    'button{margin:4px;}\n'
    '</style></head><body>\n'
    '<button class="btn" id="bt1" display="none" data-x="1" style="color:red;"'
    ' onclick="f(\'bt1\');">点我</button>\n'
    '</body></html>'
)
jsj("HD.app.openHtml('t45.html', %s); 1" % json.dumps(T45_DOC))
wait_until("(function(){var d=HD.app.activeDoc();"
           "return !!(d && d.isStable() && d.contentDoc().querySelector('#bt1'));})()",
           8000, "T45 文档就绪")

d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), el=cd.querySelector('#bt1');
  var props=HD.collectProps(cd, el);
  var srcs=props.map(function(r){return r[2];});
  var merged=HD.attrview.merge(props);
  var counts={}; merged.forEach(function(r){counts[r.name]=(counts[r.name]||0)+1;});
  var disp=merged.filter(function(r){return r.name==='display';});
  var colors=merged.filter(function(r){return r.name==='color';});
  return JSON.stringify({
    srcs: srcs.join(','),
    hasAttr: srcs.indexOf('attr')>=0, hasInline: srcs.indexOf('inline')>=0,
    hasId: srcs.indexOf('id')>=0, hasClass: srcs.indexOf('class')>=0,
    hasTag: srcs.indexOf('tag')>=0,
    dispCount: disp.length,
    dispValue: disp.length? disp[0].value : '',
    dispSrc: disp.length? disp[0].src : '',
    dispShadow: disp.length? disp[0].shadow : '',
    hasDup: Object.keys(counts).some(function(k){return counts[k]>1;}),
    colorRows: colors.length,
    colorValue: colors.length? colors[0].value : ''
  });
})()""")
check("T45 属性来源五种全收得到（标签 / 内联 / #id / .class / 标签选择器）",
      d.get("hasAttr") and d.get("hasInline") and d.get("hasId")
      and d.get("hasClass") and d.get("hasTag"),
      "来源=%s" % d.get("srcs"))
check("T45b 同名只留一行：display 留 CSS 生效值，标签上的降级成备注",
      d.get("dispCount") == 1 and d.get("dispValue") == "inline-block"
      and d.get("dispSrc") == "id" and d.get("dispShadow") == "none",
      "display 行数=%s 值=%s 来源=%s 被顶掉的=%s"
      % (d.get("dispCount"), d.get("dispValue"), d.get("dispSrc"), d.get("dispShadow")))
check("T45c 合并后没有任何重名；内联 color 压过 .class 的 color",
      d.get("hasDup") is False and d.get("colorRows") == 1 and d.get("colorValue") == "red",
      "重名=%s color 行数=%s 值=%s" % (d.get("hasDup"), d.get("colorRows"), d.get("colorValue")))

# 悬浮气泡
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), el=cd.querySelector('#bt1');
  el.dispatchEvent(new MouseEvent('mouseover',{bubbles:true,clientX:40,clientY:40}));
  var tip=document.getElementById('hoverTip');
  return JSON.stringify({
    shown: !tip.hidden,
    dispRows: tip.querySelectorAll('.av-row[data-name="display"]').length,
    rows: tip.querySelectorAll('.av-row').length,
    note: (tip.querySelector('.av-note')||{}).textContent || '',
    srcMark: tip.textContent.indexOf('[#id]') >= 0
  });
})()""")
check("T45d 悬浮气泡：display 只有一行、标出来源、被顶掉的写成行尾备注",
      d.get("shown") is True and d.get("dispRows") == 1 and d.get("rows", 0) >= 4
      and "浏览器忽略" in (d.get("note") or "") and d.get("srcMark") is True,
      "display 行=%s 总行=%s 备注='%s'"
      % (d.get("dispRows"), d.get("rows"), (d.get("note") or "")[:44]))

# 编辑器自己的高亮不该混进来
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), el=cd.querySelector('#bt1');
  doc.select(HD.pathOf(el, cd.documentElement));
  el.dispatchEvent(new MouseEvent('mouseover',{bubbles:true,clientX:40,clientY:40}));
  var names=HD.collectProps(cd,el).map(function(r){return r[0];});
  var leaked=names.filter(function(n){
    return n.indexOf('outline')===0 || n.indexOf('transition')===0;});
  return JSON.stringify({
    selected: el.classList.contains('hd-sel'),
    hovered: el.classList.contains('hd-hover'),
    leaked: leaked.join(',')
  });
})()""")
check("T45e 选中 + 悬浮时也不漏编辑器自己的 outline-* / transition-*（注入样式表被跳过）",
      d.get("selected") is True and d.get("hovered") is True and (d.get("leaked") or "") == "",
      "漏出=%s" % d.get("leaked"))

# 属性面板：上可编辑 / 下只读 CSS
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), el=cd.querySelector('#bt1');
  doc.select(HD.pathOf(el, cd.documentElement));
  HD.Panel.open('attrs');
  var tagKeys=Array.prototype.map.call(
      document.querySelectorAll('#rpBody .attr-row'), function(r){return r.dataset.key;}).join(',');
  var cssRows=document.querySelectorAll('#rpBody .av-cssbox .av-row');
  var cssNames=Array.prototype.map.call(cssRows, function(r){return r.dataset.name;}).join(',');
  return JSON.stringify({
    tagKeys: tagKeys, cssCount: cssRows.length, cssNames: cssNames,
    hasLegend: !!document.querySelector('#rpBody .av-cssbox .av-legend')
  });
})()""")
check("T45f 属性面板：上半「标签属性（可编辑）」+ 下半「CSS 声明（只读）」带来源图例",
      "onclick" in (d.get("tagKeys") or "") and "display" in (d.get("tagKeys") or "")
      and d.get("cssCount", 0) >= 3 and "color" in (d.get("cssNames") or "")
      and "display" in (d.get("cssNames") or "") and d.get("hasLegend") is True,
      "标签键=%s / CSS 行=%s 名字=%s 图例=%s"
      % (d.get("tagKeys"), d.get("cssCount"), d.get("cssNames"), d.get("hasLegend")))

# 元素树下格（SBF「属性」——区是右栏共享的，不再长在面板 DOM 里）
d = jsj("""(function(){
  HD.Panel.open('tree');
  var rows=document.querySelectorAll('#rpBody .tree-row');
  var target=null;
  Array.prototype.forEach.call(rows, function(r){
    if(r.textContent.indexOf('button#bt1') >= 0) target=r;
  });
  if(!target) return JSON.stringify({found:false});
  target.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));
  var slot=document.querySelector('#sbfSlot0 .sbf-slot-body');
  if(!slot) return JSON.stringify({found:true, noSlot:true});
  var names=Array.prototype.map.call(slot.querySelectorAll('.av-row'),
      function(r){return r.dataset.name;}).join(',');
  return JSON.stringify({
    found:true, avRows: slot.querySelectorAll('.av-row').length,
    hasLegend: !!slot.querySelector('.av-legend'), names:names,
    dispRows: slot.querySelectorAll('.av-row[data-name="display"]').length
  });
})()""")
check("T45g 元素树下格也是三来源视图（图例 + display 只一行）",
      d.get("found") is True and d.get("avRows", 0) >= 4 and d.get("hasLegend") is True
      and d.get("dispRows") == 1,
      "av 行=%s 图例=%s display 行=%s 名字=%s"
      % (d.get("avRows"), d.get("hasLegend"), d.get("dispRows"), d.get("names")))
jsj("HD.SBF.closeAll(); 1")

# ======================================================================
# T46 值转义：单行写法（\n \t \\ \"）+ 属性值里的换行存成 &#10; 不折行
# ======================================================================
_VAL_PROBE = 'a\nb\tc\\d"e'
d = jsj("""(function(){
  var x = %s;
  var enc = HD.encodeValue(x);
  return JSON.stringify({
    enc: enc, back: HD.decodeValue(enc), keep: HD.decodeValue(%s),
    hasRealNL: enc.indexOf(String.fromCharCode(10)) >= 0
  });
})()""" % (json.dumps(_VAL_PROBE), json.dumps("\\d+")))
check("T46 值转义写法：\\n \\t \\\\ \\\" 编码后原样解回，认不出的转义（\\d）不被吃掉",
      d.get("back") == _VAL_PROBE and d.get("hasRealNL") is False
      and d.get("keep") == "\\d+" and "\\n" in (d.get("enc") or ""),
      "编码=%r 解回一致=%s 保留=%r"
      % (d.get("enc"), d.get("back") == _VAL_PROBE, d.get("keep")))

T46_DOC = ('<!DOCTYPE html><html><head><style>\n.a{color:red;}\n</style></head>'
           '<body><p id="p1" title="x">hi</p></body></html>')
jsj("HD.app.openHtml('t46.html', %s); 1" % json.dumps(T46_DOC))
wait_until("(function(){var d=HD.app.activeDoc();"
           "return !!(d && d.isStable() && d.contentDoc().querySelector('#p1'));})()",
           8000, "T46 文档就绪")

d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), el=cd.querySelector('#p1');
  var NL=String.fromCharCode(10), TAB=String.fromCharCode(9);
  el.setAttribute('title','L1'+NL+'L2'+TAB+'T');
  el.setAttribute('data-q','say "hi"');
  var ser=doc.serialize();
  var m=ser.match(/title="[^"]*"/);
  var q=ser.match(/data-q="[^"]*"/);
  var st=ser.match(/<style>([\\s\\S]*?)<\\/style>/);
  var parsed=new DOMParser().parseFromString(ser,'text/html');
  var p2=parsed.querySelector('#p1');
  return JSON.stringify({
    titleAttr: m?m[0]:'', qAttr: q?q[0]:'', styleText: st?st[1]:'',
    roundTitle: p2?p2.getAttribute('title'):'', roundQ: p2?p2.getAttribute('data-q'):''
  });
})()""")
check("T46b 属性值里的换行/制表存成 &#10; &#9;，源码不折行，读回一字不差",
      d.get("titleAttr") == 'title="L1&#10;L2&#9;T"' and d.get("roundTitle") == "L1\nL2\tT",
      "序列化=%s 读回=%r" % (d.get("titleAttr"), d.get("roundTitle")))
check("T46c 属性值里的引号存成 &quot;，标签没被写坏",
      d.get("qAttr") == 'data-q="say &quot;hi&quot;"' and d.get("roundQ") == 'say "hi"',
      "序列化=%s 读回=%s" % (d.get("qAttr"), d.get("roundQ")))
check("T46d `<style>` 正文一个字符引用都没被塞进去（哨兵只碰真属性）",
      d.get("styleText") == "\n.a{color:red;}\n",
      "style 正文=%r" % (d.get("styleText")))

d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), el=cd.querySelector('#p1');
  el.textContent='a & b < c > d';
  doc.commit('T46 文本');
  var ser=doc.serialize();
  var back=new DOMParser().parseFromString(ser,'text/html')
      .querySelector('#p1').textContent;
  return JSON.stringify({
    back: back,
    hasRef: ser.indexOf('&amp;')>=0 && ser.indexOf('&lt;')>=0 && ser.indexOf('&gt;')>=0
  });
})()""")
check("T46e 文本里的 & < > 以字符引用写出，读回原样",
      d.get("back") == "a & b < c > d" and d.get("hasRef") is True,
      "读回=%r 引用=%s" % (d.get("back"), d.get("hasRef")))

d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), el=cd.querySelector('#p1');
  el.setAttribute('title','L1'+String.fromCharCode(10)+'L2');
  doc.select(HD.pathOf(el, cd.documentElement));
  HD.Panel.open('attrs');
  var row=document.querySelector('#rpBody .attr-row[data-key="title"]');
  if(!row) return JSON.stringify({found:false});
  row.click(); row.click();
  var inp=document.querySelector('#rpBody .attr-row[data-key="title"] .attr-input');
  if(!inp) return JSON.stringify({found:true, editable:false});
  var shown=inp.value;
  inp.value='A\\\\nB';
  inp.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  return JSON.stringify({found:true, editable:true, shown:shown});
})()""")
d2 = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), el=cd.querySelector('#p1');
  return JSON.stringify({ title: el.getAttribute('title') });
})()""")
check("T46f 属性面板：值里的真换行显示成 \\n（看得见也能编），在面板里敲 \\n 写回真换行",
      d.get("editable") is True and d.get("shown") == "L1\\nL2"
      and d2.get("title") == "A\nB",
      "显示=%r 写回=%r" % (d.get("shown"), d2.get("title")))

# ======================================================================
# T47 代码提示三档：光标处（浮层）/ 底部（取代手册区）/ 从不（只留手册）
# ======================================================================
d = jsj("""(function(){
  HD.store.del('suggestMode');
  HD.Panel.open('code');
  var ed = HD.Panel.getEditor('code');
  var box = document.querySelector('#rpBody .suggest-mode');
  if(!box) return JSON.stringify({found:false});
  return JSON.stringify({
    found:true,
    opts: Array.prototype.map.call(box.options, function(o){return o.value;}).join(','),
    current: box.value, api: ed.suggestMode()
  });
})()""")
check("T47 代码面板多了「提示」三档下拉（光标处/底部/从不），默认光标处",
      d.get("found") is True and d.get("opts") == "cursor,bottom,off"
      and d.get("current") == "cursor" and d.get("api") == "cursor",
      "档位=%s 当前=%s" % (d.get("opts"), d.get("current")))

d = jsj("""(function(){
  var ed=HD.Panel.getEditor('code');
  ed.setSuggestMode('cursor');
  var ta=document.querySelector('#rpBody .code-area');
  ta.value='<di'; ta.selectionStart=ta.selectionEnd=3;
  ta.dispatchEvent(new Event('input',{bubbles:true}));
  return JSON.stringify({
    floatShown: !document.querySelector('#rpBody .suggest').hidden,
    floatItems: document.querySelectorAll('#rpBody .suggest .sug-item').length,
    bottomRows: document.querySelectorAll('#rpBody .manual-list .sug-manual-row').length
  });
})()""")
check("T47b 光标处档：浮层弹出来（盖在代码上），手册区里不放候选",
      d.get("floatShown") is True and d.get("floatItems", 0) >= 1
      and d.get("bottomRows") == 0,
      "浮层=%s 浮层候选=%s 手册区候选=%s"
      % (d.get("floatShown"), d.get("floatItems"), d.get("bottomRows")))

d = jsj("""(function(){
  var ed=HD.Panel.getEditor('code');
  ed.setSuggestMode('bottom');
  var ta=document.querySelector('#rpBody .code-area');
  ta.value='<di'; ta.selectionStart=ta.selectionEnd=3;
  ta.dispatchEvent(new Event('input',{bubbles:true}));
  var rows=document.querySelectorAll('#rpBody .manual-list .sug-manual-row');
  var shown={ floatHidden: document.querySelector('#rpBody .suggest').hidden,
              manualOpen: !document.querySelector('#rpBody .manual').hidden,
              rows: rows.length };
  var hit=HD.searchKeywords('html','<di')[0];
  var expect=hit.ins.replace('$','');
  ta.dispatchEvent(new KeyboardEvent('keydown',{key:'1',bubbles:true}));
  shown.afterPick = ta.value; shown.expect = expect;
  return JSON.stringify(shown);
})()""")
check("T47c 底部档：浮层不弹了、候选挪到手册区，1~9 照样能插",
      d.get("floatHidden") is True and d.get("manualOpen") is True
      and d.get("rows", 0) >= 1 and d.get("afterPick") == d.get("expect"),
      "浮层收=%s 手册开=%s 候选=%s 插入后=%s（应=%s）"
      % (d.get("floatHidden"), d.get("manualOpen"), d.get("rows"),
         d.get("afterPick"), d.get("expect")))

d = jsj("""(function(){
  var ed=HD.Panel.getEditor('code');
  ed.setSuggestMode('off');
  var ta=document.querySelector('#rpBody .code-area');
  ta.value='<di'; ta.selectionStart=ta.selectionEnd=3;
  ta.dispatchEvent(new Event('input',{bubbles:true}));
  return JSON.stringify({
    floatHidden: document.querySelector('#rpBody .suggest').hidden,
    floatItems: document.querySelectorAll('#rpBody .suggest .sug-item').length,
    bottomRows: document.querySelectorAll('#rpBody .manual-list .sug-manual-row').length
  });
})()""")
check("T47d 从不档：一条候选都不弹、也不占手册区",
      d.get("floatHidden") is True and d.get("floatItems") == 0
      and d.get("bottomRows") == 0,
      "浮层收=%s 浮层候选=%s 手册区候选=%s"
      % (d.get("floatHidden"), d.get("floatItems"), d.get("bottomRows")))

d = jsj("""(function(){
  HD.Panel.getEditor('code').setSuggestMode('bottom');
  var stored=HD.store.get('suggestMode');
  HD.Panel.open('code');                       // 重开一次面板
  var ed2=HD.Panel.getEditor('code');
  return JSON.stringify({
    stored: stored, mode2: ed2.suggestMode(),
    box2: document.querySelector('#rpBody .suggest-mode').value
  });
})()""")
check("T47e 选过的档位写进配置，重开面板还是这一档",
      d.get("stored") == "bottom" and d.get("mode2") == "bottom"
      and d.get("box2") == "bottom",
      "配置=%s 重开=%s 下拉=%s" % (d.get("stored"), d.get("mode2"), d.get("box2")))
# 收尾：把偏好清掉，别泄漏给下一轮
jsj("HD.store.del('suggestMode'); HD.Panel.open('code'); 1")

# ======================================================================
# T48 设置代码：打开面板就认出手上已有的数据（用户给的原例）
#     <button onclick="f('bt1');" id="bt1">
# ======================================================================
T48_DOC = ('<!DOCTYPE html><html><body>'
           '<button onclick="f(\'bt1\');" id="bt1">按我</button>'
           '</body></html>')
jsj("HD.app.openHtml('t48.html', %s); 1" % json.dumps(T48_DOC))
wait_until("(function(){var d=HD.app.activeDoc();"
           "return !!(d && d.isStable() && d.contentDoc().querySelector('#bt1'));})()",
           8000, "T48 文档就绪")

d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), el=cd.querySelector('#bt1');
  doc.select(HD.pathOf(el, cd.documentElement));
  HD.Panel.open('setCode');
  var sel=document.querySelector('#rpBody .setcode-evsel');
  var ta=document.querySelector('#rpBody .setcode-code');
  return JSON.stringify({
    ev: sel? sel.value : '', code: ta? ta.value : '',
    boundRows: document.querySelectorAll('#rpBody .setcode-row').length
  });
})()""")
check("T48 设置代码：打开就自动挑中已绑的 onclick、把已有代码读进代码框",
      d.get("ev") == "click" and d.get("code") == "f('bt1');" and d.get("boundRows", 0) >= 1,
      "选中事件=%s 代码=%r 已绑行=%s" % (d.get("ev"), d.get("code"), d.get("boundRows")))

d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), el=cd.querySelector('#bt1');
  var ta=document.querySelector('#rpBody .setcode-code');
  ta.value='a();\\\\nb();';                     // 单行写法：反斜杠 n
  document.querySelector('#rpBody .setcode-pick .btn-primary').click();
  return JSON.stringify({ attr: el.getAttribute('onclick') });
})()""")
d2 = jsj("""(function(){
  var ta=document.querySelector('#rpBody .setcode-code');
  return JSON.stringify({ code: ta? ta.value : '' });
})()""")
check("T48b 代码框里敲 \\n 写回元素的是真换行，重新显示又变回 \\n",
      d.get("attr") == "a();\nb();" and d2.get("code") == "a();\\nb();",
      "写回=%r 重显=%r" % (d.get("attr"), d2.get("code")))


# ======================================================================
# T49 SBF 下格区：多开 / 覆盖 vs 双开 / 最小化 / 彻底关闭 / 顶栏管理条
#     规矩（和 Python 版同一套）：可以开任意多个，**同时最多显示两个**；
#     发起者决定摆位 —— 外部入口（右键 / 快捷键 / 菜单勾选）= 覆盖，
#     SBF 内部互跳 = 双开（来源在上、新开的在下）。
# ======================================================================
T49_DOC = (
    '<!DOCTYPE html><html><head><style>\n'
    'table{border-collapse:collapse;}\n'
    '#tb1 td{border:1px solid #ccc;padding:2px 6px;}\n'
    '</style></head><body>\n'
    '<h1 id="h1">标题</h1>\n'
    '<table id="tb1"><tr><td>A1</td><td>B1</td></tr>'
    '<tr><td>A2</td><td>B2</td></tr></table>\n'
    '</body></html>'
)
jsj("HD.app.openHtml('t49.html', %s); 1" % json.dumps(T49_DOC))
wait_until("(function(){var d=HD.app.activeDoc();"
           "return !!(d && d.isStable() && d.contentDoc().querySelector('#tb1'));})()",
           8000, "T49 文档就绪")
jsj("HD.SBF.closeAll(); 1")

# ① 树里右键 h1 → 下格区开 AE（外部入口 → 覆盖显示位）
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), h1=cd.querySelector('#h1');
  doc.select(HD.pathOf(h1, cd.documentElement));
  HD.Panel.open('tree');
  var rows=document.querySelectorAll('#rpBody .tree-row'), hit=null;
  Array.prototype.forEach.call(rows, function(r){
    if (r.textContent.indexOf('h1#h1') >= 0) hit=r;
  });
  if (!hit) return JSON.stringify({noRow:true});
  hit.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));
  var m = HD.SBF.metaOf('attrs') || {};
  return JSON.stringify({
    shown: HD.SBF.displayed(), cur: HD.SBF.current(), kind: m.kind, owner: m.owner,
    zoneShown: !document.getElementById('sbfZone').hidden,
    from: m.opened_from
  });
})()""")
check("T49a 树里右键节点 → 开 AE（属性）· 外部入口 = 覆盖显示位",
      d.get("shown") == ["attrs"] and d.get("kind") == "AE" and d.get("owner") == "tree"
      and d.get("zoneShown") is True and d.get("from") == "",
      "显示=%s kind=%s 归属=%s 下格区=%s 来源=%r"
      % (d.get("shown"), d.get("kind"), d.get("owner"), d.get("zoneShown"), d.get("from")))

# ② AE 里点「编辑文本」→ 总管认出发起者 → 双开（属性在上、文本在下）
d = jsj("""(function(){
  var node = HD.SBF.get('attrs');
  var bs = node.querySelectorAll('.sbf-btn'), btn=null;
  Array.prototype.forEach.call(bs, function(b){ if (b.textContent === '编辑文本') btn=b; });
  if (!btn) return JSON.stringify({noBtn:true});
  btn.click();
  var m = HD.SBF.metaOf('text') || {};
  return JSON.stringify({
    shown: HD.SBF.displayed(), dual: HD.SBF.host().isDual(),
    from: m.opened_from, kind: m.kind,
    slot0: !!document.querySelector('#sbfSlot0 .sbf-slot-body .sbf-box'),
    heads: document.querySelectorAll('.sbf-slot-head:not([hidden])').length
  });
})()""")
check("T49b SBF 内互跳（属性 → 文本）→ 双开：来源在上、新开的在下",
      d.get("shown") == ["attrs", "text"] and d.get("dual") is True
      and d.get("from") == "attrs" and d.get("kind") == "TE" and d.get("heads") == 2,
      "显示=%s 双开=%s 来源=%r kind=%s 块头=%s"
      % (d.get("shown"), d.get("dual"), d.get("from"), d.get("kind"), d.get("heads")))

# ③ 外部开 DE（选中表格格子 → 右键格子）→ 覆盖双开：AE/TE 变不可见但仍开着
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), tb=cd.querySelector('#tb1');
  doc.select(HD.pathOf(tb, cd.documentElement));
  HD.Panel.open('detail');
  var cell=document.querySelector('#rpBody .xl-cell[data-r="0"][data-c="0"]');
  if (!cell) return JSON.stringify({noCell:true});
  cell.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));
  var ents={}; HD.SBF.entries().forEach(function(e){ ents[e.key]=e.shown; });
  return JSON.stringify({
    shown: HD.SBF.displayed(), dual: HD.SBF.host().isDual(),
    keys: HD.SBF.keys().sort(), shownMap: ents,
    cellHTML: (HD.SBF.get('cellText') || {querySelector:function(){return null;}})
      && document.querySelector('#sbfSlot0 .sbf-rte')
      ? document.querySelector('#sbfSlot0 .sbf-rte').innerHTML : ''
  });
})()""")
check("T49c 外部入口开 DE → 覆盖双开：DE 独占前台，AE/TE 只隐不关",
      d.get("shown") == ["cellText"] and d.get("dual") is False
      and d.get("keys") == ["attrs", "cellText", "text"]
      and d.get("shownMap", {}).get("attrs") is False
      and d.get("shownMap", {}).get("text") is False
      and d.get("cellHTML") == "A1",
      "显示=%s 双开=%s 开着的=%s 勾选态=%s 格内容=%r"
      % (d.get("shown"), d.get("dual"), d.get("keys"), d.get("shownMap"), d.get("cellHTML")))

# ④ DE 里点「格子属性」→ 双开（文本在上、属性在下）
d = jsj("""(function(){
  var node=HD.SBF.get('cellText');
  var bs=node.querySelectorAll('.sbf-btn'), btn=null;
  Array.prototype.forEach.call(bs, function(b){ if (b.textContent === '格子属性') btn=b; });
  if (!btn) return JSON.stringify({noBtn:true});
  btn.click();
  var m = HD.SBF.metaOf('cellAttr') || {};
  return JSON.stringify({
    shown: HD.SBF.displayed(), from: m.from, kind: m.kind,
    opened_from: m.opened_from, point: m.point,
    attrRows: document.querySelectorAll('#sbfSlot1 .av-row').length
  });
})()""")
check("T49d 文本 → 格子属性 互跳 → 双开，属性带 kind/指向/来源",
      d.get("shown") == ["cellText", "cellAttr"] and d.get("kind") == "AE"
      and d.get("opened_from") == "cellText" and d.get("point") == "<table>"
      and d.get("attrRows", 0) >= 2,
      "显示=%s kind=%s 来源=%s 指向=%s 属性行=%s"
      % (d.get("shown"), d.get("kind"), d.get("opened_from"), d.get("point"), d.get("attrRows")))

# ⑤ 显示位上的块头 `−` 最小化：移出显示位，SBF 还开着、内容不丢
d = jsj("""(function(){
  document.querySelector('#sbfSlot1 .sbf-mini').click();
  var ents={}; HD.SBF.entries().forEach(function(e){ ents[e.key]=e.shown; });
  return JSON.stringify({
    shown: HD.SBF.displayed(), stillOpen: HD.SBF.isOpen('cellAttr'),
    shownMap: ents, slot1Hidden: document.getElementById('sbfSlot1').hidden
  });
})()""")
check("T49e 块头「−」= 最小化：移出显示位，SBF 还开着、单显恢复占满",
      d.get("shown") == ["cellText"] and d.get("stillOpen") is True
      and d.get("shownMap", {}).get("cellAttr") is False and d.get("slot1Hidden") is True,
      "显示=%s 还开着=%s 勾选态=%s 下格隐藏=%s"
      % (d.get("shown"), d.get("stillOpen"), d.get("shownMap"), d.get("slot1Hidden")))

# ⑥ 块头 `✕` 彻底关闭（先落盘）→ 回到上次打开的那个
d = jsj("""(function(){
  /* 格子在被测文档（iframe）里，不在主文档 —— 选它要走 contentDoc */
  var cd = HD.app.activeDoc().contentDoc();
  var cell = cd.querySelector('#tb1 tr:first-child td:first-child');
  document.querySelector('#sbfSlot0 .sbf-rte').innerHTML = 'X1改了';
  document.querySelector('#sbfSlot0 .sbf-kill').click();
  var hist = HD.app.activeDoc().history.currentLabel();
  return JSON.stringify({
    shown: HD.SBF.displayed(), open: HD.SBF.isOpen('cellText'),
    keys: HD.SBF.keys().sort(), cellHTML: cell.innerHTML, hist: hist
  });
})()""")
check("T49f 块头「✕」= 彻底关闭（先落盘）：未提交内容写回格子、前台回到剩下的",
      d.get("shown") == ["cellAttr"] and d.get("open") is False
      and d.get("keys") == ["attrs", "cellAttr", "text"]
      and d.get("cellHTML") == "X1改了" and "写入单元格 A1" in (d.get("hist") or ""),
      "显示=%s 还开着=%s 开着的=%s 格内容=%r 历史=%r"
      % (d.get("shown"), d.get("open"), d.get("keys"), d.get("cellHTML"), d.get("hist")))

# ⑦ 顶栏管理条：每个开着的 SBF 一块 [标题][−][✕]，按下去 = 切到它；「双开」按钮
d = jsj("""(function(){
  var chips=document.querySelectorAll('#sbfChips .sbf-chip');
  var parts=[];
  Array.prototype.forEach.call(chips, function(c){
    parts.push((c.querySelector('.sbf-tab')?'t':'-')
             + (c.querySelector('.sbf-mini')?'m':'-')
             + (c.querySelector('.sbf-kill')?'k':'-'));
  });
  var chipsBefore=chips.length;
  chips[0].querySelector('.sbf-tab').click();
  var afterTab = HD.SBF.current();
  var order = HD.SBF.keys();
  var beforeDual = HD.SBF.displayed();
  document.getElementById('sbfDual').click();
  var afterDual = HD.SBF.displayed();
  document.getElementById('sbfDual').click();
  return JSON.stringify({
    chips: chipsBefore, parts: parts.join(','), afterTab: afterTab,
    order: order, beforeDual: beforeDual, afterDual: afterDual,
    now: HD.SBF.displayed(),
    dualDisabledWhenOne: (function(){
      HD.SBF.closeAll(); HD.SBF.command('open', {key:'x', node:document.createElement('div'),
        title:'x', kind:'DE', owner:'detail'});
      var dis = document.getElementById('sbfDual').disabled;
      HD.SBF.closeAll();
      return dis;
    })()
  });
})()""")
check("T49g 管理条：每块 [标题][−][✕] 齐全；标题点击 = 切到它；「双开」摆最后两个、只剩一个时禁用",
      d.get("chips") == 3 and d.get("parts") == "tmk,tmk,tmk"
      and d.get("afterTab") == "attrs"
      and d.get("afterDual") == d.get("order", [])[-2:]
      and d.get("afterDual") == ["text", "cellAttr"]
      and d.get("now") == ["cellAttr"]
      and d.get("dualDisabledWhenOne") is True,
      "块数=%s 部件=%s 点标题后=%s 顺序=%s 双开后=%s 再点=%s 单块禁用=%s"
      % (d.get("chips"), d.get("parts"), d.get("afterTab"), d.get("order"),
         d.get("afterDual"), d.get("now"), d.get("dualDisabledWhenOne")))

# ======================================================================
# T50 页头第 5 个菜单「SBF」：动态列出 / 勾选 = 覆盖显示 / ✕ 删除 / 跨面板自动切
# ======================================================================
d = jsj("""(function(){
  HD.SBF.closeAll();
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), tb=cd.querySelector('#tb1');
  doc.select(HD.pathOf(tb, cd.documentElement));
  HD.Panel.open('detail');
  var cell=document.querySelector('#rpBody .xl-cell[data-r="1"][data-c="1"]');
  cell.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));
  var node=HD.SBF.get('cellText');
  var bs=node.querySelectorAll('.sbf-btn'), b2=null;
  Array.prototype.forEach.call(bs, function(b){ if (b.textContent === '格子属性') b2=b; });
  b2.click();                                   // 双开：cellText + cellAttr
  var btns=document.querySelectorAll('.menu-btn');
  btns[btns.length-1].click();
  var pop=document.querySelector('.menu-pop-sbf');
  if (!pop) return JSON.stringify({noPop:true});
  var rows=pop.querySelectorAll('.menu-sbf-row');
  var labels=Array.prototype.map.call(rows, function(r){
    return r.querySelector('span').textContent; }).join(' | ');
  var checked=Array.prototype.map.call(rows, function(r){
    return r.querySelector('input').checked ? 1 : 0; }).join('');
  return JSON.stringify({
    menuLabel: btns[btns.length-1].textContent,
    explain: (pop.querySelector('.menu-explain').textContent || '').slice(0, 24),
    hasLegend: pop.querySelector('.menu-explain').textContent.indexOf('DE = ') >= 0,
    rows: rows.length, labels: labels, checked: checked
  });
})()""")
check("T50 页头第 5 个菜单「SBF」：说明行含类型图例，每个开着的 SBF 一行、勾选态 = 显示态",
      d.get("menuLabel") == "SBF" and d.get("rows") == 2 and d.get("checked") == "11"
      and d.get("hasLegend") is True and "DE" in (d.get("labels") or "")
      and "AE" in (d.get("labels") or ""),
      "菜单=%s 行数=%s 勾选=%s 图例=%s 行=%s"
      % (d.get("menuLabel"), d.get("rows"), d.get("checked"), d.get("hasLegend"), d.get("labels")))

# 勾掉一行 = 最小化（还开着）；勾上一个别的面板的 = 自动切面板并显示
d = jsj("""(function(){
  var pop=document.querySelector('.menu-pop-sbf');
  var rows=pop.querySelectorAll('.menu-sbf-row');
  var cb0=rows[0].querySelector('input');
  cb0.checked=false; cb0.dispatchEvent(new Event('change',{bubbles:true}));
  var afterHide=HD.SBF.displayed(), stillOpen=HD.SBF.isOpen('cellText');
  var repaintRows=document.querySelectorAll('.menu-pop-sbf .menu-sbf-row');
  return JSON.stringify({afterHide:afterHide, stillOpen:stillOpen, rows:repaintRows.length});
})()""")
check("T50b 取消勾选 = 最小化：移出显示位但 SBF 还开着，菜单当场重画",
      d.get("afterHide") == ["cellAttr"] and d.get("stillOpen") is True and d.get("rows") == 2,
      "显示=%s 还开着=%s 行数=%s" % (d.get("afterHide"), d.get("stillOpen"), d.get("rows")))

d = jsj("""(function(){
  var pop=document.querySelector('.menu-pop-sbf');
  var rows=pop.querySelectorAll('.menu-sbf-row');
  var cb0=rows[0].querySelector('input');
  cb0.checked=true; cb0.dispatchEvent(new Event('change',{bubbles:true}));
  return JSON.stringify({shown:HD.SBF.displayed(), cur:HD.SBF.current(),
                         keys:HD.SBF.keys()});
})()""")
check("T50c 勾上「显示」= 覆盖显示位（不是追加）",
      d.get("shown") == ["cellText"] and d.get("cur") == "cellText",
      "显示=%s 前台=%s 开着=%s" % (d.get("shown"), d.get("cur"), d.get("keys")))

d = jsj("""(function(){
  /* 造一个归别的面板的 SBF：树里右键 → AE；再回「SBF」菜单勾它 → 自动切回 tree 面板 */
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), h1=cd.querySelector('#h1');
  doc.select(HD.pathOf(h1, cd.documentElement));
  HD.Panel.open('tree');
  var rows=document.querySelectorAll('#rpBody .tree-row'), hit=null;
  Array.prototype.forEach.call(rows, function(r){ if (r.textContent.indexOf('h1#h1')>=0) hit=r; });
  hit.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));
  HD.SBF.command('hide', {key:'attrs'});
  /* 先回到表格上再开细节编辑 —— 挑选中 h1 时这个面板「没有表格」，重建时它自己那两块
     SBF 交不回来，会被按协议丢掉（Python 版同理，不是 bug）。后面的 ✕ 得有个真的
     开着的 SBF 可删，所以这里把上下文还原。 */
  doc.select(HD.pathOf(cd.querySelector('#tb1'), cd.documentElement));
  HD.Panel.open('detail');                       // 前台换成细节编辑
  HD.Menubar.closeAll();                         // 上个菜单还开着：再点同一个按钮是「切换关闭」
  var btns=document.querySelectorAll('.menu-btn');
  btns[btns.length-1].click();
  var target=document.querySelector('.menu-pop-sbf .menu-sbf-row[data-key="attrs"]');
  if (!target) return JSON.stringify({noAE:true});
  var cb=target.querySelector('input');
  cb.checked=true; cb.dispatchEvent(new Event('change',{bubbles:true}));
  return JSON.stringify({
    shown:HD.SBF.displayed(), panel:HD.Panel.current(), hasAttrBox:!!document.querySelector('#rpBody .tree-row'),
    keys:HD.SBF.keys()
  });
})()""")
check("T50d 勾上一个别的面板的 SBF → 自动切到那个面板并显示它",
      d.get("shown") == ["attrs"] and d.get("panel") == "tree" and d.get("hasAttrBox") is True
      and sorted(d.get("keys") or []) == ["attrs", "cellAttr", "cellText"],
      "显示=%s 前台面板=%s 树在=%s 开着=%s"
      % (d.get("shown"), d.get("panel"), d.get("hasAttrBox"), d.get("keys")))

d = jsj("""(function(){
  var pop=document.querySelector('.menu-pop-sbf');
  var rows=pop?pop.querySelectorAll('.menu-sbf-row'):[];
  var before=HD.SBF.keys().length;
  var labels=Array.prototype.map.call(rows, function(r){ return r.querySelector('span').textContent; });
  var target=document.querySelector('.menu-pop-sbf .menu-sbf-row[data-key="cellText"]');
  if (!target) return JSON.stringify({noDE:true, pop:!!pop, labels:labels, keys:HD.SBF.keys()});
  target.querySelector('.sbf-row-x').click();
  return JSON.stringify({before:before, after:HD.SBF.keys().length, open:HD.SBF.isOpen('cellText'),
                         menuOpen:!!document.querySelector('.menu-pop-sbf')});
})()""")
check("T50e 菜单行末尾 ✕ = 彻底关闭这个 SBF（管理器里也没了）",
      d.get("before", 0) - d.get("after", 0) == 1 and d.get("open") is False,
      "删前=%s 删后=%s 还开着=%s 行=%s 开着=%s"
      % (d.get("before"), d.get("after"), d.get("open"), d.get("labels"), d.get("keys")))
# ======================================================================
# T51 快捷打开：总管按「谁能造」挑面板（外部入口不落空）· 焦点在 SBF 里不改判
# ======================================================================
d = jsj("""(function(){
  HD.SBF.closeAll();
  HD.SBF.log.length = 0; HD.SBF.trace.length = 0;
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), tb=cd.querySelector('#tb1');
  doc.select(HD.pathOf(tb, cd.documentElement));
  HD.Panel.open('tree');                          // 前台 = 元素树（它造不出 DE）
  document.dispatchEvent(new KeyboardEvent('keydown',
    {key:'q', ctrlKey:true, altKey:true, bubbles:true, cancelable:true}));
  /* 记录里找最后一条「挑面板」的痕迹：DE@<面板> —— 证明总管是按「谁能造」选的，
     而不是拿前台面板硬开。（挑完之后面板自己那条 open 记录会排在它后面。） */
  var pick = null;
  HD.SBF.trace.forEach(function(t){ if (t[0] === 'quick_open') pick = t; });
  return JSON.stringify({
    shown:HD.SBF.displayed(), panel:HD.Panel.current(),
    lastCmd:pick?pick[0]:'', lastTarget:pick?pick[1]:'', lastOrigin:pick?pick[2]:'',
    key:HD.SBF.current()
  });
})()""")
check("T51a 真按 Ctrl+Alt+Q：前台面板造不出 DE → 总管换上细节编辑并真的开出来",
      d.get("shown") == ["cellText"] and d.get("panel") == "detail"
      and d.get("lastTarget") == "DE@detail",
      "显示=%s 前台=%s 记录=%s" % (d.get("shown"), d.get("panel"), d.get("lastTarget")))

d = jsj("""(function(){
  /* 焦点落在 DE 的编辑区里 → 总管认得出「现在在哪个 SBF 里」，
     但下一条**外部**命令仍然是外部发起（覆盖），不会被误记成 DE 发的 */
  HD.SBF.closeAll();
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), h1=cd.querySelector('#h1');
  doc.select(HD.pathOf(h1, cd.documentElement));
  HD.Panel.open('tree');
  var rows=document.querySelectorAll('#rpBody .tree-row'), hit=null;
  Array.prototype.forEach.call(rows, function(r){ if (r.textContent.indexOf('h1#h1')>=0) hit=r; });
  hit.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));
  /* 焦点落在 SBF 里的控件上（按钮 / 输入框都行）→ 总管认得出「现在在哪个 SBF 里」，
     但下一条**外部**命令仍然是外部发起（覆盖），不会被误记成这个 SBF 发的 */
  var inside=document.querySelector('#sbfSlot0 .sbf-btn');
  var focusKey=null;
  if (inside) { inside.focus(); focusKey=HD.SBF.host().originFromFocus(); }
  var before=HD.SBF.displayed();
  document.dispatchEvent(new KeyboardEvent('keydown',
    {key:'t', ctrlKey:true, altKey:true, bubbles:true, cancelable:true}));
  var m=HD.SBF.metaOf('text')||{};
  return JSON.stringify({
    focusKey:focusKey, before:before, after:HD.SBF.displayed(),
    from:m.opened_from, kind:m.kind, panel:HD.Panel.current()
  });
})()""")
check("T51b 焦点落在 SBF 里只用于「认得出」；外部命令仍算外部 → 覆盖，来源不记",
      d.get("focusKey") == "attrs" and d.get("before") == ["attrs"]
      and d.get("after") == ["text"] and d.get("from") == "" and d.get("kind") == "TE",
      "焦点归属=%s 之前=%s 之后=%s 来源=%r"
      % (d.get("focusKey"), d.get("before"), d.get("after"), d.get("from")))

d = jsj("""(function(){
  /* 没有目标时给提示、不静默 */
  HD.SBF.closeAll();
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  doc.clearSelection();
  HD.Panel.open('tree');
  HD.app.cmd('sbf.quick.cellText');
  var t=document.getElementById('toast');
  return JSON.stringify({shown:HD.SBF.displayed(), toast:t.textContent, cls:t.className});
})()""")
check("T51c 没有目标时不静默：给一条提示，一格都不开",
      d.get("shown") == [] and "没找到" in (d.get("toast") or ""),
      "显示=%s 提示=%r" % (d.get("shown"), d.get("toast")))

# ======================================================================
# T52 面板重建协议：落盘 → 记住 → 重开 → 没交回来的丢掉 → 显示位照实摆回
# ======================================================================
d = jsj("""(function(){
  HD.SBF.closeAll();
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), tb=cd.querySelector('#tb1');
  doc.select(HD.pathOf(tb, cd.documentElement));
  HD.Panel.open('detail');
  var cell=document.querySelector('#rpBody .xl-cell[data-r="0"][data-c="1"]');
  cell.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));
  var node=HD.SBF.get('cellText');
  var bs=node.querySelectorAll('.sbf-btn'), b2=null;
  Array.prototype.forEach.call(bs, function(b){ if (b.textContent === '格子属性') b2=b; });
  b2.click();                                    // 双开：cellText + cellAttr
  var before=HD.SBF.displayed();
  /* 改点东西但不提交，然后**整面板重建**（refresh = 走重建协议） */
  document.querySelector('#sbfSlot0 .sbf-rte').innerHTML = 'B1改了';
  HD.Panel.refresh();
  var ents={}; HD.SBF.entries().forEach(function(e){ ents[e.key]=e.shown; });
  return JSON.stringify({
    before:before, after:HD.SBF.displayed(), keys:HD.SBF.keys().sort(),
    shownMap:ents,
    cellHTML:cd.querySelector('#tb1 tr:first-child td:nth-child(2)').innerHTML,
    boxCount:document.querySelectorAll('#sbfZone .sbf-slot-body .sbf-box').length,
    headCount:document.querySelectorAll('.sbf-slot-head:not([hidden])').length
  });
})()""")
check("T52a 面板重建：未落盘内容先落盘、SBF 用新节点交回来、显示位照原样摆回",
      d.get("before") == ["cellText", "cellAttr"] and d.get("after") == ["cellText", "cellAttr"]
      and d.get("keys") == ["cellAttr", "cellText"]
      and d.get("cellHTML") == "B1改了" and d.get("boxCount") == 2 and d.get("headCount") == 2,
      "重建前=%s 重建后=%s 开着的=%s 格内容=%r 格数=%s 块头=%s"
      % (d.get("before"), d.get("after"), d.get("keys"), d.get("cellHTML"),
         d.get("boxCount"), d.get("headCount")))

d = jsj("""(function(){
  /* 用户把一个都不显示 → 重建后还是「一个都不显示」，不许自作主张打开最后一个 */
  HD.SBF.command('hide', {key:'cellText'});
  HD.SBF.command('hide', {key:'cellAttr'});
  var before=HD.SBF.displayed();
  HD.Panel.refresh();
  var after=HD.SBF.displayed();                  // 现取（后面的 show 会改显示位）
  var openAfter=HD.SBF.keys();
  var zoneHidden=document.getElementById('sbfZone').hidden;
  /* 再演示另一个方向：切到别的面板再切回来，会话还在 */
  HD.SBF.command('show', {key:'cellAttr'});
  HD.Panel.open('tree');
  var mid=HD.SBF.displayed();
  HD.Panel.open('detail');
  return JSON.stringify({
    before:before, after:after, openAfter:openAfter,
    zoneHidden:zoneHidden, mid:mid, finalShown:HD.SBF.displayed(),
    finalKeys:HD.SBF.keys().sort()
  });
})()""")
check("T52b 显示位为空时重建不替用户打开；切面板来回走 SBF 会话不丢",
      d.get("before") == [] and d.get("after") == [] and d.get("zoneHidden") is True
      and d.get("openAfter") == ["cellText", "cellAttr"] and d.get("mid") == ["cellAttr"]
      and d.get("finalShown") == ["cellAttr"]
      and d.get("finalKeys") == ["cellAttr", "cellText"],
      "空重建：前=%s 后=%s 区隐藏=%s；来回：中=%s 终=%s 开着的=%s"
      % (d.get("before"), d.get("after"), d.get("zoneHidden"), d.get("mid"),
         d.get("finalShown"), d.get("finalKeys")))

d = jsj("""(function(){
  /* 换文档：锚点清掉 → 重建时交不回来 → 由 rebuildEnd 收尾丢掉（不留幻影） */
  HD.app.openHtml('t52.html', '<!DOCTYPE html><html><body><p id="p2">另一页</p></body></html>');
  HD.Panel.refresh();
  return JSON.stringify({keys:HD.SBF.keys(), shown:HD.SBF.displayed()});
})()""")
# 新文档还在 srcdoc 重载里（contentDocument 是空壳、面板只能说「还没渲染完」）——
# 等它真的就绪再按快捷键，否则测的是「文档没就绪时按了没反应」，不是这一条要测的东西。
wait_until("(function(){var d=HD.app.activeDoc();"
           "return !!(d && d.isStable() && d.contentDoc().querySelector('#p2'));})()",
           8000, "T52c 新文档就绪")
d2 = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc(), p=cd.querySelector('#p2');
  doc.select(HD.pathOf(p, cd.documentElement));
  HD.Panel.refresh();
  document.dispatchEvent(new KeyboardEvent('keydown',
    {key:'a', ctrlKey:true, altKey:true, bubbles:true, cancelable:true}));
  return JSON.stringify({shown:HD.SBF.displayed(), cur:HD.SBF.current(),
                         panel:HD.Panel.current()});
})()""")
check("T52c 换文档后旧锚点交不回来 → rebuildEnd 丢掉（不留幻影）；新文档里快捷键照常开",
      d.get("keys") == [] and d.get("shown") == []
      and d2.get("shown") == ["attrs"] and d2.get("panel") == "tree",
      "换文档后开着=%s；新文档里显示=%s 前台=%s"
      % (d.get("keys"), d2.get("shown"), d2.get("panel")))


# ======================================================================
# 阶段 3：快捷键体系（记号 / 总线 / 设置对话框 / 导航键 / 局部键）
# ======================================================================

# ---- T53 记号解析（content/keys.js） ----
d = jsj("""(function(){
  function one(t){ var sp=HD.keys.parse(t); return sp ? {code:HD.keys.code(sp[0]),
    accel:HD.keys.accel(sp[0]), combo:!!sp[0].combo,
    inst:HD.keys.installable(sp[0])} : null; }
  return JSON.stringify({
    ca: one('^!a'), sh6: one('+6'), bang: one('+1'), hash: one('+3'),
    plus: one('+='), pipe: one('+' + String.fromCharCode(92)), combo: one('Enterr'),
    lctrl: one('Lctrl'), pgup: one('PgUp'), esc: one('Escape'),
    multi: HD.keys.accelText('^+s|^y'),
    rows: HD.keys.describeRows().length
  });
})()""")
check("T53a 记号往返：^!a / +6 / +1 / +3 / += / +\ 都能解析、还原、显示",
      (d.get("ca") or {}).get("code") == "^!a" and (d.get("ca") or {}).get("accel") == "Ctrl+Alt+A"
      and (d.get("sh6") or {}).get("code") == "+6" and (d.get("sh6") or {}).get("accel") == "Shift+6"
      and (d.get("bang") or {}).get("code") == "+1" and (d.get("bang") or {}).get("accel") == "Shift+1"
      and (d.get("hash") or {}).get("code") == "+3" and (d.get("hash") or {}).get("accel") == "Shift+3"
      and (d.get("plus") or {}).get("code") == "+=" and (d.get("plus") or {}).get("accel") == "Shift+="
      and (d.get("pipe") or {}).get("code") == '+\\' and (d.get("pipe") or {}).get("accel") == 'Shift+\\',
      "ca=%s sh6=%s bang=%s hash=%s plus=%s pipe=%s"
      % (d.get("ca"), d.get("sh6"), d.get("bang"), d.get("hash"),
         d.get("plus"), d.get("pipe")))
check("T53b 组合键 / 单按修饰键：认得出但装不上（installable=False）",
      (d.get("combo") or {}).get("combo") is True and (d.get("combo") or {}).get("inst") is False
      and (d.get("lctrl") or {}).get("inst") is False,
      "combo=%s lctrl=%s" % (d.get("combo"), d.get("lctrl")))
check("T53c 具名键最长匹配 + 别名归一化 + 多备用键显示",
      (d.get("pgup") or {}).get("accel") == "PgUp" and (d.get("esc") or {}).get("accel") == "Esc"
      and d.get("multi") == "Ctrl+Shift+S / Ctrl+Y" and d.get("rows", 0) >= 8,
      "pgup=%s esc=%s multi=%s rows=%s"
      % (d.get("pgup"), d.get("esc"), d.get("multi"), d.get("rows")))

# ---- T54 总线：翻译 / 改键 / 撞键 / 装不上记档 ----
d = jsj("""(function(){
  function ev(o){ return new KeyboardEvent('keydown',
    Object.assign({bubbles:true, cancelable:true}, o)); }
  var t1 = HD.Commands.translate(ev({key:'z', ctrlKey:true}));
  var t2 = HD.Commands.translate(ev({key:'2', ctrlKey:true, altKey:true}));
  var conf = Object.keys(HD.Commands.conflicts());
  HD.Commands.bind('code.tree', ['^4']);
  var afterBind = HD.Commands.translate(ev({key:'t', ctrlKey:true}));
  var byNew = HD.Commands.translate(ev({key:'4', ctrlKey:true}));
  var acc = HD.shortcutOf('code.tree');
  var ovr = HD.keyOverrides();
  HD.Commands.bind('code.tree', ['^t', '^4']);      // 还原
  HD.Commands.bind('tab.refresh', ['Enterr']);       // 装不上的
  HD.Commands.install(document);
  var skip = HD.Commands.skipped.slice();
  HD.Commands.bind('tab.refresh', ['F5']);           // 还原
  HD.Commands.install(document);
  return JSON.stringify({t1:t1, t2:t2, conf:conf, afterBind:afterBind,
                         byNew:byNew, acc:acc, ovr:ovr, skip:skip,
                         ran:HD.Commands.log.length > 0});
})()""")
check("T54a 总线翻译：Ctrl+Z → edit.undo；Ctrl+Alt+2 → sbf.dual；默认无撞键",
      d.get("t1") == "edit.undo" and d.get("t2") == "sbf.dual"
      and d.get("conf") == [],
      "t1=%s t2=%s 撞键=%s" % (d.get("t1"), d.get("t2"), d.get("conf")))
check("T54b 运行时改键：^t→^4 后旧键失效新键生效、显示文本跟着变、覆盖进了活表",
      d.get("afterBind") is None and d.get("byNew") == "code.tree"
      and d.get("acc") == "Ctrl+4" and (d.get("ovr") or {}).get("code.tree") == ["^4"],
      "旧键=%s 新键=%s 显示=%s 覆盖=%s"
      % (d.get("afterBind"), d.get("byNew"), d.get("acc"), d.get("ovr")))
check("T54c 装不上的记号被 install 记档（skipped），不静默丢",
      any(x[1] == "Enterr" for x in (d.get("skip") or []))
      and d.get("ran") is True,
      "skipped=%s 总线跑过命令=%s" % (d.get("skip"), d.get("ran")))

# ---- T55 设置对话框 ----
d = jsj("""(function(){
  document.dispatchEvent(new KeyboardEvent('keydown',
    {key:'k', ctrlKey:true, altKey:true, bubbles:true, cancelable:true}));
  var dlg=document.querySelector('.modal');
  if (!dlg) return JSON.stringify({noDlg:true});
  var rows=dlg.querySelectorAll('#scTable tr[data-cmd]').length;
  var cmds=HD.Commands.names().length;
  var inp=dlg.querySelector('#scTable input[data-cmd="code.tree"]');
  var navRows=dlg.querySelectorAll('#scTable tr[data-cmd^="nav."]').length;
  inp.value='Lctrl';                              // 装不上 → 标红拦确定
  inp.dispatchEvent(new Event('input', {bubbles:true}));
  var badRow=!!dlg.querySelector('#scTable tr[data-cmd="code.tree"].is-bad');
  var okBtn=dlg.querySelector('.modal-foot .btn-primary');
  var okBlocked=okBtn && okBtn.disabled;
  var resetBtn=null;
  dlg.querySelectorAll('.modal-foot button').forEach(function(b){
    if (b.textContent==='恢复初始设置') resetBtn=b; });
  resetBtn.click();                               // 恢复初始设置（不关对话框）
  var stillOpen=!!document.querySelector('.modal #scTable');
  var backVal=dlg.querySelector('#scTable input[data-cmd="code.tree"]').value;
  var okFree=okBtn && !okBtn.disabled;
  /* 正经改一次键并保存：code.tree → ^4 */
  inp.value='^4'; inp.dispatchEvent(new Event('input', {bubbles:true}));
  okBtn.click();
  var closed=!document.querySelector('.modal-mask.show');
  var acc=HD.shortcutOf('code.tree');
  var stored=HD.store.get('shortcutKeys', {});
  /* 还原：清覆盖 + 清持久化 */
  HD.resetKeys(); HD.store.del('shortcutKeys'); HD.store.del('navKeys');
  /* 按键写法说明：再开一次对话框，点顶上的说明按钮 */
  document.dispatchEvent(new KeyboardEvent('keydown',
    {key:'k', ctrlKey:true, altKey:true, bubbles:true, cancelable:true}));
  document.getElementById('scKeysBtn').click();
  var keysDlg=!!document.querySelector('.sc-keys-dialog');
  var masks=document.querySelectorAll('.modal-mask').length;
  document.querySelectorAll('.modal-mask').forEach(function(m){ m.remove(); });
  return JSON.stringify({rows:rows, cmds:cmds, navRows:navRows, badRow:badRow,
    okBlocked:okBlocked, stillOpen:stillOpen, backVal:backVal, okFree:okFree,
    closed:closed, acc:acc, stored:stored, keysDlg:keysDlg, masks:masks});
})()""")
check("T55a Ctrl+Alt+K 开设置对话框：行数=命令数、nav 四行在最后",
      d.get("rows") == d.get("cmds") and d.get("navRows") == 4,
      "行=%s 命令=%s nav行=%s" % (d.get("rows"), d.get("cmds"), d.get("navRows")))
check("T55b 认不出的写法标红并拦住「确定」；「恢复初始设置」退回默认且不关对话框",
      d.get("badRow") is True and d.get("okBlocked") is True
      and d.get("stillOpen") is True and d.get("backVal") == "^t|^4"
      and d.get("okFree") is True,
      "标红=%s 拦住=%s 还开着=%s 恢复成=%s 放行=%s"
      % (d.get("badRow"), d.get("okBlocked"), d.get("stillOpen"),
         d.get("backVal"), d.get("okFree")))
check("T55c 确定保存：显示文本与持久化都换新；「按键写法说明…」能弹出全量按键表",
      d.get("closed") is True and d.get("acc") == "Ctrl+4"
      and (d.get("stored") or {}).get("code.tree") == ["^4"]
      and d.get("keysDlg") is True and d.get("masks") == 3,
      "关了=%s 显示=%s 存了=%s 说明表=%s 弹层=%s"
      % (d.get("closed"), d.get("acc"), d.get("stored"), d.get("keysDlg"),
         d.get("masks")))

# ---- T56 元素导航（表尾四行：默认 Shift+方向） ----
jsj("HD.app.openHtml('t56.html', '<!DOCTYPE html><html><body>"
    "<div id=wrap><p id=a>甲</p><p id=b>乙</p><p id=c>丙</p></div>"
    "</body></html>'); 1")
wait_until("(function(){var d=HD.app.activeDoc();"
           "return !!(d && d.isStable() && d.contentDoc().querySelector('#wrap'));})()",
           8000, "T56 文档就绪")
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  function sel(){ return doc.getSelected() ? doc.getSelected().id : ''; }
  function key(k, sh){ document.dispatchEvent(new KeyboardEvent('keydown',
    {key:k, shiftKey:!!sh, bubbles:true, cancelable:true})); }
  doc.select(HD.pathOf(cd.querySelector('#a'), cd.documentElement));
  var s0=sel();
  key('ArrowDown', true); var s1=sel();
  key('ArrowDown', true); var s2=sel();
  key('ArrowUp', true); var s3=sel();
  key('ArrowUp', true); var s4=sel();
  key('ArrowLeft', true); var s5=sel();
  key('ArrowRight', true); var s6=sel();
  return JSON.stringify({s0:s0, s1:s1, s2:s2, s3:s3, s4:s4, s5:s5, s6:s6});
})()""")
check("T56 元素导航：Shift+上下在同级绕圈、左到父、右进第一个子",
      d.get("s0") == "a" and d.get("s1") == "b" and d.get("s2") == "c"
      and d.get("s3") == "b" and d.get("s4") == "a"
      and d.get("s5") == "wrap" and d.get("s6") == "a",
      "0=%s ↓=%s ↓=%s ↑=%s ↑=%s ←=%s →=%s"
      % (d.get("s0"), d.get("s1"), d.get("s2"), d.get("s3"),
         d.get("s4"), d.get("s5"), d.get("s6")))

# ---- T57 局部键（sbfkey.RICH.*）：富文本编辑框里 ^b/^i/^u/^d ----
jsj("HD.app.openHtml('t57.html', '<!DOCTYPE html><html><body>"
    "<table id=tb><tr><td id=c1>格子甲</td><td id=c2>格子乙</td></tr>"
    "</table></body></html>'); 1")
wait_until("(function(){var d=HD.app.activeDoc();"
           "return !!(d && d.isStable() && d.contentDoc().querySelector('#tb'));})()",
           8000, "T57 文档就绪")
d = jsj("""(function(){
  var doc=HD.app.activeDoc(), cd=doc.contentDoc();
  doc.select(HD.pathOf(cd.querySelector('#tb'), cd.documentElement));
  document.dispatchEvent(new KeyboardEvent('keydown',
    {key:'q', ctrlKey:true, altKey:true, bubbles:true, cancelable:true}));
  var rte=document.querySelector('#sbfSlot0 .sbf-rte');
  if (!rte) return JSON.stringify({noRte:true});
  rte.innerHTML='要加粗的字';
  rte.focus();
  var sel=window.getSelection(); sel.removeAllRanges();
  var r2=document.createRange(); r2.selectNodeContents(rte); sel.addRange(r2);
  function key(k){ rte.dispatchEvent(new KeyboardEvent('keydown',
    {key:k, ctrlKey:true, bubbles:true, cancelable:true})); }
  key('b');
  var afterB=rte.innerHTML;
  key('d');
  var afterD=rte.innerHTML;
  var match=HD.Commands.matchLocal('RICH',
    new KeyboardEvent('keydown', {key:'i', ctrlKey:true}));
  return JSON.stringify({afterB:afterB, afterD:afterD, match:match});
})()""")
_ab = d.get("afterB") or ""
_ad = d.get("afterD") or ""
check("T57 局部键走总线：^b 加粗、^d 删除线、matchLocal 认得出动作",
      ("b>" in _ab or "font-weight" in _ab)
      and ("line-through" in _ad or "strike" in _ad)
      and d.get("match") == "italic",
      "加粗后=%s 删除线后=%s match=%s"
      % (d.get("afterB"), d.get("afterD"), d.get("match")))

jsj("HD.SBF.closeAll(); 1")

# ======================================================================
passed = sum(1 for _, ok, _ in RESULTS if ok)
total = len(RESULTS)
log("-" * 68)
log("%d/%d 通过" % (passed, total))
print("-" * 68)
print("%d/%d 通过" % (passed, total))
if passed < total:
    print("失败项：")
    for name, ok, det in RESULTS:
        if not ok:
            print("  - " + name + "   " + str(det))
log("失败项：" + ", ".join(n for n, ok, _ in RESULTS if not ok))

_logf.close()
sys.stdout.flush()
os._exit(0 if passed == total else 2)
