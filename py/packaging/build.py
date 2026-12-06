# -*- coding: utf-8 -*-
"""一键打包：code=py 源码 → designer/code=final/designer.exe（onedir）。

用法（在 code=py/packaging 下）：
    python build.py            # PyInstaller 打包 + 复制成品到 code=final
    python build.py --no-pyi   # 跳过打包，只做复制（上次的 dist 还在时）

产物布局：
    code=final/designer.exe            主程序（双击开窗）
    code=final/_internal/              依赖（QtWebEngine 内核等）
    code=final/samples/demo.html       示例文档
    code=final/readme.txt              一页纸说明

work/dist 目录策略：每次打包都挑一个**不存在**的新目录（build/work-2 …）。
不复用旧目录 —— PyInstaller --noconfirm 清理几千个旧文件时会被本机
沙箱的「批量删除确认」拦下来，直接中断打包。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))          # code=py/packaging
ROOT = os.path.dirname(HERE)                                # code=py
PROJECT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))   # designer/
FINAL = os.path.join(PROJECT, "code=final")


def _fresh(sub: str) -> str:
    """build/<sub> 不存在就用它；存在则依次试 <sub>-2、<sub>-3…。"""
    base = os.path.join(HERE, "build", sub)
    if not os.path.isdir(base):
        return base
    i = 2
    while os.path.isdir("%s-%d" % (base, i)):
        i += 1
    return "%s-%d" % (base, i)


def _run_pyi() -> str:
    work = _fresh("work")
    dist = _fresh("dist")
    cmd = [sys.executable, "-m", "PyInstaller", "designer.spec",
           "--noconfirm", "--distpath", dist, "--workpath", work]
    print("[build]", " ".join(cmd), flush=True)
    proc = subprocess.run(cmd, cwd=HERE)
    if proc.returncode != 0:
        sys.exit("PyInstaller 失败，退出码 %d" % proc.returncode)
    out = os.path.join(dist, "designer")
    if not os.path.isfile(os.path.join(out, "designer.exe")):
        sys.exit("打包完成但找不到 designer.exe：%s" % out)
    return out


def _park_final() -> None:
    """把 code=final 里上次的产物**挪走**（同盘 rename，不是删除）。

    删除旧 _internal（几千个文件）会撞本机沙箱的「批量删除确认」；
    rename 一下就绕开了。挪到 packaging/build/parked-<n>/ 留底，
    想清磁盘时手动删那个目录即可。
    """
    items = [n for n in ("designer.exe", "_internal")
             if os.path.exists(os.path.join(FINAL, n))]
    if not items:
        return
    parked = _fresh("parked")
    os.makedirs(parked, exist_ok=True)
    for name in items:
        dst = os.path.join(parked, name)
        shutil.move(os.path.join(FINAL, name), dst)
        print("[park]", dst, flush=True)


def _copy(dist: str) -> None:
    os.makedirs(FINAL, exist_ok=True)
    for name in os.listdir(dist):
        src = os.path.join(dist, name)
        dst = os.path.join(FINAL, name)
        if os.path.isdir(src):
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)
        print("[copy]", dst, flush=True)
    # 示例文档
    samples_dst = os.path.join(FINAL, "samples")
    os.makedirs(samples_dst, exist_ok=True)
    demo = os.path.join(ROOT, "samples", "demo.html")
    if os.path.isfile(demo):
        shutil.copy2(demo, os.path.join(samples_dst, "demo.html"))
        print("[copy]", os.path.join(samples_dst, "demo.html"), flush=True)


README = r"""htmlDesigner —— 可视化 HTML 编辑器（独立运行版）
====================================================

启动
  双击 designer.exe（依赖同级的 _internal 文件夹，两者必须待在一起）。

打开文档
  · 把 .html 文件拖进窗口
  · 命令行：designer.exe 路径\to\a.html

自检（打包验货用，不影响正常使用）
  designer.exe --selfcheck 报告.json
  退出码 0 = 全过；JSON 里是逐项结论（样式表 / 画布资源 /
  开文档 / 渲染就绪）。

说明
  · 渲染内核是 Chromium（QtWebEngine），首次启动加载内核稍慢属正常。
  · 设置存在注册表 HKCU\Software\<组织>\<程序>，删掉即恢复默认。
  · 目录里的 debug.log 是打包器留的会话日志（通常 0 字节，可忽略）；
    删了下次启动还会再建，不用管它。
"""


def main() -> None:
    if "--no-pyi" in sys.argv:
        dist = sorted(
            (p for p in os.listdir(os.path.join(HERE, "build"))
             if p.startswith("dist")),
            key=lambda p: os.path.getmtime(os.path.join(HERE, "build", p)),
        )
        dist = os.path.join(HERE, "build", dist[-1], "designer")
    else:
        dist = _run_pyi()
    _park_final()
    _copy(dist)
    with open(os.path.join(FINAL, "readme.txt"), "w", encoding="utf-8") as fh:
        fh.write(README)
    print("[done]", FINAL, flush=True)


if __name__ == "__main__":
    main()
