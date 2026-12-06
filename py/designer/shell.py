# -*- coding: utf-8 -*-
"""外壳：主窗口 —— 把菜单 / 标签栏 / 画布 / 右栏 / 状态栏 / 快捷键串起来。

对应 HTML 版的 app.js + index.html 的骨架。分工照旧：
  · 菜单结构来自 menubar.MENUS，加速键统一来自 content/helptext.SHORTCUTS
  · 「谁改了文档」只有一条路：面板改 DOM → commit_dom() → 序列化 + 进历史
  · 命令分发是 cmd(cmd) 一个大 switch，跟 app.js 的命令名一字不差
"""

from __future__ import annotations

import json
import os
from typing import Callable, Dict, List, Optional

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QToolButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from . import APP_TITLE, util
from .canvas import Canvas
from .commands import CommandBus, qt_accel, sequences
from .content import elements as EL
from .content import keys as KEYS
from .content.helptext import (SHORTCUTS, DEFAULT_NAV_KEYS,
                               NAV_DIRECTIONS, NAV_DIR_LABELS, GROUP_LABELS,
                               DEFAULT_SHORTCUTS, set_overrides, current_keys,
                               default_keys, set_nav_keys, nav_keys,
                               reset_nav_keys, keys_of, notation_help,
                               key_table_html)
from .content.helptext import nav_specs as HT_nav_specs
from .menubar import MENUS, NEED_DOC
from .model import Doc
from .panels import PanelContext, PanelHost, alive
from .panels.sbf import KINDS, kind_cmd, kind_label
from .store import Store
from .tabs import TabStrip, tab_tip_html

#: 用户快捷键覆盖落在 Store 的这个键下：{cmd: [紧凑记号, ...]}
SETTINGS_KEY_SHORTCUTS = "shortcutKeys"
#: 导航方向键位：{direction: 紧凑记号}
SETTINGS_KEY_NAV = "navKeys"

#: 这些面板在文档变化 / 选中变化时要重建（带输入框的面板不在此列，
#: 否则会把用户正在打的内容冲掉）
LIVE_PANELS = {"attrs", "tree", "head", "help"}
#: 切换标签时跟着重建的面板
SWITCH_PANELS = {"attrs", "tree", "text", "code", "css", "js", "preview",
                 "head", "detail"}

#: 菜单里出现过的命令名 —— 它们的加速键由各自的 QAction 管（菜单里要显示
#: 提示），命令总线**不能**再给它们装一遍 QShortcut：同一按键既挂窗口级
#: QAction 又挂 QShortcut，Qt 判「歧义」→ 两个都不触发（T61u4 守这个）。
MENU_CMDS = {str(item["cmd"])
             for spec in MENUS if not spec.get("dynamic")
             for item in (spec.get("items") or ())
             if item.get("cmd")}


def _loads(text, dft):
    """宽容的 JSON 解析：桥那边可能是空串 / 已经是对象。"""
    if text is None:
        return dft
    if not isinstance(text, str):
        return text
    if not text.strip():
        return dft
    try:
        return json.loads(text)
    except ValueError:
        return dft


#: 具名键 token 一律走 content/keys.member_token（记号层唯一真相）——
#: 外壳不再自己维护 Qt.Key 名字 → token 的对照表。


def _nav_key_token(key_int: int, keypad: bool = False) -> Optional[str]:
    """Qt 的按键整数 → 记号 token（"up" / "u" / "f5" / "num1" …）。

    和 content/keys.KeySpec.key 对齐 —— 导航过滤器和局部键匹配都靠它。
    认不出的返回 None。
    """
    if key_int <= 0:
        return None
    if keypad and 0x30 <= key_int <= 0x39:      # 小键盘数字：Key_1 + KeypadModifier
        return "num%s" % chr(key_int)
    try:
        name = Qt.Key(key_int).name                    # "Key_Up" / "Key_F5" / "Key_U"
    except ValueError:
        return None
    if not name.startswith("Key_"):
        return None
    return KEYS.member_token(name, keypad=keypad)


#: 这些控件自己要用方向键（改选区 / 换格子 / 列表导航）——焦点在它们身上时
#: Shift+方向键归它们，不触发元素导航。
_EDIT_WIDGETS = (QTextEdit, QPlainTextEdit, QLineEdit, QComboBox, QAbstractItemView)


class _NavKeyFilter(QObject):
    """应用级键盘过滤器：按当前导航键位（在「快捷键设置」里改）触发元素导航。

    为什么不走 QAction / QShortcut：那套会在快捷键匹配时**先于控件**把
    Shift+方向吃掉，文本编辑器里「Shift+方向扩选」就废了。事件过滤器可以
    先看焦点是谁再决定抢不抢。

    键位就是「快捷键设置」表里最后那四行（元素导航），默认 Shift+↑↓←→；
    想换 Alt+U/D/L/R、单字母 U/D/L/R 或者别的组合，直接改那四行。
    修饰键一律**精确**匹配（==），Ctrl/Alt 加着别的都不算，防止误触。

    焦点在编辑类控件（文本框 / 下拉 / 表格树）身上 → 不抢；
    弹出菜单 / 模态对话框开着 → 不抢；其余（画布 / 主窗口 / 工具条）→ 抢。
    """

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win

    def eventFilter(self, obj, ev):                                     # noqa: N802
        if ev.type() != QEvent.Type.KeyPress:
            return False
        specs = self.win.nav_specs()             # 每次按键现取（用户可随时改键）
        if not specs:
            return False
        mods = ev.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        meta = bool(mods & Qt.KeyboardModifier.MetaModifier)
        # 修饰键里除了这四个，还按着别的（比如 AltGr）→ 不算命中
        if mods & ~(Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.MetaModifier):
            return False
        key_char = _nav_key_token(ev.key(),
                                  keypad=bool(mods & Qt.KeyboardModifier.KeypadModifier))
        if not key_char:
            return False
        direction = None
        for name, items in specs.items():
            for spec in items:
                if spec.key == key_char and spec.mods() == (ctrl, shift, alt, meta):
                    direction = name
                    break
            if direction:
                break
        if direction is None:
            return False
        if QApplication.activePopupWidget() is not None:
            return False                                # 菜单开着，方向键归菜单
        if QApplication.activeModalWidget() is not None:
            return False                                # 模态对话框开着，别捣乱
        widget = QApplication.focusWidget()
        while widget is not None:
            if isinstance(widget, _EDIT_WIDGETS):
                return False                            # 编辑类控件要用方向键 / 打字
            widget = widget.parentWidget()
        try:
            self.win.nav_move(direction)
        except RuntimeError:
            return False                                # 窗口已经销毁（C++ 侧）
        return True


