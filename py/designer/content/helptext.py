# -*- coding: utf-8 -*-
"""内容层：快捷键表 + 帮助文案（HTML 版 content/help.js 的 Python 移植）。

快捷键在这里统一定义，菜单栏的加速键提示、键盘分发、帮助里的快捷键表都从
这一份取 —— 改一处，三处生效。

2026-10-01 起，「键位」改用紧凑记号写（见 content/keys.py）：
``^``=Ctrl、``+``=Shift、``!``=Alt、``#``=Win，F 键写 ``F5``，小键盘写 ``N1``。
表里只写 ``keys``（记号），其余字段（accel / key / ctrl / shift / alt / meta）
由 :func:`_derive` 统一算出来 —— 加一行命令只写三个字段，不用再手抄
「Ctrl+Alt+T」和「ctrl=True, alt=True, key='t'」两遍（以前两处不同步就出鬼）。

用户改了键怎么办：``set_overrides({cmd: [keys, ...]})`` 重算整张表
（:data:`DEFAULT_SHORTCUTS` 永远不动，是「恢复默认」的底）。
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

from . import keys as K

#: 分组标签（设置对话框按它分页 / 分组显示）
GROUP_LABELS: Dict[str, str] = {
    "file": "文件", "edit": "编辑", "code": "常规代码", "help": "帮助",
    "tab": "标签页", "sbf": "SBF 侧块功能", "sbfkey": "SBF 内专用键",
    "nav": "元素导航",
}


def _sc(cmd: str, key: str, label: str) -> Dict[str, object]:
    """一行快捷键（默认表里只写命令 / 记号 / 说明）。"""
    return {"cmd": cmd, "keys": key, "label": label}


#: 快捷键**默认**表（权威；用户改键只覆盖 SHORTCUTS，不动这里）
#: 同一命令可以有多行（多个备用键）。nav.* 四行不在菜单里、也不走 QAction
#: （方向键交给 QAction 会被它从文本编辑器手里抢走），由外壳的事件过滤器接管。
DEFAULT_SHORTCUTS: List[Dict[str, object]] = [
    _sc("file.open", "^o", "打开文件"),
    _sc("file.new", "^n", "新建空白页"),
    _sc("file.save", "^s", "保存（直接写回磁盘）"),
    _sc("file.saveAs", "^+s", "另存为"),
    _sc("edit.undo", "^z", "撤销"),
    _sc("edit.redo", "^+z", "重做"),
    _sc("edit.redo", "^y", "重做（备用键）"),
    # 「编辑属性」原用 Ctrl+E，让给细节网格里的「打开格子文本编辑器」了：
    # Qt 对**同一按键**的窗口级 QAction 与局部 QShortcut 判定为「歧义」，
    # 结果两个都不触发（真按键 = 什么都不发生，用 sendEvent 绕过了快捷键表
    # 所以真按键路径测不出来）。改 Ctrl+Alt+E 后网格里的 Ctrl+E 才真能用。
    _sc("edit.attrs", "^!e", "编辑属性"),
    _sc("edit.attrs", "^1", "编辑属性（备用键）"),
    _sc("edit.text", "F2", "编辑文本"),
    _sc("edit.detail", "^+e", "细节编辑（表格）"),
    _sc("edit.detail", "^3", "细节编辑（备用键）"),
    _sc("edit.setCode", "^+j", "设置代码（事件绑定）"),
    _sc("edit.addInside", "^+i", "添加在内部"),
    _sc("edit.addBefore", "^+b", "添加在前方"),
    _sc("edit.addAfter", "^+f", "添加在后方"),
    _sc("edit.delete", "^Del", "删除元素"),
    _sc("code.tree", "^t", "显示元素树"),
    _sc("code.tree", "^4", "显示元素树（备用键）"),
    _sc("code.editCode", "^5", "编辑代码"),
    _sc("code.css", "^6", "样式表"),
    _sc("code.js", "^7", "JS 代码"),
    _sc("code.head", "^8", "编辑头标"),
    _sc("code.preview", "^9", "预览（执行页面 js）"),
    _sc("code.export", "^+x", "导出对象（JSON）"),
    _sc("code.shortcuts", "^!k", "快捷键设置…"),
    _sc("help.keywords", "^k", "关键词库"),
    _sc("help.keywords", "^0", "关键词库（备用键）"),
    _sc("help.about", "F1", "帮助 / 关于"),
    # ---- SBF（侧块功能）----
    # 这些命令不在菜单里，加速键由命令总线（designer/commands.py）统一装；
    # 键位写在这张表里 —— 菜单的 (?) 说明行、帮助表都从这一份取。
    _sc("sbf.quick.attrs", "^!a", "打开「属性」SBF（AE）"),
    _sc("sbf.quick.text", "^!t", "打开「元素文本」SBF（TE）"),
    _sc("sbf.quick.cellText", "^!q", "打开「格子文本」SBF（DE）"),
    _sc("sbf.dual", "^!2", "SBF 双开 / 单显切换"),
    _sc("sbf.next", "^!n", "显示下一个开着的 SBF"),
    _sc("sbf.prev", "^!p", "显示上一个开着的 SBF"),
    _sc("sbf.close", "^!w", "关闭当前显示的 SBF（先落盘）"),
    _sc("tab.close", "^w", "关闭当前标签页"),
    _sc("tab.closeAll", "^+w", "全部关闭"),
    _sc("tab.refresh", "F5", "重新加载当前文件"),
    # ---- 局部键（控件级作用域）：富文本编辑框的专用键 ----
    # 只写在这里 + 控件用 local_specs("RICH") 取（panels/richtext.RichEditor）。
    # 这就是「给某个 SBF 配专用键」的机制 —— 以后想给别的 SBF 加一组，
    # 照抄这几行，换个组名（sbfkey.<组>.<动作>）即可。
    # 和窗口级命令**允许同名键**（作用域不同：控件级 QShortcut 比窗口级
    # QAction 更近，先命中），但默认键位刻意避开窗口键，免得「在 SBF 里按
    # Ctrl+5 打不开代码面板」这种意外。
    # 注：QTextEdit/QPlainTextEdit 自带 Ctrl+B/I/U 的内建绑定，改键后那套
    # 内建键仍在（Qt 不给外部撤），所以默认值就取这三键，行为一致。
    _sc("sbfkey.RICH.bold", "^b", "富文本编辑：加粗（选中文字才作用于选区）"),
    _sc("sbfkey.RICH.italic", "^i", "富文本编辑：斜体"),
    _sc("sbfkey.RICH.underline", "^u", "富文本编辑：下划线"),
    _sc("sbfkey.RICH.strike", "^d", "富文本编辑：删除线"),
    # nav.* 四行的键位不写死 —— 由当前导航键位（默认 Shift+方向，用户可在
    # 「快捷键设置」里改）在 _derive() 里填（帮助表跟着变）。
    _sc("nav.up", "+Up", "选到上一个同级元素（到顶就绕到最后一个）"),
    _sc("nav.down", "+Down", "选到下一个同级元素（到底就绕回第一个）"),
    _sc("nav.left", "+Left", "选到父元素"),
    _sc("nav.right", "+Right", "选到第一个子元素"),
]

#: 活表（会被 set_overrides / 导航方案改写；`accel` 等派生字段都在这儿）
SHORTCUTS: List[Dict[str, object]] = []

#: 当前用户覆盖：{cmd: [keys, ...]}（空 = 全用默认）
_OVERRIDES: Dict[str, List[str]] = {}

#: 当前导航方向键位：{direction: [keys, ...]}
_NAV_KEYS: Dict[str, List[str]] = {}

#: 导航方向（顺序固定，设置对话框按这个顺序排）
NAV_DIRECTIONS: Tuple[str, ...] = ("up", "down", "left", "right")
NAV_DIR_LABELS: Dict[str, str] = {
    "up": "上一个同级", "down": "下一个同级", "left": "父元素", "right": "第一个子元素",
}


def _derive() -> None:
    """按 DEFAULT_SHORTCUTS + 覆盖 + 导航键位，重算活表 SHORTCUTS。

    每一行补上 accel（QKeySequence 文本，给菜单 / QAction）、key / ctrl /
    shift / alt / meta（给键盘分发）、code（紧凑记号，给设置对话框回显）。
    """
    out: List[Dict[str, object]] = []
    for row in DEFAULT_SHORTCUTS:
        cmd = str(row["cmd"])
        if cmd.startswith("nav."):
            direction = cmd.split(".", 1)[1]
            if direction not in _NAV_KEYS:
                continue                     # 方案没覆盖到这个方向 → 不列
            wanted = list(_NAV_KEYS[direction])
        else:
            # 注意：cmd 在 _OVERRIDES 里但值是空表 = 用户**清掉了**这个命令的键
            # （不是「没改过」）—— 必须区分开，否则「清空」会退回默认。
            if cmd in _OVERRIDES:
                wanted = list(_OVERRIDES[cmd])
            else:
                wanted = [str(row.get("keys") or "")]
        for entry in wanted:
            spec = K.parse(entry)
            if spec is None:
                continue
            item = dict(row)
            item["keys"] = spec.code()
            item["code"] = spec.code()
            item["accel"] = spec.to_accel()
            item["key"] = spec.key
            item["ctrl"] = spec.ctrl
            item["shift"] = spec.shift
            item["alt"] = spec.alt
            item["meta"] = spec.meta
            item["numpad"] = spec.numpad
            out.append(item)
    SHORTCUTS[:] = out


def set_overrides(mapping: Optional[Dict[str, Iterable[str]]]) -> None:
    """写入用户覆盖（{cmd: [keys, ...]}；值给空列表 = 清掉该命令所有的键）。"""
    _OVERRIDES.clear()
    for cmd, values in (mapping or {}).items():
        specs = K.parse_list(values or ())
        if specs:
            _OVERRIDES[str(cmd)] = [s.code() for s in specs]
        else:
            _OVERRIDES[str(cmd)] = []
    _derive()


def current_keys() -> Dict[str, List[str]]:
    """现在生效的键位：{cmd: [紧凑记号, ...]}。"""
    out: Dict[str, List[str]] = {}
    for row in SHORTCUTS:
        out.setdefault(str(row["cmd"]), []).append(str(row["keys"]))
    return out


def default_keys() -> Dict[str, List[str]]:
    """默认键位（「恢复默认」用）。"""
    out: Dict[str, List[str]] = {}
    for row in DEFAULT_SHORTCUTS:
        cmd = str(row["cmd"])
        if cmd.startswith("nav."):
            continue
        out.setdefault(cmd, []).append(str(row.get("keys") or ""))
    return out


def keys_of(cmd: str) -> List[str]:
    return list(current_keys().get(cmd, []))


#: ---------------------------------------------------------------- 导航方向键
#: 2026-10-01 起**没有「导航方案」了** —— 四个方向就是「快捷键设置」表里最后
#: 四行，改它跟改别的键一模一样。这里只留一份默认值（「恢复初始设置」的底）。
#: content 层不许碰 Qt，数据就是数据 —— 匹配逻辑在 shell._NavKeyFilter。
DEFAULT_NAV_KEYS: Dict[str, str] = {
    "up": "+Up", "down": "+Down", "left": "+Left", "right": "+Right",
}


def reset_nav_keys() -> None:
    """导航键回到默认（Shift+↑↓←→）。"""
    set_nav_keys(dict(DEFAULT_NAV_KEYS))


def set_nav_keys(mapping: Dict[str, str]) -> None:
    """直接设每个方向的键位（用户自定义走这里）。给空串 = 该方向不绑键。"""
    _NAV_KEYS.clear()
    for direction in NAV_DIRECTIONS:
        spec = K.parse(mapping.get(direction, ""))
        _NAV_KEYS[direction] = [spec.code()] if spec is not None else []
    _derive()


def nav_keys() -> Dict[str, List[str]]:
    """当前每个方向的键位（紧凑记号）。"""
    return {d: list(_NAV_KEYS.get(d) or []) for d in NAV_DIRECTIONS}


def nav_specs() -> Dict[str, List[K.KeySpec]]:
    """当前每个方向的 KeySpec（外壳键盘过滤器用）。"""
    out: Dict[str, List[K.KeySpec]] = {}
    for d in NAV_DIRECTIONS:
        out[d] = [s for s in (K.parse(x) for x in (_NAV_KEYS.get(d) or []))
                  if s is not None]
    return out


def accel_of(cmd: str) -> str:
    """取某个命令的快捷键显示文本（菜单栏用）。"""
    for s in SHORTCUTS:
        if s["cmd"] == cmd:
            return str(s["accel"])
    return ""


def accel_text(keys_text: str) -> str:
    """紧凑记号 → 显示用文本（认不出就原样返回）。"""
    spec = K.parse(keys_text)
    return spec.to_accel() if spec is not None else str(keys_text)


def shortcut_table() -> str:
    """帮助页的快捷键表：写法 + 按键 + 说明（教记号用）。"""
    rows = "".join(
        '<tr><td class="sc-code">%s</td><td class="sc-key">%s</td><td>%s</td></tr>'
        % (s.get("code") or s.get("keys") or "", s["accel"], s["label"])
        for s in SHORTCUTS)
    return ('<p class="sc-note">%s</p><table class="sc-table">%s</table>'
            % (K.notation_help(), rows))


def key_rules_html() -> str:
    """记号规则分条（帮助页 / 设置对话框的按键说明开头）。"""
    return "".join('<p class="sc-rule">%s</p>' % rule for rule in K.notation_rules())


def key_table_html() -> str:
    """全量按键写法表（分组 + 写法 + 说明）—— 帮助页与设置对话框共用。"""
    from html import escape

    out = ['<h4 class="help-h4">记号规则</h4>', key_rules_html(),
           '<h4 class="help-h4">按键总表</h4>']
    for group, rows in K.key_table_rows():
        out.append('<p class="sc-group">%s</p>' % escape(group))
        out.append('<table class="sc-table">')
        for key, note in rows:
            out.append('<tr><td class="sc-code">%s</td><td>%s</td></tr>'
                       % (escape(key), escape(note)))
        out.append('</table>')
    return "".join(out)


_SECTIONS: Dict[str, List[str]] = {

    # ---------------- 关于 ----------------
    "about": [
        "<h3>htmlDesigner · Python 版</h3>",
        "<p>一个「所见即所得」的 HTML 图形化编辑器。打开一个 .html 文件，直接在渲染结果上点选元素、",
        "改属性、改文本、改样式 —— 不用对着源码数标签。</p>",
        "<p>渲染内核是 QtWebEngine（就是 Chromium），画布上看到的就是真浏览器渲染的结果；",
        "而模型、历史、面板、文件读写全在 Python 侧 —— 所以「保存」能真的写回磁盘，",
        "「细节编辑」里能对单元格内选中的那段文字单独改字体字号颜色。</p>",
        "<p>编辑区<b>不执行</b>页面里的 js（不会被脚本改乱，也安全）；要跑脚本请用「常规代码 › 预览」。</p>",
        "<p>导出、另存都为干净源码：编辑器注入的高亮样式与临时类会被全部剔除。</p>",
        '<p class="rp-note">纯本地运行：Python + PySide6，没有网络依赖，不开服务端口。</p>',
        '<h4 class="help-h4">快捷键</h4>',
        "<!--shortcuts-->",
        '<h4 class="help-h4">按键怎么写（全表）</h4>',
        "<!--keytable-->",
    ],

    # ---------------- 功能（使用指南） ----------------
    "feature": [
        "<h3>使用指南</h3>",
        '<ol class="help-list">',
        "<li><b>打开</b>：文件 › 打开（Ctrl+O）选一个 .html；也可以直接把文件拖进窗口。</li>",
        "<li><b>看元素</b>：鼠标悬浮 → 显示属性与样式，元素轻微放大；单击 → 蓝框选中（同时只有一个）。",
        "气泡与「属性速览」都是<b>按浏览器规则</b>合并过的：<b>一个名字只占一行</b>，",
        "颜色标出来源（<span style=\"color:#2f6fed\">标签</span> / "
        "<span style=\"color:#b26a00\">内联</span> / <span style=\"color:#8b3fd0\">#id</span> / "
        "<span style=\"color:#0f8a5f\">.class</span> / "
        "<span style=\"color:#5b6b7f\">标签选择器</span>）。标签上写的 "
        "<code>display=\"none\"</code> 之类的 HTML 属性浏览器<b>不当样式用</b>，",
        "所以那一行显示的是 CSS 里真正生效的值，标签上那条降级成行尾小字备注 —— "
        "以前同一个名字出现两次，就是因为两个来源混在一张表里。</li>",
        "<li><b>改文本</b>：对着已选中的元素再点一次，右栏直接开「编辑文本」。</li>",
        "<li><b>右键元素</b>：编辑属性 / 细节编辑 / 编辑文本 / 选中。</li>",
        "<li><b>编属性</b>：上面那张表是标签属性（可改可增删），下面「浏览器实际生效（CSS · 只读）」",
        "按来源着色列出样式表里命中的声明 —— 想改样式写「样式表」，那张表管不着它。",
        "值里写 <code>\\n</code> 是换行、<code>\\\"</code> 是引号、<code>\\\\</code> 是反斜杠，",
        "写回时还原成真字符（源码里换行存成 <code>&amp;#10;</code>，属性不会折行）。"
        "「设置代码」里绑事件也一样，<code>onclick=\"f(&quot;bt1&quot;);</code> 这类现成的",
        "事件选中后会自动填进代码框。</li>",
        "<li><b>改结构</b>：编辑 › 添加在内部 / 前方 / 后方；删除有子元素的节点会先问一次。</li>",
        "<li><b>编表格</b>：编辑 › 细节编辑（Ctrl+Shift+E）。选中表格里的任意格子打开，就是一块",
        "Excel 式的网格：点选 / 拖框 / Shift 扩选，方向键与 Tab 移动，双击或直接打字改内容，",
        "<code>Enter</code> 确认、<code>Esc</code> 取消。工具条收成「文字 / 对齐 / 行 / 列 / 合并 / 单元格」六个下拉菜单：",
        "加粗斜体下划线删除线、字体字号、字色填充色；上下左右插行列、复制行列、删行列、末尾追加；",
        "向左合并 / 向上合并 / 合并选区 / 取消合并；复制、粘贴、向下填充、向右填充、填充选区、",
        "清空内容、删除单元格。<b>编辑格子里时用鼠标或 Shift+方向键选中一段文字再点加粗，",
        "格式只作用于这段</b>（已经粗过/斜过的再点一次就是拆掉）；不进编辑、直接选中整格时作用于整个格子。",
        "选中非表格元素时会提示「转成表格」，一键把子元素整成表再编。</li>",
        "<li><b>改代码</b>：常规代码 › 样式表 / JS 代码 / 编辑代码。面板顶部「⌨ 手册」是速查抽屉；",
        "在输入框里打字符会按当前位置给候选，按大键盘 <b>1~9</b> 插入（esc 关掉）。候选右侧的灰字是",
        "参数规范/常用取值，<b>右键词条</b>看完整说明。候选<b>摆哪儿有三档</b>（工具条「提示：」选，记住选择）：",
        "<b>光标处</b>跟着光标弹（会盖住一点代码）、<b>底部</b>显示在下半屏手册区（不挡代码，",
        "点一下或按 1~9 都能插）、<b>从不</b>完全不弹，下半屏只留手册 —— 嫌浮层挡代码就换「底部」。</li>",
        "<li><b>元素树</b>：左键选中并高亮，右键 / 双击把右栏拆成上下两格看属性，默认不自动展开。</li>",
        "<li><b>键盘走元素</b>：选中一个元素后，默认 <b>Shift+↑ / ↓</b> 在同级元素之间移动",
        "（到头绕圈：↑ 在第一个会跳到最后一个，↓ 在最后一个会跳回第一个）；",
        "<b>Shift+←</b> 选到父元素，<b>Shift+→</b> 选到第一个子元素。",
        "焦点在文本框 / 表格里时方向键归它们，不会误触。想换成 Alt+U/D/L/R、单字母 U/D/L/R",
        "或者别的组合：<b>常规代码 › 快捷键设置</b>，最后那四行「元素导航」直接改",
        "（2026-10-01 起不再有单独的「导航方案」对话框）。",
        "细节编辑的网格里<b>右键格子</b>（或 <b>Ctrl+E</b>），右栏下半部会打开该格的文本编辑器，",
        "可切「富文本 / 纯文本」两档；点「格子属性」切到属性速览。下格区可以同时开着",
        "<b>任意多个 SBF</b>（顶栏管理条每块带 <code>−</code> 最小化 / <code>✕</code> 彻底关闭、",
        "「双开」上下各半），关掉前内容先落盘；页头「SBF」菜单管理全部。要开某一种 SBF，",
        "快捷键（<code>Ctrl+Alt+Q / A / T</code>）由总管挑能开的那个面板，不用先切面板。</li>",
        "<li><b>快捷键写法</b>：<code>^</code>=Ctrl、<code>+</code>=Shift、<code>!</code>=Alt、",
        "<code>#</code>=Win，一个符号就是一个修饰键；多个备用键用 <code>|</code> 隔开",
        "（逗号不是分隔符 —— 它是个真键，写 <code>,</code> 就是逗号键）。",
        "小写字母 / 数字 / 单个符号直接写；<b>具名键</b>用「大写开头 + 小写」写并<b>最长匹配</b>：",
        "<code>Enter</code>、<code>Esc</code>、<code>Tab</code>、<code>Ins</code>、<code>Del</code>、",
        "<code>Home</code>、<code>End</code>、<code>PgUp</code>、<code>PgDn</code>、",
        "<code>Up</code>/<code>Down</code>/<code>Left</code>/<code>Right</code>、",
        "<code>F1</code>…<code>F24</code>、小键盘 <code>N0</code>…<code>N9</code> / ",
        "<code>Nplus</code>、左右修饰键 <code>Lctrl</code>…、多媒体 <code>VolUp</code> 等。",
        "要写 <code>^ ! # + |</code> 这五个符号<b>本身</b>，得连 Shift 一起写：",
        "<code>+6</code> <code>+1</code> <code>+3</code> <code>+=</code> <code>+\\</code> ——",
        "正因为它们都是「上符号」，记号里才不会有歧义。",
        "例：<code>^!+h</code> = Ctrl+Shift+Alt+H，<code>^N1</code> = Ctrl+小键盘1，",
        "<code>#F11</code> = Win+F11，<code>^o | ^n</code> = Ctrl+O 或 Ctrl+N。",
        "在 <b>常规代码 › 快捷键设置</b> 里直接改这一列；认不出 / 装不上 / 撞键会当场标红",
        "并拦住「确定」；「恢复初始设置」一键退回默认；改完立刻生效，不用重启。</li>",
        "<li><b>面板直达键</b>：<code>Ctrl+1</code> 属性 · <code>F2</code> 编辑文本 · ",
        "<code>Ctrl+3</code> 细节编辑 · <code>Ctrl+4</code> 元素树 · <code>Ctrl+5</code> 编辑代码 · ",
        "<code>Ctrl+6</code> 样式表 · <code>Ctrl+7</code> JS · <code>Ctrl+8</code> 头标 · ",
        "<code>Ctrl+9</code> 预览 · <code>Ctrl+0</code> 关键词库；<code>F1</code> 帮助，",
        "<code>F5</code> 重新加载当前文件。</li>",
        "<li><b>历史</b>：Ctrl+Z / Ctrl+Shift+Z，每个文件一份独立历史；标签悬浮能看到条数。</li>",
        "<li><b>存盘</b>：Ctrl+S 直接写回原文件；没有原文件（新建的）会先问你存到哪，",
        "之后 Ctrl+S 就是原地覆盖。「另存为」随时可以另存一份。</li>",
        "<li><b>右栏</b>：正常隐藏，需要时出现，宽度可拖（20%~80%），每种面板各记一份宽度。</li>",
        "</ol>",
    ],

    # ---------------- 查询（FAQ） ----------------
    "search": [
        "<h3>常见问题</h3>",
        '<div class="faq">',
        "<p><b>打开没反应？</b>只接受 .html / .htm，其它后缀会被拒绝并提示。</p>",
        "<p><b>悬浮时元素被放大了，会影响布局吗？</b>不会。用的是 transform，不参与文档流重排，",
        "移开就复原。</p>",
        "<p><b>导出的文件里有编辑器残留吗？</b>没有。序列化时会剔除 <code>hd-injected</code> 样式表和",
        "<code>hd-hover</code> / <code>hd-sel</code> / <code>hd-cell-sel</code> / <code>hd-cell-anchor</code>",
        "这些临时类。</p>",
        "<p><b>细节编辑怎么用？</b>先点中一个 <code>&lt;table&gt;</code>（或它里面的任意格子），再开「细节编辑」。",
        "整块网格和画布是联动的：网格里改完，上面画布立刻同步；点画布上的格子，网格选区也会跟过去。",
        "单元格合并会真的写成 <code>rowspan</code> / <code>colspan</code>，不是视觉假合并。</p>",
        "<p><b>能把 Excel 的内容贴进来吗？</b>能。复制 Excel 的一片单元格（是 TSV 文本），",
        "在网格上按 <code>Ctrl+V</code> 就从锚点格子往右下铺开，行列不够会自动补。",
        "反向也行：<code>Ctrl+C</code> 复制选区，直接粘回 Excel。走的是系统剪贴板，真正的互通。</p>",
        "<p><b>单元格里怎么只把「两个字」加粗？</b>双击进编辑，鼠标拖选或 Shift+方向键选中那几个字，",
        "再点工具条里的加粗 —— 只作用在这段上。这是 Python 版相对网页版的硬优势：",
        "用原生富文本引擎（QTextCharFormat）处理，选中范围内精确套格式，且不进撤销栈的碎步。</p>",
        "<p><b>关键词库有多少词条？</b>覆盖 HTML 元素与全部可用属性（含全局属性、ARIA、事件处理器）、",
        "CSS 全部属性与取值单位/颜色/函数/选择器/at 规则、JS 全部常用 API 及参数与返回值，",
        "合计 1000+ 条。面板里按分类铺开，搜框支持中文描述与英文名混搜。</p>",
        "<p><b>单元格的背景色和填充色有什么区别？</b>「填充颜色」写的是单元格自身的",
        "<code>background-color</code>（格子底色）；「单元格 › 填充」是把某个格子的值复制到整片选区，",
        "两个「填充」不是一回事。</p>",
        "<p><b>保存会不会改坏我的编码？</b>读的时候先看 <code>meta charset</code>，gbk/gb2312 走 GBK 解码，",
        "否则按 UTF-8 严格解码，失败了再退回 GBK。写回时统一落 UTF-8，并把 <code>meta charset</code>",
        "改成 utf-8 —— 免得出现「文件是 UTF-8、声明却是 gbk」这种乱码。</p>",
        "<p><b>为什么编辑区里 js 不跑？</b>故意的 —— 画布里的文档放在只给 <code>allow-same-origin</code>、",
        "不给 <code>allow-scripts</code> 的沙箱里。需要执行环境请开「预览」面板。</p>",
        "<p><b>撤销会撤销哪些操作？</b>所有进历史的动作：改属性、改文本、插入、删除、",
        "代码/样式/JS/头标的保存、细节编辑的结构与内容改动。「清除历史记录」只作用于当前文件。</p>",
        "</div>",
    ],
}


def section_html(key: str) -> str:
    """取某节的 HTML，并把快捷键表 / 按键总表填进去。"""
    body = "".join(_SECTIONS.get(key) or ["<p>暂无内容。</p>"])
    body = body.replace("<!--shortcuts-->", shortcut_table())
    return body.replace("<!--keytable-->", key_table_html())


def section_title(key: str) -> str:
    return {"about": "关于", "feature": "功能", "search": "查询",
            "keywords": "关键词库"}.get(key, "帮助")


def kw_detail_html(kw) -> str:
    """词条详情（右键说明）的 HTML。"""
    from html import escape

    d = kw.detail()
    out = ['<p class="kw-big">%s</p>' % escape(d["title"])]
    for label, value in d["lines"]:
        out.append('<p class="kw-line"><b>%s</b>%s</p>' % (escape(label), escape(value)))
    out.append('<pre class="kw-ins">%s</pre>' % escape(d["code"]))
    return "".join(out)


def find_shortcut(key: str, ctrl: bool, shift: bool, alt: bool = False,
                  meta: bool = False, keypad: bool = False) -> Optional[Dict[str, object]]:
    """键盘事件 → 命令（修饰键必须**精确**匹配）。

    每一行自己的 ctrl / shift / alt / meta 都要精确相等 —— nav.* 那几行
    （Shift+方向键，ctrl=False）不许被 Ctrl+Shift+方向误触到；「编辑属性」的
    Ctrl+Alt+E 也不许被光按 Ctrl+E 当成命中；小键盘数字（keypad=True）与主
    键盘数字分家（N1 ≠ 1）。
    """
    if not ctrl:
        return None
    # key 可以是 Qt.Key 成员名（"Key_Up"）也可以是单字符；记号层统一换算
    token = K.member_token(key, keypad) or K.event_token(key, keypad)
    for s in SHORTCUTS:
        if (s.get("key") == token
                and bool(s.get("ctrl")) == bool(ctrl)
                and bool(s.get("shift")) == bool(shift)
                and bool(s.get("alt", False)) == bool(alt)
                and bool(s.get("meta", False)) == bool(meta)):
            return s
    return None


# ======================================================================
# SBF 内专用键（局部作用域）
# ======================================================================
def local_keys(group: str) -> List[Dict[str, object]]:
    """取某一组局部键（\"DE\" 这种）。返回 [{cmd, keys, accel, label}, ...]。

    局部键也是普通快捷键行（`sbfkey.<组>.<动作>`），所以用户能在「快捷键设置」
    里改，帮助表也列得出来；只是**装的位置不同** —— 窗口命令装在窗口上，
    局部键由控件自己装在自己身上（WidgetWithChildren 作用域）。
    """
    prefix = "sbfkey.%s." % group
    out: List[Dict[str, object]] = []
    for s in SHORTCUTS:
        if str(s.get("cmd", "")).startswith(prefix):
            out.append({"cmd": str(s["cmd"]),
                        "action": str(s["cmd"])[len(prefix):],
                        "keys": str(s.get("keys") or ""),
                        "accel": str(s.get("accel") or ""),
                        "label": str(s.get("label") or "")})
    return out


def local_specs(group: str):
    """某一组局部键的 KeySpec 列表 [(spec, cmd), ...]（控件安装用）。"""
    out = []
    for row in local_keys(group):
        spec = K.parse(row["keys"])
        if spec is not None:
            out.append((spec, row["cmd"]))
    return out


#: 启动时先把活表算出来（默认导航键 + 无覆盖）
reset_nav_keys()

#: 记号说明 / 按键总表（设置对话框 / 帮助页脚注）—— 转自 content/keys.py
notation_help = K.notation_help
notation_rows = K.notation_rows
notation_rules = K.notation_rules
key_table_rows = K.key_table_rows
key_table_text = K.key_table_text
