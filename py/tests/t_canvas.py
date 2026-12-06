# -*- coding: utf-8 -*-
"""画布层自检：不通过就不必往下写了。

验证：包装页 + 沙箱 iframe 起得来、文档挂得上、DOM 读得到、
页面脚本不执行、选中/序列化/就地替换/表格读写都对。

注意路径记法：从 documentElement 起算的 children 下标链，
所以 [0]=head、[1]=body，body 的第一个孩子是 [1,0]。
"""

import json
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from designer import flags                                          # noqa: E402
flags.apply(software=True)
from designer.scheme import register_scheme                         # noqa: E402
register_scheme()

from PySide6.QtCore import Qt, QTimer, QEventLoop                   # noqa: E402
from PySide6.QtWidgets import QApplication                          # noqa: E402

QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)

from designer.canvas import Canvas                                  # noqa: E402
from designer.model import Doc                                      # noqa: E402

PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>t</title>
<style>#b{width:120px;height:40px;background:#ff0000}</style>
<script>window.__ran = 1;</script></head>
<body><div id="b">hello</div><p id="probe">probe-text</p>
<table border="1"><thead><tr><th>A</th><th>B</th></tr></thead>
<tbody><tr><td>1</td><td>2</td></tr><tr><td>3</td><td>4</td></tr></tbody></table>
</body></html>"""

DIV, P, TABLE = [1, 0], [1, 1], [1, 2]

CONSOLE = []
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print("%s %s%s" % ("PASS" if ok else "FAIL", name,
                       ("   " + str(detail)) if detail else ""))


def pump(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def probe(script):
    """在包装页上取一个值（不经过 Canvas.call 的封装，便于诊断）。"""
    return canvas.call(script)


app = QApplication(sys.argv)
canvas = Canvas()
canvas.bridge.logEvent.connect(lambda lv, m, ln, s: CONSOLE.append((lv, m, s, ln)))
canvas.show()

canvas.start()
for _ in range(160):
    if canvas._booted:
        break
    pump(50)
check("C1 包装页启动 + QWebChannel 通道建立", canvas._booted,
      "loaded=%s" % canvas._loaded)
check("C1b 包装页本身加载成功", canvas._loaded)

doc = Doc("t", PAGE, "t.html")
canvas.mount(doc)
check("C2 文档挂载并进入就绪（交互已挂上）", canvas.wait_ready(doc, 12))

check("C3 文档里的 <script> 没执行",
      probe("(function(){var w=document.querySelector('iframe.hd-canvas').contentWindow;"
            "return String(!!w.__ran);})()") == "false")

style = probe("(function(){var cd=document.querySelector('iframe.hd-canvas').contentDocument;"
              "var b=cd.getElementById('b');var cs=cd.defaultView.getComputedStyle(b);"
              "return cs.backgroundColor+'|'+Math.round(b.getBoundingClientRect().width);})()")
check("C4 子文档计算样式与布局可读（真 Chromium 渲染）",
      style == "rgb(255, 0, 0)|120", style)

html = canvas.serialize(doc)
check("C5 序列化拿到干净源码（无注入样式、保留 doctype）",
      html.startswith("<!DOCTYPE html>") and "hd-injected" not in html and 'id="probe"' in html,
      html[:60].replace("\n", "\\n"))

# ---- 选中与描述 ----
canvas.select(doc, DIV)
pump(80)
check("C6 选中 div#b → 描述正确", canvas.describe(doc) == "div#b", canvas.describe(doc))
canvas.select(doc, P)
pump(80)
check("C6b 有 id 的元素优先显示 id（且 hd-sel 不泄漏到标签里）",
      canvas.describe(doc) == "p#probe", canvas.describe(doc))
check("C6c 选中类应挂在子文档上且只有一个",
      probe("(function(){var cd=document.querySelector('iframe.hd-canvas').contentDocument;"
            "return String(cd.querySelectorAll('.hd-sel').length);})()") == "1")

# ---- DOM 写入 ----
canvas.set_attr(doc, "data-x", "7")
canvas.set_attr(doc, "id", "")
canvas.set_text(doc, "改过了")
pump(100)
html = canvas.serialize(doc)
check("C7 改属性 + 改文本写进 DOM 且序列化可见",
      'data-x="7"' in html and "改过了" in html, html[:200])
check("C7b 属性置空串等于删掉（id 没了）", 'id="probe"' not in html)

# ---- 就地替换 ----
before = probe("(function(){return String(document.querySelector('iframe.hd-canvas')"
               ".contentDocument.body.children.length);})()")
doc.html = canvas.serialize(doc).replace("改过了", "再改一次")
mode = canvas.set_html(doc)
pump(150)
after = probe("(function(){return String(document.querySelector('iframe.hd-canvas')"
              ".contentDocument.body.children.length);})()")
check("C8 整份换 DOM 走就地替换（不是 srcdoc 重载）且内容更新",
      mode == "inplace" and before == after == "3"
      and "再改一次" in canvas.serialize(doc), "%s | %s -> %s" % (mode, before, after))

# ---- 表格 ----
tp = canvas.table_find(doc, TABLE)
check("C9 找得到选中元素所属的表格", isinstance(tp, list), tp)
model = canvas.table_read(doc, tp or [])
check("C9b 表格结构读得回来（表头 1 行 + 2 行数据，各 2 格）",
      model and len(model["rows"]) == 3
      and all(len(r["cells"]) == 2 for r in model["rows"]), model)

if model:
    model["rows"][1]["cells"][0]["cs"] = 2
    model["rows"][1]["cells"][1] = None
    res = canvas.table_write(doc, tp, model)
    pump(120)
    check("C9c 表格写回：colspan 写成真属性",
          res.get("ok") and 'colspan="2"' in canvas.serialize(doc),
          canvas.serialize(doc)[-260:])

check("C10 改完 DOM 后页面脚本依然不执行",
      probe("(function(){var w=document.querySelector('iframe.hd-canvas').contentWindow;"
            "return String(!!w.__ran);})()") == "false")

hard = [c for c in CONSOLE if "Uncaught" in c[1]]
check("C11 画布层没有未捕获异常", not hard, hard)

failed = [n for n, ok in RESULTS if not ok]
print("=" * 60)
print("画布层自检: %d/%d 通过%s" % (len(RESULTS) - len(failed), len(RESULTS),
                                  "" if not failed else "   失败: %s" % failed))
sys.stdout.flush()
os._exit(1 if failed else 0)
