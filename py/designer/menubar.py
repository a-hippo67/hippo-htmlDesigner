# -*- coding: utf-8 -*-
"""页头菜单结构（HTML 版 menubar.js 的 Python 移植）。

这里只有**结构**：标签、命令名、提示、分隔线。加速键不写在这儿 ——
统一从 content/helptext.py 的 SHORTCUTS 取（改一处，菜单与帮助都跟着变）。
"""

from __future__ import annotations

from typing import Dict, List

MENUS: List[Dict] = [
    {
        "label": "文件", "items": [
            {"label": "打开…", "cmd": "file.open"},
            {"label": "另存为…", "cmd": "file.saveAs"},
            {"label": "保存", "cmd": "file.save",
             "tip": "直接写回磁盘；新建的文件第一次会让你选位置"},
            {"divider": True},
            {"label": "新建", "cmd": "file.new"},
            {"divider": True},
            {"label": "关闭当前标签页", "cmd": "tab.close"},
            {"label": "全部关闭", "cmd": "tab.closeAll"},
            {"divider": True},
            {"label": "重新加载当前文件", "cmd": "tab.refresh",
             "tip": "把画布重置回最近一次保存/提交的状态（F5）"},
        ]
    },
    {
        "label": "编辑", "items": [
            {"label": "撤销", "cmd": "edit.undo"},
            {"label": "重做", "cmd": "edit.redo"},
            {"divider": True},
            {"label": "添加在内部…", "cmd": "edit.addInside"},
            {"label": "添加在前方…", "cmd": "edit.addBefore"},
            {"label": "添加在后方…", "cmd": "edit.addAfter"},
            {"divider": True},
            {"label": "编辑属性", "cmd": "edit.attrs"},
            {"label": "编辑文本", "cmd": "edit.text"},
            {"label": "设置代码", "cmd": "edit.setCode"},
            {"label": "细节编辑（表格）", "cmd": "edit.detail"},
            {"divider": True},
            {"label": "删除元素", "cmd": "edit.delete"},
            {"label": "清除历史记录（限当前文件）", "cmd": "edit.clearHistory"},
        ]
    },
    {
        "label": "常规代码", "items": [
            {"label": "样式表", "cmd": "code.css"},
            {"label": "JS 代码", "cmd": "code.js"},
            {"label": "预览", "cmd": "code.preview"},
            {"label": "编辑代码", "cmd": "code.editCode"},
            {"label": "显示元素树", "cmd": "code.tree"},
            {"label": "编辑头标", "cmd": "code.head"},
            {"divider": True},
            {"label": "快捷键设置…", "cmd": "code.shortcuts",
             "tip": "一张表改掉所有快捷键：写法 ^=Ctrl +=Shift !=Alt #=Win，"
                    "多个备用键用 | 隔开，具名键最长匹配（Enter / PgUp / F11 / N1 / "
                    "Lctrl …），导航键（默认 Shift+方向键）也在表里那四行改"},
            {"label": "恢复默认快捷键", "cmd": "code.resetShortcuts",
             "tip": "把全部键位（含导航键与 SBF 内专用键）退回初始设置"},
            {"divider": True},
            {"label": "导出对象（JSON）", "cmd": "code.export"},
        ]
    },
    {
        "label": "帮助", "items": [
            {"label": "关于", "cmd": "help.about"},
            {"label": "功能", "cmd": "help.feature"},
            {"label": "查询", "cmd": "help.search"},
            {"label": "关键词库", "cmd": "help.keywords"},
        ]
    },
    {
        # 「SBF」菜单是**动态**的：内容 = 当前所有开着的侧块功能，
        # 每次展开时由 shell._rebuild_sbf_menu() 重建（shell.py）
        "label": "SBF", "dynamic": True, "items": [],
    },
]

#: 这些命令必须有打开的文档才能执行（与 HTML 版 app.js 的 needDoc 列表一致）
NEED_DOC = {
    "file.save", "file.saveAs", "edit.undo", "edit.redo", "edit.attrs", "edit.text",
    "edit.delete", "edit.clearHistory", "edit.addInside", "edit.addBefore",
    "edit.addAfter", "edit.detail", "edit.setCode", "code.css", "code.js",
    "code.preview", "code.editCode", "code.tree", "code.head", "code.export",
    "tab.close", "tab.refresh",
}
