# -*- coding: utf-8 -*-
"""命令总线：把「按键 / 菜单 / 按钮」都翻译成**命令名**，再交给同一份处理器。

为什么要这一层
--------------

以前加一个「快捷打开某个 SBF」，要同时动好几处：面板里连槽、菜单里加
action、helptext 里加 SHORTCUTS 行、shell 的 cmd() 里加分支 —— 漏一处
就是「按了没反应」，或者菜单显示的状态和实际对不上（2026-09-30 用户报的
「SBF 管理器不同步」就是这个病根：状态散在各面板、菜单只认快照）。

现在只有一张表：

    bus.register("sbf.quick.text", handler, title="打开元素文本",
                 accels=["Ctrl+Alt+T"])
    bus.run("sbf.quick.text")         # 菜单 / 按钮 / 快捷键都调它

  · **按键 → 命令名的翻译**只有 translate() 一处；
  · **把快捷键装到窗口上**只有 install() 一处（装之前先 conflicts() 查重）；
  · 要换键：改一行表，或者运行时 bind() 覆盖（将来「用户自设计快捷键」的落点）。

和菜单的关系
------------
带菜单 QAction 的命令，加速键由 QAction 自己管（菜单里要显示提示），
**不要**再 install() 一遍 —— 同一按键既挂窗口级 QAction 又挂 QShortcut，
Qt 会判「歧义」然后两个都不触发（T61u4 就是守这个的）。
所以：`in_menu=True` 的命令交给菜单，其余（纯快捷键命令，比如 sbf.*）
由 install() 装在窗口上，两者互斥。
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence

from PySide6.QtCore import Qt, QObject, QKeyCombination, Signal
from PySide6.QtGui import QKeySequence, QShortcut

from .content import keys as K

#: 快捷键作用域
SCOPE_WINDOW = "window"

#: 非菜单命令的快捷键作用域：窗口在前台就生效（等价于 QAction 的默认行为）
SC_WINDOW = Qt.ShortcutContext.WindowShortcut

_KM = Qt.KeyboardModifier


def _mod_flags(ctrl: bool, shift: bool, alt: bool, meta: bool,
               numpad: bool = False) -> Qt.KeyboardModifier:
    """四个修饰键 → Qt 的修饰位（小键盘是 KeypadModifier，不是主键的区别）。"""
    flags = _KM.NoModifier
    if ctrl:
        flags |= _KM.ControlModifier
    if shift:
        flags |= _KM.ShiftModifier
    if alt:
        flags |= _KM.AltModifier
    if meta:
        flags |= _KM.MetaModifier
    if numpad:
        flags |= _KM.KeypadModifier
    return flags


def _key_code(member: str):
    """Qt.Key 成员名 → 真键值（"-" = 认不出）。"""
    value = getattr(Qt.Key, member, None)
    return -1 if value is None else int(value)


def norm_accel(accel) -> str:
    """把加速键统一成**紧凑记号**（content/keys.py 的写法）。

    手写的 "^!t"、老写法 "Ctrl+Alt+T"、QKeySequence / QKeyCombination 对象
    四者归一 —— 撞键检测和 translate() 才能可靠。空串 = 没有键 / 认不出。

    走 QKeySequence 时**不看它的文本**，直接用 `Qt.Key(comb.key()).name` +
    修饰位反查：小键盘、CapsLock、媒体键这些 Qt 的文本写法又怪又不全，
    认名字才准。
    """
    if isinstance(accel, QKeySequence):
        if accel.count() == 0:
            return ""
        return norm_accel(accel[0])
    if isinstance(accel, QKeyCombination):
        try:
            member = Qt.Key(accel.key()).name
        except ValueError:
            return ""
        mods = accel.keyboardModifiers()
        spec = K.from_member(
            member,
            ctrl=bool(mods & _KM.ControlModifier),
            shift=bool(mods & _KM.ShiftModifier),
            alt=bool(mods & _KM.AltModifier),
            meta=bool(mods & _KM.MetaModifier),
            keypad=bool(mods & _KM.KeypadModifier))
        return spec.code() if spec is not None else ""
    return K.normalize(accel)


def qt_accel(code) -> str:
    """紧凑记号 → 给人看的文本（菜单提示 / 帮助表用）。"""
    spec = K.parse(code)
    return spec.to_accel() if spec is not None else ""


def qt_sequence(code) -> Optional[QKeySequence]:
    """紧凑记号 → 真 QKeySequence（装快捷键用）。

    用 `QKeyCombination` 直接拼，不用 Qt 的文本 —— 文本认不出 CapsLock /
    小键盘 / 媒体键，而组合对象全认。装不上的（组合键 / 单按修饰键）返回 None。
    """
    spec = K.parse(code)
    if spec is None or not spec.installable():
        return None
    key = _key_code(spec.member)
    if key < 0:
        return None
    flags = _mod_flags(spec.ctrl, spec.shift, spec.alt, spec.meta, spec.numpad)
    return QKeySequence(QKeyCombination(flags, Qt.Key(key)))


def sequences(codes) -> List[QKeySequence]:
    """一串记号 → 一串 QKeySequence（认不出的丢掉）。菜单 / 局部键共用。"""
    out: List[QKeySequence] = []
    for code in codes or ():
        seq = qt_sequence(code)
        if seq is not None and not seq.isEmpty():
            out.append(seq)
    return out


def codes_of(values) -> List[str]:
    """任意串（可以是 "|" 分隔的多键）→ 去重后的记号列表。"""
    out: List[str] = []
    for value in values or ():
        for spec in K.parse_list([value]):
            code = spec.code()
            if code not in out:
                out.append(code)
    return out


class Command:
    """一条命令：名字 + 人类说明 + 加速键 + 处理器。"""

    __slots__ = ("name", "title", "group", "tip", "accels", "handler",
                 "scope", "in_menu", "enabled")

    def __init__(self, name: str, handler: Optional[Callable] = None, *,
                 title: str = "", group: str = "", tip: str = "",
                 accels: Sequence[str] = (), scope: str = SCOPE_WINDOW,
                 in_menu: bool = False, enabled: bool = True):
        self.name = name
        self.handler = handler
        self.title = title or name
        self.group = group
        self.tip = tip
        self.accels: List[str] = codes_of(accels)
        self.scope = scope
        self.in_menu = in_menu
        self.enabled = enabled

    def __repr__(self) -> str:                                          # pragma: no cover
        return "<Command %s %s>" % (self.name, self.accels)


class CommandBus(QObject):
    """命令登记表 + 执行入口 + 按键翻译。"""

    #: 登记内容 / 加速键有变动（菜单重建、帮助表刷新听这个）
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cmds: Dict[str, Command] = {}
        self._order: List[str] = []
        self._shortcuts: List[QShortcut] = []
        self._overrides: Dict[str, List[str]] = {}
        self.log: List[str] = []            # 最近执行过的命令名（调试 / 测试用）
        #: 认得出但装不上的（命令名, 记号）—— 组合键 / 单按修饰键
        self.skipped: List[tuple] = []

    # ================================================================ 登记
    def register(self, name: str, handler: Optional[Callable] = None, *,
                 title: str = "", group: str = "", tip: str = "",
                 accels: Sequence[str] = (), scope: str = SCOPE_WINDOW,
                 in_menu: bool = False, enabled: bool = True) -> Command:
        """登记（或补登记）一条命令。

        重复登记时：handler 传 None 表示「保留原来那个」；其余字段只在
        给了新值时才覆盖 —— 这样 SHORTCUTS 行和代码里的注册可以分两处写
        而不会互相抹掉。
        """
        cmd = self._cmds.get(name)
        if cmd is None:
            cmd = Command(name, handler, title=title, group=group, tip=tip,
                          accels=accels, scope=scope, in_menu=in_menu,
                          enabled=enabled)
            self._cmds[name] = cmd
            self._order.append(name)
            self.changed.emit()
            return cmd
        if handler is not None:
            cmd.handler = handler
        if title:
            cmd.title = title
        if group:
            cmd.group = group
        if tip:
            cmd.tip = tip
        if accels:
            # **累加**而不是覆盖：同一条命令在 SHORTCUTS 里可以有好几行
            # （主键 + 备用键），逐行注册到这里得攒起来。要整体换键用 bind()。
            for a in codes_of(accels):
                if a not in cmd.accels:
                    cmd.accels.append(a)
        cmd.in_menu = in_menu or cmd.in_menu
        cmd.enabled = enabled
        self.changed.emit()
        return cmd

    def get(self, name: str) -> Optional[Command]:
        return self._cmds.get(name)

    def names(self) -> List[str]:
        return list(self._order)

    def commands(self) -> List[Command]:
        return [self._cmds[n] for n in self._order]

    def has(self, name: str) -> bool:
        return name in self._cmds

    # ================================================================ 加速键
    def accels_of(self, name: str) -> List[str]:
        """命令的加速键（运行时覆盖优先）。菜单的提示文字也走这里。"""
        if name in self._overrides:
            return list(self._overrides[name])
        cmd = self._cmds.get(name)
        return list(cmd.accels) if cmd is not None else []

    def bind(self, name: str, accels: Sequence[str]) -> bool:
        """运行时改键（传空 = 清掉所有键）。将来用户自设计就落在这里。"""
        if name not in self._cmds:
            return False
        self._overrides[name] = codes_of(accels)
        self.changed.emit()
        return True

    def translate(self, key) -> Optional[str]:
        """**按键 → 命令名**（这一层的核心）。

        接受 "Ctrl+Alt+T" 这样的文本或 QKeySequence；按登记顺序找第一条
        命中的命令，找不到返回 None。多个命令共用同一个键属于配置错误，
        conflicts() 能查出来（install() 之前会先查）。
        """
        want = norm_accel(key)
        if not want:
            return None
        for name in self._order:
            if want in self.accels_of(name):
                return name
        return None

    def conflicts(self) -> Dict[str, List[str]]:
        """撞键表：加速键 → 用到它的命令们（只列 >1 个的）。

        只算**窗口作用域**的命令（菜单命令也算，它们的键由 QAction 装，
        和 QShortcut 是同一层，撞了同样会「歧义」）。局部键（SBF 控件自己的
        `^b` 这种）各装各的控件上，互不相干，不算撞。
        """
        seen: Dict[str, List[str]] = {}
        for name in self._order:
            cmd = self._cmds[name]
            if cmd.scope != SCOPE_WINDOW:
                continue
            for accel in self.accels_of(name):
                seen.setdefault(accel, []).append(name)
        return {a: ns for a, ns in seen.items() if len(ns) > 1}

    # ================================================================ 执行
    def run(self, name: str, **kwargs) -> bool:
        """执行一条命令。没登记 / 没处理器 / 被禁用 → False。"""
        cmd = self._cmds.get(name)
        if cmd is None or cmd.handler is None or not cmd.enabled:
            return False
        self.log.append(name)
        cmd.handler(**kwargs)
        return True

    def enabled(self, name: str) -> bool:
        cmd = self._cmds.get(name)
        return bool(cmd is not None and cmd.handler is not None and cmd.enabled)

    # ================================================================ 安装
    def install(self, window) -> List[QShortcut]:
        """把**非菜单命令**的加速键装到窗口上（菜单命令交给 QAction）。

        幂等：重复调用先撤掉上一批。撞键会在装之前被忽略并记进
        self.conflicts()，宁可少装也不要造出「按了没反应」的歧义键。
        `self.skipped` 记下「认得出但 Qt 装不上」的（组合键 / 单按修饰键），
        设置对话框拿它标红。
        """
        self.uninstall()
        bad = set(self.conflicts())
        self.skipped = []
        for name in self._order:
            cmd = self._cmds[name]
            if cmd.in_menu or cmd.scope != SCOPE_WINDOW:
                continue
            for accel in self.accels_of(name):
                if accel in bad:
                    continue
                seq = qt_sequence(accel)
                if seq is None:
                    self.skipped.append((name, accel))
                    continue
                sc = QShortcut(seq, window)
                sc.setContext(SC_WINDOW)
                sc.setObjectName("cmdShortcut:%s" % name)
                sc.activated.connect(lambda n=name: self.run(n))
                self._shortcuts.append(sc)
        return list(self._shortcuts)

    def uninstall(self) -> None:
        for sc in self._shortcuts:
            try:
                sc.setEnabled(False)
                sc.setParent(None)
                sc.deleteLater()
            except RuntimeError:                                        # pragma: no cover
                pass
        self._shortcuts = []

    def shortcuts(self) -> List[QShortcut]:
        return list(self._shortcuts)

    def clear(self) -> None:
        self.uninstall()
        self._cmds.clear()
        self._order = []
        self._overrides = {}
        self.log = []

    # ================================================================ 局部键
    def local_commands(self, group: str) -> List[str]:
        """某个局部组（\"DE\" 这种）的命令名。"""
        return [n for n in self._order
                if self._cmds[n].scope == "local:%s" % group]

    def install_local(self, widget, group: str,
                      resolve: Callable[[str], Optional[Callable]]) -> "LocalKeys":
        """把某组的局部键装到控件上。

        `resolve(action)` 收到动作名（`bold` / `italic` …）返回回调；返回
        None 的动作跳过。键位从总线取（= 用户改过的值），所以设置对话框改完
        重建控件即可生效。
        """
        keys = LocalKeys(widget)
        bindings = []
        prefix = "local:%s" % group
        for name in self._order:
            if self._cmds[name].scope != prefix:
                continue
            fn = resolve(name.rsplit(".", 1)[-1])
            if fn is None:
                continue
            for accel in self.accels_of(name):
                bindings.append((accel, fn, name))
        keys.install(bindings)
        return keys


