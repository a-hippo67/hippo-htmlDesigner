# hippo-htmlDesigner — 可视化 HTML 编辑器（双版本）

同一个编辑器的两套实现，语义完全对齐（SBF 侧块功能 / 快捷键体系 / 属性三来源 / Excel 式细节表格 / 撤销历史）。

## 目录

- **[html/](html/)** — 纯 HTML/CSS/JS 版：零依赖，直接开 `html/index.html` 即用（或跑 `html/start.bat`）。
  无头回归 **132 项全绿**（`python html/tests/headless_test.py`）。
- **[py/](py/)** — PySide6 + QtWebEngine 桌面版：`python py/main.py` 启动；
  打包 `python py/packaging/build.py`（PyInstaller onedir）。
  回归 501 + smoke 48 + canvas 17 + spike 9 全绿。

两版的详细说明与改动记录见各自目录下的 `README.md`。