class MainWindow(QMainWindow):
    """htmlDesigner 主窗口。"""

    def __init__(self, store: Optional[Store] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(APP_TITLE)
        self.resize(1380, 880)
        self.setMinimumSize(880, 560)
        self.setAcceptDrops(True)

        self.store = store or Store()
        self.preview_profile = None            # 预览面板用，懒建
        self._mounted: set = set()             # 已经 mount 进画布的 doc.id
        self._active_id: Optional[str] = None
        self.toasts: List[dict] = []           # 给测试看的历史

        # ---- 对话框钩子 ----
        # 默认走原生对话框；无头测试里换成回调，避免弹模态把流程卡死。
        # 命名以 _hook 结尾的一律是「可替换的交互出口」。
        self.confirm_hook = None      # fn(title, text) -> bool
        self.open_path_hook = None    # fn() -> str|None
        self.save_path_hook = None    # fn(doc) -> str|None
        self.export_path_hook = None  # fn(doc) -> str|None
        self.color_hook = None        # fn(name, current) -> str|None
        self.shortcut_hook = None     # fn() -> {"overrides":…, "nav":…}（替换快捷键对话框）

        # ---------------- 画布 ----------------
        self.canvas = Canvas(self)
        self.canvas.bridge.hoverEvent.connect(self._on_hover)
        self.canvas.bridge.selectionEvent.connect(self._on_selection)
        self.canvas.bridge.editTextEvent.connect(self._on_edit_text)
        self.canvas.bridge.contextMenuEvent.connect(self._on_context)
        self.canvas.bridge.docReadyEvent.connect(self._on_doc_ready)

        # ---------------- 标签栏 ----------------
        self.tabs = TabStrip(self)
        self.tabs.activated.connect(self._on_activate)
        self.tabs.closed.connect(self._on_tab_closed)
        self.tabs.newRequested.connect(lambda: self.cmd("file.new"))
        self.tabs.refreshRequested.connect(lambda: self.cmd("tab.refresh"))
        self.tabs.reordered.connect(self._on_reordered)
        self.tabs.bar.tip_provider = self._tab_tip

        # ---------------- 右栏 ----------------
        self.panel = PanelHost(self.store, self)
        self.panel.ctx_factory = self.panel_ctx
        # 关右栏的**唯一**出口是面板自己的 closed 信号 —— 不管是点标题栏的 ✕、
        # 还是别处调 panel.close()，收尾动作都落在同一个地方。
        # （之前漏了这条连接，于是 ✕ 只清了 body，右栏照样杵在那儿。）
        self.panel.closed.connect(self._on_panel_closed)
        self._register_panels()

        # ---------------- 左列（标签栏 + 画布） ----------------
        left = QWidget(self)
        llay = QVBoxLayout(left)
        llay.setContentsMargins(0, 0, 0, 0)
        llay.setSpacing(0)
        llay.addWidget(self.tabs, 0)
        llay.addWidget(self.canvas, 1)

        #: 右栏竖跨「标签栏 + 编辑区」——照需求「占据占标签栏和编辑区约 40%」
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setObjectName("mainSplit")
        self.splitter.setHandleWidth(5)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(left)
        self.splitter.addWidget(self.panel)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.panel.setVisible(False)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)
        self.setCentralWidget(self.splitter)

        # ---------------- 状态栏 ----------------
        bar = QStatusBar(self)
        bar.setSizeGripEnabled(False)
        self.st_name = QLabel("未打开文件")
        self.st_name.setObjectName("stName")
        self.st_sel = QLabel("未选中元素")
        self.st_sel.setObjectName("stSel")
        self.st_hist = QLabel("")
        self.st_hist.setObjectName("stHist")
        bar.addWidget(self.st_name, 1)
        bar.addPermanentWidget(self.st_sel, 1)
        bar.addPermanentWidget(self.st_hist, 0)
        self.setStatusBar(bar)

        # ---------------- 悬浮提示 ----------------
        self.toast_label = QLabel("", self)
        self.toast_label.setObjectName("toast")
        self.toast_label.setVisible(False)
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._hide_toast)

        # ---------------- 菜单 / 快捷键 ----------------
        self.actions: Dict[str, QAction] = {}
        # 快捷键配置：先恢复「用户改过的键位 + 导航方向键」（这批数据在
        # content/helptext 的活表里），再建总线 —— 总线登记时从活表取键，
        # 顺序反了就会装成默认键。
        self._load_shortcut_settings()
        # 命令总线：一切「按键 / 菜单 / 按钮 → 命令名」的翻译都过它
        self.bus = CommandBus(self)
        self.sbf_menus: List[QMenu] = []
        self._register_commands()
        self._build_menus()
        self.bus.install(self)               # 非菜单命令的快捷键（sbf.* 等）
        self.bus.changed.connect(self._sync_menu_accels)
        self._sync_actions()

        self.canvas.start()
        self.sync_chrome()
        # Shift+方向键导航（过滤器的父级是 self —— 窗口销毁时 Qt 会自动
        # 把它从应用的事件过滤器列表里摘掉，不会留悬空指针）
        self._nav_filter = _NavKeyFilter(self, self)
        QApplication.instance().installEventFilter(self._nav_filter)
        QTimer.singleShot(0, lambda: self.toast("就绪 —— 文件 › 打开，或把 .html 拖进窗口"))

    # ==================================================================
    # 面板注册
    # ==================================================================
    def _register_panels(self) -> None:
        from .panels import basic as P_BASIC
        from .panels import code as P_CODE
        from .panels import detail as P_DETAIL
        from .panels import head as P_HEAD
        from .panels import help as P_HELP
        from .panels import preview as P_PREVIEW
        from .panels import tree as P_TREE

        for panel in (
            P_BASIC.AttrsPanel(), P_BASIC.TextPanel(), P_BASIC.SetCodePanel(),
            P_TREE.TreePanel(), P_PREVIEW.PreviewPanel(),
            P_CODE.EditCodePanel(), P_CODE.CssPanel(), P_CODE.JsPanel(),
            P_HEAD.HeadPanel(), P_HELP.HelpPanel(), P_DETAIL.DetailPanel(),
        ):
            # 外壳引用先给上：`sbf_fit()` 要在面板**还没建过页面**时就能
            # 回答「我现在能不能造这种 SBF」（否则快捷键找不到提供者）。
            panel._app = self
            self.panel.register(panel)

    def panel_ctx(self, opts: Optional[dict] = None) -> PanelContext:
        return PanelContext(self, self.active_doc(), opts or {})

    def open_panel(self, name: str, **opts) -> None:
        """打开右栏面板，并按该面板记的宽度恢复比例。"""
        self.panel.open(name, None, **opts)
        self.panel.setVisible(True)
        self._apply_panel_width()

    def refresh_panel(self) -> None:
        if self.panel.current_name is None:
            return
        panel = self.panel.registry.get(self.panel.current_name)
        if panel is not None and panel.busy:
            return
        if panel is not None and not panel.live_refresh:
            return
        self.panel.refresh()

    def mark_dirty(self) -> None:
        self.panel.mark_dirty(True)

    def insert_to_code_panel(self, lang: str, kw) -> None:
        """关键词库 / 手册点词条 → 插进对应代码面板的光标处（关注点 3、7）。"""
        name = {"html": "code", "css": "css", "js": "js"}.get(lang, "code")
        label = {"code": "编辑代码", "css": "样式表", "js": "JS 代码"}[name]
        panel = self.panel.registry.get(name)
        if panel is None:
            self.toast("面板「%s」不存在" % label, "warn")
            return
        if self.panel.current_name != name:
            self.toast("先打开「%s」面板，再点词条插入" % label, "warn")
            return
        if not hasattr(panel, "_area"):
            self.toast("「%s」面板还没准备好" % label, "warn")
            return
        panel._insert_from_manual(kw)

    # ==================================================================
    # 菜单
    # ==================================================================
    def _register_commands(self) -> None:
        """把所有命令登记进命令总线。

        加速键的**唯一权威表**还是 content/helptext.SHORTCUTS（改一处：
        菜单提示、键盘分发、帮助表三处生效）；总线只是从它那儿把键取过来，
        再补上「不在菜单里的命令」（sbf.* 这些）和它们的处理器。

        带菜单的命令 → in_menu=True，加速键交给 QAction；
        其余的 → 由 bus.install() 装成窗口快捷键。两者互斥（见 MENU_CMDS）。
        """
        # 1) SBF 侧块功能：每种类型一个「快捷打开」命令（加一种 SBF 只需
        #    在 panels/sbf.register_kind 里多写一行，这里自动生成）。
        for kind, info in KINDS.items():
            cmd = info.get("cmd")
            if not cmd:
                continue
            self.bus.register(
                str(cmd), handler=(lambda k=kind: self._cmd_sbf_quick(k)),
                title="打开「%s」" % kind_label(kind), group="sbf",
                tip=str(info.get("hint") or ""))

        ops = (
            ("sbf.close", "关闭当前显示的 SBF（先落盘）", self._cmd_sbf_close),
            ("sbf.dual", "SBF 双开 / 单显切换", self._cmd_sbf_dual),
            ("sbf.next", "显示下一个开着的 SBF", self._cmd_sbf_next),
            ("sbf.prev", "显示上一个开着的 SBF", self._cmd_sbf_prev),
        )
        for cmd, title, fn in ops:
            self.bus.register(cmd, handler=fn, title=title, group="sbf")

        # 2) 表里已有的命令（含菜单命令）：补齐加速键与兜底处理器
        for row in SHORTCUTS:
            cmd = str(row["cmd"])
            if cmd.startswith("nav."):
                continue         # 导航键归事件过滤器（方向键不能交给 QAction）
            if cmd.startswith("sbfkey."):
                continue         # 局部键归控件自己装（见下面 3)）
            accel = str(row.get("keys") or "")
            known = self.bus.get(cmd)
            self.bus.register(
                cmd,
                handler=None if known is not None else (lambda c=cmd: self.cmd(c)),
                title=str(row.get("label") or cmd), group=cmd.split(".")[0],
                accels=[accel] if accel else [],
                in_menu=cmd in MENU_CMDS)

        # 3) 局部键（控件级作用域）：`sbfkey.<组>.<动作>` —— 不进菜单、**不装
        #    到窗口上**，由控件自己用 `bus.install_local()` 装在自己身上。
        #    登记在这里的唯一目的是：设置对话框列得出来、改得了、查得了撞键。
        for row in SHORTCUTS:
            cmd = str(row["cmd"])
            if not cmd.startswith("sbfkey."):
                continue
            group = cmd.split(".")[1] if cmd.count(".") >= 2 else ""
            self.bus.register(
                cmd, handler=None, title=str(row.get("label") or cmd),
                group="sbfkey", accels=[str(row.get("keys") or "")],
                scope="local:%s" % group)

    def _build_menus(self) -> None:
        bar = self.menuBar()
        for spec in MENUS:
            menu: QMenu = bar.addMenu(spec["label"])
            if spec.get("dynamic"):
                # 动态菜单（「SBF」）：展开前重建 + 状态一变立刻重建
                menu.setObjectName("menu:" + spec["label"])
                self.sbf_menus.append(menu)
                menu.aboutToShow.connect(
                    lambda m=menu: self._rebuild_sbf_menu(m))
                continue
            for item in spec["items"]:
                if item.get("divider"):
                    menu.addSeparator()
                    continue
                cmd = item["cmd"]
                act = QAction(item["label"], self)
                act.setObjectName("act:" + cmd)
                if item.get("tip"):
                    act.setStatusTip(item["tip"])
                    act.setToolTip(item["tip"])
                accels = self.bus.accels_of(cmd) or self._accels_of(cmd)
                seqs = sequences(accels)
                if seqs:
                    act.setShortcuts(seqs)
                    # 加速键提示落在菜单文字里，和帮助里的表同源
                    act.setShortcutVisibleInContextMenu(True)
                act.triggered.connect(lambda _=False, c=cmd: self.cmd(c))
                menu.addAction(act)
                self.actions[cmd] = act
        # SBF 集合 / 显示位一变 → 开着的菜单立刻重建（不再等下次展开）
        self.panel.sbf.changed.connect(self._refresh_sbf_menus)
        self.bus.changed.connect(self._refresh_sbf_menus)

    def _sync_menu_accels(self) -> None:
        """用户改键后把菜单 QAction 的加速键重装一遍（键位同源：总线）。"""
        for cmd, act in self.actions.items():
            if not alive(act):
                continue
            codes = self.bus.accels_of(cmd) or self._accels_of(cmd)
            act.setShortcuts(sequences(codes))

    @staticmethod
    def _accels_of(cmd: str) -> List[str]:
        return [str(s["accel"]) for s in SHORTCUTS if s["cmd"] == cmd]

    # ==================================================================
    # SBF 命令（侧块功能）：键 → 命令 → 总线 → 这里
    # ==================================================================
    @property
    def sbf(self):
        """全窗口唯一的 SBF 总管（右上共享区的状态都在这儿）。"""
        return self.panel.sbf

    def _cmd_sbf_quick(self, kind: str) -> bool:
        """快捷打开某种 SBF（快捷键 / 菜单）：**交给总管**挑面板。

        以前这里直接问「当前前台面板」—— 前台造不出这种 SBF（元素树里没有
        「格子文本编辑」、细节编辑里没有「元素文本」）时命令就静悄悄什么也
        没开，看着像「快捷键被旁路了」。现在由总管按 `sbf_fit` 挑出能造的
        那个面板（必要时把面板换上来 / 建出来），目标永远是 kind 对应的 SBF。
        """
        if self.sbf.command("quick_open", kind=kind, host=self.panel):
            return True
        self.toast("没有能打开「%s」的面板 —— 先在编辑区选中目标（表格格子 / 元素），"
                   "或在右栏打开元素树 / 细节编辑" % kind_label(kind), "warn")
        return False

    def _cmd_sbf_close(self) -> bool:
        if not self.sbf.keys():
            self.toast("现在没有开着的 SBF", "warn")
            return False
        self.sbf.command("close")
        return True

    def _cmd_sbf_dual(self) -> bool:
        host = self.sbf.host()
        if host is None or not host.keys():
            self.toast("现在没有开着的 SBF", "warn")
            return False
        if not self.sbf.command("dual", on=not host.is_dual()):
            self.toast("要双开得先开着两个 SBF", "warn")
            return False
        return True

    def _cmd_sbf_next(self) -> bool:
        return bool(self.sbf.command("cycle", step=1))

    def _cmd_sbf_prev(self) -> bool:
        return bool(self.sbf.command("cycle", step=-1))

    def _refresh_sbf_menus(self) -> None:
        """SBF 状态变了 → 把**正开着**的 SBF 菜单立刻重建（不然是旧快照）。"""
        for menu in list(self.sbf_menus):
            if alive(menu) and menu.isVisible():
                self._rebuild_sbf_menu(menu)

    # ==================================================================
    # 「SBF」菜单：管理所有开着的侧块功能（点 o 显示，✕ 删除）
    #
    # 数据源只有一个：MainWindow.sbf（SBFManager）。以前是翻各面板的
    # `_host` 快照 —— 面板一重建快照就是僵尸对象，于是出现「我关了 DE、
    # 工具篮还显示 DE」「勾了却没反应」这类不同步。现在菜单和展示区
    # 说的是同一份状态，状态一变（sbf.changed）开着的菜单立刻重建。
    # ==================================================================
    def _sbf_entries(self) -> List[dict]:
        """所有开着的 SBF 摊平成菜单行（直接来自总管）。"""
        return self.sbf.entries()

    def _sbf_row_text(self, e: dict) -> str:
        """一行的显示文字：`DE  <h2> 论生活真美好…（细节编辑 · 来自 AE）`。

        尾巴里那个「来自 X」是**发起者**（谁把它叫出来的），跟「这一行是谁」
        （= 目标，看 kind/指向）分得清清楚楚 —— 用户报的「被记为 SBF1」就是
        这两件事以前搅在一起。
        """
        label = e.get("label") or e.get("title") or e.get("key") or ""
        owner = e.get("owner") or ""
        panel = self.panel.registry.get(owner) if owner else None
        who = panel.title if panel is not None else owner
        src = e.get("opened_from") or ""
        if src:
            meta = self.sbf.meta_of(src) or {}
            who = "%s · 来自 %s" % (who, meta.get("kind") or src)
        return "%s　（%s）" % (label, who) if who else label

    def _sbf_explain(self) -> str:
        """(?) 说明行：SBF 是什么 + 类型码含义 + 快捷键（键从总线取，同源）。"""
        lines = ["开着的侧块功能（SBF）：勾选 = 显示它（覆盖显示位，"
                 "原来的变「不可见」但仍开着）；"
                 "勾掉（或 SBF 上的「−」）= 最小化，还开着只是不显示；"
                 "✕ = 彻底关闭（先落盘）。",
                 "同时显示最多两个：SBF 内互跳（属性 ⇄ 文本）会自动上下分半，"
                 "也可以按「双开」把最后打开的两个摆成两半。",
                 "每行末尾的「来自 X」= 它是被哪个 SBF 叫出来的（发起者）；"
                 "这一行本身是**目标** —— 勾选 / ✕ 都只作用在它身上。"]
        for kind, info in KINDS.items():
            cmd = str(info.get("cmd") or "")
            accels = self.bus.accels_of(cmd) if cmd else []
            tail = ("（%s）" % qt_accel(accels[0])) if accels else ""
            lines.append("  %s = %s%s" % (kind, info.get("label", ""), tail))
        ops = []
        for cmd, title in (("sbf.dual", "双开"), ("sbf.close", "关闭当前"),
                           ("sbf.next", "下一个"), ("sbf.prev", "上一个")):
            accels = self.bus.accels_of(cmd)
            if accels:
                ops.append("%s %s" % (qt_accel(accels[0]), title))
        if ops:
            lines.append("快捷键：" + " · ".join(ops))
        return "\n".join(lines)

    def _rebuild_sbf_menu(self, menu: QMenu) -> None:
        """重建菜单内容：(?说明) + 每个开着的 SBF 一行 `o 摘要 ✕`。"""
        menu.clear()
        expl = QLabel(self._sbf_explain())
        expl.setWordWrap(True)
        expl.setContentsMargins(8, 4, 8, 4)
        wa = QWidgetAction(menu)
        wa.setDefaultWidget(expl)
        wa.setEnabled(False)
        menu.addAction(wa)
        menu.addSeparator()
        entries = self._sbf_entries()
        if not entries:
            empty = QLabel("（还没有开着的 SBF —— 在细节表里右键格子、"
                           "在元素树里右键/双击节点就能打开；"
                           "也可以按 Ctrl+Alt+Q / Ctrl+Alt+A / Ctrl+Alt+T）")
            empty.setContentsMargins(8, 2, 8, 2)
            wa0 = QWidgetAction(menu)
            wa0.setDefaultWidget(empty)
            wa0.setEnabled(False)
            menu.addAction(wa0)
            return
        for e in entries:
            menu.addAction(self._sbf_row_action(menu, e))

    def _sbf_row_action(self, menu: QMenu, e: dict) -> QWidgetAction:
        """一行：`o DE <h2> 论生活真美好…（细节编辑 · 来自 AE）  ✕`。

        行里只记 key —— 状态每次都现问总管（`_sbf_entries` 的快照只用来
        建行，勾选态、显示位、删除目标全是现场读的），所以不管中途面板
        有没有重建 / 菜单有没有被重建，这一行都不会指向虚空。
        **勾选 / ✕ 都只作用在这一行的 key（目标）上**，跟它是谁叫出来的无关。
        """
        key = str(e["key"])
        row = QWidget(menu)
        h = QHBoxLayout(row)
        h.setContentsMargins(8, 2, 2, 2)
        h.setSpacing(6)
        cb = QCheckBox(self._sbf_row_text(e), row)
        cb.setToolTip("勾 = 显示这个 SBF（覆盖显示位 —— 勾它 = 切到它）；"
                      "取消勾 = 最小化（收进管理器，SBF 还开着、内容不丢）")
        cb.setChecked(bool(e.get("shown")))
        h.addWidget(cb, 1)
        x = QToolButton(row)
        x.setObjectName("miniX")
        x.setText("✕")
        x.setFixedWidth(24)
        x.setToolTip("彻底关闭这个 SBF（先落盘，管理器里也消失）")
        h.addWidget(x, 0)

        def toggle(on: bool) -> None:
            sbf = self.sbf
            if not sbf.is_open(key):        # 最后一次刷新后它已经被关掉了
                cb.setChecked(False)
                return
            if on:
                # 归属面板没在前台就切过去 —— 不然用户看不见显示效果
                owner = sbf.owner_of(key)
                if owner and self.panel.current_name != owner:
                    self.open_panel(owner)
            sbf.command("show" if on else "hide", key=key)

        def delete() -> None:
            self.sbf.command("close", key=key)

        cb.toggled.connect(toggle)
        x.clicked.connect(delete)
        wa = QWidgetAction(menu)
        wa.setDefaultWidget(row)
        return wa

    def _sync_actions(self) -> None:
        """按「有没有打开的文档」决定哪些命令可用。"""
        has = self.active_doc() is not None
        for cmd, act in self.actions.items():
            if cmd in NEED_DOC:
                act.setEnabled(has)
        # 撤销/重做还要看历史栈
        doc = self.active_doc()
        if "edit.undo" in self.actions:
            self.actions["edit.undo"].setEnabled(bool(doc and doc.history.can_undo()))
        if "edit.redo" in self.actions:
            self.actions["edit.redo"].setEnabled(bool(doc and doc.history.can_redo()))

    # ==================================================================
    # 文档
    # ==================================================================
    def active_doc(self) -> Optional[Doc]:
        return self.tabs.active_doc()

    def doc_by_id(self, doc_id: str) -> Optional[Doc]:
        return self.tabs.get(doc_id)

    def open_doc(self, file_name: str, html: str,
                 disk_path: Optional[str] = None) -> Doc:
        short = file_name
        for ext in (".html", ".htm"):
            if short.lower().endswith(ext):
                short = short[: -len(ext)]
                break
        doc = Doc(short, html, file_name, disk_path)
        self.tabs.add(doc)
        self.toast("已打开 " + file_name)
        return doc

    def new_doc(self) -> Doc:
        n = len(self.tabs.docs)
        name = "未命名.html" if n == 0 else "未命名-%d.html" % (n + 1)
        return self.open_doc(name, EL.BLANK_HTML)

    def open_path(self, path: str) -> Optional[Doc]:
        """从磁盘打开一个 .html。编码按 meta charset / GBK / UTF-8 依次判。"""
        if not os.path.isfile(path):
            self.toast("文件不存在：%s" % path, "warn")
            return None
        if not path.lower().endswith((".html", ".htm")):
            self.toast("只支持 .html / .htm 文件", "warn")
            return None
        try:
            html, enc = util.read_text(path)
        except OSError as exc:
            self.toast("读文件失败：%s" % exc, "warn")
            return None
        doc = self.open_doc(os.path.basename(path), html, disk_path=path)
        if enc != "utf-8":
            self.toast("已打开 %s（按 %s 解码）" % (os.path.basename(path), enc))
        return doc

    # ------------------------------------------------------------ 标签事件
    def _on_activate(self, doc_id: str) -> None:
        doc = self.doc_by_id(doc_id) if doc_id else None
        self._active_id = doc.id if doc else None

        if doc is None:
            self.canvas.activate(None)
            self.panel.close(True)          # closed 信号里会顺手藏掉右栏
            self.sync_chrome()
            return

        if doc.id not in self._mounted:
            self._mounted.add(doc.id)
            self.canvas.mount(doc)                 # 首次：srcdoc 渲染，异步
        else:
            self.canvas.activate(doc)
            if doc.selected_path:
                self.canvas.select(doc, doc.selected_path)

        if self.panel.current_name:
            self.panel.setVisible(True)
            self._apply_panel_width()       # 关过右栏的话尺寸被归零了，得还回来
            if self.panel.current_name in SWITCH_PANELS:
                self.panel.refresh()
        self.sync_chrome()

    def _on_tab_closed(self, doc_id: str) -> None:
        # 注意：信号发出来时 Doc 已经从标签栏里摘掉了，doc_by_id 会是 None。
        # 已经挂进画布的 id 自己记着（_mounted），按 id 卸载 —— 否则 iframe 会漏。
        if doc_id in self._mounted:
            self.canvas.unmount_id(doc_id)
            self._mounted.discard(doc_id)
        if self.panel.current_name and not self.active_doc():
            self.panel.close(True)          # closed 信号里会顺手藏掉右栏
        self.sync_chrome()

    def _on_doc_ready(self, doc_id: str) -> None:
        doc = self.doc_by_id(doc_id)
        if doc is None:
            return
        doc.ready = True
        if doc.id == self._active_id:
            if doc.selected_path:
                self.canvas.select(doc, doc.selected_path)
            self.sync_chrome()
            if self.panel.current_name is not None:
                self.panel.refresh()

    def _tab_tip(self, index: int) -> str:
        if index < 0 or index >= len(self.tabs.docs):
            return ""
        doc = self.tabs.docs[index]
        return tab_tip_html(doc, self.canvas.element_count(doc))

    def _on_reordered(self) -> None:
        """标签拖动排序后，把新顺序告诉画布（iframe 的层级要跟着走）。"""
        self.canvas.js_fire("HDCanvas.reorder",
                            json.dumps(self.tabs.reorder_ids(), ensure_ascii=False))

    # ------------------------------------------------------------ 画布事件
    def _bind_event_doc(self, doc_id: str) -> Optional[Doc]:
        """画布报事件时，若报的不是当前文档就先切过去（多标签下会发生）。"""
        doc = self.doc_by_id(doc_id)
        if doc is None:
            return None
        if doc.id != self._active_id:
            self.tabs.activate(doc.id)
        return doc

    def _on_hover(self, doc_id: str, payload: str) -> None:
        doc = self.doc_by_id(doc_id)
        if doc is None or doc.id != self._active_id:
            self.canvas.hide_hover()
            return
        if not payload:
            self.canvas.hide_hover()
            return
        try:
            data = json.loads(payload)
        except ValueError:
            return
        self.canvas.show_hover(data)

    def _on_selection(self, doc_id: str, path_json: str) -> None:
        doc = self._bind_event_doc(doc_id)
        if doc is None:
            return
        doc.selected_path = _loads(path_json, None)
        self._defer(lambda: self._after_select(doc))

    def _on_edit_text(self, doc_id: str, path_json: str) -> None:
        doc = self._bind_event_doc(doc_id)
        if doc is None:
            return
        doc.selected_path = _loads(path_json, None)

        def go() -> None:
            self._after_select(doc)
            self.open_panel("text")

        self._defer(go)

    def _on_context(self, doc_id: str, path_json: str, x: int, y: int) -> None:
        doc = self._bind_event_doc(doc_id)
        if doc is None:
            return
        doc.selected_path = _loads(path_json, None)
        self.canvas.hide_hover()
        self._defer(lambda: self._after_select(doc))

        menu = QMenu(self)
        menu.addAction("编辑属性", lambda: self._ctx_cmd("el.attrs"))
        menu.addAction("细节编辑", lambda: self._ctx_cmd("el.detail"))
        menu.addAction("编辑文本", lambda: self._ctx_cmd("el.text"))
        menu.addSeparator()
        menu.addAction("选中", lambda: self._ctx_cmd("el.select"))
        menu.exec(self.canvas.mapToGlobal(QPoint(int(x), int(y))))

    def _defer(self, fn: Callable[[], None]) -> None:
        """把「要同步取 JS 值」的收尾推到下一轮事件循环。

        坑：JS 发起的槽（点击 / 右键 / 双击进编辑）里**不能**同步取值 ——
        渲染进程正卡在「回调到 Python」这一步，runJavaScript 的返回值回不来，
        于是 describe() 拿到空串，状态栏就永远显示「未选中元素」。
        推到下一轮事件循环，渲染进程已经交还控制权，取值恢复正常。
        """
        QTimer.singleShot(0, fn)

    def _ctx_cmd(self, cmd: str) -> None:
        doc = self.active_doc()
        if doc is None:
            return
        if cmd == "el.select":
            return
        self.open_panel({"el.attrs": "attrs", "el.detail": "detail",
                         "el.text": "text"}[cmd])

    def _after_select(self, doc: Doc) -> None:
        self.sync_chrome()
        if doc.selected_path is None:
            return
        if self.panel.current_name == "attrs" and not self.panel.dirty:
            self.panel.refresh()
        tree = self.panel.registry.get("tree")
        if self.panel.current_name == "tree" and tree is not None:
            tree.highlight(doc.selected_path)
        detail = self.panel.registry.get("detail")
        if self.panel.current_name == "detail" and detail is not None:
            # 页面是在「还没选中表格」时建的（model 为空）→ 现在选中了表格，
            # 这一页已经过期：不重建的话细节编辑一直停在「先选中一个表格」，
            # 顺带让 Ctrl+E / Ctrl+Alt+Q 这些快捷开 DE 的命令全部失效
            # （面板自己没有表格模型 = 返回 False = 用户看到「按了没反应」）。
            if getattr(detail, "model", None) is None \
                    and self.canvas.table_find(doc, doc.selected_path) is not None:
                self.refresh_panel()
            else:
                detail.sync_from_doc(doc)

    # ==================================================================
    # 状态
    # ==================================================================
    def sync_chrome(self) -> None:
        doc = self.active_doc()
        self.canvas.js_fire("HDCanvas.welcome", doc is not None)
        self.tabs._render()

        if doc is None:
            self.st_name.setText("未打开文件")
            self.st_sel.setText("未选中元素")
            self.st_hist.setText("")
        else:
            self.st_name.setText(doc.label)
            desc = self.canvas.describe(doc) if doc.selected_path else ""
            self.st_sel.setText("选中 " + desc if desc else "未选中元素")
            h = doc.history
            total = max(0, h.size() - 1)
            tail = "" if h.can_undo() else " · 起点"
            self.st_hist.setText("历史 %d/%d%s" % (h.index, total, tail))
        self._sync_actions()

    def commit_dom(self, label: str = "编辑") -> bool:
        """面板改完 DOM 后的统一入口：序列化 → 进历史 → 刷新状态。"""
        doc = self.active_doc()
        if doc is None:
            return False
        changed = doc.commit_from_dom(self.canvas.serialize, label)
        self.canvas.hide_hover()
        self.sync_chrome()
        if self.panel.current_name == "tree":
            # 走 refresh_panel（尊重 busy / live_refresh）—— 树面板现在带
            # SBF 编辑态（live_refresh=False），直接 refresh() 会把整个
            # SBFHost 连控件一起销毁，写一笔就把下格区关掉
            self.refresh_panel()
        return changed

    def select_path(self, path) -> None:
        doc = self.active_doc()
        if doc is None:
            return
        doc.selected_path = list(path) if path else None
        self.canvas.select(doc, doc.selected_path)
        self._after_select(doc)
        if doc.selected_path is None:
            self.sync_chrome()

    # ------------------------------------------------------------ 快捷键设置
    def _load_shortcut_settings(self) -> None:
        """启动时从配置恢复：用户改过的快捷键 + 导航方向键。"""
        overrides = self.store.get(SETTINGS_KEY_SHORTCUTS, {}) or {}
        if not isinstance(overrides, dict):
            overrides = {}
        set_overrides({str(k): list(v or []) for k, v in overrides.items()})
        nav = self.store.get(SETTINGS_KEY_NAV, None)
        if isinstance(nav, dict) and any(str(nav.get(d) or "") for d in NAV_DIRECTIONS):
            set_nav_keys({d: str(nav.get(d) or "") for d in NAV_DIRECTIONS})
        else:
            reset_nav_keys()

    def _persist_shortcuts(self) -> None:
        """把「与默认不同的键位」写进配置（局部键也算）。

        只存差值：以后默认表改了，没被用户动过的命令自动跟上新默认。
        导航键单独存（它不走 cmd→keys 那张表，是按方向存的）。
        """
        cur, dft = current_keys(), default_keys()
        diff = {c: v for c, v in cur.items()
                if not c.startswith("nav.") and v != dft.get(c)}
        self.store.set(SETTINGS_KEY_SHORTCUTS, diff)
        self.store.set(SETTINGS_KEY_NAV, nav_keys())
        self.store.sync()

    def nav_specs(self):
        """当前导航键的 KeySpec（事件过滤器每次按键都来取 —— 改键立刻生效）。"""
        return HT_nav_specs()

    def set_nav_keys(self, mapping) -> None:
        """直接设导航方向键（快捷键设置对话框用：四个方向随便填）。"""
        set_nav_keys({d: str((mapping or {}).get(d) or "") for d in NAV_DIRECTIONS})
        self._persist_shortcuts()

    def apply_shortcuts(self, overrides: dict,
                        nav: Optional[dict] = None) -> bool:
        """设置对话框「确定」：整体换掉键位并**立刻生效**（不用重启）。

        四件事：① 重算内容层活表；② 存差值；③ 总线上重新绑定 + 重装窗口
        快捷键 + 刷菜单加速键；④ 重建当前面板 —— 局部键（控件级）是控件
        建的时候装的，重建一次就带上新键了。

        `nav` 的三种语义：
          · 一个方向→记号 的字典 → 用户逐个改了导航键
          · `None` → **没带导航信息 = 导航回到默认**（「清空覆盖 → 全部
            回到默认」那条路；设置对话框永远会带 nav，所以只有程序化调用
            会走到这里）
          · `{}` → 和 None 同义（四个方向都空 = 没有自定义）
        """
        set_overrides(overrides or {})
        navd = {d: str((nav or {}).get(d) or "") for d in NAV_DIRECTIONS}
        if any(navd.values()):
            set_nav_keys(navd)
        else:
            reset_nav_keys()
        self._persist_shortcuts()
        self._rebind_all()
        return True

    def _rebind_all(self) -> None:
        """把活表重新推给总线 / 菜单 / 当前面板（改键后唯一的重装点）。"""
        for name in self.bus.names():
            if name.startswith("nav."):
                continue         # 导航键不走总线（归事件过滤器），单独设
            self.bus.bind(name, keys_of(name))
        self.bus.install(self)
        self._sync_menu_accels()
        if self.panel.current_name:
            self.panel.refresh()

    def reset_shortcuts(self) -> None:
        """「常规代码 › 恢复默认快捷键」：把全部键位退回初始设置。"""
        set_overrides({})
        reset_nav_keys()
        self._persist_shortcuts()
        self._rebind_all()
        self.toast("快捷键已恢复默认（含导航键与 SBF 内专用键）")

    def choose_shortcuts(self) -> None:
        """「常规代码 › 快捷键设置」：一张表改所有键位（含导航键）。

        无头测试可换 `shortcut_hook`（收 overrides/nav 两个字典）。
        """
        if self.shortcut_hook is not None:
            got = self.shortcut_hook() or {}
            self.apply_shortcuts(got.get("overrides") or {}, got.get("nav"))
            return
        dlg = ShortcutDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.apply_shortcuts(dlg.overrides(), dlg.nav_keys())
            self.toast("快捷键已更新（%d 条改动）" % dlg.changed_count())

    # ------------------------------------------------------------ Shift+方向键
    def nav_move(self, direction: str) -> None:
        """Shift+方向键在元素间移动「选中」（不动 DOM，只动蓝框）。

        ↑↓ 在**同级**之间走（到头绕圈）；← 走到父元素；→ 走到第一个子元素。
        树取一次 canvas.tree()，路径全是 `children` 下标，纯算术就能算。
        """
        doc = self.active_doc()
        import os as _os
        if _os.environ.get("HD_NAV_DEBUG"):
            print("[nav_move] dir=%s doc=%s sel=%s" % (
                direction, doc.label if doc else None,
                doc.selected_path if doc else None), flush=True)
        if doc is None:
            return
        if not doc.selected_path:
            self.toast("先在编辑区选中一个元素，再用导航键移动（常规代码 › 快捷键设置）", "warn")
            return
        tree = self.canvas.tree(doc) or []
        # 展平：路径 → 节点；每个节点的同级列表 = 它父节点的 kids 路径
        by_path: Dict[tuple, dict] = {}
        siblings: Dict[tuple, list] = {}

        def flat(nodes) -> None:
            top: list = []
            for node in nodes or []:
                path = tuple(node.get("path") or [])
                if not path:
                    continue
                by_path[path] = node
                top.append(path)
                kids = [tuple(k.get("path") or []) for k in (node.get("kids") or [])]
                for kp in kids:
                    siblings[kp] = kids
                flat(node.get("kids"))
            if top:
                for tp in top:
                    siblings.setdefault(tp, top)

        flat(tree)
        sel = tuple(doc.selected_path)
        if sel not in by_path:
            return                                  # 选中的不在树里（文本节点？）
        nxt: Optional[tuple] = None
        if direction in ("up", "down"):
            sib = siblings.get(sel) or [sel]
            idx = sib.index(sel) if sel in sib else 0
            # 到头绕圈：↑ 在第一个 → 跳到最后一个；↓ 在最后一个 → 跳回第一个
            step = -1 if direction == "up" else 1
            nxt = sib[(idx + step) % len(sib)]
        elif direction == "left":
            if len(sel) > 1:
                nxt = sel[:-1]                      # 父元素（顶层元素没有树内的爹）
        elif direction == "right":
            node = by_path[sel]
            kids = [tuple(k.get("path") or []) for k in (node.get("kids") or [])]
            if kids:
                nxt = kids[0]                       # 第一个子元素
        if nxt and nxt != sel:
            self.select_path(list(nxt))

    def toast(self, message: str, level: str = "info") -> None:
        self.toasts.append({"message": message, "level": level})
        self.toast_label.setText(("⚠ %s" % message) if level == "warn" else message)
        self.toast_label.setProperty("level", level)
        self.toast_label.style().unpolish(self.toast_label)
        self.toast_label.style().polish(self.toast_label)
        self.toast_label.adjustSize()
        self._place_toast()
        self.toast_label.setVisible(True)
        self.toast_label.raise_()
        self._toast_timer.start(3200)

    def _hide_toast(self) -> None:
        self.toast_label.setVisible(False)

    def _place_toast(self) -> None:
        if self.toast_label.parent() is None:
            return
        x = 16
        y = self.height() - self.toast_label.height() - self.statusBar().height() - 15
        self.toast_label.move(x, y)

    def resizeEvent(self, ev):                                        # noqa: N802
        super().resizeEvent(ev)
        self._place_toast()

    # ==================================================================
    # 右栏宽度（每种面板各记一份）
    # ==================================================================
    def _apply_panel_width(self) -> None:
        pct = self.panel.width_percent()
        total = max(1, self.splitter.width())
        right = int(total * pct / 100.0)
        self.splitter.setSizes([total - right, right])

    def _on_splitter_moved(self, _pos: int, _index: int) -> None:
        if self.panel.current_name is None:
            return
        total = max(1, self.splitter.width())
        sizes = self.splitter.sizes()
        if len(sizes) < 2:
            return
        pct = util.clamp(sizes[1] / total * 100.0, 20.0, 80.0)
        self.panel.save_width(pct)

    def close_panel(self) -> None:
        self.panel.close()

    def _on_panel_closed(self, _name: str = "") -> None:
        """右栏真的收起来：藏起来，并把宽度还给编辑区。

        光 `setVisible(False)` 在 QSplitter 里会留下一条窄缝（尺寸还记着上次
        的比例），所以顺手把尺寸归零；下次 open_panel 会按记下来的宽度恢复。
        """
        self.panel.setVisible(False)
        total = max(1, self.splitter.width())
        self.splitter.setSizes([total, 0])

    # ==================================================================
    # 命令分发
    # ==================================================================
    def cmd(self, cmd: str) -> None:
        # SBF 侧块功能：全部走命令总线 —— 加一种 SBF / 换一个键都不用
        # 动这个 switch（也不会出现「菜单有、cmd 里忘了写」这种漏接）
        if cmd.startswith("sbf."):
            if not self.bus.run(cmd):
                self.toast("未知命令：%s" % cmd, "warn")
            return

        doc = self.active_doc()
        if cmd in NEED_DOC and doc is None:
            self.toast("先打开一个文件", "warn")
            return

        # ---- 文件 ----
        if cmd == "file.open":
            self._file_open()
        elif cmd == "file.new":
            self.new_doc()
        elif cmd == "file.save":
            self.file_save(doc)
        elif cmd == "file.saveAs":
            self.file_save_as(doc)

        # ---- 标签 ----
        elif cmd == "tab.close":
            self.tabs.close(self.tabs.active_id)
        elif cmd == "tab.closeAll":
            self.tabs.close_all()
        elif cmd == "tab.refresh":
            self.canvas.reload(doc)
            self.toast("已重新加载 " + doc.label)

        # ---- 编辑 ----
        elif cmd == "edit.undo":
            self._do_undo()
        elif cmd == "edit.redo":
            self._do_redo()
        elif cmd == "edit.attrs":
            if not doc.selected_path:
                self.toast("先在编辑区选中一个元素", "warn")
                return
            self.open_panel("attrs")
        elif cmd == "edit.text":
            if not doc.selected_path:
                self.toast("先在编辑区选中一个元素", "warn")
                return
            self.open_panel("text")
        elif cmd == "edit.detail":
            self.open_panel("detail")
        elif cmd == "edit.setCode":
            if not doc.selected_path:
                self.toast("先在编辑区选中一个元素", "warn")
                return
            self.open_panel("setCode")
        elif cmd == "edit.addInside":
            self.add_element("inside")
        elif cmd == "edit.addBefore":
            self.add_element("before")
        elif cmd == "edit.addAfter":
            self.add_element("after")
        elif cmd == "edit.delete":
            self.delete_selected()
        elif cmd == "edit.clearHistory":
            doc.clear_history()
            self.toast("当前文件的历史记录已清除")
            self.sync_chrome()

        # ---- 常规代码 ----
        elif cmd == "code.css":
            self.open_panel("css")
        elif cmd == "code.js":
            self.open_panel("js")
        elif cmd == "code.preview":
            self.open_panel("preview")
        elif cmd == "code.editCode":
            self.open_panel("code")
        elif cmd == "code.tree":
            self.open_panel("tree")
        elif cmd == "code.head":
            self.open_panel("head")
        elif cmd == "code.export":
            self.export_object()
        elif cmd == "code.shortcuts":
            self.choose_shortcuts()
        elif cmd == "code.resetShortcuts":
            self.reset_shortcuts()

        # ---- 帮助 ----
        elif cmd.startswith("help."):
            self.open_panel("help", section=cmd.split(".", 1)[1])

        else:
            self.toast("未知命令：%s" % cmd, "warn")

    # ------------------------------------------------------------ 文件
    def ask_open_path(self) -> Optional[str]:
        if self.open_path_hook is not None:
            return self.open_path_hook()
        path, _ = QFileDialog.getOpenFileName(
            self, "打开 HTML 文件", self.store.get("lastOpenDir", "") or "",
            "HTML 文件 (*.html *.htm);;所有文件 (*)")
        return path or None

    def ask_save_path(self, doc: Doc) -> Optional[str]:
        if self.save_path_hook is not None:
            return self.save_path_hook(doc)
        start = doc.disk_path or os.path.join(
            self.store.get("lastOpenDir", "") or os.path.expanduser("~"), doc.label)
        path, _ = QFileDialog.getSaveFileName(
            self, "另存为", start, "HTML 文件 (*.html *.htm);;所有文件 (*)")
        if path and not path.lower().endswith((".html", ".htm")):
            path += ".html"
        return path or None

    def ask_export_path(self, doc: Doc) -> Optional[str]:
        if self.export_path_hook is not None:
            return self.export_path_hook(doc)
        start = os.path.join(
            self.store.get("lastOpenDir", "") or os.path.expanduser("~"),
            doc.name + ".json")
        path, _ = QFileDialog.getSaveFileName(
            self, "导出对象（JSON）", start, "JSON 文件 (*.json);;所有文件 (*)")
        if path and not path.lower().endswith(".json"):
            path += ".json"
        return path or None

    def ask_confirm(self, title: str, text: str) -> bool:
        if self.confirm_hook is not None:
            return bool(self.confirm_hook(title, text))
        ans = QMessageBox.question(
            self, title, text,
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes)
        return ans == QMessageBox.StandardButton.Yes

    def ask_color(self, label: str, current: str = "#2f6fed") -> Optional[str]:
        if self.color_hook is not None:
            return self.color_hook(label, current)
        from PySide6.QtGui import QColor
        col = QColorDialog.getColor(QColor(current), self, label)
        return col.name() if col.isValid() else None

    def _file_open(self) -> None:
        path = self.ask_open_path()
        if not path:
            return
        self.store.set("lastOpenDir", os.path.dirname(path))
        self.open_path(path)

    def file_save(self, doc: Optional[Doc] = None) -> bool:
        doc = doc or self.active_doc()
        if doc is None:
            return False
        if not doc.disk_path:
            return self.file_save_as(doc)
        return self._write_doc(doc, doc.disk_path)

    def file_save_as(self, doc: Optional[Doc] = None) -> bool:
        doc = doc or self.active_doc()
        if doc is None:
            return False
        path = self.ask_save_path(doc)
        if not path:
            return False
        self.store.set("lastOpenDir", os.path.dirname(path))
        return self._write_doc(doc, path)

    def _write_doc(self, doc: Doc, path: str) -> bool:
        html = doc.html
        try:
            n = util.write_text(path, html)
        except OSError as exc:
            self.toast("保存失败：%s" % exc, "warn")
            return False
        doc.disk_path = path
        doc.file_name = os.path.basename(path)
        base = doc.file_name
        for ext in (".html", ".htm"):
            if base.lower().endswith(ext):
                base = base[: -len(ext)]
                break
        doc.name = base
        self.tabs._render()
        self.sync_chrome()
        self.toast("已保存到磁盘：%s（%s）" % (path, util.fmt_bytes(n)))
        return True

    def export_object(self) -> None:
        doc = self.active_doc()
        if doc is None:
            return
        raw = self.canvas.export_json(doc)
        try:
            data = json.loads(raw)
        except ValueError:
            self.toast("文档还没就绪，稍等一下再导出", "warn")
            return
        if data is None:
            self.toast("文档还没就绪，稍等一下再导出", "warn")
            return
        path = self.ask_export_path(doc)
        if not path:
            return
        self.store.set("lastOpenDir", os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        self.toast("已导出 JSON 对象：" + os.path.basename(path))

    # ------------------------------------------------------------ 编辑
    def _do_undo(self) -> None:
        doc = self.active_doc()
        if doc is None:
            return
        r = doc.undo()
        if not r:
            self.toast("没有可撤销的操作")
            return
        self.canvas.set_html(doc)
        self.sync_chrome()
        self.toast("已撤销：" + str(r[1] or ""))

    def _do_redo(self) -> None:
        doc = self.active_doc()
        if doc is None:
            return
        r = doc.redo()
        if not r:
            self.toast("没有可重做的操作")
            return
        self.canvas.set_html(doc)
        self.sync_chrome()
        self.toast("已重做：" + str(r[1] or ""))

    def add_element(self, mode: str) -> None:
        doc = self.active_doc()
        if doc is None:
            return
        if not doc.selected_path:
            self.toast("先选中一个元素，再添加", "warn")
            return
        mode_text = {"inside": "添加到内部", "before": "添加到前方",
                     "after": "添加到后方"}[mode]
        dlg = ElementPicker(mode_text, self.canvas.describe(doc), self)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.chosen:
            return
        res = self.canvas.insert_html(doc, mode, dlg.chosen)
        self.commit_dom("添加元素")
        path = (res or {}).get("path")
        if path:
            self.select_path(path)
            self.open_panel("attrs")

    def delete_selected(self) -> None:
        doc = self.active_doc()
        if doc is None:
            return
        if not doc.selected_path:
            self.toast("先选中一个元素", "warn")
            return
        kids = self.canvas.child_count(doc)
        label = self.canvas.describe(doc)
        if kids > 0:
            if not self.ask_confirm(
                    "删除元素",
                    "「%s」内部还有 %d 个子元素，一并删除？" % (label, kids)):
                return
        self.canvas.delete_el(doc)
        self.canvas.clear_selection(doc)
        doc.selected_path = None
        self.commit_dom("删除元素")
        self.sync_chrome()
        self.toast("已删除 " + label)

    # ==================================================================
    # 拖放
    # ==================================================================
    def dragEnterEvent(self, ev):                                     # noqa: N802
        if ev.mimeData().hasUrls():
            for url in ev.mimeData().urls():
                if url.isLocalFile() and url.toLocalFile().lower().endswith((".html", ".htm")):
                    ev.acceptProposedAction()
                    return
        ev.ignore()

    def dragMoveEvent(self, ev):                                      # noqa: N802
        self.dragEnterEvent(ev)

    def dropEvent(self, ev):                                          # noqa: N802
        for url in ev.mimeData().urls():
            if url.isLocalFile():
                self.open_path(url.toLocalFile())
                break
        ev.acceptProposedAction()


# ======================================================================
# 快捷键设置对话框（常规代码 › 快捷键设置）
# ======================================================================
class ShortcutDialog(QDialog):
    """一张表改掉所有键位（含导航四方向 + SBF 内专用键）。

    行 = 一条命令；「写法」列用紧凑记号（content/keys.py 的规矩），
    多个备用键用 ``|`` 隔开。导航那四行排在最后 —— 想换导航键就直接改那四行
    （2026-10-01 起不再有单独的「导航方案」对话框）。

    · 认不出的写法 / 装不上的写法（组合键 ``Enterr``、单按修饰键 ``Lctrl``）/
      两个窗口命令撞同一个键 → 那格标红，且「确定」按不下去
      （宁可拦住，也别造出「按了没反应」的歧义键）；
    · 「恢复初始设置」把整张表（含导航键）退回默认 —— 只动这份配置，不碰文档；
    · 顶部「按键写法说明…」弹出全量按键表（所有能写的键都列在里面）。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("快捷键设置")
        self.resize(780, 640)
        self._cmds: List[str] = []          # 行号 → 命令名（nav.* 也在里面）

        box = QVBoxLayout(self)
        head = QHBoxLayout()
        hint = QLabel(notation_help(), self)
        hint.setObjectName("dlgHint")
        hint.setWordWrap(True)
        head.addWidget(hint, 1)
        self.keys_btn = QToolButton(self)
        self.keys_btn.setObjectName("scKeys")
        self.keys_btn.setText("按键写法说明…")
        self.keys_btn.setToolTip("所有能写的键（修饰键 / 分隔符 / 普通键 / 具名键 / 小键盘 / 多媒体键）")
        self.keys_btn.clicked.connect(self.show_keys)
        head.addWidget(self.keys_btn, 0, Qt.AlignmentFlag.AlignTop)
        box.addLayout(head)

        self.table = QTableWidget(self)
        self.table.setObjectName("scTable")
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(
            ["分组", "命令", "写法（多个键用 | 隔开）"])
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(2, 250)
        box.addWidget(self.table, 1)

        self.status = QLabel("", self)
        self.status.setObjectName("dlgHint")
        self.status.setWordWrap(True)
        box.addWidget(self.status)

        buttons = QDialogButtonBox(self)
        self.ok_btn = buttons.addButton("确定", QDialogButtonBox.ButtonRole.AcceptRole)
        cancel = buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        reset = buttons.addButton("恢复初始设置",
                                  QDialogButtonBox.ButtonRole.ResetRole)
        self.ok_btn.setObjectName("scOk")
        cancel.setObjectName("scCancel")
        reset.setObjectName("scReset")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.clicked.connect(self._on_clicked)
        box.addWidget(buttons)

        self._fill()
        self.table.itemChanged.connect(lambda _it: self._validate())

    # ---- 按键说明 ----------------------------------------------------
    def key_help_dialog(self) -> QDialog:
        """按键写法说明对话框（只建不 exec —— 无头测试直接拿它看内容）。"""
        dlg = QDialog(self)
        dlg.setObjectName("scKeysDialog")
        dlg.setWindowTitle("按键写法说明")
        dlg.resize(680, 620)
        lay = QVBoxLayout(dlg)
        view = QTextBrowser(dlg)
        view.setObjectName("scKeysView")
        view.setHtml(key_table_html())
        lay.addWidget(view, 1)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, dlg)
        btns.button(QDialogButtonBox.StandardButton.Close).setText("知道了")
        btns.rejected.connect(dlg.reject)
        btns.accepted.connect(dlg.accept)
        lay.addWidget(btns)
        return dlg

    def show_keys(self) -> None:
        """弹出全量按键写法表（所有能写的键都在里面）。"""
        dlg = self.key_help_dialog()
        self._keys_dialog = dlg
        dlg.exec()

    # ---- 建表 --------------------------------------------------------
    def _fill(self) -> None:
        cur = current_keys()
        rows: List[tuple] = []
        seen = set()
        for row in DEFAULT_SHORTCUTS:
            cmd = str(row["cmd"])
            if cmd.startswith("nav.") or cmd in seen:
                continue
            seen.add(cmd)
            rows.append((str(GROUP_LABELS.get(cmd.split(".")[0], cmd.split(".")[0])),
                         str(row.get("label") or cmd), cmd, cur.get(cmd) or []))
        nav = nav_keys()
        for d in NAV_DIRECTIONS:
            label = "元素导航"
            desc = "导航：%s（%s）" % (NAV_DIR_LABELS.get(d, d), d)
            rows.append((label, desc, "nav." + d, nav.get(d) or []))

        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        for i, (group, desc, cmd, values) in enumerate(rows):
            self._cmds.append(cmd)
            g = QTableWidgetItem(group)
            g.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(i, 0, g)
            d = QTableWidgetItem(desc)
            d.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(i, 1, d)
            cell = QTableWidgetItem(KEYS.join_multi(values))
            cell.setData(Qt.ItemDataRole.UserRole, cmd)
            self.table.setItem(i, 2, cell)
        self.table.blockSignals(False)
        self._validate()

    # ---- 收集 --------------------------------------------------------
    def _cell(self, row: int) -> str:
        item = self.table.item(row, 2)
        return item.text().strip() if item is not None else ""

    def overrides(self) -> Dict[str, List[str]]:
        """窗口命令的键位：{cmd: [紧凑记号, ...]}（含 sbfkey.* 局部键）。"""
        out: Dict[str, List[str]] = {}
        for i, cmd in enumerate(self._cmds):
            if cmd.startswith("nav."):
                continue
            out[cmd] = [s.code() for s in KEYS.parse_multi(self._cell(i))]
        return out

    def nav_keys(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for i, cmd in enumerate(self._cmds):
            if not cmd.startswith("nav."):
                continue
            specs = KEYS.parse_multi(self._cell(i))
            out[cmd.split(".", 1)[1]] = specs[0].code() if specs else ""
        return out

    @staticmethod
    def _split(text: str) -> List[str]:
        """多键文本 → 写法列表（分隔符是 ``|``；逗号是普通键，不参与切分）。"""
        return KEYS.split_multi(text)

    def changed_count(self) -> int:
        """跟默认值比，改了几条（弹提示用）。"""
        cur, dft = self.overrides(), default_keys()
        n = sum(1 for c, v in cur.items() if v != dft.get(c))
        n += sum(1 for d, v in self.nav_keys().items()
                 if [v] != [KEYS.normalize(DEFAULT_NAV_KEYS.get(d, ""))])
        return n

    # ---- 校验 --------------------------------------------------------
    def _validate(self) -> bool:
        """认不出 / 装不上 / 撞键 → 标红 + 停用「确定」。返回是否全绿。"""
        problems: List[str] = []
        used: Dict[str, str] = {}
        bad_rows = set()
        for i, cmd in enumerate(self._cmds):
            raw = self._split(self._cell(i))
            specs = []
            for piece in raw:
                spec = KEYS.parse(piece)
                if spec is None:
                    bad_rows.add(i)
                    problems.append("第 %d 行「%s」认不出：%s" % (i + 1, cmd, piece))
                    continue
                if not spec.installable():
                    bad_rows.add(i)
                    problems.append(
                        "%s 的 %s 装不上：Qt 只支持「修饰键 + 一个主键」，"
                        "组合键 / 单按修饰键不能用" % (cmd, spec.code()))
                specs.append(spec)
            if cmd.startswith("nav."):
                continue                    # 导航键归事件过滤器，不算窗口撞键
            for spec in specs:
                other = used.get(spec.code())
                if other is not None and other != cmd:
                    bad_rows.add(i)
                    problems.append("%s 的 %s 与 %s 撞键"
                                    % (cmd, spec.code(), other))
                else:
                    used[spec.code()] = cmd
        for i in range(self.table.rowCount()):
            item = self.table.item(i, 2)
            if item is None:
                continue
            item.setForeground(Qt.GlobalColor.red if i in bad_rows else
                               self.palette().text())
        self.ok_btn.setEnabled(not problems)
        self.status.setText("；".join(problems[:3]) if problems
                            else "写法都对，没有撞键，也都装得上。")
        return not problems

    # ---- 按钮 --------------------------------------------------------
    def _on_clicked(self, button) -> None:
        if button.objectName() != "scReset":
            return
        self.reset_table()

    def reset_table(self) -> None:
        """把整张表（含导航四行）退回初始设置。"""
        dft = default_keys()
        self.table.blockSignals(True)
        for i, cmd in enumerate(self._cmds):
            if cmd.startswith("nav."):
                values = [DEFAULT_NAV_KEYS.get(cmd.split(".", 1)[1], "")]
            else:
                values = list(dft.get(cmd) or [])
            item = self.table.item(i, 2)
            if item is not None:
                item.setText(KEYS.join_multi([v for v in values if v]))
        self.table.blockSignals(False)
        self._validate()


# ======================================================================
# 添加元素对话框
# ======================================================================
class ElementPicker(QDialog):
    """「添加在内部 / 前方 / 后方」的选取对话框。

    HTML 版是个动画弹出的浮层；这里用真正的 QDialog —— 可以搜、可以键盘选，
    也是原生模态。
    """

    def __init__(self, mode_text: str, base_label: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(mode_text)
        self.resize(460, 520)
        self.chosen: Optional[str] = None

        box = QVBoxLayout(self)
        hint = QLabel("%s：基准元素 %s" % (mode_text, base_label), self)
        hint.setObjectName("dlgHint")
        hint.setWordWrap(True)
        box.addWidget(hint)

        self.search = QLineEdit(self)
        self.search.setPlaceholderText("搜索元素…")
        box.addWidget(self.search)

        self.list = QListWidget(self)
        self.list.setObjectName("pickList")
        box.addWidget(self.list, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("插入")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        box.addWidget(buttons)

        self._items = EL.ELEMENT_LIB
        self.search.textChanged.connect(self._paint)
        self.list.itemDoubleClicked.connect(lambda _i: self._accept())
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        self._paint("")
        self.search.setFocus()

    def _paint(self, query: str) -> None:
        self.list.clear()
        q = (query or "").strip().lower()
        last_group = None
        for it in self._items:
            if q and q not in it["label"].lower() and q not in it["tag"].lower():
                continue
            if not q and it["group"] != last_group:
                last_group = it["group"]
                head = QListWidgetItem(it["group"])
                head.setFlags(Qt.ItemFlag.NoItemFlags)
                head.setData(Qt.ItemDataRole.UserRole, None)
                self.list.addItem(head)
            row = QListWidgetItem("%s    <%s>" % (it["label"], it["tag"]))
            row.setData(Qt.ItemDataRole.UserRole, it["html"])
            row.setToolTip(it["html"])
            self.list.addItem(row)
        # 光标落到第一个可选行，回车即可插入
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole):
                self.list.setCurrentRow(i)
                break

    def _accept(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        html = item.data(Qt.ItemDataRole.UserRole)
        if not html:
            return
        self.chosen = html
        self.accept()
