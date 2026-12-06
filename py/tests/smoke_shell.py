# -*- coding: utf-8 -*-
"""冒烟测试：把整个外壳 + 全部面板拉起来跑一遍，先抓装配错误。

不是回归套件（那个是 tests/regression.py），这里只求「能起来、能点开、
不抛异常、画布真的渲染了」。跑法：

    python tests/smoke_shell.py
"""

from __future__ import annotations

import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("HD_OFFSCREEN", "1")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from designer import boot                                       # noqa: E402

boot.bootstrap(True)

from PySide6.QtWidgets import QApplication                      # noqa: E402

from designer.shell import MainWindow                            # noqa: E402

PASS, FAIL = [], []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(name)
    print("%-4s %s%s" % ("OK" if ok else "FAIL", name,
                         ("  ← " + detail) if detail and not ok else ""))


def wait(pred, timeout: float = 10.0, step: float = 40.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return True
        boot.pump(int(step))
    return pred()


TABLE_DOC = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>表格样例</title>
</head>
<body>
  <h1 id="tt">表格样例</h1>
  <p class="lead">下面是一张表。</p>
  <table border="1">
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


def main() -> int:
    app = QApplication([])
    win = MainWindow()
    win.show()

    check("画布包装页加载", wait(lambda: win.canvas._loaded), "wrapper not loaded")
    check("QWebChannel 注入", wait(lambda: win.canvas._booted), "bridge not ready")

    # ---------------- 新建文档 ----------------
    doc = win.new_doc()
    check("新建文档进标签栏", len(win.tabs.docs) == 1, str(len(win.tabs.docs)))
    check("画布里的文档就绪", win.canvas.wait_ready(doc, 10.0))
    check("序列化带 doctype", win.canvas.serialize(doc).lstrip().lower().startswith("<!doctype"))
    check("状态栏显示文件名", win.st_name.text() == doc.label, win.st_name.text())

    # ---------------- 选中 / 状态 ----------------
    body_path = [1]
    win.select_path(body_path)
    check("选中 body 生效", doc.selected_path == [1], str(doc.selected_path))
    check("状态栏显示选中", win.st_sel.text().startswith("选中"), win.st_sel.text())

    # ---------------- 各面板都能开且不炸 ----------------
    for name in ("attrs", "text", "setCode", "tree", "head", "css", "js", "code",
                 "help", "detail", "preview"):
        ok = True
        detail = ""
        try:
            if name == "help":
                win.open_panel("help", section="about")
            else:
                win.open_panel(name)
            boot.pump(80)
            err = win.panel.body.widget()
            ok = win.panel.current_name == name
            detail = "current=%s" % win.panel.current_name
        except Exception as exc:                                  # noqa: BLE001
            ok = False
            detail = "%s: %s" % (type(exc).__name__, exc)
        check("面板可打开：%s" % name, ok, detail)
        win.close_panel()

    # ---------------- 帮助的四个节 ----------------
    for section in ("about", "feature", "search", "keywords"):
        ok = True
        try:
            win.open_panel("help", section=section)
            boot.pump(60)
            ok = win.panel.title_label.text() in ("关于", "功能", "查询", "关键词库")
        except Exception as exc:                                  # noqa: BLE001
            ok = False
        check("帮助节：%s" % section, ok)
    win.close_panel()

    # ---------------- 代码面板 + 关键词插入 ----------------
    win.open_panel("code")
    boot.pump(80)
    panel = win.panel.get("code")
    check("代码面板读出源码", "DOCTYPE" in panel.value().upper(), panel.value()[:40])
    before = panel.value()
    from designer.content import keywords as KW
    kw = KW.search("css", "color")[0]
    win.panel.open("css")          # 切到样式表面板
    boot.pump(60)
    win.insert_to_code_panel("css", kw)
    boot.pump(60)
    after = win.panel.get("css").value()
    check("关键词插入到样式表", after != "" and ("color" in after), after[:60])
    win.close_panel()

    # ---------------- 表格文档 → 细节编辑 ----------------
    win.open_doc("t.html", TABLE_DOC)
    tdoc = win.active_doc()
    check("表格文档就绪", win.canvas.wait_ready(tdoc, 10.0))

    # 先选中表格
    tree = win.canvas.tree(tdoc)
    table_path = None
    for node in tree:
        for kid in node.get("kids", []):
            if kid.get("tag") == "table":
                table_path = kid.get("path")
    check("元素树里找到 table", table_path is not None, str(table_path))
    if table_path:
        win.select_path(table_path)
        raw = win.canvas.table_read(tdoc, table_path)
        check("读到表格结构", bool(raw and raw.get("rows")), str(raw)[:80])
        if raw:
            check("表头是 th", raw["rows"][0]["cells"][0]["tag"] == "th")

        win.open_panel("detail")
        boot.pump(120)
        dpanel = win.panel.get("detail")
        check("细节编辑识别到表格", dpanel.state() is not None
              and dpanel.state()["rows"] == 4, str(dpanel.state()))
        if dpanel.state():
            check("网格 dump 正确", dpanel.dump()[1][0] == "张三", str(dpanel.dump())[:80])

            # 插一行
            n0 = dpanel.state()["rows"]
            dpanel.set_selection(1, 0)
            ok = dpanel.act("row-below")
            check("下方插入行", ok and dpanel.state()["rows"] == n0 + 1,
                  str(dpanel.state()))
            # 删掉
            dpanel.set_selection(2, 0)
            ok = dpanel.act("row-delete")
            check("删除行回到原状", ok and dpanel.state()["rows"] == n0,
                  str(dpanel.state()))
            # 写入
            dpanel.set_selection(1, 2)
            ok = dpanel.act("write-cell", {"text": "100"})
            check("写入单元格", ok and dpanel.dump()[1][2] == "100",
                  str(dpanel.dump())[:80])
            # 合并 + 拆分
            dpanel.set_selection(1, 0, 1, 1)
            ok = dpanel.act("merge-selection")
            merged = dpanel.model.cell_at(dpanel.model.matrix()[0], 1, 0)
            check("合并两格", ok and merged.cs == 2, "cs=%s" % (merged.cs if merged else None))
            dpanel.set_selection(1, 0)
            ok = dpanel.act("split")
            check("取消合并", ok and merged.cs == 1, "cs=%s" % merged.cs)
            # 整格格式
            dpanel.set_selection(1, 0)
            ok = dpanel.act("bold")
            cell = dpanel.anchor_cell()
            check("整格加粗写入 style", ok and "700" in cell.get_style("font-weight"),
                  cell.attrs.get("style", ""))
            # 格内富文本：选一段文字加粗
            dpanel.set_selection(1, 0)
            dpanel.begin_edit()
            boot.pump(80)
            ed = dpanel._editor
            check("格内编辑器出现", ed is not None)
            if ed is not None:
                cur = ed.textCursor()
                cur.setPosition(0)
                cur.setPosition(1, cur.MoveMode.KeepAnchor)
                ed.setTextCursor(cur)
                ok = dpanel.act("bold")
                check("局部加粗（选中 1 字）", ok)
                dpanel.finish_edit(True)
                boot.pump(80)
                html = dpanel.anchor_cell().html
                check("局部加粗落到单元格 HTML", "<b>" in html.lower(), html)
            # TSV 复制/粘贴
            dpanel.set_selection(1, 0, 1, 2)
            tsv = dpanel.selection_tsv()
            check("TSV 导出", "\t" in tsv, tsv)
            n = dpanel.paste_text("甲\t乙\t丙\n丁\t戊\t己", 1, 0)
            check("TSV 粘贴 6 格", n == 6, str(n))
            check("粘贴内容正确", dpanel.dump()[1][0] == "甲", str(dpanel.dump())[:80])
        win.close_panel()

    # ---------------- 保存到磁盘（真写） ----------------
    import tempfile
    tmp = os.path.join(tempfile.gettempdir(), "hd_smoke_save.html")
    ok = win._write_doc(tdoc, tmp)
    check("写盘成功", ok and os.path.isfile(tmp))
    if os.path.isfile(tmp):
        with open(tmp, "r", encoding="utf-8") as fh:
            text = fh.read()
        check("落盘文件是干净源码", "hd-cell-sel" not in text and "hd-injected" not in text)
        check("落盘文件含粘贴内容", "甲" in text, text[:120])
        os.remove(tmp)

    # ---------------- 撤销 / 重做 ----------------
    n_before = tdoc.history.size()
    win.cmd("edit.undo")
    boot.pump(60)
    win.cmd("edit.redo")
    boot.pump(60)
    check("撤销/重做可用", tdoc.history.size() == n_before,
          "%s → %s" % (n_before, tdoc.history.size()))

    check("画布无 JS 异常", not win.canvas.errors,
          str(win.canvas.errors[:2]))

    print("\n通过 %d / %d" % (len(PASS), len(PASS) + len(FAIL)))
    if FAIL:
        print("失败：")
        for f in FAIL:
            print("  -", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    finally:
        boot.exit_hard(code)
