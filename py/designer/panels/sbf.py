# -*- coding: utf-8 -*-
"""侧块功能（SBF, Side-Block-Function）容器 —— 右栏面板的「下格区」。

元素树「右键看属性」、细节编辑「右键格子开文本编辑器」是同一套交互的两个
实例：面板下半部拉出一块功能格。统一由 **SBFHost**（展示区）+ **SBFManager**
（总管）管。规矩（2026-10-01 与用户定稿，2026-10-01 二次修订）：

**目标 ≠ 发起者（这两件事必须彻底分家）**

  · **目标** = `open(key=…)` 里的 `key` —— 「这次要开/要操作的是哪个 SBF」。
    命令打出去以后，**动作永远只落在目标身上**：显示位置给的是它、管理器里
    新建/更新的是它、✕ 关的也是它。
  · **发起者** = `origin` —— 「这条命令是谁发的」，**只影响摆位**，永远不
    参与「操作谁」。以前总管会在没给 origin 时从**当前焦点控件**反推发起者
   （`origin_from_focus()`），于是一条外部命令（快捷键 / 主编辑器 / 工具栏）
    只要焦点刚好落在某个 SBF 里，就被当成「那个 SBF 发起的」——用户报的
    「把发起者当成了目标」就是这个。**现在没有这层猜测了**：谁发的由调用方
    显式声明（SBF 内的按钮报来源 key；其余入口一律 `origin=None` = 外部）。

  · 显示方式由总管按「发起者是谁」判定（发起方只报来源，不报策略）：

      发起者                                → 显示
      ─────────────────────────────────────────────────────────────
      外部（主编辑器 / 工具篮 TB / 快捷键 / 菜单勾选）→ **覆盖**：新的独占
                                              显示位，原来显示着的全变
                                              「不可见」（还开着、内容不丢）
      某个开着的 SBF 内部互跳                → **双开**：来源在上、新开的在下
      「双开」按钮 / SBF › 双开              → 显式两半（最后打开的两个）

  · SBF 可以**无限个**同时开着（不再限 2 个）—— 顶栏的「管理条」和页头
    「SBF」菜单都能看到、管理；
  · 但**显示**最多 2 个：单显 = 1 个占满，双开 = 2 个上下各半；
  · **每个 SBF 都带两个按钮**（管理条上的那一块、以及它在显示位上的块头）：

      −  最小化：移出显示位，**SBF 还开着**（管理器里还在，勾回来就回前台）
      ✕  彻底关闭：先落盘（on_commit）再摘掉，管理器里也消失

  · 关掉正在显示的那个 → 回到上次打开的；全部关光才收起下格区。
  · 关闭**不销毁**控件 —— 控件是面板建的、面板还要复用。

面板侧用法：把 host 放进自己的外层 splitter 下格；host.zone_changed 通知
「下格区出现/消失」，面板据此调 splitter 比例（约定：出现 = 对半开）。
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import alive

#: 显示上限（开着的个数不设限 —— 菜单里全列出来管理）
MAX_SHOW = 2

#: 挂在 SBF 内容控件上的动态属性名（值 = 它的 key）——
#: 认「这条命令是谁发的」时沿焦点控件的 parent 链找它。
ATTR_SBF_KEY = "sbfKey"

#: 类型码注册表：kind → {"label": 中文说明, "cmd": 快捷打开命令名, "hint": 一行用法}
#: 加一种 SBF = 在这里登记一次 + 面板侧注册一个 builder，菜单说明行和
#: 快捷命令自动带上，不用再改 shell / 菜单代码。
KINDS: Dict[str, dict] = {}

#: 类型码 → 中文说明（兼容旧引用；register_kind 会往这里写）
KIND_LABELS: Dict[str, str] = {}


def register_kind(kind: str, label: str, cmd: str = "", hint: str = "") -> None:
    """登记一种 SBF 类型（DE / AE / TE …）。"""
    KINDS[kind] = {"label": label, "cmd": cmd, "hint": hint}
    KIND_LABELS[kind] = label


def kind_label(kind: str) -> str:
    return KIND_LABELS.get(kind, kind or "?")


def kind_cmd(kind: str) -> str:
    """这种 SBF 的「快捷打开」命令名（没登记返回空串）。"""
    return str((KINDS.get(kind) or {}).get("cmd") or "")


def kind_legend() -> List[str]:
    """菜单 (?) 说明行用的一行行文字。"""
    out = []
    for kind, info in KINDS.items():
        out.append("%s = %s" % (kind, info.get("label", "")))
    return out


register_kind("DE", "细节编辑（表格格子文本）", cmd="sbf.quick.cellText",
              hint="在细节表里右键格子 / Ctrl+E")
register_kind("AE", "属性编辑（属性速览）", cmd="sbf.quick.attrs",
              hint="在元素树里右键节点 / 在细节表里点「格子属性」")
register_kind("TE", "文本编辑（元素文字）", cmd="sbf.quick.text",
              hint="在元素树属性里点「编辑文本」")


class _SBF:
    """一个开着的 SBF：内容控件 + 落盘回调 + 管理信息（类型/指向/预览/归属）。

    `opened_from` 记的是「上一次是谁把它叫出来的」（来源 key，空 = 外部入口）
    —— 它**只**是管理信息（菜单里标「来自 AE」、测试断言「目标没被记成发起者」），
    不参与任何动作：动作永远按 `key`（目标）走。
    """

    __slots__ = ("key", "title", "widget", "on_commit",
                 "kind", "point", "preview", "owner", "opened_from")

    def __init__(self, key: str, title: str, widget: QWidget,
                 on_commit: Optional[Callable[[], bool]] = None,
                 kind: str = "", point: str = "", preview: str = "",
                 owner: str = "", opened_from: str = ""):
        self.key = key
        self.title = title
        self.widget = widget
        self.on_commit = on_commit
        self.kind = kind
        self.point = point
        self.preview = preview
        #: 这个 SBF 是哪个面板开的（菜单里标注归属；面板重建时按它挑自己那份）
        self.owner = owner
        #: 上一次的发起者（来源 key；空 = 外部入口叫出来的）
        self.opened_from = opened_from

    def label(self) -> str:
        """菜单 / 提示用的一行摘要：`DE <h2> 论生活真美好…`。"""
        parts = []
        if self.kind:
            parts.append(self.kind)
        if self.point:
            parts.append(self.point)
        if self.preview:
            parts.append(self.preview)
        return "  ".join(parts) or self.title


class SBFHost(QWidget):
    """下格区本体：顶栏「管理条」（每个 SBF 一块 `标题 − ✕`）+ 竖向 splitter。

    splitter 里是两个**固定槽位**（slot0 = 上、slot1 = 下），SBF 控件
    按显示策略挂进槽位 —— 这样「分半」时谁上谁下由我们说了算，不用跟
    打开顺序较劲。每个槽位自带一行块头（标题 + `−` + `✕`），所以
    「最小化 / 彻底关闭」这两颗按钮在**管理条**和**显示中的块**上都有。
    """

    #: 下格区出现（True）/ 收起（False）—— 外层据此调 splitter 比例
    zone_changed = Signal(bool)
    #: 前台 SBF 换了（key；空串 = 区收起了。双开时是下面那个 = 最后选的）
    shown_changed = Signal(str)
    #: 集合或显示位有任何变化（标签 / 菜单 / 状态栏刷新听这个）
    changed = Signal()

    MAX_SHOW = MAX_SHOW    # 同时最多显示几个（类属性，方便外部读）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sbfHost")
        #: 面板侧设置：这个 host 属于哪个右栏面板（「SBF」菜单跳显用）
        self.owner_panel: str = ""
        self._sbfs: Dict[str, _SBF] = {}
        self._order: List[str] = []          # 打开顺序，旧的在前
        self._displayed: List[str] = []      # 显示中的，上→下（1 或 2 个）
        self._zone_on = False

        head = QFrame(self)
        head.setObjectName("sbfHead")
        self._bar = QHBoxLayout(head)
        self._bar.setContentsMargins(6, 4, 6, 4)
        self._bar.setSpacing(4)

        self.dual_btn = QToolButton(head)
        self.dual_btn.setObjectName("sbfDual")
        self.dual_btn.setProperty("sbfDual", True)     # QSS 认属性，不认带冒号的名
        self.dual_btn.setText("双开")
        self.dual_btn.setCheckable(True)
        self.dual_btn.setToolTip("两个 SBF 上下各半同时显示（再点恢复只显示一个）")
        self.dual_btn.clicked.connect(self.toggle_dual)
        self._bar.addWidget(self.dual_btn, 0)

        self._split = QSplitter(Qt.Orientation.Vertical, self)
        self._slot0 = self._make_slot()
        self._slot1 = self._make_slot()
        self._split.addWidget(self._slot0)
        self._split.addWidget(self._slot1)
        vb = QVBoxLayout(self)
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(0)
        vb.addWidget(head, 0)
        vb.addWidget(self._split, 1)

        self.setVisible(False)

    def _make_slot(self) -> QFrame:
        """一个显示槽：块头（标题 + `−` + `✕`）+ 正文容器。

        「最小化 / 彻底关闭」这两颗按钮就长在这里 —— 用户要的「SBF 自己显示
        两个按钮」；管理条上每个 SBF 的那一块是同一对按钮的第二处入口。
        按钮**一次连好**，点击时现取槽里此刻挂的是谁（`slot_key`），
        所以换显 / 重开都不用重连。
        """
        slot = QFrame(self._split)
        slot.setObjectName("sbfSlot")
        lay = QVBoxLayout(slot)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QFrame(slot)
        head.setObjectName("sbfSlotHead")
        hb = QHBoxLayout(head)
        hb.setContentsMargins(8, 2, 6, 2)
        hb.setSpacing(4)
        title = QLabel(head)
        title.setObjectName("sbfSlotTitle")
        hb.addWidget(title, 1)
        mini = QToolButton(head)
        mini.setObjectName("sbfMini")
        mini.setProperty("sbfMini", True)
        mini.setText("−")
        mini.setFixedWidth(22)
        mini.setToolTip("最小化：把它移出显示位（SBF 还开着，管理器里点回来）")
        kill = QToolButton(head)
        kill.setObjectName("sbfKill")
        kill.setProperty("sbfKill", True)
        kill.setText("✕")
        kill.setFixedWidth(22)
        kill.setToolTip("彻底关闭这个 SBF（先落盘）")
        hb.addWidget(mini, 0)
        hb.addWidget(kill, 0)
        head.setVisible(False)

        body = QFrame(slot)
        body.setObjectName("sbfSlotBody")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)

        lay.addWidget(head, 0)
        lay.addWidget(body, 1)

        slot.slot_head = head
        slot.slot_title = title
        slot.slot_mini = mini
        slot.slot_kill = kill
        slot.slot_body = body
        slot.slot_key = None
        mini.clicked.connect(lambda _=False, s=slot: self._slot_mini(s))
        kill.clicked.connect(lambda _=False, s=slot: self._slot_close(s))
        return slot

    def _slot_mini(self, slot) -> None:
        key = getattr(slot, "slot_key", None)
        if key:
            self.minimize(key)

    def _slot_close(self, slot) -> None:
        key = getattr(slot, "slot_key", None)
        if key:
            self.close(key)

    # ------------------------------------------------------------ 查询
    def keys(self) -> List[str]:
        """开着的 SBF，按打开顺序。"""
        return list(self._order)

    def current(self) -> Optional[str]:
        """前台（最后选中的那个显示位）；没显示任何东西 → None。"""
        return self._displayed[-1] if self._displayed else None

    def displayed(self) -> List[str]:
        """显示中的 SBF，上→下。"""
        return list(self._displayed)

    def is_dual(self) -> bool:
        return len(self._displayed) >= MAX_SHOW

    def get(self, key: str) -> Optional[QWidget]:
        s = self._sbfs.get(key)
        return s.widget if s is not None else None

    def title_of(self, key: str) -> Optional[str]:
        s = self._sbfs.get(key)
        return s.title if s is not None else None

    def meta_of(self, key: str) -> Optional[dict]:
        """菜单用的管理信息（kind / point / preview / label / owner / 来源）。"""
        s = self._sbfs.get(key)
        if s is None:
            return None
        return {"kind": s.kind, "point": s.point, "preview": s.preview,
                "label": s.label(), "title": s.title, "owner": s.owner,
                "opened_from": s.opened_from}

    def opened_from(self, key: str) -> str:
        """这个 SBF 上一次是谁叫出来的（空 = 外部入口）。"""
        s = self._sbfs.get(key)
        return s.opened_from if s is not None else ""

    def origin_of(self, key: str) -> str:
        """这次显示位里，`key` 上面挂着的是谁（来源；没有 → 空串）。"""
        d = self._displayed
        if key in d:
            i = d.index(key)
            if i > 0:
                return d[i - 1]
        return ""

    def owner_of(self, key: str) -> str:
        s = self._sbfs.get(key)
        return s.owner if s is not None else ""

    def keys_of(self, owner: str) -> List[str]:
        """某个面板开的 SBF（按打开顺序）。"""
        return [k for k in self._order if self.owner_of(k) == owner]

    def displayed_of(self, owner: str) -> List[str]:
        return [k for k in self._displayed if self.owner_of(k) == owner]

    def entries(self) -> List[dict]:
        """摊平成菜单行的数据源：一条 SBF 一行。

        菜单**只**认这个（以前是翻各面板的 _host 快照 —— 面板一重建
        就是僵尸对象，菜单显示的和实际开着的对不上，用户报的「不同步」
        就是这个）。存在 = 真开着，shown = 真显示着。
        """
        out = []
        for key in self._order:
            s = self._sbfs[key]
            out.append({
                "key": key, "kind": s.kind, "point": s.point,
                "preview": s.preview, "label": s.label(), "title": s.title,
                "owner": s.owner, "shown": key in self._displayed,
                "opened_from": s.opened_from,
            })
        return out

    def find(self, kind: str, owner: Optional[str] = None) -> Optional[str]:
        """按类型找一个开着的 SBF（快捷打开用）：先看显示中的，再看最后开的。"""
        if owner is None:
            pool = list(self._order)
        else:
            pool = self.keys_of(owner)
        for key in reversed(self._displayed):
            if key in pool and (self._sbfs[key].kind == kind):
                return key
        for key in reversed(pool):
            if self._sbfs[key].kind == kind:
                return key
        return None

    def set_title(self, key: str, title: str) -> None:
        s = self._sbfs.get(key)
        if s is not None and s.title != title:
            s.title = title
            self._sync_all()          # 管理条的块 + 槽位块头都写着标题

    # ------------------------------------------------------------ 开关
    def open(self, key: str, title: str, widget: QWidget,
             on_commit: Optional[Callable[[], bool]] = None,
             kind: str = "", point: str = "", preview: str = "",
             origin: Optional[str] = None,
             owner: str = "") -> Optional[str]:
        """打开（或切到）**目标 key** 这个 SBF，返回前台 key；失败返回 None。

        `key` = **目标**（这次要开/要操作的是谁）—— 动作只落在它身上。
        key 已开着 → 只更新信息、换显示（内容原样保留）。

        `origin` = **发起者**（只影响摆位，**不参与「操作谁」**）：
        ｜ 来源是某个**正开着的别的** SBF（带 key）→ 分半：来源在上、目标在下；
        ｜ 其余（None / 来源已关 / 来源就是自己）→ 覆盖：目标独占显示位。
        谁发的由调用方说了算 —— 外部入口（主编辑器 / 工具篮 / 快捷键 /
        菜单）一律 `None`，总管**不再**替谁猜。
        """
        if widget is None:
            return None
        if key in self._sbfs:
            s = self._sbfs[key]
            if s.widget is not widget:       # 同 key 换了控件（面板重建过）→ 换血
                self._replace_widget(key, widget)
            s.title = title
            s.on_commit = on_commit or s.on_commit
            s.kind = kind or s.kind
            s.point = point or s.point
            s.preview = preview or s.preview
            s.owner = owner or s.owner
        else:
            widget.setParent(None)           # 先摘出旧槽位再登记
            self._sbfs[key] = _SBF(key, title, widget, on_commit,
                                   kind=kind, point=point, preview=preview,
                                   owner=owner)
            self._order.append(key)

        self._focus(key, origin=origin)
        return self._displayed[-1]

    def focus(self, key: str, origin: Optional[str] = None) -> bool:
        """把**已经开着**的 key（目标）摆到显示位（不重建控件）。"""
        if key not in self._sbfs:
            return False
        self._focus(key, origin=origin)
        return True

    def _focus(self, key: str, origin: Optional[str] = None) -> None:
        """摆显示位的**唯一实现**（open / focus / reveal 共用）—— 策略就在这。

        · `key` = **目标**，它**一定**占住显示位（`assert` 守着这条）。
        · 有来源 → `[来源, 目标]`（来源在上）；来源没开着 / 就是自己 → 不认。
        · 没来源 → `[目标]`（覆盖显示位，旧的自动变「不可见」但仍开着）。
        """
        assert key in self._sbfs, "目标必须先登记：%r" % (key,)
        src = origin if (origin and origin != key
                         and origin in self._sbfs) else None
        self._displayed = [src, key] if src else [key]
        # 来源只记在「谁叫出来的」上，绝不动目标
        s = self._sbfs[key]
        if src:
            s.opened_from = src
        self._sync_all()
        self.shown_changed.emit(self._displayed[-1])

    def origin_from_focus(self) -> Optional[str]:
        """当前焦点控件挂在哪个 SBF 里？（没有 → None）

        **只读查询**，给「我现在在哪个 SBF 里」这类判断用。
        注意：**不要**拿它当目标，也不要拿它替调用方补发起者 ——
        「由焦点反推发起者」会让一条外部命令（快捷键 / 工具栏）在焦点
        恰好在某个 SBF 里时被误记成那个 SBF 发的（用户报过的坑）。
        """
        app = QApplication.instance()
        w = app.focusWidget() if app is not None else None
        hops = 0
        while w is not None and hops < 64:      # 防环
            key = w.property(ATTR_SBF_KEY)
            if key and key in self._sbfs:
                return str(key)
            w = w.parentWidget()
            hops += 1
        return None

    def switch(self, key: str) -> bool:
        """顶栏标签点击：key 独占显示（= 覆盖显示位，退出双开）。"""
        if key not in self._sbfs:
            self._sync_all()
            return False
        self._displayed = [key]
        self._sync_all()
        self.shown_changed.emit(key)
        return True

    # ---- 「SBF」菜单 / 管理条 的显示管理 ---------------------------
    def request_show(self, key: str) -> bool:
        """「SBF」菜单勾选 / 管理条点击 → **覆盖显示位**（把当前显示的换成它）。

        不是「加一个」：勾选 = 切到它，跟外部入口同义（2026-10-01 定稿）。
        想要两个同屏只有两条路 —— SBF 内互跳（自动双开）、「双开」按钮。
        """
        if key not in self._sbfs:
            return False
        if self._displayed != [key]:
            self._displayed = [key]
        self._sync_all()
        self.shown_changed.emit(key)
        return True

    def request_hide(self, key: str) -> bool:
        """菜单取消勾选 / 管理条的 `−` → 移出显示（SBF 还开着，只是不显示）。"""
        if key not in self._displayed:
            return False
        self._displayed.remove(key)
        self._sync_all()
        self.shown_changed.emit(self._displayed[-1] if self._displayed else "")
        return True

    def minimize(self, key: str) -> bool:
        """**最小化**（`−` 按钮）：收进管理器，SBF 还开着、内容不丢。

        跟 ✕（`close` = 彻底关闭，先落盘再从管理器消失）是两回事。
        """
        return self.request_hide(key)

    def close(self, key: Optional[str] = None) -> bool:
        """**彻底关闭**（✕ 按钮 / 菜单行的 ✕）：先落盘，再回「上次打开的」。

        动作只落在 `key`（目标）身上；不给 key 才退化成「关前台那个」。
        全关光 → 下格区整个收起（zone_changed(False)）。
        「回上次打开的」只在**关掉的是显示中的那个**时发生 —— 从菜单 ✕
        删一个本来就隐藏着的 SBF，不该把别的 SBF 顶上来（不可见 = 用户
        不想看，别自作主张）。
        """
        if key is None:
            key = self.current() or (self._order[-1] if self._order else None)
        if key is None or key not in self._sbfs:
            return False
        was_shown = key in self._displayed
        self._commit_and_drop(key)
        if was_shown and not self._displayed and self._order:
            self._displayed = [self._order[-1]]
        self._sync_all()
        self.shown_changed.emit(self._displayed[-1] if self._displayed else "")
        return True

    def drop(self, key: str) -> bool:
        """丢弃一个 SBF（**不落盘、不碰控件**）。

        专用在「控件已经随面板销毁」时：这时候再调 on_commit 等于伸手去摸
        已析构的 C++ 对象。用户感知是「面板重建后那个 SBF 自然消失」。
        """
        if key not in self._sbfs:
            return False
        self._commit_and_drop(key, commit=False)
        if not self._displayed and self._order:
            self._displayed = [self._order[-1]]
        self._sync_all()
        self.shown_changed.emit(self._displayed[-1] if self._displayed else "")
        return True

    def commit_owner(self, owner: str) -> int:
        """把某个面板的 SBF 未落盘内容先提交（面板重建前调），**不关**。"""
        n = 0
        for key in self.keys_of(owner):
            s = self._sbfs[key]
            try:
                if s.on_commit is not None:
                    s.on_commit()
                    n += 1
            except Exception:                                          # noqa: BLE001
                pass
        return n

    # ------------------------------------------------------------ 双开
    def toggle_dual(self) -> bool:
        if self.is_dual():
            self._displayed = self._displayed[-1:]
            self._sync_all()
            self.shown_changed.emit(self._displayed[-1])
            return False
        return self.set_dual(True)

    def set_dual(self, on: bool) -> bool:
        """双开 = 最后打开的两个同时可见（各占一半）。只剩一个时开不了。"""
        if on:
            if len(self._order) < MAX_SHOW:
                self._sync_all()
                return False
            self._displayed = self._order[-MAX_SHOW:]
        elif self._displayed:
            self._displayed = self._displayed[-1:]
        self._sync_all()
        if self._displayed:
            self.shown_changed.emit(self._displayed[-1])
        return self.is_dual()

    # ------------------------------------------------------------ 内部
    def _set_zone(self, on: bool) -> None:
        if on != self._zone_on:
            self._zone_on = on
            self.setVisible(on)
            self.zone_changed.emit(on)
        elif on:
            self.setVisible(True)

    def _replace_widget(self, key: str, widget: QWidget) -> None:
        """面板重建后控件换了血：老控件退场，新控件顶上（位置不变）。"""
        s = self._sbfs[key]
        old = s.widget
        s.widget = widget
        if alive(old):
            old.setParent(None)
            old.deleteLater()

    def _commit_and_drop(self, key: str, commit: bool = True) -> None:
        """落盘 + 摘除（不销毁，理由见 close()）。commit=False 用于死控件。"""
        s = self._sbfs.pop(key)
        self._order.remove(key)
        if commit:
            try:
                if s.on_commit is not None:
                    s.on_commit()
            except Exception:                                          # noqa: BLE001
                pass
        if alive(s.widget):
            s.widget.setParent(None)
            s.widget.setVisible(False)
        if key in self._displayed:
            self._displayed.remove(key)

    def close_all(self) -> None:
        """全部落盘关闭（菜单以后要加「全部关闭」也走这里）。"""
        for k in list(self._order):
            self._commit_and_drop(k)
        self._displayed = []
        self._sync_all()
        self.shown_changed.emit("")

    def restore_display(self, keys: List[str]) -> None:
        """面板重建恢复 SBF 后，按记录摆显示位（0 / 1 / 2 个）。

        记录里怎么写的就怎么摆 —— **空列表 = 用户当时一个都没显示**
        （下格区保持收起），别自作主张替他打开一个：恢复出来的显示位
        一变，接着的「勾选显示」就全错位（T62g 踩过）。
        """
        self._displayed = [k for k in keys if k in self._sbfs][:MAX_SHOW]
        self._sync_all()
        if self._displayed:
            self.shown_changed.emit(self._displayed[-1])

    def _sync_all(self) -> None:
        self._sync_bar()
        self._sync_body()
        self.changed.emit()          # 集合 / 显示位有变 → 菜单、状态栏刷新

    def _mount(self, slot: QFrame, key: str) -> None:
        """把**目标 key** 的控件挂进槽位的正文格，并点亮块头。

        块头上的 `−` / `✕` 按「此刻槽里是谁」动作 —— 记在 `slot.slot_key`。
        """
        s = self._sbfs.get(key)
        if s is None:
            return
        w = s.widget
        body = slot.slot_body
        slot.slot_key = key
        slot.slot_title.setText(s.title)
        slot.slot_title.setToolTip(s.label())
        slot.slot_head.setVisible(True)
        if not alive(w):
            return
        if w.parent() is not body:
            w.setParent(body)
            body.layout().addWidget(w)
        # 打标：查「焦点在哪个 SBF 里」时沿 parent 链找它
        w.setProperty(ATTR_SBF_KEY, key)
        w.setVisible(True)

    def _sync_bar(self) -> None:
        """顶栏**管理条**：每个开着的 SBF 一块 `[标题] [−] [✕]`。

        用户要的两条就在这：**后面带 x 彻底关闭**（✕ = 落盘后从管理器消失）、
        **前面一个 − 最小化**（收进管理器，SBF 还开着）。块里的标题点击 =
        切到它（覆盖显示位）。显示中的块按下去（checked）以便一眼看出谁在台前。
        布局固定是 [块…, 双开]，所以清块用 takeAt(0) 摘到 count 剩 1 为止。
        """
        while self._bar.count() > 1:
            item = self._bar.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        for key in self._order:
            s = self._sbfs[key]
            chip = QWidget(self)
            chip.setObjectName("sbfChip:%s" % key)
            h = QHBoxLayout(chip)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(2)
            tab = QToolButton(chip)
            tab.setObjectName("sbfTab:%s" % key)
            tab.setProperty("sbfTab", True)
            tab.setText(s.title)
            tab.setCheckable(True)
            tab.setChecked(key in self._displayed)
            from_ = s.opened_from
            tab.setToolTip("切到「%s」%s" % (
                s.title, "（来自 %s）" % from_ if from_ else ""))
            tab.clicked.connect(lambda _=False, k=key: self.switch(k))
            mini = QToolButton(chip)
            mini.setObjectName("sbfMini")
            mini.setProperty("sbfMini", True)
            mini.setText("−")
            mini.setFixedWidth(20)
            mini.setToolTip("最小化「%s」：收进管理器（还开着，点标题回来）" % s.title)
            mini.setEnabled(key in self._displayed)
            mini.clicked.connect(lambda _=False, k=key: self.minimize(k))
            kill = QToolButton(chip)
            kill.setObjectName("sbfKill")
            kill.setProperty("sbfKill", True)
            kill.setText("✕")
            kill.setFixedWidth(20)
            kill.setToolTip("彻底关闭「%s」（先落盘）" % s.title)
            kill.clicked.connect(lambda _=False, k=key: self.close(k))
            h.addWidget(tab, 0)
            h.addWidget(mini, 0)
            h.addWidget(kill, 0)
            self._bar.insertWidget(self._bar.count() - 1, chip)
        self.dual_btn.setEnabled(len(self._order) >= MAX_SHOW)
        self.dual_btn.setChecked(self.is_dual())

    def _sync_body(self) -> None:
        """按单显 / 双开摆正文：单显 = 上槽占满；双开 = 上下各半。

        坑：别用 `widget.isVisible()` 算 sizes —— host 自己可能整块藏着
        （父隐藏时 isVisible 恒 False）。槽位是固定的（slot0 上、slot1 下），
        摆之前把两个槽都清空，免得换显时旧控件还挂在槽里继续可见。
        """
        self._set_zone(bool(self._displayed))
        self._clear_slot(self._slot0)
        self._clear_slot(self._slot1)
        if not self._displayed:
            return
        self._mount(self._slot0, self._displayed[0])
        if len(self._displayed) >= MAX_SHOW:
            self._mount(self._slot1, self._displayed[1])
        total = max(1, sum(self._split.sizes()))
        if len(self._displayed) >= MAX_SHOW:
            self._split.setSizes([total // 2, total // 2])
        else:
            self._split.setSizes([total, 0])

    def _clear_slot(self, slot: QFrame) -> None:
        slot.slot_key = None
        slot.slot_head.setVisible(False)
        lay = slot.slot_body.layout()
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None and alive(w):
                w.setProperty(ATTR_SBF_KEY, None)   # 摘了就不算「在 SBF 里」
                w.setParent(None)
                w.setVisible(False)


class SBFManager(QObject):
    """SBF 总管：**唯一的真相源 + 唯一的创建入口 + 唯一的命令入口**。

    为什么不让面板各管各的：以前每个面板自己持一个 SBFHost，于是
    「菜单显示什么」得去翻各面板的 host 快照 —— 面板一重建快照就是
    僵尸对象，用户看到的就是「我明明关了 DE，工具篮还显示 DE」「勾了
    却什么都没发生」。现在：

      · 全窗口只有一个展示区（右栏共享的下格区），状态就在它身上；
      · 面板开 SBF 只调 `open()`（= 工厂：登记归属 + 报来源）；
      · 菜单/快捷键/状态栏只调 `command()`（= 总控：一个入口分发）；
      · `entries()` 就是菜单的唯一数据源 —— 存在 = 真开着，shown = 真显示。

    **目标 / 发起者分家**（用户 2026-10-01 报「把发起者当成了目标」之后定死）：

      · `key` 是**目标**：这次要开/要操作的是哪个 SBF —— 动作只落在它身上；
      · `origin` 是**发起者**：只决定摆位（覆盖 / 双开），**绝不**参与
        「操作谁」。谁发的由调用方**显式**声明，这里**不猜**（以前那层
        「从当前焦点反推发起者」会让外部命令在焦点恰好落在某个 SBF 里时
        被误记成那个 SBF 发的，正是这个坑）。

    数据显示方式的判断（覆盖 / 双开）**只在这里和 SBFHost._focus**：
    面板说「我开了一个 SBF」，工具篮说「我开了一个 SBF」，SBF 里的按钮
    说「我从 DE 开到 TE」—— 总管按「来源」决定摆几位、谁可见，调用方
    不需要（也不应该）自己挑策略。

    重建协议（面板重建会连自己的控件一起销毁，SBF 控件是面板造的）：

        keys = mgr.rebuild_begin("detail")     # 先落盘、记住开着哪些
        ...  面板重建，重新调 mgr.open(...) 交上新控件 ...
        mgr.rebuild_end("detail")              # 没交上来的（死控件）丢掉

    `open()` 会把 key 从 pending 里划掉，所以没被重新打开的才会被清。
    """

    #: 集合 / 显示位有变化（菜单、状态栏、测试听这个）
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._host: Optional[SBFHost] = None
        self._pending: Dict[str, set] = {}
        #: 调过的命令名（调试 / 测试用，跟 CommandBus.log 一个路子）
        self.log: List[str] = []
        #: 每条命令的 (命令, 目标, 发起者) —— 断言「动作落在目标身上」用
        self.trace: List[tuple] = []

    # ------------------------------------------------------------ 视图
    def attach(self, host: SBFHost) -> None:
        """绑定唯一的展示区。"""
        self._host = host
        host.changed.connect(self.changed.emit)
        self.changed.emit()

    def host(self) -> Optional[SBFHost]:
        return self._host

    def ready(self) -> bool:
        return self._host is not None and alive(self._host)

    # ------------------------------------------------------------ 工厂
    def create(self, key: str, widget: QWidget, *, title: str = "",
               kind: str = "", point: str = "", preview: str = "",
               owner: str = "", on_commit: Optional[Callable[[], bool]] = None,
               origin: Optional[str] = None) -> Optional[str]:
        """造一个 SBF 并摆到显示位 —— 面板侧**只该调这一个**。

        key = 目标（全局唯一；同一个 key 再调 = 换控件 / 换目标，不新建）。
        origin = 发起者（见 open；只影响摆位）。
        """
        return self.open(key, widget, title=title, kind=kind, point=point,
                         preview=preview, owner=owner, on_commit=on_commit,
                         origin=origin)

    def open(self, key: str, widget: Optional[QWidget] = None, *, title: str = "",
             kind: str = "", point: str = "", preview: str = "",
             owner: str = "", on_commit: Optional[Callable[[], bool]] = None,
             origin: Optional[str] = None) -> Optional[str]:
        """`command("open", ...)` 的实现。widget 为 None = 只摆已经开着的那个。

        `key` = **目标**；`origin` = **发起者**，两回事，别混：
          · origin = 另一个开着的 SBF 的 key → 那次打开来自它（SBF 内部互跳）
            → 摆双开（来源在上、目标在下）；
          · origin = None（默认；主编辑器 / 工具篮 / 快捷键 / 菜单）→ 覆盖。

        这里**不再**替调用方猜发起者（见类 docstring）。
        """
        host = self._host
        if host is None or not alive(host):
            return None
        self.trace.append(("open", key, origin or ""))
        if widget is None:
            return key if host.focus(key, origin=origin) else None
        got = host.open(key, title or key, widget, on_commit=on_commit, kind=kind,
                        point=point, preview=preview, origin=origin,
                        owner=owner)
        if owner:
            self._pending.get(owner, set()).discard(key)
        return got

    # ------------------------------------------------- 外部入口（快捷打开）
    def quick_open(self, kind: str, host=None) -> bool:
        """外部入口（快捷键 / 主编辑器 / 工具栏）打开某种 SBF —— 总管挑面板。

        以前这一步在外壳里直接问「**当前前台面板**」，于是前台面板造不出
        这种 SBF 时（元素树里没有「格子文本编辑」、细节编辑里没有「元素
        文本」）命令就**静悄悄什么也没开**，用户看到的是「按了快捷键没
        反应」。现在按「谁能造」挑：面板用 `sbf_fit(kind)` 报分（>0 = 能造，
        越大越优先；前台面板记 +2 的优先权，能不换就不换），总管把**那个
        面板**换上来、必要时先把它建出来，再让它开。

        无论选中哪个面板，**目标都是 kind 对应的那个 SBF**，发起者一律
        外部（`origin=None` → 覆盖）—— 不猜、不借当前焦点。
        """
        panels = getattr(host, "registry", None) or {}
        current = getattr(host, "current_name", None)
        cands = []
        for i, (name, panel) in enumerate(panels.items()):
            try:
                fit = int(panel.sbf_fit(kind))
            except Exception:                                          # noqa: BLE001
                fit = 0
            if fit <= 0:
                continue
            cands.append((fit + (2 if name == current else 0), -i, name, panel))
        cands.sort(key=lambda t: (-t[0], t[1]))
        for _score, _i, name, panel in cands:
            if getattr(host, "current_name", None) != name:
                host.open(name)            # 换上前台（页面过期/没建过都会重建）
            self.trace.append(("quick_open", "%s@%s" % (kind, name), ""))
            try:
                if panel.quick_open(kind):
                    return True
            except Exception:                                          # noqa: BLE001
                pass
            # 页面可能是在「上下文还没有」时建的（比如打开细节编辑时还没
            # 选中表格）→ 重建一次再问。只重试一次，免得来回打转。
            try:
                if getattr(host, "current_name", None) == name:
                    host.refresh()
                    self.trace.append(("quick_open-retry", "%s@%s" % (kind, name), ""))
                    if panel.quick_open(kind):
                        return True
            except Exception:                                          # noqa: BLE001
                pass
        return False

    # ------------------------------------------------------------ 总控
    def command(self, name: str, **kw) -> bool:
        """**所有**对 SBF 的操作都从这里过（菜单 / 快捷键 / 面板同一套）。"""
        fn = self._dispatch().get(name)
        if fn is None:
            return False
        self.log.append(name)
        return bool(fn(**kw))

    def commands(self) -> List[str]:
        return sorted(self._dispatch())

    def _dispatch(self) -> Dict[str, Callable]:
        return {
            "create": self.create,
            "open": self.open,
            "quick_open": self.quick_open,
            "reveal": self.reveal,
            "show": self.show,
            "hide": self.hide,
            "minimize": self.minimize,
            "close": self.close,
            "close_all": self.close_all,
            "dual": self.set_dual,
            "cycle": self.cycle,
            "restore_display": self.restore_display,
            "rebuild_begin": self.rebuild_begin,
            "rebuild_end": self.rebuild_end,
            "commit_owner": self.commit_owner,
        }

    def reveal(self, key: str, origin: Optional[str] = None) -> bool:
        """把已开着的 key（目标）摆到显示位（origin 语义同 open）。"""
        host = self._host
        if host is None or not alive(host):
            return False
        self.trace.append(("reveal", key, origin or ""))
        return bool(host.focus(key, origin=origin))

    def show(self, key: str) -> bool:
        """菜单勾选 = 显示这个（**覆盖显示位**，语义同外部入口）。"""
        host = self._host
        return bool(host is not None and alive(host) and host.request_show(key))

    def hide(self, key: str) -> bool:
        """菜单取消勾选 / 管理条 `−` = 最小化（还开着，只是不显示）。"""
        host = self._host
        return bool(host is not None and alive(host) and host.request_hide(key))

    def minimize(self, key: str) -> bool:
        return self.hide(key)

    def close(self, key: Optional[str] = None,
              owner: Optional[str] = None) -> bool:
        """**彻底关闭**一个（默认前台那个）。owner 给了就只关这个面板的 SBF。"""
        host = self._host
        if host is None or not alive(host):
            return False
        if key is None and owner:
            pool = host.displayed_of(owner) or host.keys_of(owner)
            key = pool[-1] if pool else None
        self.trace.append(("close", key or "", ""))
        return bool(host.close(key))

    def close_all(self, owner: Optional[str] = None) -> bool:
        host = self._host
        if host is None or not alive(host):
            return False
        if owner is None:
            host.close_all()
            return True
        for key in list(host.keys_of(owner)):
            host.close(key)
        return True

    def set_dual(self, on: bool = True) -> bool:
        host = self._host
        return bool(host is not None and alive(host) and host.set_dual(bool(on)))

    def toggle_dual(self) -> bool:
        host = self._host
        return bool(host is not None and alive(host) and host.toggle_dual())

    def cycle(self, step: int = 1) -> bool:
        """在前台轮换显示下一个 / 上一个开着的 SBF（一键翻 SBF）。"""
        host = self._host
        if host is None or not alive(host):
            return False
        keys = host.keys()
        if not keys:
            return False
        cur = host.current()
        idx = keys.index(cur) if cur in keys else -1
        return host.switch(keys[(idx + step) % len(keys)])

    def restore_display(self, keys: List[str]) -> bool:
        host = self._host
        if host is None or not alive(host):
            return False
        host.restore_display(list(keys))
        return True

    # ---- 重建协议 --------------------------------------------------
    def rebuild_begin(self, owner: str) -> List[str]:
        """面板要重建了：先把它那份 SBF 的未落盘内容提交，并记下开着的 key。"""
        host = self._host
        if host is None or not alive(host):
            return []
        keys = host.keys_of(owner)
        self._pending[owner] = set(keys)
        host.commit_owner(owner)
        return keys

    def rebuild_end(self, owner: str) -> List[str]:
        """面板重建完：没被重新 open 的（控件已随面板销毁）→ 丢掉，返回丢掉的。"""
        pending = self._pending.pop(owner, set())
        host = self._host
        if host is None or not alive(host):
            return []
        dropped = []
        for key in sorted(pending):
            if key in host.keys():
                host.drop(key)           # 死控件：不落盘、不碰
                dropped.append(key)
        return dropped

    def commit_owner(self, owner: str) -> int:
        host = self._host
        return host.commit_owner(owner) if (host is not None and alive(host)) else 0

    # ------------------------------------------------------------ 查询
    def entries(self, owner: Optional[str] = None) -> List[dict]:
        """菜单行的数据源。"""
        host = self._host
        if host is None or not alive(host):
            return []
        rows = host.entries()
        return [r for r in rows if owner is None or r["owner"] == owner]

    def keys(self, owner: Optional[str] = None) -> List[str]:
        host = self._host
        if host is None or not alive(host):
            return []
        return host.keys() if owner is None else host.keys_of(owner)

    def displayed(self, owner: Optional[str] = None) -> List[str]:
        host = self._host
        if host is None or not alive(host):
            return []
        return host.displayed() if owner is None else host.displayed_of(owner)

    def current(self) -> Optional[str]:
        host = self._host
        return host.current() if (host is not None and alive(host)) else None

    def is_open(self, key: str) -> bool:
        return key in self.keys()

    def owner_of(self, key: str) -> str:
        host = self._host
        return host.owner_of(key) if (host is not None and alive(host)) else ""

    def meta_of(self, key: str) -> Optional[dict]:
        host = self._host
        return host.meta_of(key) if (host is not None and alive(host)) else None

    def title_of(self, key: str) -> Optional[str]:
        host = self._host
        return host.title_of(key) if (host is not None and alive(host)) else None

    def get(self, key: str) -> Optional[QWidget]:
        host = self._host
        return host.get(key) if (host is not None and alive(host)) else None

    def find(self, kind: str, owner: Optional[str] = None) -> Optional[str]:
        """按类型找一个开着的 SBF（快捷打开命令用）。"""
        host = self._host
        return host.find(kind, owner) if (host is not None and alive(host)) else None

    def describe(self) -> str:
        """状态栏 / 提示用的一行摘要。"""
        host = self._host
        if host is None or not alive(host) or not host.keys():
            return ""
        shown = host.displayed()
        parts = []
        for key in host.keys():
            meta = host.meta_of(key) or {}
            tag = meta.get("kind") or meta.get("title") or key
            parts.append("[%s]" % tag if key in shown else tag)
        return "SBF: " + " ".join(parts)
