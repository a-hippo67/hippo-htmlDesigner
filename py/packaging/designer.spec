# -*- mode: python ; coding: utf-8 -*-
"""htmlDesigner 打包配置（PyInstaller onedir）。

产物：dist/designer/designer.exe + 同级 _internal/ 依赖目录。
assets（app.qss / canvas.html / canvas.js）以 designer/assets 落进
_internal，运行时由 designer/resources.py 从 sys._MEIPASS 定位。

打包命令（在 code=py/packaging 下执行）：
    python -m PyInstaller designer.spec --noconfirm \
        --distpath build/dist --workpath build/work --specpath .

然后由打包脚本把 build/dist/designer/* 复制到工程 code=final/。
"""

import os

SPEC_DIR = os.path.dirname(os.path.abspath(SPEC))      # code=py/packaging
ROOT = os.path.dirname(SPEC_DIR)                        # code=py

a = Analysis(
    [os.path.join(ROOT, "main.py")],
    pathex=[ROOT],
    binaries=[],
    # 画布资源：打包后位于 _MEIPASS/designer/assets
    datas=[(os.path.join(ROOT, "designer", "assets"), os.path.join("designer", "assets"))],
    hiddenimports=[
        # canvas.py 里静态 import，正常能被抓到；列出来是保险
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebChannel",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # 工程配套不进包
        "tests", "tools", "samples", "docs", "packaging",
        "tkinter", "unittest", "pydoc_data",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="designer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # 窗口程序；自检结论走 --selfcheck 落盘 JSON
    icon=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="designer",
)
