# -*- coding: utf-8 -*-
"""出一张界面截图（README 用 / 肉眼验收用）。

    python tools/shot.py                          # 默认：编辑表格 → 细节编辑
    python tools/shot.py a.html docs/x.png        # 换源文件 / 换输出
    python tools/shot.py a.html docs/x.png code   # 拍「编辑代码」那半屏手册的版式
    python tools/shot.py a.html docs/x.png help   # 拍「帮助 · 关于」的快捷键表（写法 / 按键两列）
    python tools/shot.py a.html docs/x.png shortcuts  # 拍「快捷键设置」对话框
    python tools/shot.py a.html docs/x.png keys       # 拍「按键写法说明」全量按键表

offscreen 下 Chromium 也能渲染，所以这脚本不需要真显示器。
WebEngine 那块在离屏环境里偶尔会渲成空白 —— 那是平台限制，不影响界面结构。
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("HD_OFFSCREEN", "1")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from designer import boot                                            # noqa: E402

boot.bootstrap(True)

from PySide6.QtGui import QTextCursor                                # noqa: E402
from PySide6.QtWidgets import QApplication                            # noqa: E402

from designer.shell import MainWindow                                 # noqa: E402


def walk(nodes):
    for node in nodes:
        yield node
        for kid in walk(node.get("kids") or []):
            yield kid


def path_of(win, doc, tag, ident=""):
    for node in walk(win.canvas.tree(doc)):
        if node.get("tag") == tag and (not ident or ident in (node.get("label") or "")):
            return node.get("path")
    return None


def shot_detail(win, doc) -> None:
    """选一个表格 → 打开细节编辑，把「网格态」的界面拍下来。"""
    tbl = path_of(win, doc, "table")
    if not tbl:
        return
    win.select_path(tbl)
    boot.pump(200)
    win.open_panel("detail")
    boot.pump(400)
    panel = win.panel.get("detail")
    if panel.state() is not None:
        panel.set_selection(0, 0, 1, 2)
        boot.pump(300)


def shot_code(win, doc) -> None:
    """打开「编辑代码」：手册在下半屏 + HTML 环境下的候选浮层。

    光标故意停在一个**带空格的标签**里（`<table `）—— 那是属性名位置，
    候选只该在 `<...>` 里出现（关注点 3），这张图就是那条规则的肉眼证据。
    标签名写全了（`<div`）反而不弹，那是不打扰。
    """
    win.open_panel("code")
    boot.pump(400)
    area = win.panel.get("code").code_area()
    text = area.toPlainText()
    at = -1
    for i in range(len(text) - 2):
        if (text[i] == "<" and text[i + 1].isalpha()
                and " " in text[i:i + 12]):          # `<table ` 这种带属性的
            at = text.index(" ", i) + 1
            break
    if at > 0:
        cur = area.textCursor()
        cur.setPosition(at)
        area.setTextCursor(cur)
        area.setFocus()
        boot.pump(120)
        area.refresh_suggest()
        boot.pump(200)
        print("候选 %d 条（弹层可见=%s）"
              % (len(area._hits), area._popup.isVisible()), flush=True)


def shot_help(win, doc) -> None:
    """打开「帮助 · 关于」并滚到快捷键表 —— 看「写法 / 按键 / 说明」三列的版式。

    表里「写法」列是用户要敲的**记号**（`^!+h`），「按键」列是它翻译出来的
    Qt 文本（`Ctrl+Shift+Alt+H`）—— 这张图就是「两个都列出来」的肉眼证据。
    """
    from PySide6.QtWidgets import QTextBrowser
    win.open_panel("help", section="about")
    boot.pump(400)
    panel = win.panel.get("help")
    root = panel.root_widget()
    view = root.findChild(QTextBrowser, "helpDoc") if root is not None else None
    if view is None:
        print("没找到帮助正文控件", flush=True)
        return
    view.moveCursor(QTextCursor.MoveOperation.Start)
    if view.find("写法"):
        view.ensureCursorVisible()
    boot.pump(200)
    print("快捷键表行数 =", view.document().blockCount(), flush=True)


def shot_sbf(win, doc):
    """拍「下格区」：开两个 SBF 双开 —— 看管理条每块的 `标题 − ✕`
    和显示位块头上的同一对按钮（最小化 / 彻底关闭）。"""
    tbl = path_of(win, doc, "table")
    if not tbl:
        print("样例里没有表格", flush=True)
        return
    win.select_path(tbl)
    win.open_panel("detail")
    boot.pump(400)
    win.cmd("sbf.quick.cellText")
    boot.pump(400)
    panel = win.panel.get("detail")
    if panel is not None and panel.model is not None:
        panel.open_cell_attrs(1, 1, via="cellText")   # SBF 内互跳 → 双开
        boot.pump(500)
    zone = win.panel.zone
    print("keys=%s displayed=%s 双开=%s"
          % (zone.keys(), zone.displayed(), zone.is_dual()), flush=True)
    # 离屏下 splitter 比例可能没跟上（布局事件被吞），抓图前再要一次高度
    win.panel._on_sbf_zone(True)
    boot.pump(400)
    return win.panel        # 就拍右栏：管理条 + 下格区一目了然


def shot_shortcuts(win, doc):
    """拍「快捷键设置」对话框（一张表改所有键位）。"""
    from designer.shell import ShortcutDialog
    dlg = ShortcutDialog(win)
    dlg.show()
    boot.pump(300)
    print("快捷键表 %d 行；按键说明按钮=%s"
          % (dlg.table.rowCount(), dlg.keys_btn.text()), flush=True)
    return dlg


def shot_keys(win, doc):
    """拍「按键写法说明」—— 全量按键总表（修饰键 / 分隔符 / 普通键 / 具名键 …）。"""
    from designer.shell import ShortcutDialog
    from PySide6.QtWidgets import QTextBrowser
    dlg = ShortcutDialog(win)
    sub = dlg.key_help_dialog()
    sub.show()
    boot.pump(300)
    view = sub.findChild(QTextBrowser, "scKeysView")
    print("按键总表 %d 段" % (view.document().blockCount() if view else -1), flush=True)
    return sub


def main(argv) -> int:
    src = argv[1] if len(argv) > 1 else os.path.join(ROOT, "samples", "demo.html")
    out = argv[2] if len(argv) > 2 else os.path.join(ROOT, "docs", "screenshot.png")
    which = argv[3] if len(argv) > 3 else "detail"
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)

    app = QApplication([])
    win = MainWindow()
    win.resize(1380, 880)
    win.show()
    boot.pump(300)

    doc = win.open_path(os.path.abspath(src))
    if doc is None:
        print("打开失败：%s" % src, flush=True)
        return 2
    if not win.canvas.wait_ready(doc, 15.0):
        print("画布没就绪（超时）", flush=True)
        return 3
    boot.pump(300)

    target = win
    if which == "code":
        shot_code(win, doc)
    elif which == "help":
        shot_help(win, doc)
    elif which == "shortcuts":
        target = shot_shortcuts(win, doc)
    elif which == "keys":
        target = shot_keys(win, doc)
    elif which == "sbf":
        target = shot_sbf(win, doc) or win
    else:
        shot_detail(win, doc)

    pix = target.grab()
    ok = pix.save(out)
    print("截图 -> %s  (%dx%d)  [%s]  %s"
          % (out, pix.width(), pix.height(), which, "OK" if ok else "保存失败"), flush=True)
    boot.exit_hard(0 if ok else 4)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
