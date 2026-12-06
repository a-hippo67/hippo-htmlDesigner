# -*- coding: utf-8 -*-
"""htmlDesigner 启动入口（双击 / 命令行都从这儿进）。

    python main.py                       # 开窗
    python main.py samples\\demo.html      # 起来就打开一个文件
    python main.py --offscreen a.html     # 离屏（无头调试 / CI）

`python -m designer.main` 是同一套逻辑的另一条进口，两边等价。

这一层只干一件事：**把工程根塞进 sys.path**，然后交给 designer.main.main()。
所以它在哪儿被调用都行 —— 双击、从别的目录 `python D:\\...\\main.py`、
或者被别的脚本 import，都不会踩到 "No module named 'designer'"。
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def run(argv=None) -> int:
    from designer.main import main
    return main(argv)


if __name__ == "__main__":
    from designer import boot
    boot.exit_hard(run())
