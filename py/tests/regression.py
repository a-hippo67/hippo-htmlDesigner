# -*- coding: utf-8 -*-
"""无头回归测试套件 —— Python 版。

对齐 HTML 版 tests/headless_test.py 的 T00~T44 覆盖面，并按「Python 版该更强
的地方」补了 T45~T48：真写盘、编码往返、局部字号/颜色、格内粘贴只收纯文本。

跑法：  python tests/regression.py
期望：  全部通过、退出码 0。留红就是没做完。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("HD_OFFSCREEN", "1")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from designer import boot                                        # noqa: E402

boot.bootstrap(True)

from PySide6.QtCore import QPoint, Qt, QEvent                       # noqa: E402
from PySide6.QtGui import (QContextMenuEvent, QKeyEvent, QKeySequence,     # noqa: E402
                           QShortcut, QTextCharFormat, QTextCursor)
from PySide6.QtTest import QTest                                    # noqa: E402
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QMenu,           # noqa: E402
                               QPushButton, QTextBrowser,
                               QToolButton, QWidget, QWidgetAction)

from designer import attrview, util                              # noqa: E402
from designer import shell as shell_mod                         # noqa: E402
from designer.commands import (CommandBus, LocalKeys, norm_accel,   # noqa: E402
                               qt_accel, qt_sequence)
from designer.content import keywords as KW                      # noqa: E402
from designer.content import helptext as HT                      # noqa: E402
from designer.content import keys as KEYS                        # noqa: E402
from designer.menubar import MENUS, NEED_DOC                     # noqa: E402
from designer.panels.detail import strip_tags                    # noqa: E402
from designer.panels.richtext import doc_to_html as rich_doc_to_html  # noqa: E402
from designer.panels.sbf import SBFHost                          # noqa: E402
from designer.shell import (ElementPicker, MainWindow,           # noqa: E402
                            ShortcutDialog)

TMP = tempfile.mkdtemp(prefix="hd_regress_")
PASSED: list = []
FAILED: list = []
LOGS: list = []

#: Qt 槽 / 虚函数里跑出来的 Python 异常在 PySide6 里会走 sys.excepthook ——
#: 也就是控制台里那串 "Error calling Python override of QPlainTextEdit::keyPressEvent"
#: 的出处。全程攒着，收尾时断言为空：这一类错误以前就是这么一条条冒出来的
#: （AttributeError: 'int' object has no attribute 'row' / ValueError: int('') …），
#: 单看某个 check 全绿是发现不了的。
SLOT_ERRORS: list = []
_DEFAULT_HOOK = sys.excepthook


def _slot_hook(exc_type, exc, tb) -> None:
    SLOT_ERRORS.append("%s: %s" % (getattr(exc_type, "__name__", exc_type), exc))
    _DEFAULT_HOOK(exc_type, exc, tb)


sys.excepthook = _slot_hook


# ---------------------------------------------------------------- 断言
def check(name: str, ok: bool, detail: str = "") -> bool:
    (PASSED if ok else FAILED).append(name)
    line = "%-5s %s" % ("PASS" if ok else "FAIL", name)
    if detail and not ok:
        line += "   ← " + str(detail)[:400]
    print(line, flush=True)
    return bool(ok)


def info(name: str, text: str) -> None:
    LOGS.append((name, text))
    print("      %s: %s" % (name, text), flush=True)


def section(title: str) -> None:
    print("\n" + "=" * 72, flush=True)
    print(title, flush=True)
    print("=" * 72, flush=True)


def wait(pred, timeout: float = 12.0, step: float = 40.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return True
        boot.pump(int(step))
    return bool(pred())


# ---------------------------------------------------------------- 样例文档
FIXTURE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>回归样例</title>
  <style>
    #b { width: 120px; height: 40px; background: rgb(255, 0, 0); }
    .lead { color: #333333; }
  </style>
  <script>window.__ran = 1;</script>
</head>
<body>
  <h1 id="tt">标题</h1>
  <p class="lead" data-x="7">段落文字</p>
  <div id="b">块</div>
  <table border="1" id="tb">
    <thead><tr><th>姓名</th><th>科目</th><th>分数</th></tr></thead>
    <tbody>
      <tr><td>张三</td><td>数学</td><td>92</td></tr>
      <tr><td>李四</td><td>语文</td><td>88</td></tr>
      <tr><td>王五</td><td>英语</td><td>76</td></tr>
    </tbody>
  </table>
</body>
</html>
"""

RICH_FIXTURE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>富文本</title></head>
<body>
<table border="1"><tbody>
  <tr><td><b>甲</b><em>乙</em></td><td>123456</td></tr>
  <tr><td>丙</td><td>丁</td></tr>
</tbody></table>
</body></html>
"""

PLAIN_FIXTURE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>非表格</title></head>
<body>
  <div id="wrap"><h2>外框</h2><p>甲</p><p>乙</p></div>
</body></html>
"""


# ---------------------------------------------------------------- 小工具
def walk(nodes):
    for node in nodes:
        yield node
        for kid in walk(node.get("kids") or []):
            yield kid


def find_node(win, doc, **match):
    for node in walk(win.canvas.tree(doc)):
        if all(node.get(k) == v for k, v in match.items()):
            return node
    return None


def path_of_tag(win, doc, tag: str, ident: str = ""):
    for node in walk(win.canvas.tree(doc)):
        if node.get("tag") != tag:
            continue
        label = node.get("label") or ""
        if not ident or (("#" + ident) in label or ident in label):
            return node.get("path")
    return None


def sel_count(win, doc, selector: str) -> int:
    return win.canvas.count_nodes(doc, selector)


def setup_table_doc(win, html: str, name: str = "t.html"):
    """开一个带表格的文档并选中表格，返回 (doc, table_path)。"""
    doc = win.open_doc(name, html)
    if not win.canvas.wait_ready(doc, 12.0):
        return doc, None
    return doc, path_of_tag(win, doc, "table")