class LocalKeys:
    """控件级快捷键（WidgetWithChildren 作用域）。

    为什么和窗口键分开装：同一个按键在窗口与控件上都要用时（SBF 文本编辑器里
    `^b` = 加粗），Qt 靠**作用域**分优先级 —— 控件级比窗口级更近，先命中，
    不会像「同一层两个 QAction/QShortcut」那样判成歧义然后两个都不触发。

    装在容器控件上（`WidgetWithChildrenShortcut`）：焦点落在它自己或它的任一
    子控件里都生效 —— 这样文本编辑器、纯文本档、工具条按钮共用一套键，
    切档不用重装。
    """

    def __init__(self, widget):
        self.widget = widget
        self._shortcuts: List[QShortcut] = []
        self._codes: List[str] = []

    def install(self, bindings) -> List[QShortcut]:
        """bindings = [(紧凑记号 或 KeySpec, 回调, 名字), ...]。"""
        self.clear()
        for entry in bindings or ():
            code, fn, name = (list(entry) + ["", None, ""])[:3]
            spec = K.parse(code)
            if spec is None or fn is None:
                continue
            seq = qt_sequence(spec)
            if seq is None:
                continue                    # 装不上（理论上局部键不会走到这儿）
            sc = QShortcut(seq, self.widget)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.setObjectName("localKey:%s" % name)
            sc.activated.connect(fn)
            self._shortcuts.append(sc)
            self._codes.append(spec.code())
        return list(self._shortcuts)

    def clear(self) -> None:
        for sc in self._shortcuts:
            try:
                sc.setEnabled(False)
                sc.setParent(None)
                sc.deleteLater()
            except RuntimeError:                                        # pragma: no cover
                pass
        self._shortcuts = []
        self._codes = []

    def codes(self) -> List[str]:
        """装上的键（紧凑记号，确认 / 测试用）。"""
        return list(self._codes)

    def names(self) -> List[str]:
        return [sc.objectName() for sc in self._shortcuts]
