# -*- coding: utf-8 -*-
"""程序入口（真正的逻辑在这儿；`code=py\\main.py` 是同一套的薄壳）。

    python main.py                           # ← 推荐，双击 / 命令行都行
    python -m designer.main                  # 等价写法
    python main.py path/to/a.html            # 起来就打开一个文件
    python main.py --offscreen a.html        # 离屏（无头调试 / CI）
"""

from __future__ import annotations

import os
import sys

from . import APP_NAME, APP_TITLE, ORG_NAME, __version__


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)

    # 打包自检：在一切之前截获（详见 selfcheck.py）
    if "--selfcheck" in argv:
        idx = argv.index("--selfcheck")
        out = (argv[idx + 1] if idx + 1 < len(argv)
               else "selfcheck-report.json")
        from .selfcheck import run
        return run(out)

    # 参数要在 QApplication 之前读：offscreen 决定 Qt 平台插件
    offscreen = "--offscreen" in argv
    argv = [a for a in argv if a != "--offscreen"]
    files = [a for a in argv[1:] if not a.startswith("-")]

    from . import boot
    boot.bootstrap(offscreen)

    from PySide6.QtWidgets import QApplication

    from .shell import MainWindow

    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_TITLE)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationVersion(__version__)

    from .resources import asset_path

    qss = asset_path("app.qss")
    if os.path.isfile(qss):
        with open(qss, "r", encoding="utf-8") as fh:
            app.setStyleSheet(fh.read())

    win = MainWindow()
    win.show()
    for path in files:
        win.open_path(os.path.abspath(path))

    code = app.exec()
    boot.exit_hard(code)
    return code


if __name__ == "__main__":
    sys.exit(main())