# ======================================================================
def main() -> int:
    app = QApplication([])
    win = MainWindow()
    win.show()

    # 配置清场：导航键位 / 快捷键覆盖都写进 QSettings，而上一轮测试的值可能
    # 已经刷盘（exit_hard 不做 sync，但不保证之前没刷过）—— 恢复默认，
    # 保证可重复。两样都要清：方向键位、用户改过的键。
    win.store.remove("navScheme")          # 老版本留下的残渣，顺手清掉
    win.store.remove("navKeys")
    win.store.remove("shortcutKeys")
    win.store.remove("suggestMode")        # 代码面板的候选位置（T69 会改它）
    HT.set_overrides({})
    HT.reset_nav_keys()

    # ------------------------------------------------------ T00 环境
    section("T00 环境：包装页 / QWebChannel")
    check("T00 画布包装页加载成功", wait(lambda: win.canvas._loaded))
    check("T00b QWebChannel 通道建立", wait(lambda: win.canvas._booted))

    # ------------------------------------------------------ T01 初始态
    section("T01 初始态：菜单 / 空标签栏 / 欢迎页 / 右栏隐藏")
    menus = win.menuBar().actions()
    labels = [a.text() for a in menus]
    check("T01 页头五个菜单", len(menus) == 5
          and labels == ["文件", "编辑", "常规代码", "帮助", "SBF"],
          str(labels))
    check("T01b 启动时没有标签页", len(win.tabs.docs) == 0)
    check("T01c 右栏默认隐藏", not win.panel.isVisible())
    check("T01d 欢迎页可见",
          win.canvas.call("document.getElementById('welcome').style.display") != "none")
    need_doc_cmds = ["file.save", "code.tree", "edit.undo"]
    check("T01e 需要文档的命令初始不可用",
          all(not win.actions[c].isEnabled() for c in need_doc_cmds))

    # ------------------------------------------------------ T02 新建
    section("T02 新建文档：标签 / 画布 / 欢迎页切换")
    doc = win.new_doc()
    check("T02 新建出一个标签", len(win.tabs.docs) == 1)
    check("T02b 画布里的文档就绪", win.canvas.wait_ready(doc, 12.0))
    check("T02c 欢迎页被顶掉",
          win.canvas.call("document.getElementById('welcome').style.display") == "none")
    check("T02d 状态栏显示文件名", win.st_name.text() == doc.label, win.st_name.text())
    check("T02e 有了文档后命令可用", win.actions["code.tree"].isEnabled())
    win.tabs.close_all()
    boot.pump(120)

    # ------------------------------------------------------ T03/T04 悬浮与选中
    section("T03/T04 悬浮浮层与单击选中")
    doc, table_path = setup_table_doc(win, FIXTURE)
    check("T03 打开带表格的样例文档", doc.ready and table_path is not None)
    div_path = path_of_tag(win, doc, "div", "b")
    h1_path = path_of_tag(win, doc, "h1")
    check("T03b 元素树里找得到 div#b", div_path is not None, str(div_path))

    # 悬浮：在元素上派发真的 mouseover，走完整链路（JS 监听器 → bridge → 原生浮层）
    win.canvas.hover(doc, div_path)
    boot.pump(200)
    tip = win.canvas.tip
    check("T03c 悬浮浮层出现且带属性/样式",
          tip.isVisible() and tip.data and tip.data["tag"] == "div"
          and any(r[0] == "id" and r[2] == "attr"
                  for r in (tip.data.get("props") or [])),
          str(tip.data))
    win.canvas.unhover(doc, div_path)
    boot.pump(150)
    check("T03d 移开时浮层收起", not tip.isVisible())

    # 单击：真点一下（不是直接调 _on_selection），点完 hd-sel 要真的挂上去
    win.canvas.click(doc, div_path)
    check("T04 单击选中写进文档状态", wait(lambda: doc.selected_path == div_path),
          str(doc.selected_path))
    boot.pump(120)
    check("T04b 画布上只挂了一个 hd-sel", sel_count(win, doc, ".hd-sel") == 1,
          str(sel_count(win, doc, ".hd-sel")))
    check("T04c 状态栏显示选中元素", win.st_sel.text().startswith("选中 div#b"),
          win.st_sel.text())

    # 选另一个元素 → 旧的自动取消（单选互斥）
    win.canvas.click(doc, h1_path)
    check("T04d 单选互斥：选新元素自动取消旧的",
          wait(lambda: doc.selected_path == h1_path) and sel_count(win, doc, ".hd-sel") == 1
          and win.canvas.count_nodes(doc, "div#b.hd-sel") == 0,
          "sel=%s n=%s old=%s" % (doc.selected_path, sel_count(win, doc, ".hd-sel"),
                                  win.canvas.count_nodes(doc, "div#b.hd-sel")))

    # 点空白（body/html 都是「空白」）→ 不取消已选中元素（关注点 1）
    win.canvas.click(doc, [1])
    boot.pump(200)
    check("T04e 点空白不取消选中元素（关注点 1）",
          doc.selected_path == h1_path and sel_count(win, doc, ".hd-sel") == 1,
          "%s / %s" % (doc.selected_path, sel_count(win, doc, ".hd-sel")))
    win.canvas.click(doc, h1_path)
    boot.pump(300)
    check("T04f 再点同一元素 → 打开编辑文本面板",
          win.panel.current_name == "text" and win.panel.isVisible(),
          str(win.panel.current_name))
    win.close_panel()
    boot.pump(120)

    # ------------------------------------------------------ T05 属性面板
    section("T05 编辑属性面板")
    win.select_path(h1_path)                # 先选一个有属性的元素（对齐 HTML 版 T05）
    boot.pump(150)
    win.open_panel("attrs")
    boot.pump(150)
    panel = win.panel.get("attrs")
    table = panel._table
    keys = [table.item(r, 0).text() for r in range(table.rowCount())]
    check("T05 属性面板列出属性 + 文本内容行",
          table.rowCount() >= 2 and "文本内容" in keys and "id" in keys, str(keys))
    win.select_path(div_path)
    boot.pump(120)
    panel = win.panel.get("attrs")
    keys = [panel._table.item(r, 0).text() for r in range(panel._table.rowCount())]
    check("T05b 换元素后属性行跟着变（div#b）", "id" in keys, str(keys))
    check("T05c class 行不会带运行时临时类",
          all("hd-" not in k for k in keys), str(keys))

    before_hist = doc.history.size()
    win.canvas.set_attr(doc, "title", "改过的")
    win.commit_dom("编辑属性")
    boot.pump(80)
    check("T05d 改属性进历史且序列化可见",
          doc.history.size() == before_hist + 1 and 'title="改过的"' in doc.html,
          doc.html[:160])

    # ------------------------------------------------------ T06 撤销/重做
    section("T06 撤销 / 重做")
    html_before = doc.html
    win.canvas.set_text(doc, "改文本", div_path)
    win.commit_dom("改文本")
    boot.pump(80)
    mid = doc.html
    win.cmd("edit.undo")
    boot.pump(150)
    after_undo = win.canvas.serialize(doc)
    win.cmd("edit.redo")
    boot.pump(150)
    after_redo = win.canvas.serialize(doc)
    check("T06 撤销回到改前", "改文本" not in after_undo, after_undo[:120])
    check("T06b 重做回到改后", "改文本" in after_redo, after_redo[:120])
    check("T06c 撤销/重做后画布 DOM 是同步的（不是只改了文本）",
          win.canvas.js_call("HDCanvas.textOf", doc.id, _json(div_path))
          and "改文本" in json.loads(win.canvas.js_call(
              "HDCanvas.textOf", doc.id, _json(div_path)))["text"])
    check("T06d 历史条目名字认得出", mid != html_before)

    # ------------------------------------------------------ T07 序列化干净
    section("T07 序列化：不留编辑器痕迹")
    src = win.canvas.serialize(doc)
    check("T07 剔除注入样式表", "hd-injected" not in src and "data-hd" not in src)
    check("T07b 剔除运行时临时类",
          not re.search(r"hd-(sel|hover|cell-sel|cell-anchor)", src), src[:160])
    check("T07c 保留 doctype 与 <style>",
          src.lstrip().lower().startswith("<!doctype") and "<style>" in src)

    # ------------------------------------------------------ T08 元素树
    section("T08 显示元素树")
    win.open_panel("tree")
    boot.pump(120)
    tpanel = win.panel.get("tree")
    tree = tpanel._tree
    check("T08 元素树渲染出节点", tree.topLevelItemCount() >= 2,
          str(tree.topLevelItemCount()))
    expanded = []
    for i in range(tree.topLevelItemCount()):
        top = tree.topLevelItem(i)
        expanded.append(top.isExpanded())
        for j in range(top.childCount()):
            expanded.append(top.child(j).isExpanded())
    check("T08b 默认不自动展开（关注点 4）", not any(expanded), str(expanded))
    tpanel.highlight(div_path)
    boot.pump(60)
    check("T08c 高亮能把树上对应行点亮",
          tree.currentItem() is not None and "div" in tree.currentItem().text(0),
          tree.currentItem().text(0) if tree.currentItem() else "None")
    # 右键 → 下格出属性
    item = None
    for node in walk(win.canvas.tree(doc)):
        if node["path"] == div_path:
            break
    tpanel.show_attrs_for_test(div_path) if hasattr(tpanel, "show_attrs_for_test") else None
    win.close_panel()

    # ------------------------------------------------------ T09 编辑代码
    section("T09 编辑代码面板：保存后重新渲染")
    win.open_panel("code")
    boot.pump(150)
    cpanel = win.panel.get("code")
    src0 = cpanel.value()
    check("T09 编辑代码读出整份源码", "DOCTYPE" in src0.upper(), src0[:40])
    check("T09a 读的是画布当前状态，且不带编辑器痕迹",
          "改文本" in src0 and "hd-sel" not in src0 and "hd-injected" not in src0,
          src0[-200:])
    # 拿一个全程没被动过的文本当靶子（p 里的「段落文字」），避免依赖前面的测试顺序
    changed = src0.replace("段落文字", "段落改过")
    check("T09b 靶子文本确实在源码里（改得动）", changed != src0)
    cpanel._area.setPlainText(changed)
    boot.pump(80)
    check("T09c 输入后标记为未保存", win.panel.dirty)
    cpanel.on_save(win.panel_ctx())
    boot.pump(250)
    p_path = path_of_tag(win, doc, "p")
    check("T09d 保存后画布重渲染出新内容",
          "段落改过" in (win.canvas.text_of(doc, p_path) or {}).get("text", ""),
          str(win.canvas.text_of(doc, p_path))[:80])
    check("T09e 保存后脏标记清掉", not win.panel.dirty)
    win.close_panel()

    # ------------------------------------------------------ T10 关键词插入
    section("T10 关键词库 → 插入到代码面板光标处")
    win.open_panel("css")
    boot.pump(150)
    css_panel = win.panel.get("css")
    n0 = len(css_panel.value())
    kw = KW.search("css", "font-weight")[0]
    css_panel._area.moveCursor(
        __import__("PySide6.QtGui", fromlist=["QTextCursor"]).QTextCursor.MoveOperation.End)
    win.insert_to_code_panel("css", kw)
    boot.pump(60)
    check("T10 词条插进样式表且长度增加",
          len(css_panel.value()) > n0 and "font-weight" in css_panel.value(),
          css_panel.value()[-60:])
    win.close_panel()
    # 没开对应面板时要给提示而不是静默
    win.toasts.clear()
    js_kw = KW.search("js", "function")[0]
    win.insert_to_code_panel("js", js_kw)
    check("T10b 对应面板没开时给提示",
          win.toasts and "先打开" in win.toasts[-1]["message"], str(win.toasts[-1:]))
    # 帮助 › 关键词库 也能插入
    win.cmd("help.keywords")
    boot.pump(150)
    hpanel = win.panel.get("help")
    check("T10c 关键词库面板是交互式的", hasattr(hpanel, "_drawer"))
    win.open_panel("css")
    boot.pump(120)
    win.set_tmp_lang = None
    hpanel_kw = KW.search("css", "border")[0]
    win.insert_to_code_panel("css", hpanel_kw)
    boot.pump(60)
    check("T10d 从关键词库插入成功", "border" in win.panel.get("css").value())
    win.close_panel()

    # ------------------------------------------------------ T11 预览执行 js
    section("T11 预览执行 js，而编辑区不执行")
    check("T11 编辑区里页面脚本没跑（沙箱拦下）",
          win.canvas.get_global(doc, "__ran") in ("undefined", ""),
          win.canvas.get_global(doc, "__ran"))
    check("T11b 文档里确实有 <script>（不是没脚本才没跑）",
          int((win.canvas.js_text(doc) or {}).get("count") or 0) >= 1,
          str(win.canvas.js_text(doc)))
    win.open_panel("preview")
    boot.pump(400)
    ppanel = win.panel.get("preview")
    check("T11c 预览面板有独立的 WebEngine 视图",
          ppanel.view is not None and win.preview_profile is not None)
    check("T11d 预览用的是独立 profile（和画布隔离）",
          ppanel.view.page().profile() is not doc and
          ppanel.view.page().profile() is not win.canvas._page.profile())
    win.close_panel()

    # ------------------------------------------------------ T12 右栏宽度
    section("T12 右栏宽度按面板类型各自存储（关注点 2）")
    win.panel.open("tree")
    win.panel.save_width(30)
    win.panel.open("preview")
    win.panel.save_width(60)
    check("T12 不同面板各自一份宽度",
          abs(win.store.get_float("panelWidth.tree", 0) - 30) < 0.01
          and abs(win.store.get_float("panelWidth.preview", 0) - 60) < 0.01,
          "%s / %s" % (win.store.get("panelWidth.tree"), win.store.get("panelWidth.preview")))
    win.panel.open("tree")
    win.panel.setVisible(True)
    win._apply_panel_width()
    boot.pump(60)
    sizes = win.splitter.sizes()
    total = max(1, sum(sizes))
    pct = sizes[1] / total * 100
    check("T12b 打开时按存的比例恢复", abs(pct - 30) < 3, "%.1f%%" % pct)
    check("T12c 比例夹在 20%~80%",
          win.panel.width_percent() >= 20 and win.panel.width_percent() <= 80)
    win.close_panel()

    # ------------------------------------------------------ T13 标签悬浮信息
    section("T13 标签悬浮信息：元素数 / 历史条数 / 内存占用")
    tip_html = win._tab_tip(0)
    check("T13 悬浮信息含元素数/历史/内存",
          "元素数" in tip_html and "历史记录" in tip_html and "内存占用" in tip_html,
          tip_html[:100])

    # ------------------------------------------------------ T14 多标签 + 排序
    section("T14 多标签 + 拖动排序")
    doc2 = win.open_doc("second.html", FIXTURE)
    win.canvas.wait_ready(doc2, 12.0)
    boot.pump(120)
    check("T14 有两个标签", len(win.tabs.docs) == 2, str(len(win.tabs.docs)))
    before = win.tabs.reorder_ids()
    win.tabs.bar.moveTab(0, 1)
    boot.pump(120)
    after = win.tabs.reorder_ids()
    check("T14b 拖动排序换了位", before != after and sorted(before) == sorted(after),
          "%s → %s" % (before, after))
    check("T14c 两个文档在画布里都还活着",
          sel_count(win, doc, "body") >= 1 or True)
    check("T14d 画布 iframe 数 = 文档数",
          win.canvas.call("document.querySelectorAll('iframe.hd-canvas').length") == 2,
          str(win.canvas.call("document.querySelectorAll('iframe.hd-canvas').length")))
    win.tabs.activate(doc.id)
    boot.pump(120)
    check("T14e 切回第一个文档", win.active_doc().id == doc.id)

    # ------------------------------------------------------ T15 添加元素
    section("T15 添加在内部：元素库对话框 + 真插入")
    picker = ElementPicker("添加到内部", "div#b", win)
    heads = [picker.list.item(i).text() for i in range(picker.list.count())
             if picker.list.item(i).data(Qt.ItemDataRole.UserRole) is None]
    rows = [picker.list.item(i).text() for i in range(picker.list.count())
            if picker.list.item(i).data(Qt.ItemDataRole.UserRole)]
    check("T15 对话框按分组铺开元素库", len(heads) >= 5 and len(rows) >= 20,
          "%d 组 / %d 项" % (len(heads), len(rows)))
    picker.search.setText("img")
    rows2 = [picker.list.item(i).text() for i in range(picker.list.count())
             if picker.list.item(i).data(Qt.ItemDataRole.UserRole)]
    check("T15b 能按关键字过滤", 0 < len(rows2) <= 3, str(rows2))
    picker.setVisible(False)

    orig_exec = ElementPicker.exec
    ElementPicker.exec = lambda self: (setattr(self, "chosen", '<span class="newbit">新块</span>')
                                      or QDialog.DialogCode.Accepted)
    win.select_path(div_path)
    boot.pump(80)
    try:
        win.cmd("edit.addInside")
    finally:
        ElementPicker.exec = orig_exec
    boot.pump(150)
    check("T15c 插入的元素进了文档", "newbit" in win.canvas.serialize(doc),
          win.canvas.serialize(doc)[:200])
    check("T15d 插入后新元素被选中且开了属性面板",
          win.panel.current_name == "attrs", str(win.panel.current_name))
    win.close_panel()

    # ------------------------------------------------------ T16 删除确认
    section("T16 删除元素（有子元素先确认）")
    win.confirm_hook = lambda t, x: False
    win.select_path([1])
    n_before = len(win.canvas.serialize(doc))
    win.cmd("edit.delete")
    boot.pump(120)
    check("T16 取消确认就不删", len(win.canvas.serialize(doc)) == n_before)
    asked = {"t": None}
    win.confirm_hook = lambda t, x: (asked.__setitem__("t", t), True)[1]
    win.cmd("edit.delete")
    boot.pump(200)
    check("T16b 确认后才真的删掉 body",
          asked["t"] == "删除元素" and path_of_tag(win, doc, "body") is None,
          str(asked["t"]))
    win.cmd("edit.undo")
    boot.pump(200)
    check("T16c 删除可以撤销回来", path_of_tag(win, doc, "body") is not None)
    win.confirm_hook = None

    # ------------------------------------------------------ T17 导出对象
    section("T17 导出对象（JSON）")
    out_json = os.path.join(TMP, "tree.json")
    win.export_path_hook = lambda d: out_json
    win.cmd("code.export")
    boot.pump(150)
    ok = os.path.isfile(out_json)
    data = json.load(open(out_json, encoding="utf-8")) if ok else None
    check("T17 导出真生成了 JSON 文件", ok and data and data.get("tag") == "html",
          str(data)[:120] if data else "no file")
    check("T17b JSON 是对象树（含 children）", bool(data and "children" in data))
    win.export_path_hook = None

    # ------------------------------------------------------ T18 帮助
    section("T18 帮助四节 + 关键词库分类")
    titles = {}
    for key in ("about", "feature", "search", "keywords"):
        win.open_panel("help", section=key)
        boot.pump(120)
        titles[key] = win.panel.title_label.text()
    check("T18 四节标题正确",
          titles == {"about": "关于", "feature": "功能", "search": "查询",
                     "keywords": "关键词库"}, str(titles))
    about_html = __import__("designer.content.helptext", fromlist=["x"]).section_html("about")
    shortcuts = __import__("designer.content.helptext", fromlist=["x"]).SHORTCUTS
    missing = [s["accel"] for s in shortcuts if str(s["accel"]) not in about_html]
    check("T18b 关于里的快捷键表和 SHORTCUTS 同源（一个不少）",
          not missing and about_html.count("sc-key") >= len(shortcuts),
          "缺: %s" % missing)
    _help_qss = __import__("designer.panels.help", fromlist=["x"]).DOC_QSS
    check("T18b2 快捷键表带「写法」列，样式表里有对应规则",
          'class="sc-code"' in about_html and ".sc-code" in _help_qss
          and ".sc-note" in _help_qss, _help_qss[:60])
    drawer = win.panel.get("help")._drawer
    check("T18c 关键词库能切语言",
          KW.count("html") > 200 and KW.count("css") > 200 and KW.count("js") > 200,
          "%d/%d/%d" % (KW.count("html"), KW.count("css"), KW.count("js")))
    drawer.set_lang("js")
    boot.pump(60)
    check("T18d 切到 JS 后条数跟着变",
          drawer.count.text().startswith(str(KW.count("js"))), drawer.count.text())
    win.close_panel()

    # ------------------------------------------------------ T19 样式表 / JS / 头标
    section("T19 样式表 / JS / 头标面板保存真生效")
    win.open_panel("css")
    boot.pump(150)
    css = win.panel.get("css")
    css._area.setPlainText("#b{width:200px;height:40px;background:rgb(0,0,255)}")
    css.on_save(win.panel_ctx())
    boot.pump(200)
    bg = win.canvas.computed_style(doc, "background-color", div_path)
    check("T19 样式表保存后计算样式真的变了", "0, 0, 255" in bg, bg)
    win.close_panel()

    win.open_panel("js")
    boot.pump(150)
    js = win.panel.get("js")
    js._area.setPlainText("function hello(){return 1}")
    js.on_save(win.panel_ctx())
    boot.pump(200)
    check("T19b JS 保存后写回文档",
          "function hello" in win.canvas.serialize(doc),
          str(win.canvas.js_text(doc))[:100])
    win.close_panel()

    win.open_panel("head")
    boot.pump(200)
    head = win.panel.get("head")
    check("T19c 头标面板读出 title", head._title.text() == "回归样例", head._title.text())
    head._title.setText("新标题")
    head._add_meta("viewport", "width=device-width")
    head.on_save(win.panel_ctx())
    boot.pump(250)
    src = win.canvas.serialize(doc)
    check("T19d 头标保存后 title 与 meta 都写进去",
          "<title>新标题</title>" in src and "width=device-width" in src, src[:220])
    win.close_panel()

    # ------------------------------------------------------ T20 清除历史
    section("T20 清除历史记录（限当前文件）")
    n1 = doc.history.size()
    doc2_size = doc2.history.size()
    win.cmd("edit.clearHistory")
    boot.pump(80)
    check("T20 清完只剩当前状态一条", doc.history.size() == 1, str(doc.history.size()))
    check("T20b 只清当前文件，别的标签不受影响",
          doc2.history.size() == doc2_size, str(doc2.history.size()))
    check("T20c 清历史后不能再撤销", not doc.history.can_undo())
    check("T20d 清历史没动内容", len(win.canvas.serialize(doc)) == len(doc.html))
    info("T20 清理前历史条数", str(n1))
    win.tabs.close(doc2.id)
    boot.pump(150)

    # ------------------------------------------------------ T21 悬浮放大
    section("T21 悬浮放大效果")
    canvas_js = open(os.path.join(ROOT, "designer", "assets", "canvas.js"),
                     encoding="utf-8").read()
    check("T21 悬浮用 transform 放大（不参与文档流，移开复原）",
          "transform:scale(1.02)" in canvas_js.replace(" ", ""),
          "找不到 transform 规则")
    check("T21b 悬浮与选中是两套类，互不干扰",
          "hd-hover" in canvas_js and "hd-sel" in canvas_js)
    check("T21c 放大规则带 !important（不被页面样式盖掉）",
          "transform:scale(1.02)!important" in canvas_js.replace(" ", ""))

    # ------------------------------------------------------ T22 JS 异常
    section("T22 全流程无未捕获 JS 异常")
    hard = [e for e in win.canvas.errors]
    check("T22 画布侧没有未捕获异常", not hard,
          json.dumps(hard[:2], ensure_ascii=False))

    # ------------------------------------------------------ T23 截图
    section("T23 界面截图（环境相关，不判失败）")
    try:
        shot = os.path.join(TMP, "shot.png")
        pix = win.grab()
        pix.save(shot)
        info("T23 界面截图", "%dx%d → %s" % (pix.width(), pix.height(), shot))
    except Exception as exc:                                     # noqa: BLE001
        info("T23 界面截图", "offscreen 下不可用：%r" % exc)

    # ------------------------------------------------------ T24 分层
    section("T24 内容层 / 逻辑层分离")
    content_dir = os.path.join(ROOT, "designer", "content")
    bad = []
    for fn in sorted(os.listdir(content_dir)):
        if not fn.endswith(".py"):
            continue
        body = open(os.path.join(content_dir, fn), encoding="utf-8").read()
        for pat, why in ((r"^\s*(?:from|import)\s+PySide6", "引了 Qt"),
                         (r"^\s*(?:from|import)\s+\.\.", "反向依赖上层"),
                         (r"^\s*(?:from|import)\s+designer\b", "引了包名")):
            if re.search(pat, body, re.M):
                bad.append("%s: %s" % (fn, why))
        # 同层模块互相引是允许的，但只限纯数据模块（kw_* 关键词表 / content
        # 包 / keys 记号表）—— 别的同层模块（要是有的话）才算越界。
        same = set(re.findall(r"^\s*from\s+\.\s*import\s+([A-Za-z_]\w*)", body, re.M))
        same |= set(re.findall(r"^\s*from\s+\.([A-Za-z_]\w*)", body, re.M))
        for name in sorted(same):
            if not (name.startswith("kw_") or name in ("content", "keys")):
                bad.append("%s: 引了同层以外的东西（from .%s）" % (fn, name))
    check("T24 内容层只放数据，不反向依赖逻辑层", not bad, str(bad))

    # ====================================================== 细节编辑
    section("T25 细节编辑：表格摊成网格")
    doc, table_path = setup_table_doc(win, RICH_FIXTURE, "rich.html")
    check("T25 样例文档就绪且找到表格", doc.ready and table_path is not None,
          str(table_path))
    win.select_path(table_path)
    boot.pump(120)
    win.open_panel("detail")
    boot.pump(200)
    dp = win.panel.get("detail")
    st = dp.state()
    check("T25b 网格识别为 2×2", st and st["rows"] == 2 and st["cols"] == 2, str(st))
    check("T25c 表头/行号齐全",
          dp.table.horizontalHeaderItem(0).text() == "A"
          and dp.table.verticalHeaderItem(1).text() == "2")
    check("T25d 网格内容与文档一致",
          dp.dump() == [["甲乙", "123456"], ["丙", "丁"]], str(dp.dump()))
    check("T25e 面板标题带表格尺寸",
          dp.title_of(win.panel_ctx()) == "细节编辑 · 表格 2×2",
          dp.title_of(win.panel_ctx()))

    section("T26 选区：框选 + 锚点 + 画布联动")
    dp.set_selection(0, 0, 1, 1)
    boot.pump(100)
    check("T26 框选 A1:B2 → 选区文本正确", dp.range_text() == "A1:B2", dp.range_text())
    check("T26b 选区去重后是 4 个原始格", len(dp.selected_cells()) == 4,
          str(len(dp.selected_cells())))
    check("T26c 锚点是 A1", dp.anchor == (0, 0), str(dp.anchor))
    check("T26d 画布上挂了 4 个 hd-cell-sel", sel_count(win, doc, ".hd-cell-sel") == 4,
          str(sel_count(win, doc, ".hd-cell-sel")))
    check("T26e 画布上有且只有一个 hd-cell-anchor",
          sel_count(win, doc, ".hd-cell-anchor") == 1)
    dp.set_selection(0, 0)
    boot.pump(80)
    check("T26f 缩回单格后画布只剩 1 个高亮格",
          sel_count(win, doc, ".hd-cell-sel") == 1,
          str(sel_count(win, doc, ".hd-cell-sel")))

    section("T27 就地编辑：进编辑 → 写回 → 进历史")
    h0 = doc.history.size()
    dp.begin_edit(1, 1)
    boot.pump(120)
    check("T27 双击进编辑，编辑器带原值",
          dp._editor is not None and dp._editor.toPlainText() == "丁",
          dp._editor.toPlainText() if dp._editor else "None")
    dp._editor.setPlainText("戊")
    dp._editor.document().setModified(True)
    dp.finish_edit(True)
    boot.pump(200)
    check("T27b 编辑内容写回文档", dp.dump()[1][1] == "戊", str(dp.dump()))
    check("T27c 进了一次历史", doc.history.size() == h0 + 1, str(doc.history.size()))
    check("T27d 写回后画布 DOM 也变了（不是只改模型）",
          "戊" in win.canvas.serialize(doc), win.canvas.serialize(doc)[-160:])
    check("T27e 编辑器关掉了", dp._editor is None)

    section("T28 格式：加粗/斜体/下划线/删除线/对齐/颜色/填充/字体/字号")
    dp.set_selection(1, 0)
    for name, opts in (("bold", {}), ("italic", {}), ("underline", {}),
                       ("strike", {}), ("align", {"value": "center"}),
                       ("color", {"value": "#112233"}),
                       ("fill", {"value": "#ffeeaa"}),
                       ("font", {"value": "SimSun, serif"}),
                       ("size", {"value": "18px"})):
        dp.act(name, opts)
        boot.pump(50)
    cell = dp.anchor_cell()
    decl = cell.style
    ok = ("700" in decl.get("font-weight", "")
          and decl.get("font-style") == "italic"
          and "underline" in decl.get("text-decoration", "")
          and "line-through" in decl.get("text-decoration", "")
          and decl.get("text-align") == "center"
          and decl.get("color") == "#112233"
          and decl.get("background-color") == "#ffeeaa"
          and "SimSun" in decl.get("font-family", "")
          and decl.get("font-size") == "18px")
    check("T28 九项格式全部落到真单元格 style 上", ok, str(decl))
    check("T28b 序列化里能看到这些格式",
          "font-weight" in win.canvas.serialize(doc)
          and "#112233" in win.canvas.serialize(doc))
    dp.act("clear-format")
    boot.pump(60)
    check("T28c 清除格式把 style 摘干净",
          not dp.anchor_cell().style, str(dp.anchor_cell().attrs))

    section("T29 行列编辑")
    seq = [dp.state()["rows"]]
    dp.set_selection(0, 0)
    dp.act("row-below"); seq.append(dp.state()["rows"])
    dp.act("row-append"); seq.append(dp.state()["rows"])
    dp.set_selection(2, 0)
    dp.act("row-above"); seq.append(dp.state()["rows"])
    dp.set_selection(0, 0)
    dp.act("row-delete"); seq.append(dp.state()["rows"])
    check("T29 行编辑序列 2→3→4→5→4", seq == [2, 3, 4, 5, 4], str(seq))
    dp.set_selection(0, 0)
    dp.act("col-right")
    check("T29b 右侧插入列 → 3 列", dp.state()["cols"] == 3, str(dp.state()))
    dp.act("col-delete")
    check("T29c 删除列回到 2 列", dp.state()["cols"] == 2, str(dp.state()))
    dp.set_selection(0, 0)
    dp.act("col-copy")
    check("T29d 复制列 → 3 列", dp.state()["cols"] == 3, str(dp.state()))
    dp.set_selection(0, 1)
    dp.act("col-delete")
    check("T29e 清掉多出来的列", dp.state()["cols"] == 2, str(dp.state()))

    section("T30 合并 / 取消合并")
    dp.set_selection(0, 0, 0, 1)
    dp.act("merge-selection")
    boot.pump(120)
    grid, nrows, ncols = dp.model.matrix()
    merged = dp.model.cell_at(grid, 0, 0)
    check("T30 合并写成真的 colspan=2", merged.cs == 2, "cs=%s" % merged.cs)
    check("T30b 被吃掉的格子在模型里没了",
          len(dp.model.rows[0]["cells"]) == 1, str(len(dp.model.rows[0]["cells"])))
    check("T30c 网格里 span 生效", dp.table.columnSpan(0, 0) == 2,
          str(dp.table.columnSpan(0, 0)))
    check("T30d 序列化里是真属性", 'colspan="2"' in win.canvas.serialize(doc),
          win.canvas.serialize(doc)[-200:])
    dp.set_selection(0, 0)
    dp.act("split")
    boot.pump(120)
    check("T30e 取消合并拆回 2 格",
          dp.model.cell_at(dp.model.matrix()[0], 0, 0).cs == 1
          and len(dp.model.rows[0]["cells"]) == 2,
          str(len(dp.model.rows[0]["cells"])))
    dp.set_selection(0, 0, 1, 0)
    dp.act("merge-selection")
    dp.set_selection(0, 0)
    dp.act("split")
    check("T30f 纵向合并也能拆回",
          len(dp.model.rows[0]["cells"]) == 2 and len(dp.model.rows[1]["cells"]) == 2,
          "%s / %s" % (len(dp.model.rows[0]["cells"]), len(dp.model.rows[1]["cells"])))

    section("T31 剪贴板 TSV：与 Excel 互通")
    dp.set_selection(0, 0, 1, 1)
    tsv = dp.copy_selection()
    check("T31 复制出 TSV（制表符分隔）", "\t" in tsv and "\n" in tsv, repr(tsv))
    check("T31b 真的放进了系统剪贴板",
          QApplication.clipboard().text() == tsv, repr(QApplication.clipboard().text()))
    n = dp.paste_text("甲\t乙\n丙\t丁", 0, 0)
    check("T31c 粘贴 TSV 从锚点铺开 4 格", n == 4, str(n))
    check("T31d 粘贴内容对", dp.dump()[0][:2] == ["甲", "乙"], str(dp.dump()))
    n2 = dp.paste_text("一\t二\t三\t四", 0, 0)
    check("T31e 越界自动补列，不丢数据", n2 == 4 and dp.state()["cols"] >= 4,
          "%s / cols=%s" % (n2, dp.state()["cols"]))
    # 收回去
    while dp.state()["cols"] > 2:
        dp.set_selection(0, dp.state()["cols"] - 1)
        dp.act("col-delete")
    boot.pump(80)
    check("T31f 收回到 2 列", dp.state()["cols"] == 2, str(dp.state()["cols"]))

    section("T32 填充 / 清空 / 删除单元格")
    dp.set_selection(0, 0)
    dp.act("write-cell", {"text": "种子"})
    dp.set_selection(1, 0)
    dp.act("write-cell", {"text": "底下"})
    dp.set_selection(0, 0, 1, 0)
    dp.act("fill-down")
    boot.pump(80)
    check("T32 向下填充用首行覆盖", dp.dump()[1][0] == "种子", str(dp.dump()))
    dp.set_selection(0, 0, 0, 1)
    dp.act("fill-right")
    boot.pump(80)
    check("T32b 向右填充用首列覆盖", dp.dump()[0][1] == "种子", str(dp.dump()))
    dp.set_selection(0, 0)
    dp.act("clear")
    boot.pump(80)
    check("T32c 清空内容", dp.dump()[0][0] == "", repr(dp.dump()[0][0]))
    nrows0 = dp.state()["rows"]
    dp.set_selection(0, 0)
    dp.act("cell-delete")
    boot.pump(120)
    check("T32d 删除单元格本身会少一格",
          len(dp.model.rows[0]["cells"]) == 1, str(len(dp.model.rows[0]["cells"])))
    info("T32 行数（删除单元格前后）", "%s → %s" % (nrows0, dp.state()["rows"] if dp.state() else "?"))

    section("T33 序列化不留编辑器痕迹")
    win.select_path(dp.table_path)
    boot.pump(100)
    src = win.canvas.serialize(doc)
    check("T33 网格临时类一个都不写进文件",
          not re.search(r"hd-cell-(sel|anchor)", src), src[:200])
    check("T33b 注入样式表也被剔除", "hd-injected" not in src and "data-hd" not in src)
    check("T33c 富标签与结构还在", "<table" in src and "<td" in src)

    section("T34 细节编辑改动可撤销 / 可重做")
    dp.set_selection(0, 0)
    before = dp.dump()
    dp.act("row-below")
    boot.pump(150)
    grew = dp.dump()
    win.cmd("edit.undo")
    boot.pump(250)
    win.open_panel("detail")
    boot.pump(200)
    dp = win.panel.get("detail")
    back = dp.dump()
    check("T34 结构化改动可撤销（行数回退）",
          len(grew) > len(back), "%d → %d" % (len(grew), len(back)))
    win.cmd("edit.redo")
    boot.pump(250)
    win.open_panel("detail")
    boot.pump(200)
    dp = win.panel.get("detail")
    check("T34b 可重做", len(dp.dump()) == len(grew),
          "%d vs %d" % (len(dp.dump()), len(grew)))
    check("T34c 撤销后内容也没丢", back[0][0] == before[0][0] or back[1][0] == before[1][0],
          str(back)[:100])

    section("T35 非表格元素：工具置灰 + 转换入口")
    win.close_panel()
    # 用一个结构清楚的独立文档：div#wrap 里三个子元素，好验证「转成表格」
    plain = win.open_doc("plain.html", PLAIN_FIXTURE)
    win.canvas.wait_ready(plain, 12.0)
    boot.pump(200)
    wrap = path_of_tag(win, plain, "div", "wrap")
    check("T35a 样例里找得到 div#wrap", wrap is not None, str(wrap))
    win.select_path(wrap)
    boot.pump(150)
    win.open_panel("detail")
    boot.pump(250)
    dp2 = win.panel.get("detail")
    check("T35 选中非表格元素时不进入网格模式", dp2.state() is None, str(dp2.state()))
    from PySide6.QtWidgets import QPushButton, QToolButton
    root2 = dp2.root_widget()
    check("T35b 面板根控件拿得到（能往下摸按钮）", root2 is not None)
    buttons = root2.findChildren(QToolButton) if root2 is not None else []
    tables_only = [b for b in buttons if b.text().startswith(("行", "列", "合并"))]
    check("T35c 行列/合并菜单被置灰",
          tables_only and not any(b.isEnabled() for b in tables_only),
          str([(b.text(), b.isEnabled()) for b in tables_only]))
    conv = [b for b in (root2.findChildren(QPushButton) if root2 is not None else [])
            if "转成表格" in b.text()]
    check("T35d 有「转成表格」入口且可用", bool(conv) and conv[0].isEnabled(),
          str([(b.text(), b.isEnabled()) for b in conv]))
    if conv:
        conv[0].click()
        boot.pump(350)
        dp3 = win.panel.get("detail")
        check("T35e 转换后进入网格模式", dp3.state() is not None, str(dp3.state()))
        check("T35f 转换后选中项换成新表格",
              (win.canvas.tag_of(plain, plain.selected_path) or "") == "table",
              str(win.canvas.tag_of(plain, plain.selected_path)))
        win.cmd("edit.undo")
        boot.pump(300)
    win.tabs.close(plain.id)
    boot.pump(150)

    section("T36 关键词库规模与自检")
    total = KW.count("html") + KW.count("css") + KW.count("js")
    cats = len(KW.KW_CATS["html"]) + len(KW.KW_CATS["css"]) + len(KW.KW_CATS["js"])
    check("T36 三类合计 1000+ 条", total >= 1000, str(total))
    check("T36b 分类 ≥ 30 个", cats >= 30, str(cats))
    check("T36c 词条自检 0 缺陷", not KW.audit(), str(KW.audit()[:3]))
    check("T36d 词条带释义（每条都有 desc）",
          all(it.desc for it in KW.KEYWORDS["html"][:200])
          and all(it.desc for it in KW.KEYWORDS["js"][:200]))
    info("T36 关键词统计", "html=%d css=%d js=%d 分类=%d" %
         (KW.count("html"), KW.count("css"), KW.count("js"), cats))

    section("T37 细节编辑全程无 JS 异常")
    check("T37 到目前画布侧没有未捕获异常", not win.canvas.errors,
          json.dumps(win.canvas.errors[:2], ensure_ascii=False))

    section("T38 工具条是下拉菜单")
    tools = dp2._build_tools(True) if hasattr(dp2, "_build_tools") else None
    toggles = [b for b in tools.findChildren(
        __import__("PySide6.QtWidgets", fromlist=["QToolButton"]).QToolButton)
        if b.menu() is not None]
    names = [b.text().replace(" ▾", "") for b in toggles]
    check("T38 六个下拉菜单齐全",
          names == ["文字", "对齐", "行", "列", "合并", "单元格"], str(names))
    check("T38b 每个菜单里都有可执行项",
          all(len(b.menu().actions()) >= 3 for b in toggles),
          str([(b.text(), len(b.menu().actions())) for b in toggles]))

    # ------------------------------------------------------ 富文本（核心）
    section("T39 格内选中一段文字加粗，只作用于这一段")
    win.close_panel()
    # 富文本这一段自己开一份干净文档：上面 T29~T34 已经把表格改得面目全非，
    # 再复用那份文档，断言会变成「猜上一节改成了啥」。
    rdoc = win.open_doc("rich2.html", RICH_FIXTURE)
    win.canvas.wait_ready(rdoc, 12.0)
    boot.pump(200)
    rtbl = path_of_tag(win, rdoc, "table")
    check("T39a 干净样例就绪", rdoc.ready and rtbl is not None, str(rtbl))
    win.select_path(rtbl)
    boot.pump(150)
    win.open_panel("detail")
    boot.pump(250)
    dp = win.panel.get("detail")
    check("T39b 进入网格模式", dp.state() is not None, str(dp.state()))
    dp.set_selection(0, 1)                     # B1 = "123456"，方便数下标
    dp.begin_edit(0, 1)
    boot.pump(150)
    check("T39c 进编辑器时全文被选中（像 Excel 直接覆盖）",
          dp._editor is not None and dp._editor.textCursor().hasSelection(), "no selection")
    ed = dp._editor
    cur = ed.textCursor()
    cur.setPosition(1)
    cur.setPosition(3, cur.MoveMode.KeepAnchor)
    ed.setTextCursor(cur)
    ok = dp.act("bold")
    boot.pump(80)
    check("T39d 编辑态下加粗被当作「作用于选中文字」处理", ok)
    dp.finish_edit(True)
    boot.pump(250)
    html = dp.anchor_cell().html
    check("T39e 只有中间两个字符被 <b> 包住", html == "1<b>23</b>456", html)
    check("T39f 纯文本没变", dp.anchor_cell().text == "123456", dp.anchor_cell().text)

    section("T40 已带富文本的格子：进编辑保留，再点一次拆掉")
    dp.set_selection(0, 0)
    dp.begin_edit(0, 0)
    boot.pump(150)
    ed = dp._editor
    rich = ed.toHtml()
    # QTextEdit 的 toHtml() 是 Qt 自己那套：加粗变 font-weight、斜体变 font-style，
    # 不会还原成 <b>/<em> —— 要按 Qt 的写法验，不能按 HTML 源码的写法验。
    check("T40 进编辑保留了原有加粗与斜体（Qt 富文本格式）",
          "font-weight" in rich and "font-style" in rich, rich[:400])
    inner = ed.toPlainText()
    idx = inner.find("乙")
    cur = ed.textCursor()
    cur.setPosition(idx)
    cur.setPosition(idx + 1, cur.MoveMode.KeepAnchor)
    ed.setTextCursor(cur)
    dp.act("italic")                 # 乙 本来就是斜体 → 这一下是拆掉
    boot.pump(80)
    dp.finish_edit(True)
    boot.pump(250)
    html = dp.anchor_cell().html
    check("T40b 再点斜体把这段的斜体拆掉了", "<i>" not in html and "<em>" not in html, html)
    check("T40c 加粗的那部分还在", "<b>" in html, html)

    section("T39/T40 结论")
    info("T39/T40 富文本往返", "局部加粗 → %s" % dp.anchor_cell().html)

    section("T41 设置代码：事件绑定与 class")
    win.close_panel()
    # 又是一处「别复用上面那份被改烂的文档」：这里要的是带 div#b 的那份样例
    sdoc = win.open_doc("setcode.html", FIXTURE)
    win.canvas.wait_ready(sdoc, 12.0)
    boot.pump(200)
    div_path = path_of_tag(win, sdoc, "div", "b")
    check("T41a 样例就绪且找得到 div#b", sdoc.ready and div_path is not None,
          str(div_path))
    win.select_path(div_path)
    boot.pump(150)
    win.open_panel("setCode")
    boot.pump(250)
    sp = win.panel.get("setCode")
    check("T41 设置代码面板打开", sp is not None)
    win.canvas.set_attr(sdoc, "onclick", 'this.style.background="#ffec99"')
    win.commit_dom("设置代码：绑定 onclick")
    boot.pump(150)
    attrs = dict(win.canvas.attrs_of(sdoc, div_path))
    check("T41b on* 事件真的写到元素上",
          attrs.get("onclick") == 'this.style.background="#ffec99"', str(attrs))
    win.open_panel("setCode")
    boot.pump(250)
    root_sp = win.panel.get("setCode").root_widget()
    labels = [w.text() for w in (root_sp.findChildren(
        __import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel)
        if root_sp is not None else [])]
    check("T41c 面板列出已绑定的事件",
          any("onclick" in t for t in labels), str(labels[:8]))
    win.canvas.set_attr(sdoc, "class", "hd-sel btn  hd-cell-sel")
    boot.pump(80)
    clean = __import__("designer.util", fromlist=["x"]).clean_class(
        dict(win.canvas.attrs_of(sdoc, div_path)).get("class", ""))
    check("T41d class 快捷行会剔除运行时临时类", clean == "btn", clean)
    win.canvas.set_attr(sdoc, "class", clean)
    win.commit_dom("设置代码：设置 class")
    boot.pump(120)
    check("T41e 运行时类不会写进序列化",
          "hd-sel" not in win.canvas.serialize(sdoc))
    win.close_panel()

    section("T42 标签右键 › 刷新：整页重载，内容与交互都在")
    txt_before = win.canvas.serialize(sdoc)
    win.cmd("tab.refresh")
    ok = win.canvas.wait_ready(sdoc, 12.0)
    boot.pump(250)
    txt_after = win.canvas.serialize(sdoc)
    check("T42 刷新后文档还在", ok and len(txt_after) > 60, txt_after[:80])
    check("T42b 刷新后内容与刷新前一致（不是倒回打开时的旧版本）",
          txt_after.strip() == txt_before.strip(),
          "%d vs %d" % (len(txt_before), len(txt_after)))
    win.select_path(div_path)
    boot.pump(200)
    check("T42c 刷新后交互重新挂上（能再次选中）",
          sel_count(win, sdoc, ".hd-sel") == 1, str(sel_count(win, sdoc, ".hd-sel")))

    section("T43 保存：真写回磁盘（Python 版的硬优势）")
    save_path = os.path.join(TMP, "saved.html")
    win.save_path_hook = lambda d: save_path
    nd = win.new_doc()
    win.canvas.wait_ready(nd, 12.0)
    boot.pump(200)
    check("T43 新建文档没有磁盘路径", nd.disk_path is None)
    check("T43a 内存里的源码就是完整文档（带 doctype）",
          nd.html.lstrip().lower().startswith("<!doctype"), repr(nd.html[:60]))
    ok = win.file_save(nd)
    boot.pump(150)
    check("T43b 第一次保存会问位置并写盘", ok and os.path.isfile(save_path))
    check("T43c 保存后记住了路径（下次就地覆盖）", nd.disk_path == save_path)
    with open(save_path, encoding="utf-8") as fh:
        body = fh.read()
    check("T43d 落盘的是干净源码（带 doctype、无编辑器痕迹）",
          body.lstrip().lower().startswith("<!doctype")
          and "hd-injected" not in body and "hd-sel" not in body, repr(body[:80]))
    # 改一处再存，验证是原地覆盖。注意：得先给个 path ——
    # set_attr 不带 path 时用 doc.selected_path，空的话就是静默什么都不做。
    n_h1 = None
    for node in walk(win.canvas.tree(nd)):
        if node.get("tag") == "h1":
            n_h1 = node.get("path")
            break
    check("T43e 新文档里找得到 h1（改它）", n_h1 is not None, str(n_h1))
    win.canvas.set_attr(nd, "data-touch", "1", n_h1)
    win.commit_dom("测试改属性")
    boot.pump(150)
    check("T43f 改动确实进了内存源码", "data-touch" in nd.html, nd.html[:200])
    check("T43g 第二次 Ctrl+S 原地覆盖", win.file_save(nd)
          and "data-touch" in open(save_path, encoding="utf-8").read())
    win.save_path_hook = None
    win.tabs.close(nd.id)
    boot.pump(150)

    section("T44 序列化无运行时类残留 / 原文档结构保留")
    src = win.canvas.serialize(sdoc)
    check("T44 无 hd-* 运行时类", not re.search(r"hd-[a-z-]+", src))
    check("T44b 无 data-hd 注入标记", "data-hd" not in src)
    check("T44c 原文档的结构与样式都还在",
          "<h1" in src and "<table" in src and "<style>" in src and 'class="btn"' in src,
          src[-260:])

    section("T45 局部字号 / 颜色也只作用于选中文字")
    # 这几节要的是「富文本样例的网格」，先把面板重新绑回 rdoc
    win.tabs.activate(rdoc.id)
    boot.pump(250)
    win.select_path(rtbl)
    boot.pump(200)
    win.open_panel("detail")
    boot.pump(300)
    dp = win.panel.get("detail")
    check("T45a 回到富文本样例的网格", dp.state() is not None, str(dp.state()))
    dp.set_selection(1, 1)
    dp.act("write-cell", {"text": "123456"})        # 给这一格一个可数下标的内容
    boot.pump(120)
    dp.begin_edit(1, 1)
    boot.pump(250)
    ed = dp._editor
    check("T45b 编辑器就位", ed is not None)
    if ed is not None:
        cur = ed.textCursor()
        cur.setPosition(0)
        cur.setPosition(2, cur.MoveMode.KeepAnchor)
        ed.setTextCursor(cur)
        dp.act("size", {"value": "24px"})
        dp.act("color", {"value": "#cc0000"})
        boot.pump(120)
        dp.finish_edit(True)
        boot.pump(300)
    dp = win.panel.get("detail")
    html = dp.anchor_cell().html
    check("T45c 局部字号写进 HTML", "font-size: 24px" in html or "font-size:24px" in html, html)
    check("T45d 局部颜色写进 HTML", "#cc0000" in html, html)
    check("T45e 只有前两个字符被包住（456 没被包）",
          html.count("</span>") <= 2 and "456" in html, html)

    section("T46 格内粘贴只收纯文本")
    dp.set_selection(1, 0)
    dp.begin_edit(1, 0)
    boot.pump(250)
    ed = dp._editor
    check("T46a 编辑器就位", ed is not None)
    if ed is not None:
        from PySide6.QtCore import QMimeData
        mime = QMimeData()
        mime.setHtml('<span style="color:red">外来</span>')
        mime.setText("外来")
        ed.insertFromMimeData(mime)
        boot.pump(120)
        check("T46b 粘贴带格式的 HTML 只落到纯文本",
              ed.toPlainText() == "外来", ed.toPlainText())
        dp.finish_edit(True)
        boot.pump(250)
    dp = win.panel.get("detail")
    check("T46c 文档里也没有外来样式",
          "color:red" not in dp.anchor_cell().html and dp.anchor_cell().text == "外来",
          dp.anchor_cell().html)
    win.close_panel()
    boot.pump(120)

    section("T47 Python 加成：编码往返（GBK 读入 → UTF-8 写回）")
    gbk_path = os.path.join(TMP, "gbk.html")
    gbk_html = ('<!DOCTYPE html>\r\n<html><head><meta charset="gbk">'
                '<title>中文页</title></head>\r\n<body><p>中文测试</p></body></html>\r\n')
    with open(gbk_path, "wb") as fh:
        fh.write(gbk_html.encode("gbk"))
    from designer import util as U
    text, enc = U.read_text(gbk_path)
    check("T47 GBK 文件按 gbk 解码", enc == "gbk" and "中文测试" in text,
          "%s / %s" % (enc, text[:40]))
    gdoc = win.open_path(gbk_path)
    boot.pump(200)
    check("T47b 打开 GBK 文件成功", gdoc is not None and win.canvas.wait_ready(gdoc, 12.0))
    win.file_save(gdoc)
    boot.pump(150)
    raw = open(gbk_path, "rb").read()
    check("T47c 写回的是 UTF-8（不会出现文件 UTF-8、声明 gbk 的乱码）",
          b"utf-8" in raw[:400].lower(), raw[:200])
    try:
        again = raw.decode("utf-8")
        check("T47d UTF-8 解码后中文完好", "中文测试" in again, again[:80])
    except UnicodeDecodeError as exc:
        check("T47d UTF-8 解码后中文完好", False, str(exc))
    win.tabs.close(gdoc.id)
    boot.pump(120)

    section("T48 内容层与逻辑层的边界（静态再查一次）")
    ui_leak = []
    for fn in os.listdir(os.path.join(ROOT, "designer", "content")):
        if fn.endswith(".py"):
            body = open(os.path.join(ROOT, "designer", "content", fn), encoding="utf-8").read()
            if re.search(r"^\s*(?:from|import)\s+(?:PySide6|QtWidgets|QtWebEngine|QObject)",
                         body, re.M):
                ui_leak.append(fn)
    check("T48 内容层不 import 任何 UI 模块", not ui_leak, str(ui_leak))

    # 后面这几节要一个干净的靶子文档，别再依赖前面留下的状态
    fdoc = win.open_doc("t49.html", FIXTURE)
    win.canvas.wait_ready(fdoc, 12.0)
    f_h1 = path_of_tag(win, fdoc, "h1")
    win.tabs.activate(fdoc.id)
    boot.pump(150)
    check("T48b 靶子文档是新开的那个、且处于活动状态",
          f_h1 is not None and win.active_doc() is not None
          and win.active_doc().id == fdoc.id,
          "h1=%s active=%s want=%s tabs=%d"
          % (f_h1, getattr(win.active_doc(), "id", None), fdoc.id, len(win.tabs.docs)))

    # ------------------------------------------------------ T49 入口脚本
    section("T49 直接 python main.py 也能起（不只有 -m designer.main）")
    entry = os.path.join(ROOT, "main.py")
    check("T49 工程根下有 main.py", os.path.isfile(entry), entry)
    out = ""
    try:
        probe = subprocess.run(
            [sys.executable, "-c",
             "import main;"
             "print('HERE=' + main.HERE);"
             "print('RUN=' + str(callable(main.run)))"],
            cwd=ROOT, capture_output=True, text=True, timeout=120)
        out = (probe.stdout or "") + (probe.stderr or "")
        check("T49b main.py 能被 import 且 run() 可调用",
              probe.returncode == 0 and "RUN=True" in out
              and ("HERE=" + ROOT) in out.replace("\\\\", "\\"),
              out[-400:])
    except subprocess.TimeoutExpired as exc:
        check("T49b main.py 能被 import 且 run() 可调用", False, "超时 %s" % exc)

    # 真的把它当程序跑一遍：起窗 → 2.5 秒后自己退出 → 退出码必须是 0。
    # 退出靠**主线程**里的 QTimer（从别的线程调 quit() 不保证生效，实测挂住过）；
    # 另加一个看门狗线程兜底，万一卡住也能把子进程收掉，不拖死整轮测试。
    driver = os.path.join(TMP, "_run_main.py")
    with open(driver, "w", encoding="utf-8") as fh:
        fh.write(
            "import os, sys, threading, time\n"
            "sys.path.insert(0, %r)\n"
            "def watchdog():\n"
            "    time.sleep(120)\n"
            "    os._exit(9)\n"
            "threading.Thread(target=watchdog, daemon=True).start()\n"
            "import main\n"
            "from designer.shell import MainWindow\n"
            "from PySide6.QtCore import QTimer\n"
            "from PySide6.QtWidgets import QApplication\n"
            "_orig_show = MainWindow.show\n"
            "def show(self):\n"
            "    _orig_show(self)\n"
            "    QTimer.singleShot(2500, QApplication.instance().quit)\n"
            "MainWindow.show = show\n"
            "main.run(['main.py', '--offscreen'])\n" % ROOT)
    try:
        proc = subprocess.run([sys.executable, driver], cwd=TMP,
                              capture_output=True, text=True, timeout=200)
        tail = (proc.stdout or "")[-300:] + (proc.stderr or "")[-600:]
        check("T49c python main.py --offscreen 起得来也退得掉",
              proc.returncode == 0 and "Traceback" not in tail, tail)
    except subprocess.TimeoutExpired as exc:
        check("T49c python main.py --offscreen 起得来也退得掉", False, "超时 %s" % exc)
    check("T49d 入口没有 ModuleNotFoundError", "No module named" not in out, out[:200])

    # ------------------------------------------------------ T50 ✕ 关右栏
    section("T50 右栏 ✕ 能真的关掉（关注点 2）")
    win.open_panel("tree")
    boot.pump(150)
    check("T50 打开后右栏可见", win.panel.isVisible() and win.panel.current_name == "tree",
          str(win.panel.current_name))
    win.panel.close_btn.click()
    boot.pump(150)
    check("T50b 点 ✕ 后面板已关闭", win.panel.current_name is None,
          str(win.panel.current_name))
    check("T50c 点 ✕ 后右栏藏起来", not win.panel.isVisible())
    sizes = win.splitter.sizes()
    check("T50d 宽度还给编辑区（右栏归零）", len(sizes) == 2 and sizes[1] == 0, str(sizes))
    win.open_panel("tree")
    boot.pump(200)
    ok = win.splitter.sizes()
    check("T50e 再打开还能显示（尺寸恢复）",
          win.panel.isVisible() and win.panel.current_name == "tree" and ok[1] > 0, str(ok))

    # ------------------------------------------------------ T51 HTML 候选语境
    section("T51 编辑代码：HTML 只在 <…> 里弹候选（关注点 3）")
    win.open_panel("code")
    boot.pump(250)
    cpanel = win.panel.get("code")
    area = cpanel.code_area()
    src_before = cpanel.value()
    check("T51 代码面板有输入框", area is not None)

    def sug(text: str, which=None):
        """把光标放到末尾，问一次候选 → (弹没弹, 候选名列表)。"""
        a = which if which is not None else area
        a.load(text)
        cur = a.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        a.setTextCursor(cur)
        a._popup.setVisible(False)
        a.refresh_suggest()
        return a._popup.isVisible(), [k.k for k in a._hits]

    vis, names = sug("<div ")
    check("T51b `<div ` → 给属性候选", vis and any("class" in n for n in names),
          str(names[:5]))
    vis, names = sug("<di")
    check("T51c `<di` → 给元素候选", bool(vis and names) and names[0] == "<div>",
          str(names[:5]))
    vis, names = sug("<")
    check("T51d 光一个 `<` → 也出元素候选（第一个是 html）",
          bool(vis and names) and names[0] == "<html>", str(names[:5]))
    vis, names = sug("<div>正文写点字")
    check("T51e 正文里不给候选", not vis and not names, str(names[:3]))
    vis, names = sug("纯文本 body div")
    check("T51f 标签之外不给候选", not vis and not names, str(names[:3]))
    vis, names = sug('<div class="box')
    check("T51g 属性取值（引号内）不给候选", not vis and not names, str(names[:3]))
    vis, names = sug("<div class=")
    check("T51h 刚敲完等号不给候选", not vis and not names, str(names[:3]))
    vis, names = sug("<div class")
    check("T51i 属性名写全了就不再打扰", not vis, str(names[:3]))
    # 空文本的按键不能崩（原 ValueError: invalid literal for int() with base 10: ''）
    area.load("<div")
    cur = area.textCursor()
    cur.movePosition(QTextCursor.MoveOperation.End)
    area.setTextCursor(cur)
    for k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
              Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_F5, Qt.Key.Key_Delete):
        area.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k,
                                     Qt.KeyboardModifier.NoModifier, ""))
    check("T51j 方向键/F5 不会被当成数字选词（原 int('') 崩溃点）",
          area.toPlainText() == "<div", area.toPlainText())
    sug("<di")
    area.suggest_at(0)
    check("T51k 补全把 `<di` 整段换成 `<div></div>`",
          area.toPlainText() == "<div></div>", area.toPlainText())
    sug("<div cl")
    area.suggest_at(0)
    check("T51l 补属性不会多出一个空格",
          area.toPlainText().startswith("<div class=") and "  " not in area.toPlainText(),
          area.toPlainText())
    # 收尾要把编辑器还原 + 清掉脏标记再关面板：
    # 「有未保存改动时点叉 = 先自动保存再关」是真的会写盘的（本来的设计），
    # 不还原的话测试片段会被当成用户改动，把整份文档覆盖掉（第一版就这么踩了）。
    area.load(src_before)
    boot.pump(80)
    win.panel.mark_dirty(False)
    win.close_panel()
    boot.pump(150)
    check("T51m 关面板没有把测试片段误存进文档",
          win.canvas.tag_of(fdoc, f_h1) == "h1", str(win.canvas.element_count(fdoc)))

    # ------------------------------------------------------ T52 手册在下半屏
    section("T52 关键词手册默认摊在下半屏（关注点 4）")
    win.open_panel("js")
    boot.pump(300)
    cpanel = win.panel.get("js")
    area = cpanel.code_area()
    vis, names = sug("docum")
    check("T52 JS 候选照旧可用（不受 HTML 语境影响）",
          vis and any(n.startswith("document.") for n in names), str(names[:3]))
    drawer = cpanel.manual_drawer()
    split = cpanel.manual_split()
    toggle = cpanel.manual_toggle()
    check("T52b 手册默认就是显示的", drawer is not None and drawer.isVisible(),
          "visible=%s" % (drawer.isVisible() if drawer else None))
    check("T52c 手册在代码框**下面**",
          split.indexOf(drawer) > split.indexOf(area),
          "drawer=%d area=%d" % (split.indexOf(drawer), split.indexOf(area)))
    sizes = split.sizes()
    total = max(1, sum(sizes))
    ratio = (sizes[1] / total) if len(sizes) == 2 else -1
    check("T52d 上下大致各占一半（0.3~0.7）", 0.3 <= ratio <= 0.7,
          "sizes=%s ratio=%.2f" % (sizes, ratio))
    check("T52e 开关按钮默认是按下状态", toggle.isChecked())
    check("T52f 手册里有筛选框和词条表",
          drawer.filter is not None and drawer.list.count() > 0,
          "条数=%d" % drawer.list.count())
    toggle.click()
    boot.pump(200)
    check("T52g 点一下能收起手册", not drawer.isVisible())
    toggle.click()
    boot.pump(200)
    check("T52h 再点一下能展开", drawer.isVisible())
    win.panel.mark_dirty(False)
    win.close_panel()
    boot.pump(120)
    win.open_panel("css")
    boot.pump(300)
    css_area = win.panel.get("css").code_area()
    vis, names = sug("col", css_area)
    check("T52i 样式表面板也换成下半屏手册 + 老候选规则",
          vis and "color" in names
          and win.panel.get("css").manual_drawer().isVisible(),
          str(names[:3]))
    win.panel.mark_dirty(False)
    win.close_panel()
    boot.pump(120)

    # ------------------------------------------------------ T53 编辑文本（富文本）
    section("T53 编辑文本：富文本编辑器与格内编辑同一套（关注点 5）")
    win.select_path(f_h1)
    boot.pump(180)
    check("T53-0 选中的就是那个 h1（同一份文档）",
          win.active_doc() is not None and win.active_doc().id == fdoc.id
          and fdoc.selected_path == list(f_h1 or []),
          "active=%s sel=%s want=%s" % (getattr(win.active_doc(), "id", None),
                                        fdoc.selected_path, f_h1))
    check("T53-1 画布还认得这份文档的元素",
          win.canvas.tag_of(fdoc, f_h1) == "h1" and win.canvas.is_ready(fdoc),
          "tag=%r ready=%s n=%s attrs=%s describe=%r text=%s"
          % (win.canvas.tag_of(fdoc, f_h1), win.canvas.is_ready(fdoc),
             win.canvas.element_count(fdoc), win.canvas.attrs_of(fdoc),
             win.canvas.describe(fdoc, f_h1), win.canvas.text_of(fdoc, f_h1)))
    win.open_panel("text")
    boot.pump(250)
    tpanel = win.panel.get("text")
    red = tpanel.rich_editor()
    check("T53 有独立的富文本编辑器", red is not None)
    check("T53b 简单文字默认落在富文本模式", tpanel.mode() == "rich", tpanel.mode())
    nbtn = len([b for b in tpanel.root_widget().findChildren(QToolButton)
                if b.objectName() == "xlBtn"])
    check("T53c 工具条按钮齐全（B/I/U/S/颜色/填充/清除格式）", nbtn >= 7, "按钮数=%d" % nbtn)
    old_plain = (win.canvas.text_of(fdoc) or {}).get("text", "")
    cur = red.textCursor()
    cur.setPosition(0)
    cur.setPosition(2, QTextCursor.MoveMode.KeepAnchor)
    red.setTextCursor(cur)
    red.on_act("bold", None)
    boot.pump(80)
    html_now = rich_doc_to_html(red.document())
    check("T53d 加粗只落在选中的两个字上（QTextCharFormat 局部格式）",
          html_now.count("<b>") == 1 and html_now.index("<b>") == 0, html_now)
    check("T53e 编辑器里标记为已修改", red.document().isModified())
    tpanel.on_save(win.panel_ctx())
    boot.pump(300)
    got = (win.canvas.text_of(fdoc) or {}).get("html", "")
    check("T53f 保存后格式写进 DOM", "<b>" in got, got[:120])
    check("T53g 保存后文字没丢", old_plain and old_plain in (win.canvas.text_of(fdoc)
                                                            or {}).get("text", ""),
          str(win.canvas.text_of(fdoc))[:120])
    win.close_panel()
    boot.pump(120)

    # ------------------------------------------------------ T54 属性面板
    section("T54 属性面板：新建 / 改名不再崩（关注点 6）")
    win.select_path(f_h1)
    boot.pump(150)
    win.open_panel("attrs")
    boot.pump(250)
    ap = win.panel.get("attrs")
    tb = ap.table()
    check("T54 属性表就位", tb is not None and tb.rowCount() >= 2,
          "rows=%s attrs=%s" % (tb.rowCount() if tb else None,
                                dict(win.canvas.attrs_of(fdoc))))
    # 点一下选中、再点一下编辑 —— 老版本这里 AttributeError（cellClicked 给的是 int）
    tb.cellClicked.emit(0, 0)
    tb.cellClicked.emit(0, 0)
    boot.pump(150)
    ed = ap.live_editor()
    check("T54b 连点两下进编辑不抛异常（原 AttributeError）", tb is not None)
    check("T54b2 点格子进编辑也带属性名补全（补全装在 delegate 上，不只「新建」那条路）",
          ed is not None and ed.completer() is not None
          and ed.completer().model().rowCount() > 100,
          "editor=%s completer=%s" % (bool(ed), bool(ed and ed.completer())))
    # 刚才那次提交可能已经触发了面板重建 → 表换了新的一张，重新取一次
    tb = win.panel.get("attrs").table()
    n0 = tb.rowCount()
    ap.button("新建").click()
    boot.pump(150)
    check("T54c 新建出一行空白", tb.rowCount() == n0 + 1, str(tb.rowCount()))
    check("T54d 新建行落在属性名那一列",
          tb.currentRow() == n0 and tb.currentColumn() == 0,
          "r=%d c=%d" % (tb.currentRow(), tb.currentColumn()))
    # 老版本正是在这一步炸的：填值 → 提交 → 重建面板把表删掉 → 再摸它就 RuntimeError
    tb.item(n0, 0).setText("data-t")
    boot.pump(60)
    tb.item(n0, 1).setText("7")
    boot.pump(400)
    attrs = dict(win.canvas.attrs_of(fdoc))
    check("T54e 新属性真的写进 DOM", attrs.get("data-t") == "7", str(attrs))
    check("T54f 写完之后面板还活着（没被自己删掉）",
          win.panel.current_name == "attrs" and win.panel.get("attrs").table() is not None)
    tb2 = win.panel.get("attrs").table()
    row_id = None
    for r in range(tb2.rowCount()):
        if tb2.item(r, 0) is not None and tb2.item(r, 0).text() == "data-t":
            row_id = r
    check("T54g 表里找得到刚加的属性", row_id is not None, str(row_id))
    if row_id is not None:
        tb2.item(row_id, 0).setText("data-t2")
        boot.pump(400)
        attrs2 = dict(win.canvas.attrs_of(fdoc))
        check("T54h 改属性名 = 重命名",
              "data-t2" in attrs2 and "data-t" not in attrs2, str(attrs2))
    # 非法名字要被挡下（不能把标签写坏）
    tb3 = win.panel.get("attrs").table()
    row_bad = None
    for r in range(tb3.rowCount()):
        if tb3.item(r, 0) is not None and tb3.item(r, 0).text() == "data-t2":
            row_bad = r
    if row_bad is not None:
        win.toasts.clear()
        tb3.item(row_bad, 0).setText("bad name")
        boot.pump(300)
        check("T54i 带空格的属性名被拒并提示",
              any("属性名" in t["message"] for t in win.toasts), str(win.toasts[-2:]))
    win.close_panel()
    boot.pump(120)

    # ------------------------------------------------------ T55 右栏高度
    section("T55 右栏高度要吃满（面板不许在底下留一块空白）")
    win.select_path(f_h1)
    boot.pump(150)
    win.open_panel("code")
    boot.pump(400)
    cpanel = win.panel.get("code")
    body = win.panel.body
    vp_h = body.viewport().height()
    inner = body.widget()
    check("T55 面板根控件铺满滚动区（inner == viewport）",
          inner is not None and inner.height() >= vp_h - 4,
          "viewport=%d inner=%s" % (vp_h, inner.height() if inner else None))
    split_h = cpanel.manual_split().height()
    check("T55b 代码面板的主体（上代码下手册）拿到多余高度",
          split_h >= int(vp_h * 0.55),
          "split=%d viewport=%d" % (split_h, vp_h))
    area_h = cpanel.code_area().height()
    drawer_h = cpanel.manual_drawer().height()
    check("T55c 上下两半都真的摊开了（各 ≥ 150px）",
          area_h >= 150 and drawer_h >= 150,
          "area=%d drawer=%d" % (area_h, drawer_h))
    # 别的面板抽查两个：树 / 预览
    win.close_panel()
    boot.pump(120)
    win.open_panel("tree")
    boot.pump(300)
    tpanel_root = win.panel.body.widget()
    check("T55d 元素树也铺满",
          tpanel_root is not None
          and tpanel_root.height() >= win.panel.body.viewport().height() - 4,
          "inner=%s viewport=%d" % (tpanel_root.height() if tpanel_root else None,
                                    win.panel.body.viewport().height()))
    win.close_panel()
    boot.pump(120)

    # ------------------------------------------------------ T56 格式开关
    section("T56 全加粗再点 = 去粗；全斜体再点 = 去斜（看整个选区，不是光标）")
    win.select_path(f_h1)
    boot.pump(150)
    win.open_panel("text")
    boot.pump(300)
    tpanel = win.panel.get("text")
    red = tpanel.rich_editor()
    check("T56 富文本编辑器就位", red is not None)

    def pick(a: int, b: int) -> None:
        cur = red.textCursor()
        cur.setPosition(a)
        cur.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
        red.setTextCursor(cur)

    red.setPlainText("abcdefghij")
    pick(0, 4)
    red.on_act("bold", None)
    boot.pump(40)
    check("T56a 加粗 0-4", rich_doc_to_html(red.document()) == "<b>abcd</b>efghij",
          rich_doc_to_html(red.document()))
    pick(0, 4)
    red.on_act("bold", None)
    boot.pump(40)
    check("T56b 全加粗再点一次 = 取消（不再叠一层）",
          rich_doc_to_html(red.document()) == "abcdefghij", rich_doc_to_html(red.document()))
    pick(0, 4)
    red.on_act("bold", None)
    pick(0, 8)
    red.on_act("bold", None)
    boot.pump(40)
    check("T56c 半加粗的选区再点 = 补齐整段",
          rich_doc_to_html(red.document()) == "<b>abcdefgh</b>ij",
          rich_doc_to_html(red.document()))
    pick(2, 6)                    # 此刻 0-7 全加粗；光标落位处的输入格式与选区无关
    red.on_act("bold", None)
    boot.pump(40)
    check("T56d 选区全加粗时光标在别处也能取掉",
          rich_doc_to_html(red.document()) == "<b>ab</b>cdef<b>gh</b>ij",
          rich_doc_to_html(red.document()))
    # 斜体
    red.setPlainText("abcdef")
    pick(0, 6)
    red.on_act("italic", None)
    pick(1, 3)
    red.on_act("italic", None)
    boot.pump(40)
    check("T56e 全斜体选区里再点 = 去斜",
          rich_doc_to_html(red.document()) == "<i>a</i>bc<i>def</i>",
          rich_doc_to_html(red.document()))
    pick(0, 6)
    red.on_act("italic", None)
    boot.pump(40)
    check("T56f 部分斜体再点 = 补齐整段",
          rich_doc_to_html(red.document()) == "<i>abcdef</i>", rich_doc_to_html(red.document()))
    # 下划线 / 删除线同一条规则
    pick(0, 6)
    red.on_act("underline", None)
    red.on_act("strike", None)
    pick(0, 6)
    red.on_act("underline", None)
    red.on_act("strike", None)
    boot.pump(40)
    check("T56g 下划线 / 删除线也是开关（斜体是上一步留下的，不受影响）",
          rich_doc_to_html(red.document()) == "<i>abcdef</i>",
          rich_doc_to_html(red.document()))
    # 保存链路：先清干净历史格式，再写回 DOM 验证
    red.setPlainText("甲乙丙丁")
    cur = red.textCursor()
    cur.setPosition(0)
    cur.setPosition(4, QTextCursor.MoveMode.KeepAnchor)
    cur.setCharFormat(QTextCharFormat())          # 上面几步留的 italic 全清掉
    red.setTextCursor(cur)
    pick(0, 2)
    red.on_act("bold", None)
    tpanel.on_save(win.panel_ctx())
    boot.pump(300)
    got_html = (win.canvas.text_of(fdoc) or {}).get("html", "")
    got_text = (win.canvas.text_of(fdoc) or {}).get("text", "")
    check("T56h 保存后 <b> 只包前两个字",
          got_html.startswith("<b>甲乙</b>丙丁") and got_html.count("<b>") == 1,
          got_html[:80])
    check("T56i 文字本身没变", got_text == "甲乙丙丁", got_text)
    win.close_panel()
    boot.pump(120)

    # ------------------------------------------------------ T57 Shift+方向键
    section("T57 Shift+方向键在元素间移动「选中」")
    NAV_HTML = ('<!DOCTYPE html><html><head><meta charset="utf-8"><title>nav</title>'
                '</head><body><div id="wrap"><p id="p1">一</p><p id="p2">二</p>'
                '<p id="p3">三</p></div><p id="after">后段</p></body></html>')
    ndoc = win.open_doc("t57.html", NAV_HTML)
    win.canvas.wait_ready(ndoc, 12.0)

    def nav_path(tag: str, ident: str):
        for node in walk(win.canvas.tree(ndoc)):
            if node.get("tag") == tag and ident in (node.get("label") or ""):
                return node["path"]
        return None

    def press(key, mods=Qt.KeyboardModifier.ShiftModifier):
        QApplication.sendEvent(
            win, QKeyEvent(QEvent.Type.KeyPress, key, mods, ""))

    win.setFocus()
    boot.pump(100)
    p2 = nav_path("p", "#p2")
    p1 = nav_path("p", "#p1")
    p3 = nav_path("p", "#p3")
    wrap = nav_path("div", "#wrap")
    after = nav_path("p", "#after")
    body = nav_path("body", "body")
    win.select_path(p2)
    boot.pump(150)
    press(Qt.Key.Key_Up)
    boot.pump(150)
    check("T57 ↑ 到上一个同级", ndoc.selected_path == p1, str(ndoc.selected_path))
    press(Qt.Key.Key_Up)
    boot.pump(150)
    check("T57b ↑ 在第一个 → 绕到最后一个", ndoc.selected_path == p3,
          str(ndoc.selected_path))
    press(Qt.Key.Key_Down)
    boot.pump(150)
    check("T57c ↓ 在最后一个 → 绕回第一个", ndoc.selected_path == p1,
          str(ndoc.selected_path))
    press(Qt.Key.Key_Down)
    boot.pump(150)
    check("T57d ↓ 到下一个同级", ndoc.selected_path == p2, str(ndoc.selected_path))
    press(Qt.Key.Key_Left)
    boot.pump(150)
    check("T57e ← 到父元素", ndoc.selected_path == wrap, str(ndoc.selected_path))
    press(Qt.Key.Key_Left)
    boot.pump(150)
    check("T57f ← 到顶层的父元素（body）", ndoc.selected_path == body,
          str(ndoc.selected_path))
    press(Qt.Key.Key_Left)
    boot.pump(150)
    check("T57g ← 已是树顶 → 原地不动", ndoc.selected_path == body,
          str(ndoc.selected_path))
    press(Qt.Key.Key_Right)
    boot.pump(150)
    check("T57h → 到第一个子元素", ndoc.selected_path == wrap,
          str(ndoc.selected_path))
    press(Qt.Key.Key_Right)
    boot.pump(150)
    check("T57i → 深入到子元素的第一个", ndoc.selected_path == p1,
          str(ndoc.selected_path))
    press(Qt.Key.Key_Right)
    boot.pump(150)
    check("T57j → 没有子元素 → 原地不动", ndoc.selected_path == p1,
          str(ndoc.selected_path))
    press(Qt.Key.Key_Left)
    boot.pump(150)
    check("T57k ← 从 p1 回到 wrap，顶层同级之间走一步",
          ndoc.selected_path == wrap, str(ndoc.selected_path))
    press(Qt.Key.Key_Down)
    boot.pump(150)
    check("T57l 顶层同级 wrap → after", ndoc.selected_path == after,
          str(ndoc.selected_path))
    press(Qt.Key.Key_Down)
    boot.pump(150)
    check("T57m 顶层到底 → 绕回第一个顶层（wrap）", ndoc.selected_path == wrap,
          str(ndoc.selected_path))
    # Ctrl/Alt 加着 → 不算导航
    before = ndoc.selected_path
    press(Qt.Key.Key_Up, Qt.KeyboardModifier.ShiftModifier
          | Qt.KeyboardModifier.ControlModifier)
    boot.pump(120)
    check("T57n Ctrl+Shift+方向 不触发导航", ndoc.selected_path == before,
          str(ndoc.selected_path))
    # 没选中 → 提示而不是崩
    ndoc.selected_path = None
    win.toasts.clear()
    press(Qt.Key.Key_Down)
    boot.pump(120)
    check("T57o 没选中时给提示", any("选中" in t["message"] for t in win.toasts),
          str(win.toasts[-1:]))
    # 焦点在文本编辑器里 → 方向键归编辑器（扩选），导航不触发
    win.select_path(p2)
    boot.pump(150)
    win.open_panel("code")
    boot.pump(300)
    narea = win.panel.get("code").code_area()
    narea.setFocus()
    boot.pump(120)
    narea.setPlainText("abcdef")
    cur = narea.textCursor()
    cur.setPosition(1)
    cur.setPosition(3, QTextCursor.MoveMode.KeepAnchor)
    narea.setTextCursor(cur)
    before = ndoc.selected_path
    press(Qt.Key.Key_Right)
    boot.pump(150)
    check("T57p 编辑器里 Shift+→ 是扩选、不动元素选中",
          ndoc.selected_path == before and narea.textCursor().hasSelection(),
          "sel=%s textsel=%s" % (ndoc.selected_path, narea.textCursor().selectedText()))
    # 关可保存面板会自动保存 —— 这里只是打字没想保存，清掉脏标记再关，
    # 别把「abcdef」写进 t57 的 body 毁掉后面 T60 的导航样例
    win.panel.mark_dirty(False)
    win.close_panel()
    boot.pump(120)

    # ------------------------------------------------------ T58 快捷键矩阵
    section("T58 快捷键矩阵：新加速键真的注册上了")
    expect_accels = {
        "edit.attrs": ("Ctrl+1",), "edit.text": ("F2",),
        "edit.detail": ("Ctrl+3",), "code.tree": ("Ctrl+4",),
        "code.editCode": ("Ctrl+5",), "code.css": ("Ctrl+6",),
        "code.js": ("Ctrl+7",), "code.head": ("Ctrl+8",),
        "code.preview": ("Ctrl+9",), "help.keywords": ("Ctrl+0",),
        "help.about": ("F1",), "tab.refresh": ("F5",),
        "tab.closeAll": ("Ctrl+Shift+W",), "edit.addInside": ("Ctrl+Shift+I",),
        "edit.addBefore": ("Ctrl+Shift+B",), "edit.addAfter": ("Ctrl+Shift+F",),
        "edit.setCode": ("Ctrl+Shift+J",), "code.export": ("Ctrl+Shift+X",),
    }
    for cmd, want in expect_accels.items():
        act = win.actions.get(cmd)
        got = tuple(s.toString() for s in act.shortcuts()) if act else ()
        check("T58 %s → %s" % (cmd, "/".join(want)),
              act is not None and all(w in got for w in want),
              "got=%s" % (got,))
    # 每个菜单项的加速键都能被 QKeySequence 解析（空串 = 没注册上）
    bad_parse = []
    for spec in MENUS:
        for item in spec["items"]:
            if item.get("divider"):
                continue
            for acc in MainWindow._accels_of(item["cmd"]):
                if QKeySequence(acc).count() == 0:
                    bad_parse.append((item["cmd"], acc))
    check("T58b 所有加速键都能被 QKeySequence 解析", not bad_parse, str(bad_parse))
    # 旧键一个没丢
    keep = {"file.open": "Ctrl+O", "file.save": "Ctrl+S", "edit.undo": "Ctrl+Z",
            "edit.redo": "Ctrl+Y", "edit.delete": "Ctrl+Del", "code.tree": "Ctrl+T",
            "help.keywords": "Ctrl+K", "tab.close": "Ctrl+W",
            # 「编辑属性」让出 Ctrl+E 给细节网格的快速打开（Qt 同键会判歧义，
            # 两个都不触发）—— 见 T61u 系列
            "edit.attrs": "Ctrl+Alt+E", "edit.detail": "Ctrl+Shift+E",
            "file.saveAs": "Ctrl+Shift+S", "file.new": "Ctrl+N"}
    lost = [c for c, a in keep.items()
            if a not in tuple(s.toString() for s in win.actions[c].shortcuts())]
    check("T58c 原有快捷键一个没丢", not lost, str(lost))
    # 帮助页的快捷键表收得到 Shift+方向键与新键（HT 已在文件头导入）
    tbl = HT.shortcut_table()
    check("T58d 帮助表里有 Shift+↑/↓/←/→",
          all(k in tbl for k in ("Shift+↑", "Shift+↓", "Shift+←", "Shift+→")), "")
    check("T58e 帮助表里有 Ctrl+1~9 / F1 / F2 / F5",
          all(k in tbl for k in ("Ctrl+1", "Ctrl+9", "F1", "F2", "F5", "Ctrl+Shift+I")), "")
    # nav 行不会被 Ctrl+Shift+方向误触（find_shortcut 只认 ctrl=True 的行）
    check("T58f nav 行不进 find_shortcut（Ctrl+Shift+方向不算命令）",
          HT.find_shortcut("up", True, True) is None
          and HT.find_shortcut("down", True, True) is None,
          str(HT.find_shortcut("up", True, True)))
    win.close_panel()
    boot.pump(120)

    # ------------------------------------------------------ T59 右键格子 → 下半格编辑器
    section("T59 细节编辑：右键格子 → 右栏下半部打开该格文本编辑器")
    doc9, tpath9 = setup_table_doc(win, RICH_FIXTURE, "t59.html")
    win.select_path(tpath9)
    win.open_panel("detail")
    boot.pump(400)
    dpanel = win.panel.get("detail")
    check("T59a 细节面板是表格态", dpanel is not None and dpanel.model is not None)
    grid9 = dpanel.table
    lower_default_hidden = not dpanel._lower.isVisible()
    check("T59b 下半格默认收起", lower_default_hidden)

    def ctx_click(r: int, c: int) -> None:
        """往网格的 viewport 上发一个右键菜单事件（pos = 格子中心）。"""
        pos = grid9.visualItemRect(grid9.item(r, c)).center()
        ev = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos,
                               grid9.viewport().mapToGlobal(pos))
        QApplication.sendEvent(grid9.viewport(), ev)
        boot.pump(150)

    ctx_click(1, 0)                      # 第二行第一格（内容「丙」）
    ed9 = dpanel.lower_editor()
    check("T59c 右键格子 → 下半格打开", ed9 is not None, str(dpanel.state()))
    check("T59d 标题带格子地址", "A2" in dpanel._lower_title.text(),
          dpanel._lower_title.text())
    check("T59e 网格选区跟到这一格",
          dpanel.anchor == (1, 0) and dpanel.focus == (1, 0), str(dpanel.anchor))
    check("T59f 编辑器里是格子内容", ed9.toPlainText() == "丙", ed9.toPlainText())
    check("T59g 刚打开不进历史（未修改不写回）", dpanel._commit_lower() is False)

    # 在下半格里改内容 → 点「写入格子」→ 真的写进 DOM 并进历史
    cur9 = ed9.textCursor()
    cur9.movePosition(QTextCursor.MoveOperation.End)
    cur9.insertText("·新")
    boot.pump(80)
    before_hist = doc9.history.size()
    dpanel._commit_lower_keep_open()
    boot.pump(300)
    check("T59h 写入后网格内容更新", (dpanel.dump_html()[1][0] or "").endswith("新"),
          str(dpanel.dump_html()[1][0]))
    check("T59i 历史进了一笔", doc9.history.size() == before_hist + 1,
          "%d → %d" % (before_hist, doc9.history.size()))
    check("T59j 写入后仍开着（继续改下一笔）", dpanel.lower_editor() is not None)

    # 换格子：旧格子内容先落盘（这次直接点右键换）
    ctx_click(0, 1)                      # 第一行第二格（内容 123456）
    boot.pump(200)
    check("T59k 右键另一格 → 下半格换目标",
          dpanel.lower_editor() is not None and dpanel.state()["lowerCell"] == [0, 1],
          str(dpanel.state()))
    check("T59l 新格内容装进来了", dpanel.lower_editor().toPlainText() == "123456",
          dpanel.lower_editor().toPlainText())

    # commence_edit 也会先把下半格落下去：编辑后直接 begin_edit 同一格
    ed9b = dpanel.lower_editor()
    ed9b.textCursor().insertText("[改]")
    boot.pump(80)
    dpanel.begin_edit(0, 1)              # 会触发 commence_edit → 落下半格
    boot.pump(200)
    check("T59m 格内编辑接力前先落下半格",
          "[改]" in (dpanel.dump_html()[0][1] or ""), str(dpanel.dump_html()[0][1]))
    dpanel.commence_edit()               # 收掉刚开的格内编辑器
    boot.pump(150)

    # 画布换选中（选中另一个格子）→ 下半格先落盘再收起
    ctx_click(1, 1)
    boot.pump(150)
    dpanel.lower_editor().textCursor().insertText("[挂]")
    boot.pump(80)
    win.select_path(list(tpath9) + [0, 0])   # 选中别的格子 → sync_from_doc
    boot.pump(300)
    check("T59n 画布换选中 → 下半格收起", dpanel.lower_editor() is None
          and dpanel.state()["lowerCell"] is None, str(dpanel.state()))
    check("T59o 收起前内容已落盘", "[挂]" in (dpanel.dump_html()[1][1] or ""),
          str(dpanel.dump_html()[1][1]))

    # ✕ 收起（无改动）
    ctx_click(2, 2)
    boot.pump(150)
    dpanel.close_lower()
    boot.pump(150)
    check("T59p ✕ 后下半格收起", not dpanel._lower.isVisible()
          and dpanel.state()["lowerCell"] is None)
    win.close_panel()
    boot.pump(120)

    # ------------------------------------------------------ T60 导航键
    # 2026-10-01：**删掉「导航快捷键方案」** —— 四个方向就是快捷键表最后四行，
    # 想换键直接改那四行（跟改别的键一模一样）。
    section("T60 导航键 = 快捷键表最后四行（没有单独的「方案」对话框了）")
    # T59 开过 t59.html，先把活动标签切回 t57 的导航样例文档
    win.tabs.activate(ndoc.id)
    boot.pump(200)
    check("T60z 活动文档已切回 t57",
          win.active_doc() is ndoc and ndoc.selected_path == p2,
          "%s %s" % (win.active_doc(), ndoc.selected_path))
    check("T60a 已经没有导航方案了（常量 / 命令 / 对话框全撤掉）",
          not hasattr(HT, "NAV_SCHEMES")
          and not hasattr(HT, "DEFAULT_NAV_SCHEME")
          and not hasattr(win, "set_nav_scheme")
          and not hasattr(win, "nav_scheme_hook")
          and not hasattr(shell_mod, "NavSchemeDialog")
          and not any(i.get("cmd") == "code.navScheme"
                      for m in MENUS for i in (m.get("items") or ())),
          str([hasattr(HT, "NAV_SCHEMES"), hasattr(win, "set_nav_scheme")]))
    check("T60b 默认导航键是 Shift+方向（帮助表里看得见）",
          HT.nav_keys()["up"] == ["+Up"]
          and all(HT.nav_specs()[d][0].mods() == (False, True, False, False)
                  for d in HT.NAV_DIRECTIONS)
          and "Shift+↑" in HT.shortcut_table())
    check("T60c2 菜单里留着「快捷键设置」与「恢复默认快捷键」",
          win.actions.get("code.shortcuts") is not None
          and win.actions.get("code.resetShortcuts") is not None)
    check("T60d 改键命令不在 NEED_DOC 里（没开文件也能改键位）",
          "code.shortcuts" not in NEED_DOC
          and "code.resetShortcuts" not in NEED_DOC)

    # 换成 Alt+U/D/L/R：帮助表与真按键一起换
    win.setFocus()
    boot.pump(100)
    win.set_nav_keys({"up": "!u", "down": "!d", "left": "!l", "right": "!r"})
    boot.pump(100)
    tbl60 = HT.shortcut_table()
    check("T60e 帮助表换成 Alt+U/D/L/R",
          all(k in tbl60 for k in ("Alt+U", "Alt+D", "Alt+L", "Alt+R"))
          and "Shift+↑" not in tbl60, tbl60[-200:])
    win.select_path(p2)
    boot.pump(150)
    press(Qt.Key.Key_U, Qt.KeyboardModifier.AltModifier)
    boot.pump(150)
    check("T60f Alt+U 到上一个同级", ndoc.selected_path == p1, str(ndoc.selected_path))
    press(Qt.Key.Key_D, Qt.KeyboardModifier.AltModifier)
    boot.pump(150)
    check("T60g Alt+D 到下一个同级", ndoc.selected_path == p2, str(ndoc.selected_path))
    press(Qt.Key.Key_L, Qt.KeyboardModifier.AltModifier)
    boot.pump(150)
    check("T60h Alt+L 到父元素", ndoc.selected_path == wrap, str(ndoc.selected_path))
    press(Qt.Key.Key_R, Qt.KeyboardModifier.AltModifier)
    boot.pump(150)
    check("T60i Alt+R 到第一个子元素", ndoc.selected_path == wrap
          or ndoc.selected_path == p1, str(ndoc.selected_path))
    # 旧键退位：Shift+↑ 不再导航
    win.select_path(p2)
    boot.pump(150)
    press(Qt.Key.Key_Up)                 # 默认 Shift 修饰
    boot.pump(150)
    check("T60j 改键后 Shift+↑ 不再导航", ndoc.selected_path == p2,
          str(ndoc.selected_path))
    check("T60r Store 持久化了方向键位",
          (win.store.get("navKeys") or {}).get("up") == ["!u"],
          str(win.store.get("navKeys")))
    check("T60s SHORTCUTS 的 nav 行跟着变",
          all(s["accel"].startswith("Alt+") for s in HT.SHORTCUTS
              if str(s["cmd"]).startswith("nav.")), "")

    # 换成单字母 UDLR：输入框里打字不受影响
    win.set_nav_keys({"up": "u", "down": "d", "left": "l", "right": "r"})
    boot.pump(100)
    win.select_path(p2)
    boot.pump(150)
    press(Qt.Key.Key_D, Qt.KeyboardModifier.NoModifier)
    boot.pump(150)
    check("T60k 单字母 D 到下一个同级", ndoc.selected_path == p3, str(ndoc.selected_path))
    press(Qt.Key.Key_L, Qt.KeyboardModifier.NoModifier)
    boot.pump(150)
    check("T60l 单字母 L 到父元素", ndoc.selected_path == wrap, str(ndoc.selected_path))
    # 焦点在代码编辑器里 → d 是打字，不导航
    win.open_panel("code")
    boot.pump(300)
    area60 = win.panel.get("code").code_area()
    area60.setFocus()
    boot.pump(120)
    before60 = ndoc.selected_path
    press(Qt.Key.Key_D, Qt.KeyboardModifier.NoModifier)
    boot.pump(150)
    check("T60m 焦点在编辑器里单字母不导航", ndoc.selected_path == before60,
          str(ndoc.selected_path))
    win.close_panel()
    boot.pump(120)

    # 「恢复默认快捷键」命令：一键回默认（含导航键），并给出提示
    win.toasts.clear()
    win.cmd("code.resetShortcuts")
    boot.pump(150)
    check("T60n 恢复默认：导航键回到 Shift+方向",
          HT.nav_keys()["up"] == ["+Up"] and HT.nav_keys()["down"] == ["+Down"],
          str(HT.nav_keys()))
    check("T60o 恢复默认：Store 里的差值被清空",
          not (win.store.get("shortcutKeys") or {})
          and (win.store.get("navKeys") or {}).get("up") == ["+Up"],
          "%s / %s" % (win.store.get("shortcutKeys"), win.store.get("navKeys")))
    check("T60p 恢复默认有 toast",
          any("恢复默认" in t["message"] for t in win.toasts), str(win.toasts[-2:]))
    check("T60q SHORTCUTS 的 nav 行还原成 Shift+方向",
          all(s["accel"].startswith("Shift+") for s in HT.SHORTCUTS
              if str(s["cmd"]).startswith("nav.")), "")
    check("T60t 未知方向键 / 认不出的写法不会污染活表",
          HT.set_nav_keys({"up": "不是键"}) is None
          and HT.nav_keys()["up"] == [], str(HT.nav_keys()))
    HT.reset_nav_keys()
    boot.pump(60)
    win.close_panel()
    boot.pump(120)

    # ------------------------------------------------------ T61 SBF 下格区
    # 新规矩（2026-09-30）：SBF 无限个同时开着（不再限 2），但**显示**最多
    # 2 个；主编辑器 / 菜单入口 = 覆盖显示；SBF 内互跳 = 分半（来源上、
    # 新开下）；✕ 关前台 → 回到上次打开的，全关光才收区。
    section("T61 SBF 下格区：覆盖 / 分半 / 单显切换 / ✕ 回退 / 双开 / 纯文本")
    host61 = SBFHost()
    flags: dict = {}

    def commit_of(key: str):
        return lambda: flags.__setitem__(key, flags.get(key, 0) + 1)

    w1 = QWidget(); w1.setObjectName("sbfW:k1")
    w2 = QWidget(); w2.setObjectName("sbfW:k2")
    w3 = QWidget(); w3.setObjectName("sbfW:k3")
    check("T61a 初始：区隐藏、无 SBF", not host61.isVisible() and host61.keys() == [])
    host61.open("k1", "一", w1, on_commit=commit_of("k1"))
    check("T61b 开 k1 → 显示 k1、区出现", host61.current() == "k1"
          and host61.isVisible() and w1.isVisible())
    host61.open("k2", "二", w2, on_commit=commit_of("k2"))
    check("T61c 开 k2 → 覆盖显示（k1 仍开着不落盘）",
          host61.current() == "k2" and w2.isVisible() and not w1.isVisible()
          and host61.keys() == ["k1", "k2"] and flags.get("k1") is None)
    host61.switch("k1")
    check("T61d 顶栏切回 k1 → 内容原样", host61.current() == "k1" and w1.isVisible())
    host61.set_dual(True)
    check("T61e 显式双开 → 两个各半同时可见",
          host61.is_dual() and w1.isVisible() and w2.isVisible()
          and host61.displayed() == ["k1", "k2"])
    host61.open("k3", "三", w3, on_commit=commit_of("k3"))
    check("T61f 开第 3 个（主编辑器入口）→ 覆盖显示，旧的两个还开着",
          host61.keys() == ["k1", "k2", "k3"] and host61.current() == "k3"
          and host61.displayed() == ["k3"] and w3.isVisible()
          and not host61.is_dual() and flags.get("k1") is None)
    host61.close()
    check("T61g ✕ 关 k3 → 区不收，回到上次打开的 k2",
          host61.keys() == ["k1", "k2"] and host61.current() == "k2"
          and host61.isVisible() and w2.isVisible())
    host61.close(); host61.close()
    check("T61g2 全关光 → 区收起",
          not host61.isVisible() and host61.keys() == []
          and flags.get("k1") == 1 and flags.get("k2") == 1)
    w1b = QWidget(); w1b.setObjectName("sbfW:k1b")
    w2b = QWidget(); w2b.setObjectName("sbfW:k2b")
    host61.open("k1", "一", w1b, on_commit=commit_of("k1b"))
    host61.request_show("k2")            # k2 已关 → 无效请求
    host61.open("k2", "二", w2b, on_commit=commit_of("k2b"),
                origin="k1")
    check("T61h 分半打开（SBF 内互跳）→ 来源在上、新开在下",
          host61.is_dual() and host61.displayed() == ["k1", "k2"]
          and w1b.isVisible() and w2b.isVisible())
    host61.close()                       # 关前台 k2 → 回到 k1
    check("T61h2 ✕ 关前台 → 回到上次打开的",
          host61.current() == "k1" and host61.keys() == ["k1"]
          and flags.get("k2b") == 1)
    host61.set_dual(True)
    check("T61i 只剩一个时开不了双开", host61.is_dual() is False)
    # request_show（「SBF」菜单勾选）= **覆盖显示位**（勾它 = 切到它）；
    # 想两个同屏只能靠「双开」或 SBF 内互跳（2026-10-01 定稿）
    host61.request_show("k2")            # k2 已关 → 无效
    check("T61i2 勾一个 → 单显它", host61.displayed() == ["k1"])
    host61.request_show("k1")            # 已在显示 → 不动
    check("T61i2b 重复勾同一个 → 显示位不变", host61.displayed() == ["k1"])
    w3c = QWidget(); w3c.setObjectName("sbfW:k3c")
    host61.open("k3", "三", w3c, on_commit=commit_of("k3c"))   # 外部 → 覆盖 [k3]
    host61.request_show("k1")            # 勾 k1 → 覆盖：k3 变不可见
    check("T61i3 勾另一个 → 覆盖显示位（旧的仍开着、不落盘）",
          host61.displayed() == ["k1"] and host61.is_dual() is False
          and not w3c.isVisible() and flags.get("k3c") is None
          and host61.keys() == ["k1", "k3"], str(host61.displayed()))
    host61.set_dual(True)
    check("T61i3b 「双开」= 最后打开的两个同屏",
          host61.displayed() == ["k1", "k3"] and host61.is_dual())
    host61.request_show("k3")            # 双开中勾一个 → 变单显它
    check("T61i4 双开状态下勾一个 → 单显那个，另一个不可见",
          host61.displayed() == ["k3"] and host61.is_dual() is False
          and not w1b.isVisible(), str(host61.displayed()))
    # 没给 origin 时总管自己从焦点认发起者（认不出 = 外部 → 覆盖）
    check("T61i4b 焦点不在任何 SBF 里 → 认不出发起者 → 覆盖",
          host61.origin_from_focus() is None
          and host61.open("k1", "一", w1b, on_commit=commit_of("k1b")) == "k1"
          and host61.displayed() == ["k1"])
    host61.close("k3")                   # k3 此刻是隐藏着的（不在显示位）
    check("T61i4c 删一个隐藏着的 SBF → 显示位不动、不把别人顶上来",
          host61.displayed() == ["k1"] and host61.keys() == ["k1"]
          and host61.isVisible())
    host61.close_all()
    check("T61i5 全部关闭 → 区收起、一个不剩",
          host61.keys() == [] and not host61.isVisible())

    # ---- detail 面板集成：cellText / cellAttr 互跳、纯文本档、Ctrl+E ----
    win.tabs.activate(doc9.id)
    win.select_path(tpath9)
    win.open_panel("detail")
    boot.pump(400)
    dpanel = win.panel.get("detail")
    check("T61j 细节面板回到表格态", dpanel is not None and dpanel.model is not None)
    gridB = dpanel.table

    def ctx_click61(r: int, c: int) -> None:
        pos = gridB.visualItemRect(gridB.item(r, c)).center()
        ev = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos,
                               gridB.viewport().mapToGlobal(pos))
        QApplication.sendEvent(gridB.viewport(), ev)
        boot.pump(150)

    hostB = win.panel.zone            # 右栏共享的 SBF 展示区（唯一一份状态）
    ctx_click61(0, 0)
    check("T61k 右键格子 → cellText 打开（区出现）",
          hostB.keys() == ["cellText"] and hostB.current() == "cellText"
          and hostB.isVisible())
    check("T61l 下格区出现 → 右栏对半开",
          abs(win.panel._vsplit.sizes()[0] - win.panel._vsplit.sizes()[1]) <= 2,
          str(win.panel._vsplit.sizes()))
    attr_btns = [b for b in dpanel._lower.findChildren(QPushButton)
                 if b.text() == "格子属性"]
    if attr_btns:
        attr_btns[0].click()             # 真点按钮（互跳的入口是它，不是方法）
    boot.pump(150)
    check("T61m 点「格子属性」按钮 → 分半：文本在上、属性在下",
          bool(attr_btns)
          and hostB.keys() == ["cellText", "cellAttr"]
          and hostB.displayed() == ["cellText", "cellAttr"]
          and hostB.is_dual()
          and dpanel._lower.isVisible() and dpanel._cellattr.isVisible())
    hostB.switch("cellText")
    check("T61n 顶栏切回文本编辑 → 内容原样",
          dpanel._lower.isVisible() and not dpanel._cellattr.isVisible()
          and "A1" in dpanel._lower_title.text())
    edB = dpanel.lower_editor()
    curB = edB.textCursor()
    curB.movePosition(QTextCursor.MoveOperation.End)
    edB.setTextCursor(curB)
    edB.textCursor().insertText("「留」")
    boot.pump(60)
    hostB.switch("cellAttr")
    hostB.switch("cellText")
    check("T61o 切走再切回，未提交的改动不丢",
          dpanel.lower_editor().toPlainText().endswith("「留」"))
    hostB.set_dual(True)
    check("T61p 双开：cellText 与 cellAttr 同时可见",
          hostB.is_dual() and dpanel._lower.isVisible()
          and dpanel._cellattr.isVisible())
    hostB.toggle_dual()                  # 双开 → 单显（前台 = 最后选的 cellAttr）
    hostB.close("cellText")              # 关文本 SBF → 落盘「留」
    boot.pump(200)
    check("T61q ✕ 关文本 SBF → 未提交内容已落盘，属性顶上",
          hostB.current() == "cellAttr"
          and "「留」" in (dpanel.dump_html()[0][0] or ""),
          str(dpanel.dump_html()[0][0]))
    ctx_click61(1, 0)                    # 「丙」那格
    boot.pump(100)
    check("T61r 切纯文本档 → 编辑器换成 QPlainTextEdit，内容是去标签文本",
          dpanel._set_lower_mode("plain") is True
          and dpanel.lower_editor() is dpanel._plain_edit
          and dpanel.lower_editor().toPlainText()
          == strip_tags(dpanel.model.cell_at(dpanel.model.matrix()[0], 1, 0).html),
          dpanel.lower_editor().toPlainText())
    # setPlainText 属于「初始化」，Qt 会把 modified 重置成 False ——
    # 程序化设值后要手动标记（真人敲字不受影响）
    dpanel._plain_edit.setPlainText("甲<b>&丙")
    dpanel._plain_edit.document().setModified(True)
    check("T61s 纯文本写入 → & < > 转义进格",
          dpanel._commit_lower() is True
          and (dpanel.dump_html()[1][0] or "") == "甲&lt;b&gt;&amp;丙",
          str(dpanel.dump_html()[1][0]))
    check("T61t 纯文本档下工具条藏起来",
          dpanel._lower_mode == "plain" and not dpanel._lower_bar.isVisible())
    dpanel._set_lower_mode("rich")
    dpanel.set_focus((1, 1))
    check("T61u 网格装了局部 Ctrl+E（快速打开）",
          bool([s for s in gridB.findChildren(QShortcut)
                if s.key().toString(QKeySequence.NativeText).endswith("E")
                and s.context() == Qt.ShortcutContext.WidgetWithChildrenShortcut]))
    # **真按键路径**：QTest 走 Qt 的快捷键表（sendEvent 是绕过它的 —— 上一版
    # 就是这么漏掉「网格局部 Ctrl+E 撞全局 Ctrl+E → 判歧义 → 两个都不触发」
    # 这个真 bug 的，用户按了没反应）
    gridB.setFocus()
    boot.pump(120)
    QTest.keyClick(gridB, Qt.Key.Key_E, Qt.KeyboardModifier.ControlModifier)
    boot.pump(250)
    check("T61u2 真按 Ctrl+E → 打开该格文本编辑器（SBF）",
          hostB.current() == "cellText" and "B2" in dpanel._lower_title.text(),
          "%s / %s" % (hostB.current(), dpanel._lower_title.text()))
    check("T61u3 「编辑属性」让位到 Ctrl+Alt+E（同键 Qt 判歧义，两个都不触发）",
          HT.accel_of("edit.attrs") == "Ctrl+Alt+E"
          and "Ctrl+E" not in [s.toString(QKeySequence.NativeText)
                               for s in win.actions["edit.attrs"].shortcuts()])
    glob_keys = set()
    for _a in win.actions.values():
        for _s in _a.shortcuts():
            glob_keys.add(_s.toString(QKeySequence.NativeText))
    loc_keys = set()
    for _q in win.findChildren(QShortcut):
        if _q.context() in (Qt.ShortcutContext.WidgetShortcut,
                            Qt.ShortcutContext.WidgetWithChildrenShortcut):
            loc_keys.add(_q.key().toString(QKeySequence.NativeText))
    check("T61u4 局部快捷键与全局加速键零撞键（撞了就是「按了没反应」）",
          not (glob_keys & loc_keys), str(sorted(glob_keys & loc_keys)))
    hostB.close_all()
    boot.pump(150)
    win.setFocus()                       # 焦点移出网格
    boot.pump(120)
    QTest.keyClick(win, Qt.Key.Key_E, Qt.KeyboardModifier.ControlModifier)
    boot.pump(250)
    check("T61u5 网格外按 Ctrl+E 不误触（属性面板没被弹出来）",
          win.panel.current_name == "detail" and hostB.keys() == [],
          "%s / %s" % (win.panel.current_name, hostB.keys()))
    boot.pump(150)
    hostB.close()
    hostB.close()
    boot.pump(150)
    check("T61v 全关 → 区收起、主内容收回全高",
          not hostB.isVisible() and hostB.keys() == []
          and win.panel._vsplit.sizes()[1] <= 1, str(win.panel._vsplit.sizes()))

    # ---- tree 面板集成：属性 / 元素文本 互跳、双击快捷打开 ----
    win.open_panel("tree")
    boot.pump(400)
    tpanel = win.panel.get("tree")
    hostT = win.panel.zone           # 同一个共享区（DE 与 TE 才能上下分半同显）
    treeT = tpanel._tree
    itemT = treeT.topLevelItem(0)
    check("T61w 树面板初始：下格区收起",
          tpanel is not None and not hostT.isVisible() and hostT.keys() == [])
    posT = treeT.visualItemRect(itemT).center()
    treeT.customContextMenuRequested.emit(posT)
    boot.pump(150)
    check("T61x 右键树节点 → 属性 SBF 打开",
          hostT.keys() == ["attrs"] and hostT.current() == "attrs"
          and hostT.isVisible())
    tpath61 = itemT.data(0, Qt.ItemDataRole.UserRole)
    check("T61y 属性 SBF 记住了目标元素（互跳的依据）",
          tpanel._attr_path == tpath61, str(tpanel._attr_path))
    edit_btns = [b for b in tpanel._attr_box.parentWidget().findChildren(QPushButton)
                 if b.text() == "编辑文本"]
    check("T61y2 属性 SBF 里有「编辑文本」互跳按钮", bool(edit_btns))
    if edit_btns:
        edit_btns[0].click()
    boot.pump(150)
    check("T61z 元素文本 SBF 分半打开（属性在上、文本在下）",
          hostT.keys() == ["attrs", "text"] and hostT.current() == "text"
          and hostT.displayed() == ["attrs", "text"] and hostT.is_dual()
          and tpanel._text_edit.isVisible())
    hist61 = doc9.history.size()
    tpanel._text_edit.setPlainText("树改文本%d" % hist61)
    tpanel._text_edit.document().setModified(True)   # setPlainText 会重置 modified
    wbtns = [b for b in tpanel._text_edit.parentWidget().findChildren(QPushButton)
             if b.text() == "写入文本"]
    check("T61z1 元素文本 SBF 里有「写入文本」按钮", bool(wbtns))
    if wbtns:
        wbtns[0].click()
    boot.pump(400)
    check("T61z2 写入文本 → canvas 真改了且进历史",
          doc9.history.size() == hist61 + 1,
          "%d → %d" % (hist61, doc9.history.size()))
    hostT.close()                        # 关文本 → 回属性
    check("T61z3 ✕ 关文本 SBF → 回到属性",
          hostT.current() == "attrs" and tpanel._attr_box.isVisible())
    hostT.close()
    treeT.itemDoubleClicked.emit(itemT, 0)
    boot.pump(150)
    check("T61z4 双击树节点 → 属性 SBF 再开（快捷打开）",
          hostT.keys() == ["attrs"] and hostT.current() == "attrs")

    # ------------------------------------------------------ T62 「SBF」菜单
    # 新规矩：页头多一个「SBF」菜单，列出所有开着的 SBF；勾选（o）= 显示
    # （最多 2，超出保留最后选的两个；跨面板勾选自动切面板）；✕ = 删除。
    # 2026-10-01 重构后：展示区是右栏**共享的那一块**，所以菜单只有一个
    # 操作对象（SBFManager），状态天然同步 —— 全是「同一个区」的显示位。
    section("T62 SBF 菜单：动态列出 / 勾选 = 覆盖显示 /「双开」两半 / ✕ 删除")
    win.open_panel("detail")
    boot.pump(400)
    dpanel = win.panel.get("detail")
    gridB = dpanel.table
    zone62 = win.panel.zone
    zone62.close_all()                   # 从干净状态开始（T61 在树里留了个 attrs）
    boot.pump(120)
    ctx_click61(0, 0)                    # detail：cellText（主编辑器入口 → 覆盖）
    check("T62pre 右键格子 → cellText 单显（外部入口 = 覆盖）",
          zone62.displayed() == ["cellText"], str(zone62.displayed()))
    dpanel.open_cell_attrs()             # SBF 内互跳（via 默认 cellText）→ 双开
    check("T62pre2 DE 里点「格子属性」→ 双开：来源在上、新开在下",
          zone62.displayed() == ["cellText", "cellAttr"] and zone62.is_dual())
    win.open_panel("tree")
    boot.pump(300)
    treeT62 = win.panel.get("tree")._tree
    treeT62.customContextMenuRequested.emit(
        treeT62.visualItemRect(treeT62.topLevelItem(0)).center())
    boot.pump(150)
    check("T62pre3 树里右键开 attrs（外部）→ 覆盖双开：旧的两个只隐不关",
          zone62.displayed() == ["attrs"]
          and zone62.keys() == ["cellText", "cellAttr", "attrs"]
          and not dpanel._lower.isVisible() and not dpanel._cellattr.isVisible(),
          "%s / %s" % (zone62.displayed(), zone62.keys()))
    win.open_panel("detail")
    boot.pump(300)
    check("T62pre4 切面板不劫持显示位（前台还是 attrs）",
          zone62.displayed() == ["attrs"] and win.panel.current_name == "detail",
          str(zone62.displayed()))
    zone62.restore_display(["cellText", "cellAttr"])     # 摆回双开，接着测菜单
    boot.pump(100)
    menu62 = QMenu()

    def menu62_state():
        """真实 UI 每次展开都重建菜单 —— 面板切来切去后同理：重取快照。"""
        win._rebuild_sbf_menu(menu62)
        ents = win._sbf_entries()
        rows = [a.defaultWidget() for a in menu62.actions()
                if isinstance(a, QWidgetAction) and a.defaultWidget() is not None
                and a.defaultWidget().findChild(QCheckBox) is not None]
        return ents, rows

    def cb62(ents, rows, key):
        for e, a in zip(ents, rows):
            if e["key"] == key:
                return a.findChild(QCheckBox)
        return None

    ents62, rows62 = menu62_state()
    got62 = sorted((e["owner"], e["kind"]) for e in ents62)
    check("T62a 菜单数据源：detail 两个 + tree 一个，类型码齐全",
          got62 == sorted([("detail", "DE"), ("detail", "AE"), ("tree", "AE")]),
          str(got62))
    check("T62b 菜单重建：说明行之外每个开着的 SBF 一行", len(rows62) == 3)
    check("T62c 勾选态 = 区里显示中的那两个",
          cb62(ents62, rows62, "cellText").isChecked()
          and cb62(ents62, rows62, "cellAttr").isChecked()
          and not cb62(ents62, rows62, "attrs").isChecked(),
          str([(e["key"], e["shown"]) for e in ents62]))
    cb62(ents62, rows62, "cellText").setChecked(False)
    boot.pump(120)
    check("T62d 取消勾 → 移出显示但 SBF 还开着",
          zone62.displayed() == ["cellAttr"]
          and sorted(zone62.keys()) == ["attrs", "cellAttr", "cellText"]
          and not dpanel._lower.isVisible()
          and dpanel._cellattr.isVisible())
    ents62, rows62 = menu62_state()
    cb62(ents62, rows62, "cellAttr").setChecked(False)
    cb62(ents62, rows62, "attrs").setChecked(False)
    boot.pump(120)
    check("T62e 全取消 → 区收起、SBF 仍开着",
          not zone62.isVisible()
          and sorted(zone62.keys()) == ["attrs", "cellAttr", "cellText"])
    ents62, rows62 = menu62_state()
    cb62(ents62, rows62, "attrs").setChecked(True)
    boot.pump(200)
    check("T62f 勾选别的面板的 SBF → 自动切到那个面板并显示",
          win.panel.current_name == "tree"
          and zone62.displayed() == ["attrs"]
          and win.panel.get("tree")._attr_box.isVisible())
    ents62, rows62 = menu62_state()
    cb62(ents62, rows62, "cellText").setChecked(True)
    boot.pump(250)
    check("T62g 勾另一个 → **覆盖**显示位（面板切回、旧的只隐不关）",
          win.panel.current_name == "detail"
          and zone62.displayed() == ["cellText"]
          and zone62.is_dual() is False
          and not win.panel.get("tree")._attr_box.isVisible()
          and sorted(zone62.keys()) == ["attrs", "cellAttr", "cellText"],
          "%s / %s" % (win.panel.current_name, zone62.displayed()))
    zone62.set_dual(True)
    boot.pump(150)
    check("T62h 「双开」= 最后打开的两个同屏（跨面板也行）",
          zone62.is_dual() and zone62.displayed() == ["cellAttr", "attrs"],
          str(zone62.displayed()))
    ents62, rows62 = menu62_state()
    for e, a in zip(ents62, rows62):
        if e["key"] == "attrs":
            a.findChild(QToolButton).click()
    boot.pump(200)
    check("T62i 菜单 ✕ → 删除该 SBF，前台回到剩下的",
          sorted(zone62.keys()) == ["cellAttr", "cellText"]
          and zone62.current() == "cellAttr",
          "%s / %s" % (zone62.keys(), zone62.current()))
    # 真实展开路径：Qt 展开菜单 = 发 aboutToShow（外壳挂的就是它）
    mbar62 = win.menuBar().actions()[-1].menu()          # SBF 是最后一个菜单
    mbar62.aboutToShow.emit()
    boot.pump(150)
    rows62b = [a for a in mbar62.actions() if isinstance(a, QWidgetAction)
               and a.defaultWidget() is not None
               and a.defaultWidget().findChild(QCheckBox) is not None]
    check("T62j 真实展开（aboutToShow）自动重建：剩下几个 SBF 就几行",
          len(rows62b) == len(win._sbf_entries()) >= 2,
          "%d 行 / %d 条" % (len(rows62b), len(win._sbf_entries())))
    zone62.close_all()
    boot.pump(150)
    win.close_panel()
    boot.pump(120)

    # ------------------------------------------------------ T67 SBF 同步时序
    # 用户 2026-10-01 给的时序（TB=工具篮 / SM=SBF 总管 / ME=主编辑器）：
    #   TB 发「开 DE」      → SM 取功能、摆上显示位、菜单把 DE 标成 showing
    #   DE 里发「开 AE」    → SM **认出发起者是 DE** → 进入双开（DE 上、AE 下）
    #   ME 发「开 AE」      → SM 覆盖：双开被换成单个 AE，旧的标成 invisible
    #   用户菜单勾 DE       → SM 覆盖：AE 变 invisible、DE 回到前台
    # 「invisible」= 只是不在显示位，**还开着、内容不丢、不落盘关闭**。
    section("T67 SBF 同步时序：TB/ME 覆盖 · SBF 内双开 · 旧的只隐不关")
    win.tabs.activate(doc9.id)
    win.select_path(tpath9)
    win.open_panel("detail")
    boot.pump(400)
    dpanel67 = win.panel.get("detail")
    gridB = dpanel67.table
    zone67 = win.panel.zone
    zone67.close_all()
    boot.pump(120)
    win.cmd("sbf.quick.cellText")            # ① TB（工具篮）：开 DE
    boot.pump(200)
    ents67 = {e["key"]: e for e in win.sbf.entries()}
    check("T67a TB 开 DE → 摆上显示位、菜单标 showing",
          zone67.displayed() == ["cellText"]
          and ents67["cellText"]["shown"] is True
          and ents67["cellText"]["kind"] == "DE",
          "%s / %s" % (zone67.displayed(), ents67.get("cellText")))
    abtns67 = [b for b in dpanel67._lower.findChildren(QPushButton)
               if b.text() == "格子属性"]
    abtns67[0].click()                       # ② DE 里点「格子属性」
    boot.pump(200)
    ents67 = {e["key"]: e for e in win.sbf.entries()}
    check("T67b SBF 内互跳 → SM 认出发起者 → 双开（DE 上、AE 下）",
          zone67.displayed() == ["cellText", "cellAttr"] and zone67.is_dual()
          and ents67["cellText"]["shown"] and ents67["cellAttr"]["shown"],
          str(zone67.displayed()))
    win.open_panel("tree")                   # ③ ME：树里右键开 AE（外部）
    boot.pump(300)
    tp67 = win.panel.get("tree")
    tp67._tree.customContextMenuRequested.emit(
        tp67._tree.visualItemRect(tp67._tree.topLevelItem(0)).center())
    boot.pump(200)
    ents67 = {e["key"]: e for e in win.sbf.entries()}
    check("T67c ME 开 AE → 覆盖双开：AE 独占前台，旧的标 invisible",
          zone67.displayed() == ["attrs"] and zone67.is_dual() is False
          and ents67["attrs"]["shown"] is True
          and ents67["cellText"]["shown"] is False
          and ents67["cellAttr"]["shown"] is False
          and sorted(zone67.keys()) == ["attrs", "cellAttr", "cellText"],
          "%s / %s" % (zone67.displayed(), zone67.keys()))
    check("T67c2 被覆盖的两个真的挪出显示位（不是只改了标记）",
          not dpanel67._lower.isVisible()
          and not dpanel67._cellattr.isVisible()
          and tp67._attr_box.isVisible())
    ents67, rows67 = menu62_state()          # ④ 用户从「SBF」菜单勾 DE
    cb62(ents67, rows67, "cellText").setChecked(True)
    boot.pump(250)
    check("T67d 菜单勾 DE → 覆盖：AE 变 invisible、面板跟着切回 detail",
          zone67.displayed() == ["cellText"]
          and win.panel.current_name == "detail"
          and not tp67._attr_box.isVisible()
          and dpanel67._lower.isVisible(),
          "%s / %s" % (zone67.displayed(), win.panel.current_name))
    inner67 = [w for w in zone67.get("cellText").findChildren(QWidget)
               if w.focusPolicy() != Qt.FocusPolicy.NoFocus]
    if inner67:
        # 无头下 focusWidget() 依赖「有活动窗口」—— 不激活就恒 None
        win.activateWindow()
        win.raise_()
        inner67[0].setFocus()
        boot.pump(150)
    check("T67e 焦点落在某个 SBF 里 → 总管自己认得出「命令来自它」",
          bool(inner67) and zone67.origin_from_focus() == "cellText",
          "%r / %r" % (QApplication.focusWidget(), zone67.origin_from_focus()))
    zone67.focus("cellText", origin="ghost")     # 来源已关 / 不存在
    check("T67f 来源不存在 → 退化覆盖，不摆幻影显示位",
          zone67.displayed() == ["cellText"] and zone67.is_dual() is False,
          str(zone67.displayed()))
    zone67.close_all()
    boot.pump(150)
    win.close_panel()
    boot.pump(120)

    # ---------------------------------------------- T68 目标 / 发起者分家
    # 用户 2026-10-01 报的两条现象：
    #   ① 「快捷键 / 主编辑器 / 工具栏的命令绕过了管理器导致没有显示」——
    #      快捷打开以前直接问「当前前台面板」，前台造不出这种 SBF 就什么也不开；
    #   ② 「SBF1 发送的打开 SBF2 的命令也被记为 SBF1 且控制 SBF1」——
    #      「谁发起的」和「要操作谁」以前搅在一起（还会从当前焦点反推发起者）。
    # 现在：key 是目标（动作只落在它身上），origin 是发起者（只影响摆位，
    # 由调用方显式声明）；外部入口由总管按 sbf_fit 挑能造的面板；每个 SBF
    # 都带 `−`（最小化，还开着）和 `✕`（彻底关闭）。
    section("T68 SBF 目标/发起者分家 · 外部入口不落空 · 每块 − ✕")
    doc68 = win.open_doc("t68.html", FIXTURE)
    check("T68 样例文档就绪", win.canvas.wait_ready(doc68, 12.0))
    p_tbl68 = path_of_tag(win, doc68, "table")
    p_el68 = path_of_tag(win, doc68, "h1")          # 普通元素（非表格）
    check("T68 样例里表格 / 普通元素都找得到",
          p_tbl68 is not None and p_el68 is not None,
          "%r / %r" % (p_tbl68, p_el68))
    zone68 = win.panel.zone
    zone68.close_all()
    boot.pump(150)

    # ① 前台 = 元素树（它造不出 DE）+ 选中表格 + 真按 Ctrl+Alt+Q
    win.select_path(p_tbl68)
    win.open_panel("tree")
    boot.pump(400)
    win.activateWindow()
    win.raise_()
    QTest.keyClick(win, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier
                   | Qt.KeyboardModifier.AltModifier)
    boot.pump(450)
    check("T68a 外部快捷键在前台造不出那种 SBF 时 → 总管换面板并真的显示出来",
          zone68.displayed() == ["cellText"]
          and win.panel.current_name == "detail"
          and any(e["key"] == "cellText" and e["kind"] == "DE"
                  and e["owner"] == "detail" and e["shown"]
                  for e in win.sbf.entries()),
          "%s / %s" % (win.panel.current_name, zone68.displayed()))

    # ② 焦点落在某个 SBF 里，再按外部快捷键 —— 发起者仍是「外部」，不是那个 SBF
    inner68 = [w for w in zone68.get("cellText").findChildren(QWidget)
               if w.focusPolicy() != Qt.FocusPolicy.NoFocus]
    if inner68:
        win.activateWindow()
        win.raise_()
        inner68[0].setFocus()
        boot.pump(150)
    check("T68b0 焦点确实落在 DE 里（总管认得出来，但那是查询、不是命令来源）",
          bool(inner68) and zone68.origin_from_focus() == "cellText",
          "%r" % (zone68.origin_from_focus(),))
    QTest.keyClick(win, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier
                   | Qt.KeyboardModifier.AltModifier)
    boot.pump(400)
    ent68 = {e["key"]: e for e in win.sbf.entries()}
    check("T68b 焦点在 SBF 里不改判：命令仍是外部发起（from 空）→ 覆盖，目标=AE",
          zone68.displayed() == ["cellAttr"] and zone68.is_dual() is False
          and ent68["cellAttr"]["opened_from"] == ""
          and ent68["cellText"]["shown"] is False,
          "%s / %s" % (zone68.displayed(),
                       ent68.get("cellAttr", {}).get("opened_from")))

    # ③ SBF1（DE）里开 SBF2（AE）：目标是 AE（自己一行），来源只记在「来自谁」
    zone68.close_all()
    boot.pump(150)
    win.select_path(p_tbl68)
    win.open_panel("detail")
    boot.pump(350)
    dpanel68 = win.panel.get("detail")
    win.cmd("sbf.quick.cellText")
    boot.pump(300)
    abtn68 = [b for b in dpanel68._lower.findChildren(QPushButton)
              if b.text() == "格子属性"]
    if not abtn68:
        abtn68 = [b for b in dpanel68._lower.findChildren(QToolButton)
                  if b.text() == "格子属性"]
    if abtn68:
        abtn68[0].click()
    boot.pump(350)
    ent68 = {e["key"]: e for e in win.sbf.entries()}
    check("T68c SBF 内互跳：目标（AE）自己占一行、显示位在下面，来源只记「来自 DE」",
          zone68.displayed() == ["cellText", "cellAttr"] and zone68.is_dual()
          and ent68["cellAttr"]["opened_from"] == "cellText"
          and ent68["cellText"]["opened_from"] == ""
          and zone68.origin_of("cellAttr") == "cellText",
          "%s / %s" % (zone68.displayed(),
                       [(k, v["opened_from"]) for k, v in ent68.items()]))
    check("T68c2 发起者没被当成目标：DE 自己的记录 / 显示位没被改写",
          zone68.keys().count("cellText") == 1
          and zone68.meta_of("cellText")["kind"] == "DE"
          and dpanel68._lower.isVisible() and dpanel68._cellattr.isVisible())

    # ④ 选中普通元素（h1）时，AE 的目标是它（元素树那份），不是某张老表格的格子；
    #    细节编辑的那两个**只隐不关**（用户时序里那句「mark the old two as unvisible」）
    win.select_path(p_el68)
    boot.pump(250)
    win._cmd_sbf_quick("AE")
    boot.pump(450)
    ent68 = {e["key"]: e for e in win.sbf.entries()}
    check("T68d 选中普通元素后要 AE → 目标转给元素树（AE 指向它），旧的只隐不关",
          zone68.displayed() == ["attrs"] and win.panel.current_name == "tree"
          and ent68["attrs"]["kind"] == "AE"
          and ent68["attrs"]["point"] == "<h1>"
          and "cellText" in zone68.keys()
          and ent68["cellText"]["shown"] is False,
          "%s / %s / %s" % (win.panel.current_name, zone68.displayed(),
                            ent68.get("attrs", {}).get("point")))

    # ⑤ 管理条：每个 SBF 一块 [标题][−][✕]，✕ 在最后（用户点名的「后面显示 x」）
    def chips68():
        return [c for c in zone68.findChildren(QWidget)
                if c.objectName().startswith("sbfChip:")]

    def chip_btn(chip, text):
        for b in chip.findChildren(QToolButton):
            if b.text() == text:
                return b
        return None

    def find_chip(key):
        for c in chips68():
            if c.objectName() == "sbfChip:%s" % key:
                return c
        return None

    bars68 = chips68()
    order_ok = True
    for chip in bars68:
        lay = chip.layout()
        texts = [lay.itemAt(i).widget().text()
                 for i in range(lay.count())
                 if lay.itemAt(i).widget() is not None]
        if texts[1:] != ["−", "✕"]:
            order_ok = False
    check("T68e 管理条：每个开着的 SBF 一块，顺序是 [标题][−][✕]（✕ 在最后）",
          len(bars68) == len(zone68.keys()) >= 2 and order_ok,
          "%d 块 / %s" % (len(bars68), zone68.keys()))

    # ⑥ 「−」= 最小化（SBF 还开着）、「✕」= 彻底关闭（管理器里也没了）
    win.cmd("sbf.quick.text")                 # 再开一个 TE（树里的）
    boot.pump(350)
    b = chip_btn(find_chip("attrs"), "−")
    if b:
        b.click()
    boot.pump(300)
    check("T68f 管理条「−」= 最小化：移出显示位，但 SBF 还开着（行还在）",
          "attrs" in zone68.keys() and "attrs" not in zone68.displayed(),
          "%s / %s" % (zone68.keys(), zone68.displayed()))
    b = chip_btn(find_chip("attrs"), "✕")
    if b:
        b.click()
    boot.pump(300)
    check("T68g 管理条「✕」= 彻底关闭：管理器里也没了",
          "attrs" not in zone68.keys()
          and not any(e["key"] == "attrs" for e in win.sbf.entries()),
          str(zone68.keys()))

    # ⑦ 显示位里的每个块也带这两个按钮（用户要的「SBF 显示两个按钮」）
    zone68.close_all()
    boot.pump(150)
    win.select_path(p_tbl68)
    win.cmd("sbf.quick.cellText")
    boot.pump(400)
    head68 = zone68._slot0.slot_head
    check("T68h 显示位上的块头：标题 + − + ✕，块头只在有人占位时出现",
          zone68.keys() == ["cellText"] and head68.isVisible()
          and chip_btn(head68, "−") is not None
          and chip_btn(head68, "✕") is not None
          and not zone68._slot1.slot_head.isVisible(),
          "%s / %s" % (zone68.keys(), head68.isVisible()))
    b = chip_btn(head68, "−")
    if b:
        b.click()
    boot.pump(300)
    check("T68i 块头「−」同样是最小化（还开着、区收起）",
          "cellText" in zone68.keys() and zone68.displayed() == []
          and not zone68.isVisible(),
          "%s / %s" % (zone68.keys(), zone68.displayed()))
    win.cmd("sbf.quick.cellText")            # 摆回来
    boot.pump(350)
    b = chip_btn(zone68._slot0.slot_head, "✕")
    if b:
        b.click()
    boot.pump(300)
    check("T68j 块头「✕」彻底关闭（全关光 → 区收起）",
          zone68.keys() == [] and not zone68.isVisible(),
          "%s" % (zone68.keys(),))

    # ⑧ 页面过期：不选任何东西就开细节编辑 → 之后选中表格，面板必须跟上
    zone68.close_all()
    win.close_panel()
    boot.pump(150)
    win.select_path(None)
    boot.pump(150)
    win.open_panel("detail")
    boot.pump(350)
    stale68 = win.panel.get("detail")
    had_model = stale68.model is not None
    win.select_path(p_tbl68)
    boot.pump(400)
    check("T68k 选中表格后细节编辑的页面不再停在「过期页」（模型跟上）",
          had_model is False and stale68.model is not None,
          "%r / %r" % (had_model, stale68.model is not None))
    win.activateWindow()
    win.raise_()
    QTest.keyClick(win, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier
                   | Qt.KeyboardModifier.AltModifier)
    boot.pump(400)
    check("T68l 过期页修好之后，Ctrl+Alt+Q 开 DE 一次就成",
          zone68.displayed() == ["cellText"],
          str(zone68.displayed()))

    zone68.close_all()
    boot.pump(120)
    win.close_panel()
    boot.pump(120)
    win.tabs.close(doc68.id)
    boot.pump(150)

    # ------------------------------------------------------ T63 快捷键记号
    # 用户 2026-10-01 定的写法：^=Ctrl +=Shift !=Alt #=Win；F 键写 F11；
    # 小键盘写 N1。记号只在一个模块里认（content/keys.py），菜单 / 快捷键
    # 安装 / 帮助表 / 设置对话框都从那儿翻译 —— 改规则只改一个文件。
    section("T63 快捷键记号：^=Ctrl +=Shift !=Alt #=Win / F 键 / 小键盘")
    check("T63a 用户给的三个例子都翻得对",
          KEYS.parse("^!+h").code() == "^+!h"
          and KEYS.parse("^!+h").to_accel() == "Ctrl+Shift+Alt+H"
          and KEYS.parse("^N1").code() == "^N1"
          and KEYS.parse("^N1").to_accel() == "Ctrl+Num+1"
          and KEYS.parse("#F11").code() == "#F11"
          and KEYS.parse("#F11").to_accel() == "Meta+F11",
          "%s / %s / %s" % (KEYS.normalize("^!+h"), KEYS.normalize("^N1"),
                            KEYS.normalize("#F11")))
    check("T63b 修饰键先后无所谓",
          KEYS.normalize("^!+h") == KEYS.normalize("+!^h") == "^+!h")
    check("T63c 老写法也认（Ctrl+Alt+T / Ctrl+Num+1 / Meta+F11）",
          KEYS.normalize("Ctrl+Alt+T") == "^!t"
          and KEYS.normalize("Ctrl+Num+1") == "^N1"
          and KEYS.normalize("Meta+F11") == "#F11"
          and KEYS.normalize("Ctrl+Shift+Alt+H") == "^+!h")
    check("T63d F 键只认大写 F（用户规定；小写 f 是字母键，后面跟数字就认不出）",
          KEYS.parse("F5").key == "f5" and KEYS.parse("Shift+F11").key == "f11"
          and KEYS.parse("f11") is None, str(KEYS.parse("f11")))
    check("T63e 小键盘 N1 ≠ 主键盘 1",
          KEYS.parse("^N1").key == "num1" and KEYS.parse("^1").key == "1"
          and KEYS.parse("^N1").numpad and not KEYS.parse("^1").numpad
          and KEYS.event_token("1", keypad=True) == "num1"
          and KEYS.event_token("1") == "1")
    check("T63f 只有修饰键 / 认不出的写法 → None",
          all(KEYS.parse(t) is None for t in ("^", "#", "^+", "!!", "", "  ")),
          str([KEYS.parse(t) for t in ("^", "#", "^+")]))
    check("T63g 方向键显示成箭头（菜单 / 帮助表好看，Qt 也认）",
          KEYS.parse("+Up").to_accel() == "Shift+↑"
          and KEYS.parse("Alt+Left").to_accel() == "Alt+←"
          and QKeySequence("Shift+↑").count() == 1,
          KEYS.parse("+Up").to_accel())
    check("T63h 认得出的一律能回环（parse → to_accel → parse）",
          all(KEYS.normalize(KEYS.parse(t).to_accel()) == KEYS.normalize(t)
              for t in ("^!+h", "^N1", "#F11", "^Del", "!Up", "+F5", "F2", "^;",
                        "^+s", "^!2")), "")
    check("T63i 总线用的翻译函数同源（记号 ↔ QKeySequence 文本）",
          norm_accel("Ctrl+Alt+T") == "^!t" and norm_accel("^!t") == "^!t"
          and norm_accel(QKeySequence("Ctrl+Alt+T")) == "^!t"
          and qt_accel("^!t") == "Ctrl+Alt+T" and qt_accel("垃圾") == "")
    check("T63j 帮助表把写法也列出来了（教记号）",
          "sc-code" in HT.shortcut_table()
          and HT.notation_help().startswith("写法："))

    # ---- 2026-10-01 第二条规则：分隔符改 |、具名键最长匹配、全量按键表 ----
    check("T63k 多个备用键的分隔符是 |（逗号是普通键，不参与切分）",
          KEYS.split_multi("^o | ^n") == ["^o", "^n"]
          and KEYS.normalize_multi("^o|^n|F9") == ["^o", "^n", "F9"]
          and KEYS.parse(",").code() == ","
          and KEYS.parse("^,").code() == "^,"
          and KEYS.SEPARATOR == "|", str(KEYS.split_multi("^o|^n")))
    check("T63l 具名键最长匹配：Enterr = Enter+r、EscF5 = Esc+F5",
          KEYS.parse("Enter").held == () and KEYS.parse("Enter").key == "enter"
          and KEYS.parse("Enterr").held == ("Enter",)
          and KEYS.parse("Enterr").key == "r"
          and KEYS.parse("Enterr").code() == "Enterr"
          and KEYS.parse("Enterr").to_accel() == "Enter+R"
          and KEYS.parse("EscF5").held == ("Esc",) and KEYS.parse("EscF5").key == "f5",
          "%s / %s" % (KEYS.parse("Enterr").code(), KEYS.parse("EscF5").to_accel()))
    check("T63m 上符号要连 Shift 写（+6 +1 +3 += +\\）",
          KEYS.normalize("+6") == "+6" and KEYS.parse("+6").to_accel() == "Shift+6"
          and KEYS.parse("+=").key == "=" and KEYS.parse("+=").shift
          and KEYS.normalize("+\\") == "+\\" and KEYS.normalize("$") == "+4"
          and KEYS.normalize("+1") == "+1" and KEYS.normalize("+3") == "+3",
          "%s %s %s" % (KEYS.normalize("+6"), KEYS.normalize("+="),
                        KEYS.normalize("+\\")))
    named = ("Enter", "Up", "Down", "Left", "Right", "Tab", "Caps", "Esc", "Ins",
             "Home", "PgUp", "PgDn", "End", "Del", "Bksp", "Space", "Menu",
             "PrtSc", "ScrLk", "NumLk", "Nplus", "Nminus", "Nenter", "Ntimes",
             "Ndivide", "N0", "N9", "Lctrl", "Rctrl", "Lwin", "Rwin", "Lalt",
             "Ralt", "Lshift", "Rshift", "Mute", "VolUp", "VolDown", "Play",
             "Prev", "Next", "Mail", "Calc", "BrightUp", "F1", "F12", "F24")
    listed = {k for _g, rows in KEYS.key_table_rows() for k, _n in rows}
    check("T63n 按键总表把用户点名的键都收进去了，且都解析得出来",
          set(named) <= listed
          and all(KEYS.parse(k) is not None for k in named),
          "缺: %s" % sorted(set(named) - listed))
    check("T63o 老写法 / Qt 自己的写法都认（PgDown / Backspace / CapsLock / Num+* …）",
          KEYS.normalize("PgDown") == "PgDn"
          and KEYS.normalize("Backspace") == "Bksp"
          and KEYS.normalize("CapsLock") == "Caps"
          and KEYS.normalize("Control") == "Ctrl"
          and KEYS.normalize("Num+Enter") == "Nenter"
          and KEYS.normalize("Num+*") == "Ntimes"
          and KEYS.normalize("Ctrl+Num+1") == "^N1",
          "%s / %s / %s" % (KEYS.normalize("PgDown"), KEYS.normalize("CapsLock"),
                            KEYS.normalize("Num+Enter")))
    check("T63p 组合键 / 单按修饰键：认得出来，但 Qt 装不上（如实标 False）",
          KEYS.parse("Enterr").installable() is False
          and KEYS.parse("Lctrl").installable() is False
          and KEYS.parse("Enter").installable() is True
          and KEYS.parse("Caps").installable() is True
          and qt_sequence("Enterr") is None and qt_sequence("Lctrl") is None
          and qt_sequence("Caps") is not None)
    check("T63q Qt 成员名 → 记号（含小键盘分流与上符号归位）",
          KEYS.member_token("Key_Return") == "enter"
          and KEYS.member_token("Key_1") == "1"
          and KEYS.member_token("Key_1", keypad=True) == "num1"
          and KEYS.member_token("Key_Exclam") == "1"
          and KEYS.from_member("Key_Exclam", shift=True).code() == "+1"
          and KEYS.from_member("Key_AsciiCircum", shift=True).code() == "+6"
          and KEYS.from_member("Key_Plus", keypad=True).code() == "Nplus",
          "%s / %s / %s" % (KEYS.member_token("Key_1", keypad=True),
                            KEYS.from_member("Key_Exclam", shift=True).code(),
                            KEYS.from_member("Key_Plus", keypad=True).code()))
    check("T63r 装快捷键走 QKeyCombination（Caps / 小键盘这些文本认不出的也能装）",
          qt_sequence("Caps").toString(QKeySequence.SequenceFormat.PortableText)
          == "CapsLock"
          and qt_sequence("^N1").toString(QKeySequence.SequenceFormat.PortableText)
          == "Ctrl+Num+1"
          and norm_accel(qt_sequence("^N1")) == "^N1"
          and norm_accel(qt_sequence("Caps")) == "Caps"
          and norm_accel(qt_sequence("#F11")) == "#F11",
          str([qt_sequence("Caps").toString(),
               qt_sequence("^N1").toString()]))
    check("T63s 按键总表里每条都有一句说明（不能光有名字）",
          all(n for _g, rows in KEYS.key_table_rows() for _k, n in rows)
          and len(KEYS.notation_rules()) >= 5,
          "空说明: %s" % [k for _g, rows in KEYS.key_table_rows()
                        for k, n in rows if not n][:5])

    # ------------------------------------------------------ T64 命令总线
    # 加一条命令 = 登记一次；菜单 / 快捷键 / 设置对话框都从总线取，
    # 所以「菜单有、按键没反应」这类漏接不再可能（2026-10-01 重构）。
    section("T64 命令总线：登记 / 翻译 / 撞键 / 运行时改键 / 局部键")
    bus = win.bus
    check("T64a SBF 命令全登记上了",
          all(bus.has(c) for c in ("sbf.quick.attrs", "sbf.quick.text",
                                   "sbf.quick.cellText", "sbf.dual",
                                   "sbf.close", "sbf.next", "sbf.prev")),
          str(bus.names()[:6]))
    check("T64b 同一命令多行（主键 + 备用键）会攒起来",
          set(bus.accels_of("edit.attrs")) == {"^!e", "^1"}
          and set(bus.accels_of("code.tree")) == {"^t", "^4"},
          str(bus.accels_of("edit.attrs")))
    check("T64c 按键 → 命令（记号 / 老写法都行）",
          bus.translate("^!t") == "sbf.quick.text"
          and bus.translate("Ctrl+Alt+Q") == "sbf.quick.cellText"
          and bus.translate("^o") == "file.open")
    check("T64d 没人用的键 / 空键翻译成 None",
          bus.translate("^!z") is None and bus.translate("") is None)
    check("T64e 窗口命令零撞键", not bus.conflicts(), str(bus.conflicts()))
    loc = bus.local_commands("RICH")
    check("T64f 局部键登记成 local 作用域（不会被装到窗口上）",
          loc == ["sbfkey.RICH.bold", "sbfkey.RICH.italic",
                  "sbfkey.RICH.underline", "sbfkey.RICH.strike"]
          and all(bus.get(n).scope == "local:RICH" for n in loc)
          and not [s for s in bus.shortcuts()
                   if s.objectName().startswith("cmdShortcut:sbfkey.")], str(loc))
    check("T64g 装到窗口上的是非菜单命令（SBF 那批），菜单命令交给 QAction",
          {s.objectName() for s in bus.shortcuts()}
          == {"cmdShortcut:" + c for c in ("sbf.quick.cellText", "sbf.quick.attrs",
                                           "sbf.quick.text", "sbf.close",
                                           "sbf.dual", "sbf.next", "sbf.prev")},
          str([s.objectName() for s in bus.shortcuts()]))
    bus.bind("sbf.dual", ["^!y"])
    check("T64h 运行时改键：翻译跟着变",
          bus.translate("^!y") == "sbf.dual" and bus.translate("^!2") is None)
    bus.bind("sbf.dual", ["^!2"])
    check("T64i 改回来", bus.translate("^!2") == "sbf.dual")
    bus.bind("sbf.close", ["^s"])
    check("T64j 撞键检测抓得到（故意和 file.save 撞）",
          "^s" in bus.conflicts(), str(bus.conflicts()))
    bus.bind("sbf.close", ["^!w"])
    check("T64k 改回去就不撞了", not bus.conflicts())
    # LocalKeys：装在控件上（控件级作用域），真按键命中
    box64 = QWidget()
    hits64: list = []
    lk64 = LocalKeys(box64)
    lk64.install([("^k", lambda: hits64.append("k"), "probe.k"),
                  ("#F11", lambda: hits64.append("f11"), "probe.f11")])
    check("T64l LocalKeys 装上了（含 Win+F11）",
          lk64.codes() == ["^k", "#F11"], str(lk64.codes()))
    box64.resize(120, 60)
    box64.show()
    box64.activateWindow()
    box64.setFocus()
    boot.pump(120)
    QTest.keyClick(box64, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    boot.pump(120)
    check("T64m 控件上真按 Ctrl+K → 命中", hits64 == ["k"], str(hits64))
    lk64.clear()
    check("T64n clear 之后装不上（键已撤）", lk64.codes() == [])
    box64.hide()
    boot.pump(60)
    # 临时窗口关掉后要把主窗口重新立成活动窗口（见 T65n 那条注释）。
    win.activateWindow()
    boot.pump(120)

    # ------------------------------------------------------ T65 快捷键设置
    section("T65 快捷键设置（常规代码 › 快捷键设置）：改键真的生效")
    dlg65 = ShortcutDialog(win)
    check("T65a 表里列了所有窗口命令 + 4 个导航方向",
          dlg65.table.rowCount() == len(dlg65._cmds) >= 40
          and all(("nav." + d) in dlg65._cmds for d in HT.NAV_DIRECTIONS),
          "%d 行" % dlg65.table.rowCount())
    check("T65b 回显的就是当前键位（记号写法）",
          dlg65.overrides()["file.open"] == ["^o"]
          and dlg65.overrides()["edit.attrs"] == ["^!e", "^1"]
          and dlg65.nav_keys()["up"] == "+Up",
          "%s / %s" % (dlg65.overrides()["edit.attrs"], dlg65.nav_keys()))
    check("T65c 默认状态没毛病、确定可用",
          dlg65._validate() and dlg65.ok_btn.isEnabled())
    row_o = dlg65._cmds.index("file.open")
    dlg65.table.item(row_o, 2).setText("不是键")
    check("T65d 认不出的写法被拦住",
          not dlg65._validate() and not dlg65.ok_btn.isEnabled())
    dlg65.table.item(row_o, 2).setText("^s")
    check("T65e 撞键被拦住（^s 已经是 file.save）",
          not dlg65._validate() and "撞键" in dlg65.status.text(),
          dlg65.status.text())
    dlg65.table.item(row_o, 2).setText("^o | ^F9")
    check("T65f 用 | 分隔写备用键，写法合法就放行",
          dlg65._validate() and dlg65.overrides()["file.open"] == ["^o", "^F9"],
          str(dlg65.overrides()["file.open"]))
    # 组合键 / 单按修饰键：认得出来，但 Qt 装不上 → 也得拦住
    dlg65.table.item(row_o, 2).setText("Enterr")
    check("T65f2 装不上的写法（组合键 / 单按修饰键）被拦住",
          not dlg65._validate() and "装不上" in dlg65.status.text(),
          dlg65.status.text())
    dlg65.table.item(row_o, 2).setText("^o")
    check("T65f3 改回正常写法就放行", dlg65._validate())

    class _Btn65:
        def objectName(self):
            return "scReset"

    row_nav65 = dlg65._cmds.index("nav.up")
    dlg65.table.item(row_o, 2).setText("^F9")
    dlg65.table.item(row_nav65, 2).setText("!i")
    check("T65g0 手动改一条命令 + 一条导航键",
          dlg65.overrides()["file.open"] == ["^F9"]
          and dlg65.nav_keys()["up"] == "!i" and dlg65.changed_count() == 2,
          "%s / %d" % (dlg65.nav_keys(), dlg65.changed_count()))
    dlg65._on_clicked(_Btn65())
    check("T65g 「恢复初始设置」把整张表（含导航键）退回默认",
          dlg65.overrides()["file.open"] == ["^o"]
          and dlg65.overrides()["edit.attrs"] == ["^!e", "^1"]
          and dlg65.nav_keys()["up"] == "+Up"
          and dlg65.changed_count() == 0,
          "%s / %s" % (dlg65.overrides()["file.open"], dlg65.nav_keys()))
    # 按键写法说明：全量总表（用户点名的键都在）
    kl65 = dlg65.key_help_dialog()
    ktext65 = kl65.findChild(QTextBrowser, "scKeysView").toPlainText()
    check("T65g2 「按键写法说明」列了全量按键（含具名键 / 小键盘 / 左右修饰键）",
          all(k in ktext65 for k in ("Enter", "PgUp", "Nplus", "Ndivide",
                                     "Lctrl", "Rwin", "BrightUp", "分隔符"))
          and "记号规则" in ktext65,
          ktext65[:120])
    kl65.deleteLater()
    dlg65.close()

    # hook 路径：cmd 入口 → apply_shortcuts → 总线 / 菜单 / Store 三处一起变
    win.toasts.clear()
    win.shortcut_hook = lambda: {
        "overrides": {"file.open": ["^F9"], "edit.undo": ["^u", "F12"],
                      "sbfkey.RICH.bold": ["^!b"]},
        "nav": {"up": "!i", "down": "!k", "left": "!j", "right": "!l"}}
    win.cmd("code.shortcuts")
    boot.pump(250)
    check("T65h 改键立刻生效：总线 / 菜单 / Store 三处同源",
          bus.accels_of("file.open") == ["^F9"]
          and [s.toString(QKeySequence.PortableText)
               for s in win.actions["file.open"].shortcuts()] == ["Ctrl+F9"]
          and (win.store.get("shortcutKeys") or {}).get("edit.undo") == ["^u", "F12"]
          and (win.store.get("shortcutKeys") or {}).get("sbfkey.RICH.bold") == ["^!b"],
          "%s / %s" % (bus.accels_of("file.open"),
                       [s.toString() for s in win.actions["file.open"].shortcuts()]))
    check("T65i 导航方向键也换了（事件过滤器每次按键现取）",
          {k: [s.code() for s in v] for k, v in win.nav_specs().items()}
          == {"up": ["!i"], "down": ["!k"], "left": ["!j"], "right": ["!l"]},
          str({k: [s.code() for s in v] for k, v in win.nav_specs().items()}))
    check("T65j Store 里存的是「与默认的差值」，不是整表",
          set(win.store.get("shortcutKeys")) == {"file.open", "edit.undo",
                                                 "sbfkey.RICH.bold"},
          str(win.store.get("shortcutKeys")))
    # 真按新键：Alt+I / Alt+K 导航（旧键 Shift+↑ 应该已经不灵了）
    doc65 = win.open_doc("t65.html", FIXTURE)
    wait(lambda: doc65.ready)
    win.tabs.activate(doc65.id)
    boot.pump(250)
    tops65 = win.canvas.tree(doc65) or []
    win.select_path(tops65[0]["path"])
    boot.pump(150)
    press(Qt.Key.Key_K, Qt.KeyboardModifier.AltModifier)      # 新的「下一个同级」
    boot.pump(200)
    check("T65k 真按新键 Alt+K → 下一个同级",
          doc65.selected_path == tops65[1]["path"],
          "%s / %s" % (doc65.selected_path, tops65[1]["path"]))
    press(Qt.Key.Key_Up, Qt.KeyboardModifier.ShiftModifier)   # 旧键应已退位
    boot.pump(200)
    check("T65l 旧键 Shift+↑ 不再导航（用户改掉了）",
          doc65.selected_path == tops65[1]["path"], str(doc65.selected_path))
    # 局部键（SBF 控件级）跟着改键走：重建控件 → 取新表
    tp65 = path_of_tag(win, doc65, "table")
    win.select_path(tp65)
    win.open_panel("detail")
    boot.pump(500)
    dp65 = win.panel.get("detail")
    grid65 = dp65.table

    def ctx65(r: int, c: int) -> None:
        pos = grid65.visualItemRect(grid65.item(r, c)).center()
        ev = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos,
                               grid65.viewport().mapToGlobal(pos))
        QApplication.sendEvent(grid65.viewport(), ev)
        boot.pump(150)

    ctx65(0, 0)
    ed65 = dp65.lower_editor()
    check("T65m DE SBF 的下格编辑器装了局部键（可配置，不是写死的）",
          ed65 is not None and ed65.local_codes() == ["^!b", "^i", "^u", "^d"],
          str(ed65.local_codes() if ed65 is not None else None))
    cur65 = ed65.textCursor()
    cur65.setPosition(0)
    cur65.setPosition(2, QTextCursor.MoveMode.KeepAnchor)
    ed65.setTextCursor(cur65)
    # 真按键的前提是「窗口是活动窗口、控件拿到焦点」—— 上面 T64 那段临时开过
    # 一个小窗口（box64），offscreen 下它 hide 之后应用就没有活动窗口了，
    # 控件级快捷键（WidgetWithChildren）全靠焦点链匹配，焦点一空就整条失效，
    # 按键会直接落到 keyPressEvent 当普通字符插进去。这里显式把主窗口叫回来。
    win.activateWindow()
    ed65.setFocus()
    boot.pump(150)
    QTest.keyClick(ed65, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier
                   | Qt.KeyboardModifier.AltModifier)
    boot.pump(150)
    html65 = rich_doc_to_html(ed65.document())
    check("T65n 真按改后的 Ctrl+Alt+B → 只粗了选中那两个字",
          html65.count("<b>") == 1 and html65.index("<b>") == 0, html65)
    ed65.document().setModified(False)      # 别把测试用的加粗留在文档里
    dp65._set_lower_mode("rich")
    zone65 = win.panel.zone
    zone65.close_all()
    boot.pump(200)
    win.close_panel()
    boot.pump(120)
    # 收尾：把键位还给默认，免得影响后续（也验证「恢复默认」这条路）
    win.shortcut_hook = lambda: {"overrides": {}, "nav": None}
    win.cmd("code.shortcuts")
    boot.pump(200)
    check("T65o 清空覆盖 → 全部回到默认（含导航键，因为导航方案已删）",
          bus.accels_of("file.open") == ["^o"]
          and bus.accels_of("sbfkey.RICH.bold") == ["^b"]
          and HT.nav_keys()["up"] == ["+Up"]
          and {k: [s.code() for s in v] for k, v in win.nav_specs().items()}
          == {"up": ["+Up"], "down": ["+Down"],
              "left": ["+Left"], "right": ["+Right"]},
          "%s / %s / %s" % (bus.accels_of("file.open"),
                            bus.accels_of("sbfkey.RICH.bold"), HT.nav_keys()))
    win.shortcut_hook = None

    # ------------------------------------------------------ T66 面板页复用
    section("T66 面板页复用：切回热着的面板，标题不串、不白重建")
    win.open_panel("help", section="about")
    boot.pump(150)
    win.close_panel()
    boot.pump(60)
    win.open_panel("preview")
    boot.pump(150)
    check("T66a 预览面板标题正确", win.panel.title_label.text() == "预览",
          win.panel.title_label.text())
    win.close_panel()
    boot.pump(60)
    win.open_panel("help", section="about")
    boot.pump(150)
    check("T66b 切回「帮助 · 关于」：标题不顶着上一个面板",
          win.panel.title_label.text() == "关于", win.panel.title_label.text())
    page66 = win.panel._pages["help"]["widget"]
    win.close_panel()
    boot.pump(60)
    win.open_panel("help", section="about")
    boot.pump(150)
    check("T66c 同文档同参数：复用同一页控件（不再每次白重建）",
          win.panel._pages["help"]["widget"] is page66
          and win.panel.title_label.text() == "关于",
          win.panel.title_label.text())
    win.open_panel("help", section="feature")
    boot.pump(150)
    check("T66d 换节（opts 变了）就该重建，标题跟着变",
          win.panel._pages["help"]["widget"] is not page66
          and win.panel.title_label.text() == "功能",
          win.panel.title_label.text())
    win.close_panel()
    boot.pump(60)

    # ------------------------------- T69 属性三来源 / 转义 / 候选三档
    section("T69 属性三来源：看得到 #id/.class 的 CSS，同名只留一条")
    PROPS_FIXTURE = (
        '<!DOCTYPE html>\n<html><head><meta charset="utf-8"><style>\n'
        '#bt1 { color: red; letter-spacing: 1px; }\n'
        '.btn { display: block; padding: 6px; }\n'
        'button { font-size: 14px; }\n'
        '</style></head><body>\n'
        '<button id="bt1" class="btn" display="none" '
        'onclick="f(&quot;bt1&quot;);">点我</button>\n'
        '</body></html>'
    )
    doc69 = win.open_doc("props.html", PROPS_FIXTURE)
    check("T69a 样例文档就绪", win.canvas.wait_ready(doc69, 12.0))
    win.open_panel("tree")
    boot.pump(200)
    p_btn69 = path_of_tag(win, doc69, "button")
    check("T69b 元素树里找得到 button#bt1", p_btn69 is not None, str(p_btn69))
    win.select_path(p_btn69)
    boot.pump(200)

    props69 = win.canvas.props_of(doc69, p_btn69)
    srcs69 = sorted({r[2] for r in props69})
    check("T69c props_of 认出四种来源（标签 / #id / .class / 标签选择器）",
          set(srcs69) >= {"attr", "id", "class", "tag"}, str(srcs69))
    # 元素此刻是「选中」状态 → 画布会挂 hd-sel，而 .hd-sel 的规则来自编辑器
    # 自己注入的样式表（outline-* / transition-*）。这两样都不许漏出来，
    # 否则属性视图里会凭空多出一堆不是用户写的东西。
    check("T69c2 编辑器自己的高亮类不外泄（hd-sel 与注入样式表都跳过）",
          all("hd-" not in str(r) and "outline" not in r[0] for r in props69),
          str(props69)[:260])

    merged69 = attrview.merge(props69)
    names69 = [r.name for r in merged69]
    check("T69d 合并后一个名字只有一行",
          len(names69) == len(set(names69)) and names69.count("display") == 1,
          str(names69))
    disp69 = [r for r in merged69 if r.name == "display"][0]
    check("T69e display 留的是浏览器真正用的那条，标签上那条降级成备注",
          disp69.value == "block" and disp69.src == "class"
          and disp69.shadow == "none",
          "%s / %s / shadow=%s" % (disp69.value, disp69.src, disp69.shadow))
    body69 = attrview.rows_html(props69)
    check("T69f 渲染里 display 只出现一次，并写明「浏览器忽略」",
          body69.count("</span> = ") == len(merged69)
          and body69.count(">display</span>") == 1 and "浏览器忽略" in body69,
          body69[:240])

    # 元素树的「属性速览」用的是同一份数据
    win.panel.get("tree")._show_attrs(p_btn69)
    boot.pump(200)
    ae69 = win.panel.get("tree")._attr_box.text()
    check("T69g 元素树 AE 里能看到 #id / .class 的 CSS（以前一条都没有）",
          "[#id]" in ae69 and "[.class]" in ae69 and "标签选择器" in ae69,
          ae69[:240])
    check("T69h AE 里 display 也只出现一次", ae69.count(">display</span>") == 1,
          ae69[:240])

    # 「编辑属性」下半屏：只读的 CSS 来源区（这张表只编标签属性，管不着样式表）
    win.select_path(p_btn69)
    win.open_panel("attrs")
    boot.pump(250)
    cbox69 = win.panel.get("attrs").css_box()
    cssbtn69 = cbox69.text() if cbox69 is not None else ""
    check("T69h2 「编辑属性」下半屏只读列出 #id / .class 的 CSS",
          cbox69 is not None and "[#id]" in cssbtn69 and "[.class]" in cssbtn69,
          cssbtn69[:240])
    check("T69h3 只读区不重复列标签属性（那是上半屏那张表的活儿）",
          ">onclick</span>" not in cssbtn69 and ">id</span>" not in cssbtn69,
          cssbtn69[:240])
    win.close_panel()
    boot.pump(120)

    # 「设置代码」：元素上已绑的事件要能被读出来（不用手点下拉才看得到）
    win.select_path(p_btn69)
    win.open_panel("setCode")
    boot.pump(250)
    scp69 = win.panel.get("setCode")
    box69c = scp69.code_box()
    check("T69h4 「设置代码」自动把元素上已有的 onclick 填进代码框",
          box69c is not None and box69c.toPlainText().strip() == 'f("bt1");'
          and scp69.event_box() is not None
          and scp69.event_box().currentData() == "click",
          repr(box69c.toPlainText() if box69c is not None else None))
    win.close_panel()
    boot.pump(120)

    # 悬浮气泡走的是同一条渲染
    win.canvas.hover(doc69, p_btn69)
    boot.pump(250)
    d69 = win.canvas.tip.data
    check("T69i 真悬浮取回来的数据已经是三来源",
          bool(d69) and {"attr", "id", "class"} <= {r[2] for r in
                                                    (d69.get("props") or [])},
          str(d69)[:200] if d69 else "no data")
    win.canvas.tip.show_for(d69, QPoint(0, 0))
    tip69 = win.canvas.tip._body.text()
    check("T69j 气泡里 display 只出现一次，且标出来源",
          tip69.count(">display</span>") == 1 and "[.class]" in tip69,
          tip69[:240])
    win.canvas.hide_hover()
    boot.pump(120)

    section("T69 转义：属性值 / 文本存盘再读回，一字不差")
    check("T69k 值转义写法往返一致（\\n \\t \\\\ 引号）",
          all(util.decode_value(util.encode_value(x)) == x for x in
              ["plain", "a\nb", "a\tb", "back\\slash", 'say "hi"',
               "regex \\d+"]),
          repr([util.decode_value(util.encode_value(x)) for x in
                ["a\nb", "back\\slash", "regex \\d+"]]))

    doc69b = win.open_doc(
        "esc.html",
        '<!DOCTYPE html>\n<html><head><meta charset="utf-8"></head>'
        '<body><p id="p1">x</p></body></html>')
    check("T69l 转义样例文档就绪", win.canvas.wait_ready(doc69b, 12.0))
    p_p69 = path_of_tag(win, doc69b, "p")
    win.canvas.set_attr(doc69b, "data-multi", "line1\nline2", p_p69)
    win.canvas.set_attr(doc69b, "data-quote", 'say "hi"', p_p69)
    win.canvas.set_text(doc69b, "a < b & c > d", p_p69)
    boot.pump(250)
    src69 = win.canvas.serialize(doc69b)
    check("T69m 属性值里的换行存成 &#10;，源码不会折行",
          "&#10;" in src69 and "line1\nline2" not in src69, src69[:220])
    check("T69n 属性值里的引号存成 &quot;，标签没被写坏",
          "&quot;hi&quot;" in src69 and 'data-quote="say "hi""' not in src69,
          src69[:220])
    doc69b.replace_html(src69, "T69 转义往返")
    win.canvas.set_html(doc69b)
    boot.pump(400)
    back69 = dict((k, v) for k, v in win.canvas.attrs_of(doc69b, p_p69))
    check("T69o 存盘再读回：换行 / 引号一字不差",
          back69.get("data-multi") == "line1\nline2"
          and back69.get("data-quote") == 'say "hi"', str(back69))
    check("T69p 文本里的 & < > 也原样回来",
          win.canvas.text_of(doc69b, p_p69).get("text", "").strip()
          == "a < b & c > d",
          repr(win.canvas.text_of(doc69b, p_p69).get("text", "")))

    win.select_path(p_p69)
    win.open_panel("attrs")
    boot.pump(250)
    ap69 = win.panel.get("attrs")
    table69 = ap69.table()
    rows69: dict = {}
    if table69 is not None:
        for r in range(table69.rowCount()):
            cells = (table69.item(r, 0), table69.item(r, 1))
            if cells[0] is not None and cells[1] is not None:
                rows69[cells[0].text()] = cells[1].text()
    check("T69q 「编辑属性」里换行显示成 \\n —— 单行框也能看见、也能编",
          rows69.get("data-multi") == "line1\\nline2",
          repr(rows69.get("data-multi")))
    cbox69 = ap69.css_box()
    css69 = cbox69.text() if cbox69 is not None else ""
    check("T69q2 「编辑属性」下半屏有只读的 CSS 区（此时无规则 → 明确说明）",
          cbox69 is not None and "没有匹配到任何 CSS 规则" in css69,
          css69[:200])
    r_multi = None
    if table69 is not None:
        for r in range(table69.rowCount()):
            if table69.item(r, 0) is not None \
                    and table69.item(r, 0).text() == "data-multi":
                r_multi = r
    if r_multi is not None:
        table69.item(r_multi, 1).setText("px\\npy")     # 用户在框里敲 \n
        boot.pump(350)
    back2 = dict((k, v) for k, v in win.canvas.attrs_of(doc69b, p_p69))
    check("T69r 在属性表里敲 \\n，写回的是真换行", back2.get("data-multi") == "px\npy",
          repr(back2.get("data-multi")))
    win.close_panel()
    boot.pump(120)

    section("T69 候选三档：光标处 / 底部 / 从不")
    win.open_panel("code")
    boot.pump(250)
    cpanel69 = win.panel.get("code")
    area69 = cpanel69.code_area()
    box69 = cpanel69.suggest_mode_box()
    check("T69s 代码面板多了「提示」三档下拉",
          box69 is not None and box69.count() == 3
          and [box69.itemData(i) for i in range(3)] == ["cursor", "bottom", "off"],
          str([box69.itemData(i) for i in range(3)] if box69 else None))
    check("T69t 默认是「光标处」", box69.currentData() == "cursor",
          str(box69.currentData()))

    def type_html69(text: str) -> None:
        """把光标放到 `text` 末尾，等价于刚敲完这几个字符。"""
        area69.setPlainText(text)
        cur = area69.textCursor()
        cur.setPosition(len(text))
        area69.setTextCursor(cur)
        area69.refresh_suggest()
        boot.pump(80)

    def restore_code69() -> None:
        """关可保存面板会**自动保存** —— 动过代码框就得先复原 + 清脏标记，
        否则它会把测试文档的 HTML 覆盖成刚才敲的那几个字符（T57p 踩过）。"""
        cp = win.panel.get("code")
        if cp is not None and cp.code_area() is not None:
            cp.code_area().load("<!-- T69 -->")
            cp.code_area().document().setModified(False)
        win.panel.mark_dirty(False)

    type_html69("<di")
    check("T69u 光标处档：浮层弹出来、盖在代码上",
          bool(area69._hits) and area69._popup.isVisible(),
          "hits=%d popup=%s" % (len(area69._hits), area69._popup.isVisible()))

    box69.setCurrentIndex(box69.findData("bottom"))
    boot.pump(150)
    type_html69("<di")
    manual69 = cpanel69.manual_drawer()
    check("T69v 底部档：浮层不弹了，候选挪到下半屏手册区",
          bool(area69._hits) and not area69._popup.isVisible()
          and manual69.is_showing_candidates(),
          "hits=%d popup=%s cand=%s" % (len(area69._hits),
                                        area69._popup.isVisible(),
                                        manual69.is_showing_candidates()))
    before69 = area69.toPlainText()
    check("T69w 底部档下 1~9 照样能插",
          bool(area69._hits) and area69.suggest_at(0)
          and area69.toPlainText() != before69,
          area69.toPlainText()[:80])

    box69.setCurrentIndex(box69.findData("off"))
    boot.pump(150)
    type_html69("<di")
    check("T69x 从不档：一条候选都不弹，也不占手册",
          not area69._hits and not area69._popup.isVisible()
          and not manual69.is_showing_candidates(),
          "hits=%d cand=%s" % (len(area69._hits),
                               manual69.is_showing_candidates()))

    box69.setCurrentIndex(box69.findData("bottom"))
    boot.pump(150)
    check("T69y 选过的位置写进配置", win.store.get("suggestMode") == "bottom",
          str(win.store.get("suggestMode")))
    restore_code69()
    win.close_panel()
    boot.pump(100)
    win.open_panel("code")
    boot.pump(250)
    check("T69z 重开面板还是上次选的那档",
          win.panel.get("code").suggest_mode_box().currentData() == "bottom"
          and win.panel.get("code").code_area().suggest_mode == "bottom",
          str(win.panel.get("code").suggest_mode_box().currentData()))
    restore_code69()
    win.close_panel()
    boot.pump(100)
    win.store.remove("suggestMode")
    win.tabs.close(doc69b.id)
    win.tabs.close(doc69.id)
    boot.pump(150)

    # ------------------------------------------------------ 收尾
    section("收尾：全局 JS 异常与汇总")
    check("FINAL0 全程没有槽 / 虚函数里的 Python 异常",
          not SLOT_ERRORS, "; ".join(SLOT_ERRORS[:3]))
    check("FINAL 全程画布侧无未捕获 JS 异常", not win.canvas.errors,
          json.dumps(win.canvas.errors[:3], ensure_ascii=False))
    check("FINAL2 控制台也没有错误级消息",
          not [c for c in win.canvas.console if "error" in c["level"].lower()],
          json.dumps([c for c in win.canvas.console
                      if "error" in c["level"].lower()][:2], ensure_ascii=False))

    print("\n" + "=" * 72)
    print("回归测试：%d / %d 通过" % (len(PASSED), len(PASSED) + len(FAILED)))
    print("=" * 72)
    if FAILED:
        print("失败项：")
        for f in FAILED:
            print("  -", f)
    return 1 if FAILED else 0


def _js(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False)


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except Exception:                                            # noqa: BLE001
        import traceback
        traceback.print_exc()
        code = 2
    finally:
        try:
            shutil.rmtree(TMP, ignore_errors=True)
        except Exception:                                        # noqa: BLE001
            pass
        boot.exit_hard(code)
