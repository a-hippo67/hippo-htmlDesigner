# -*- coding: utf-8 -*-
"""快捷键记号 —— 把「^!+h」这种紧凑串翻译成结构化按键。

记号规则（用户 2026-10-01 定稿）
--------------------------------

1. **修饰键 / 分隔符**：一个符号就表示一个修饰键或分隔符 ——

     ``^`` Ctrl      ``+`` Shift     ``!`` Alt       ``#`` Win
     ``|`` 多个备用键之间的分隔符

   之所以挑这几个符号，是因为它们都是「上符号」（要按着 Shift 才打得出来）：
   想表示这五个符号**本来的那个键**，就得把 Shift 一起写出来，
   于是记号里的 ``^`` 永远不会跟「按了 ^ 这个键」混淆：

     ``+6`` = ``^``    ``+1`` = ``!``    ``+3`` = ``#``
     ``+=`` = ``+``    ``+\\`` = ``|``

2. **普通按键**：除大写字母与上面那些特殊符号外，写它本来的样子 ——
   小写字母 ``a``…``z``、数字 ``0``…``9``、以及单个符号 ``- = , . / ; ' [ ] \\ ` ``。

3. **具名键**：**大写字母开头 + 后面跟小写字母（尽可能长）** 表示一个
   功能 / 多媒体 / F / 小键盘 / 修饰键。这就是把 ``Enter``、``PgUp``、
   ``F11``、``Nplus``、``Lctrl`` 和普通字母区分开的办法 —— 解析时对名字
   做**最长匹配**，所以 ``Enterr`` 切成 ``Enter`` + ``r``（= Enter 和 r
   一起按的组合），而不是切成 ``En`` 加一堆字母。

       编辑键 Enter Esc Tab Space Bksp Ins Del Home End PgUp PgDn Menu
              Pause PrtSc ScrLk Caps NumLk SysRq Help
       方向键 Up Down Left Right          功能键 F1…F24
       小键盘 N0…N9 Nplus Nminus Ntimes Ndivide Ndot Nenter Nequal
       修饰键 Lctrl Rctrl Lshift Rshift Lalt Ralt Lwin Rwin
       多媒体 Mute VolUp VolDown Play Stop Prev Next Mail Calc BrightUp BrightDown

   大小写敏感的别名也照收（``Escape`` / ``Return`` / ``Backspace`` /
   ``PageDown`` / ``CapsLock`` / ``Control`` / ``VolumeUp`` …），
   方便从 Qt 自己的写法搬过来。

为什么单独一层
--------------

「按键怎么写」和「按键怎么装到 Qt 上」是两件事。以前每个表格 / 对话框各写
各的（"Ctrl+Alt+T"、"Ctrl+1"），换种写法就得改一片代码。现在只有本模块认识
记号：

    parse(text)       文本 → KeySpec          （读用户输入 / 表里的 keys 字段）
    code(spec)        KeySpec → 文本          （紧凑记号，给人看、给人改）
    to_accel(spec)    KeySpec → 显示文本      （"Ctrl+Alt+H"，菜单 / 帮助表用）
    member(spec)      KeySpec → Qt.Key 成员名 （"Key_Return"）
    from_member(...)  Qt.Key 成员名 → KeySpec （事件 / QKeySequence 反查）

只有 UI 层（``designer/commands.py``）拿 ``member`` 去问 Qt 要真键值，
本模块属于**内容层**，不 import Qt。
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

# ======================================================================
# 修饰键 / 分隔符
# ======================================================================
#: 修饰键前缀 → 字段名。顺序 = 输出顺序（用户列记号的顺序）。
MOD_SYMBOLS: Tuple[Tuple[str, str], ...] = (
    ("^", "ctrl"),
    ("+", "shift"),
    ("!", "alt"),
    ("#", "meta"),
)
_SYMBOLS = {sym for sym, _ in MOD_SYMBOLS}
_NAME_OF_SYMBOL = {sym: name for sym, name in MOD_SYMBOLS}

#: 多个备用键之间的分隔符（用户 2026-10-01 定：不要用逗号 —— 逗号是个真键）
SEPARATOR = "|"

#: 修饰键 → QKeySequence 文本里的名字（显示用）
QT_MOD = (("ctrl", "Ctrl"), ("shift", "Shift"), ("alt", "Alt"), ("meta", "Meta"))

#: 「上符号」→ 它本体所在的主键（要写出来必须带 Shift）
SHIFTED_KEYS: Dict[str, str] = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7",
    "*": "8", "(": "9", ")": "0", "_": "-", "+": "=", "{": "[", "}": "]",
    "|": "\\", ":": ";", '"': "'", "<": ",", ">": ".", "?": "/", "~": "`",
}


# ======================================================================
# 具名键表
# ======================================================================
#: 规范名 → (Qt.Key 成员名, 事件 token, 显示名)
NAMED_KEYS: Dict[str, Tuple[str, str, str]] = {
    # 编辑 / 控制键
    "Enter": ("Key_Return", "enter", "Enter"),
    "Esc": ("Key_Escape", "escape", "Esc"),
    "Tab": ("Key_Tab", "tab", "Tab"),
    "Space": ("Key_Space", "space", "Space"),
    "Bksp": ("Key_Backspace", "backspace", "Bksp"),
    "Ins": ("Key_Insert", "insert", "Ins"),
    "Del": ("Key_Delete", "delete", "Del"),
    "Home": ("Key_Home", "home", "Home"),
    "End": ("Key_End", "end", "End"),
    "PgUp": ("Key_PageUp", "pageup", "PgUp"),
    "PgDn": ("Key_PageDown", "pagedown", "PgDn"),
    "Menu": ("Key_Menu", "menu", "Menu"),
    "Pause": ("Key_Pause", "pause", "Pause"),
    "PrtSc": ("Key_Print", "print", "PrtSc"),
    "ScrLk": ("Key_ScrollLock", "scrolllock", "ScrLk"),
    "Caps": ("Key_CapsLock", "capslock", "Caps"),
    "NumLk": ("Key_NumLock", "numlock", "NumLk"),
    "SysRq": ("Key_SysReq", "sysreq", "SysRq"),
    "Help": ("Key_Help", "helpkey", "Help"),
    # 方向键：显示成箭头字形（菜单 / 帮助表好看，Qt 也认）
    "Up": ("Key_Up", "up", "↑"),
    "Down": ("Key_Down", "down", "↓"),
    "Left": ("Key_Left", "left", "←"),
    "Right": ("Key_Right", "right", "→"),
    # 小键盘
    "Nenter": ("Key_Enter", "nenter", "Num+Enter"),
    "Nplus": ("Key_Plus", "nplus", "Num++"),
    "Nminus": ("Key_Minus", "nminus", "Num+-"),
    "Ntimes": ("Key_Asterisk", "ntimes", "Num+*"),
    "Ndivide": ("Key_Slash", "ndivide", "Num+/"),
    "Ndot": ("Key_Period", "ndot", "Num+."),
    "Nequal": ("Key_Equal", "nequal", "Num+="),
    # 单独的修饰键（左右各写各的；只作说明 —— Qt 不会把「单按修饰键」当快捷键）
    "Ctrl": ("Key_Control", "control", "Ctrl"),
    "Shift": ("Key_Shift", "shift", "Shift"),
    "Alt": ("Key_Alt", "alt", "Alt"),
    "Win": ("Key_Meta", "meta", "Win"),
    "Lctrl": ("Key_Control", "control", "Lctrl"),
    "Rctrl": ("Key_Control", "control", "Rctrl"),
    "Lshift": ("Key_Shift", "shift", "Lshift"),
    "Rshift": ("Key_Shift", "shift", "Rshift"),
    "Lalt": ("Key_Alt", "alt", "Lalt"),
    "Ralt": ("Key_Alt", "alt", "Ralt"),
    "Lwin": ("Key_Meta", "meta", "Lwin"),
    "Rwin": ("Key_Meta", "meta", "Rwin"),
    # 多媒体 / 系统键
    "Mute": ("Key_VolumeMute", "volumemute", "Mute"),
    "VolUp": ("Key_VolumeUp", "volumeup", "VolUp"),
    "VolDown": ("Key_VolumeDown", "volumedown", "VolDown"),
    "Play": ("Key_MediaPlay", "mediaplay", "Play"),
    "Stop": ("Key_MediaStop", "mediastop", "Stop"),
    "Prev": ("Key_MediaPrevious", "mediaprev", "Prev"),
    "Next": ("Key_MediaNext", "medianext", "Next"),
    "Mail": ("Key_LaunchMail", "launchmail", "Mail"),
    "Calc": ("Key_Calculator", "calculator", "Calc"),
    "BrightUp": ("Key_MonBrightnessUp", "brightnessup", "BrightUp"),
    "BrightDown": ("Key_MonBrightnessDown", "brightnessdown", "BrightDown"),
}

#: 小键盘数字（N0…N9）与功能键（F1…F24）批量补进名字表
for _i in range(10):
    NAMED_KEYS["N%d" % _i] = ("Key_%d" % _i, "num%d" % _i, "Num+%d" % _i)
for _i in range(1, 25):
    NAMED_KEYS["F%d" % _i] = ("Key_F%d" % _i, "f%d" % _i, "F%d" % _i)
del _i

#: 别名 → 规范名（大小写敏感；方便从 Qt 的写法 / 老数据搬过来）
ALIASES: Dict[str, str] = {
    "Escape": "Esc", "Return": "Enter", "Backspace": "Bksp",
    "BackSpace": "Bksp", "Delete": "Del", "Insert": "Ins",
    "PageUp": "PgUp", "PageDown": "PgDn", "Pgdown": "PgDn", "Pgup": "PgUp",
    "PgDown": "PgDn", "PgUP": "PgUp",
    "CapsLock": "Caps", "NumLock": "NumLk", "ScrollLock": "ScrLk",
    "Print": "PrtSc", "PrintScreen": "PrtSc", "PrtScn": "PrtSc",
    "SysReq": "SysRq", "Control": "Ctrl", "Meta": "Win", "Super": "Win",
    "Lmeta": "Lwin", "Rmeta": "Rwin",
    "Lcontrol": "Lctrl", "Rcontrol": "Rctrl",
    "LControl": "Lctrl", "RControl": "Rctrl",
    "LMenu": "Lalt", "RMenu": "Ralt",
    "VolumeMute": "Mute", "VolumeUp": "VolUp", "VolumeDown": "VolDown",
    "MediaPlay": "Play", "MediaStop": "Stop", "MediaNext": "Next",
    "MediaPrevious": "Prev", "MediaPrev": "Prev", "LaunchMail": "Mail",
    "Calculator": "Calc", "MonitorBrightnessUp": "BrightUp",
    "MonitorBrightnessDown": "BrightDown",
    "NumPlus": "Nplus", "NumMinus": "Nminus", "NumTimes": "Ntimes",
    "NumDivide": "Ndivide", "NumDot": "Ndot", "NumEnter": "Nenter",
    "NumEqual": "Nequal", "NumPadPlus": "Nplus", "NumPadMinus": "Nminus",
    "NumPadTimes": "Ntimes", "NumPadDivide": "Ndivide",
    "NumPadEnter": "Nenter", "NumPadDot": "Ndot", "EnterPad": "Nenter",
}

#: 写法 → 规范名（含别名）；解析时对它的键做**最长匹配**
_LOOKUP: Dict[str, str] = dict(ALIASES)
for _name in NAMED_KEYS:
    _LOOKUP.setdefault(_name, _name)
_NAMES_BY_LEN: List[str] = sorted(_LOOKUP, key=lambda n: (-len(n), n))
del _name

#: 小键盘专用：带 KeypadModifier 时 member → 规范名
_NUMPAD_BY_MEMBER: Dict[str, str] = {
    "Key_Plus": "Nplus", "Key_Minus": "Nminus", "Key_Asterisk": "Ntimes",
    "Key_Slash": "Ndivide", "Key_Period": "Ndot", "Key_Enter": "Nenter",
    "Key_Equal": "Nequal",
}
for _i in range(10):
    _NUMPAD_BY_MEMBER["Key_%d" % _i] = "N%d" % _i
del _i

#: 小键盘专用：QKeySequence 文本里 "Num+X" 的 X → 规范名（老写法解析用）
_NUMPAD_BY_TEXT: Dict[str, str] = {
    "+": "Nplus", "-": "Nminus", "*": "Ntimes", "/": "Ndivide",
    ".": "Ndot", "=": "Nequal", "Enter": "Nenter",
}
for _i in range(10):
    _NUMPAD_BY_TEXT[str(_i)] = "N%d" % _i
del _i

#: 哪些规范名属于小键盘（N0…N9 / Nplus …）—— 不看首字母，防 "NumLk" 躺枪
NUMPAD_NAMES = frozenset(list(_NUMPAD_BY_MEMBER.values())
                         + ["N%d" % i for i in range(10)])

#: Qt.Key 成员名 → 规范名（事件 / QKeySequence 反查用）
#: 小键盘那批**不进来** —— 它们要靠 KeypadModifier 才认（否则主键盘 1 会串成 N1）
_BY_MEMBER: Dict[str, str] = {}
for _name, (_member, _tok, _disp) in NAMED_KEYS.items():
    if _name in NUMPAD_NAMES:
        continue
    _BY_MEMBER.setdefault(_member, _name)
del _name, _member, _tok, _disp
#: 小键盘回车单列：Key_Enter 本来就是「小键盘那个回车」
_BY_MEMBER["Key_Enter"] = "Nenter"

#: 显示出来是单个符号的具名键 → 规范名（方向键的箭头字形）：解析文本时要能收回来
_BY_DISPLAY: Dict[str, str] = {
    disp: name for name, (_m, _t, disp) in NAMED_KEYS.items()
    if len(disp) == 1 and not disp.isalnum()
}

#: 只能当「说明」看、装不上 Qt 的键（单按修饰键 / 小键盘逗号这类）
NOT_INSTALLABLE = frozenset(("Key_Control", "Key_Shift", "Key_Alt", "Key_Meta"))

#: ASCII 可打印区里 Qt 给了名字的那些（Key_Exclam / Key_Semicolon …）→ 码位
_ASCII_MEMBER: Dict[str, int] = {}
for _code, _tail in (
        (0x21, "Exclam"), (0x22, "QuoteDbl"), (0x23, "NumberSign"),
        (0x24, "Dollar"), (0x25, "Percent"), (0x26, "Ampersand"),
        (0x27, "Apostrophe"), (0x28, "ParenLeft"), (0x29, "ParenRight"),
        (0x2A, "Asterisk"), (0x2B, "Plus"), (0x2C, "Comma"), (0x2D, "Minus"),
        (0x2E, "Period"), (0x2F, "Slash"), (0x3A, "Colon"),
        (0x3B, "Semicolon"), (0x3C, "Less"), (0x3D, "Equal"),
        (0x3E, "Greater"), (0x3F, "Question"), (0x40, "At"),
        (0x5B, "BracketLeft"), (0x5C, "Backslash"), (0x5D, "BracketRight"),
        (0x5E, "AsciiCircum"), (0x5F, "Underscore"), (0x60, "QuoteLeft"),
        (0x7B, "BraceLeft"), (0x7C, "Bar"), (0x7D, "BraceRight"),
        (0x7E, "AsciiTilde"), (0x20, "Space")):
    _ASCII_MEMBER["Key_" + _tail] = _code
del _code, _tail

#: 单字符键的 token（字母数字小写；符号原样）
#: 注意 `\+` 是必须的：光写 "Ctrl" / "Control" 是一个**键**（修饰键本身），
#: 不是老写法的修饰前缀 —— 要求后面真有个 `+` 才走 accel 分支。
_ACCEL_MODS = re.compile(r"^(Ctrl|Control|Alt|Shift|Meta|Win|Super)\+", re.I)
#: QKeySequence 里的 "Num+X"（小键盘）：X 只可能是这几种，写死免得多义
_NUM_IN_ACCEL = re.compile(r"(?:^|\+)Num\+(\+|\*|-|/|\.|=|Enter|[0-9])(?=\+|$)")

#: 主键字符 → Qt.Key 成员名的尾巴（"+" → "Plus"；字母数字自己）
_MEMBER_TAIL: Dict[str, str] = {chr(c): tail[4:] for tail, c in _ASCII_MEMBER.items()}


def _member_of_char(ch: str) -> str:
    """单字符主键 → Qt.Key 成员名（``,`` → ``Key_Comma``）。"""
    if ch.isalpha():
        return "Key_" + ch.upper()
    if ch.isdigit():
        return "Key_" + ch
    return "Key_" + _MEMBER_TAIL.get(ch, "Unknown")


def _member_char(member: str) -> Optional[str]:
    """Qt.Key 成员名 → 单字符主键（`Key_Exclam` → ``1``；带 Shift 的符号归位）。"""
    if not member.startswith("Key_"):
        return None
    tail = member[4:]
    if len(tail) == 1 and tail.isalnum():
        return tail.lower()
    code = _ASCII_MEMBER.get(member)
    if code is None:
        return None
    ch = chr(code)
    return SHIFTED_KEYS.get(ch, ch)


def _needs_shift(member: str) -> bool:
    """这个 Qt 主键是不是「上符号」（写出来必须带 Shift）？"""
    code = _ASCII_MEMBER.get(member)
    if code is None:
        return False
    return chr(code) in SHIFTED_KEYS


def _match_named(text: str) -> Optional[str]:
    """对一个「大写开头的名字串」做最长匹配，返回**写法**（不一定是规范名）。"""
    for name in _NAMES_BY_LEN:
        if text.startswith(name):
            return name
    return None


def _canon(written: str) -> str:
    return _LOOKUP.get(written, written)


# ======================================================================
# KeySpec
# ======================================================================
class KeySpec:
    """一个按键：修饰键 + （可选的组合前缀）+ 主键。"""

    __slots__ = ("ctrl", "shift", "alt", "meta", "key", "qt", "literal",
                 "numpad", "held", "member")

    def __init__(self, key: str, qt: str, *, ctrl: bool = False, shift: bool = False,
                 alt: bool = False, meta: bool = False, literal: str = "",
                 numpad: bool = False, held: Sequence[str] = (),
                 member: str = ""):
        self.ctrl = bool(ctrl)
        self.shift = bool(shift)
        self.alt = bool(alt)
        self.meta = bool(meta)
        #: 事件匹配 token（"h" / "f11" / "num1" / "up"）
        self.key = key
        #: 显示用主键名（"H" / "F11" / "↑" / "Num+1"）
        self.qt = qt
        #: 紧凑记号里的主键写法（"h" / "F11" / "N1" / "Up"）
        self.literal = literal or qt
        self.numpad = bool(numpad)
        #: 组合前缀（具名键，同时按）："Enterr" → ("Enter",)
        self.held = tuple(held or ())
        #: Qt.Key 成员名（"Key_Return"；UI 层拿它换真键值）
        self.member = member

    # ---- 输出 ----------------------------------------------------
    def code(self) -> str:
        """紧凑记号：`^!+h` / `Enterr`。"""
        out = "".join(sym for sym, name in MOD_SYMBOLS if getattr(self, name))
        return out + "".join(self.held) + self.literal

    def to_accel(self) -> str:
        """显示文本：`Ctrl+Alt+H` / `Enter+r`。"""
        parts = [name for sym, name in
                 (("^", "Ctrl"), ("+", "Shift"), ("!", "Alt"), ("#", "Meta"))
                 if getattr(self, _NAME_OF_SYMBOL[sym])]
        parts.extend(self.held)
        if self.qt:
            parts.append(self.qt)
        return "+".join(parts)

    def mods(self) -> Tuple[bool, bool, bool, bool]:
        """(ctrl, shift, alt, meta) —— 事件过滤器精确匹配用。"""
        return (self.ctrl, self.shift, self.alt, self.meta)

    def installable(self) -> bool:
        """能不能装到 Qt 上（组合前缀 / 单按修饰键 装不了）。"""
        return (not self.held and bool(self.member)
                and self.member not in NOT_INSTALLABLE)

    def matches(self, key: str, ctrl: bool, shift: bool,
                alt: bool = False, meta: bool = False) -> bool:
        """按键事件是否命中本 spec（修饰键**精确**相等）。"""
        return (not self.held
                and str(key or "").lower() == self.key
                and self.mods() == (bool(ctrl), bool(shift), bool(alt), bool(meta)))

    def __repr__(self) -> str:                                          # pragma: no cover
        return "<KeySpec %s (%s)>" % (self.code(), self.to_accel())

    def __eq__(self, other) -> bool:
        return isinstance(other, KeySpec) and self.signature() == other.signature()

    def __hash__(self) -> int:
        return hash(self.signature())

    def signature(self) -> str:
        """唯一标识（code + 主键真值）：翻译 / 撞键检测都按它比。"""
        return self.code() + "@" + self.member


# ======================================================================
# 构造
# ======================================================================
def _make_named(canonical: str, *, ctrl: bool = False, shift: bool = False,
                alt: bool = False, meta: bool = False,
                held: Sequence[str] = (), numpad: bool = False) -> KeySpec:
    member, token, display = NAMED_KEYS[canonical]
    return KeySpec(token, display, ctrl=ctrl, shift=shift, alt=alt, meta=meta,
                   literal=canonical, numpad=numpad or canonical in NUMPAD_NAMES,
                   held=held, member=member)


# ======================================================================
# 解析
# ======================================================================
def _looks_like_accel(text: str) -> bool:
    """像 QKeySequence 文本（"Ctrl+Alt+H" / "Num+1"）而不是紧凑记号？"""
    if text.startswith("Num+"):
        return True                             # Qt 的小键盘写法
    return bool(_ACCEL_MODS.match(text))


def _split_named(body: str) -> Optional[Tuple[List[str], str]]:
    """把「大写开头的名字串」切成 (组合前缀, 主键写法)。

    · ``Enter``   → ([], "Enter")        —— 单独一个具名键
    · ``Enterr``  → (["Enter"], "r")     —— Enter 和 r 一起按（最长匹配切出来的）
    · ``EscF5``   → (["Esc"], "F5")
    认不出返回 None。
    """
    parts: List[str] = []
    rest = body
    while rest and rest[0].isupper():
        written = _match_named(rest)
        if written is None:
            break
        parts.append(_canon(written))
        rest = rest[len(written):]
    if not parts:
        return None
    if not rest:
        return parts[:-1], parts[-1]
    if len(rest) == 1:
        return parts, rest
    return None


def _parse_key_body(body: str, ctrl: bool, shift: bool, alt: bool,
                    meta: bool) -> Optional[KeySpec]:
    if not body:
        return None

    def make(tok: str, qt: str, *, literal: str = "", numpad: bool = False,
             member: str = "", held: Sequence[str] = ()) -> KeySpec:
        return KeySpec(tok, qt, ctrl=ctrl, shift=shift, alt=alt, meta=meta,
                       literal=literal or tok, numpad=numpad, held=held,
                       member=member)

    if body[0].isupper():
        # 具名键（含 F / 小键盘）：最长匹配；剩下的按组合前缀处理
        split = _split_named(body)
        if split is not None:
            held, main = split
            if main[0].isupper():
                return _make_named(_canon(main), ctrl=ctrl, shift=shift,
                                   alt=alt, meta=meta, held=held)
            spec = _parse_key_body(main, ctrl, shift, alt, meta)
            if spec is None:
                return None
            spec.held = tuple(held)
            return spec
    if len(body) == 1:
        ch = body
        if ch in _BY_DISPLAY:
            # 方向键的箭头字形（"↑"）也是合法写法，归一成 Up
            return _make_named(_BY_DISPLAY[ch], ctrl=ctrl, shift=shift,
                               alt=alt, meta=meta)
        if ch.isalpha():
            # 字母一律小写 —— "Ctrl+O" 与 "^o" 是同一个键（Shift 由修饰键显式写）
            return make(ch.lower(), ch.upper(), member="Key_" + ch.upper())
        if ch.isdigit():
            return make(ch, ch, member="Key_" + ch)
        if ch in SHIFTED_KEYS:
            # 用户直接写了「上符号」本体（"$" "&" 这类）→ 归位到主键 + Shift，
            # 这样 "$" 与 "+4" 得到同一个 spec（用户定的规矩）
            base = SHIFTED_KEYS[ch]
            spec = make(base, base, member=_member_of_char(base))
            spec.shift = True
            return spec
        return make(ch, ch, member=_member_of_char(ch))
    return None


def _parse_accel(text: str) -> Optional[KeySpec]:
    """QKeySequence 文本 → KeySpec（存量数据 / 用户手滑写了老写法）。"""
    ctrl = shift = alt = meta = False
    body = text
    # 小键盘 "Num+1"：先揪出来，免得它的 '+' 被当成分隔符
    numpad = None
    m = _NUM_IN_ACCEL.search(body)
    if m:
        numpad = m.group(1)
        body = (body[:m.start()] + body[m.end():]).strip("+")
    # 退化的「+ 键」写法：Ctrl++ → 主键是加号（= Shift+=）
    plus_key = body.endswith("++")
    if plus_key:
        body = body[:-1]
    parts = [p for p in body.split("+") if p != ""]
    while parts:
        low = parts[0].lower()
        if low in ("ctrl", "control"):
            ctrl = True
        elif low == "shift":
            shift = True
        elif low == "alt":
            alt = True
        elif low in ("meta", "win", "super"):
            meta = True
        else:
            break
        parts.pop(0)
    if numpad is not None:
        canon = _NUMPAD_BY_TEXT.get(numpad)
        if canon is None:
            return None
        return _make_named(canon, ctrl=ctrl, shift=shift, alt=alt, meta=meta,
                           numpad=True)
    if plus_key and not parts:
        # "Ctrl++" 的 `+` 键：在键盘上它就是 Shift+=，所以按记号规矩归位成 +=
        return KeySpec("=", "=", ctrl=ctrl, shift=True, alt=alt, meta=meta,
                       member="Key_Equal")
    if not parts:
        return None
    spec = _parse_key_body("+".join(parts), ctrl, shift, alt, meta)
    if spec is None:
        spec = _parse_key_body("+".join(parts).capitalize(), ctrl, shift, alt, meta)
    return spec


def parse(text) -> Optional[KeySpec]:
    """文本（紧凑记号 **或** QKeySequence 写法）→ KeySpec；认不出返回 None。

    >>> parse("^!+h").code()
    '^+!h'
    >>> parse("Ctrl+Num+1").code()
    '^N1'
    >>> parse("#F11").to_accel()
    'Meta+F11'
    >>> parse("Enterr").code()
    'Enterr'
    """
    if isinstance(text, KeySpec):
        return text
    raw = str(text or "").strip()
    if not raw:
        return None
    if _looks_like_accel(raw):
        return _parse_accel(raw)
    i = 0
    while i < len(raw) and raw[i] in _SYMBOLS:
        i += 1
    if i >= len(raw):
        return None                             # 全是修饰符，没有主键
    flags = {name: False for _, name in MOD_SYMBOLS}
    for sym in raw[:i]:
        flags[_NAME_OF_SYMBOL[sym]] = True
    return _parse_key_body(raw[i:], flags["ctrl"], flags["shift"],
                           flags["alt"], flags["meta"])


# ======================================================================
# 多键（分隔符 |）
# ======================================================================
def split_multi(text) -> List[str]:
    """把「^o|^n」这种多键写法切成一个个写法（认不出的空段丢掉）。"""
    raw = str(text or "")
    return [p.strip() for p in raw.split(SEPARATOR) if p.strip()]


def join_multi(keys) -> str:
    """一串写法 / KeySpec → 一个多键文本（分隔符 |）。"""
    out: List[str] = []
    for k in keys or ():
        s = k.code() if isinstance(k, KeySpec) else normalize(k)
        if s:
            out.append(s)
    return (" " + SEPARATOR + " ").join(out)


def parse_list(texts) -> List[KeySpec]:
    """一串写法 → 一串 KeySpec（认不出的丢掉；单个元素里带 | 也会拆开）。"""
    out: List[KeySpec] = []
    for t in texts or ():
        for piece in split_multi(t) or [t]:
            spec = parse(piece)
            if spec is not None:
                out.append(spec)
    return out


def parse_multi(text) -> List[KeySpec]:
    """多键文本（``^o | ^n``）→ KeySpec 列表。"""
    return parse_list([text])


def normalize(text) -> str:
    """任意写法 → 标准化紧凑记号（认不出返回空串）。"""
    spec = parse(text)
    return spec.code() if spec is not None else ""


def normalize_multi(text) -> List[str]:
    """多键文本 → 标准化记号列表。"""
    return [s.code() for s in parse_multi(text)]


# ======================================================================
# 事件匹配
# ======================================================================
def event_token(key_char: str, keypad: bool = False) -> str:
    """把「事件里的按键」换成匹配 token。

    `key_char` 是小写字母 / 数字 / 具名（"up"）。带小键盘修饰的数字换成
    `num1` 这种 —— 这样 `N1` 与 `1` 不会互相误触。
    """
    k = str(key_char or "").lower()
    if keypad and len(k) == 1 and k.isdigit():
        return "num%s" % k
    return k


def member_token(member: str, keypad: bool = False) -> Optional[str]:
    """Qt.Key 成员名 → 匹配 token（事件 / QKeySequence 反查的**唯一**入口）。"""
    if not member:
        return None
    if keypad and member in _NUMPAD_BY_MEMBER:
        canon = _NUMPAD_BY_MEMBER[member]
        return NAMED_KEYS[canon][1] if canon in NAMED_KEYS else None
    canon = _BY_MEMBER.get(member)
    if canon is not None:
        return NAMED_KEYS[canon][1]
    ch = _member_char(member)
    if ch is None:
        return None
    if keypad and ch.isdigit():
        return "num%s" % ch
    return ch


def from_member(member: str, ctrl: bool = False, shift: bool = False,
                alt: bool = False, meta: bool = False,
                keypad: bool = False) -> Optional[KeySpec]:
    """Qt.Key 成员名 + 修饰键 → KeySpec（事件反查 / QKeySequence 归一）。

    上符号（``!`` ``+`` ``|`` ``^`` …）会自动归位成「主键 + Shift」，
    跟用户手写 ``+1`` / ``+=`` 得到同一个 KeySpec。
    """
    if not member:
        return None
    if keypad and member in _NUMPAD_BY_MEMBER:
        canon = _NUMPAD_BY_MEMBER[member]
        if canon not in NAMED_KEYS:
            ch = _member_char(member)
            return None if ch is None else KeySpec(
                ch, ch, ctrl=ctrl, shift=shift, alt=alt, meta=meta,
                literal=ch, numpad=True, member=member)
        return _make_named(canon, ctrl=ctrl, shift=shift, alt=alt, meta=meta,
                           numpad=True)
    canon = _BY_MEMBER.get(member)
    if canon is not None:
        return _make_named(canon, ctrl=ctrl, shift=shift, alt=alt, meta=meta,
                           numpad=canon in NUMPAD_NAMES)
    ch = _member_char(member)
    if ch is None:
        return None
    return KeySpec(ch, ch.upper() if ch.isalpha() else ch, ctrl=ctrl,
                   shift=shift or _needs_shift(member), alt=alt, meta=meta,
                   literal=ch, member=member)


def find_hit(specs, key_char: str, ctrl: bool, shift: bool, alt: bool = False,
             meta: bool = False, keypad: bool = False):
    """在一串 KeySpec 里找命中的那个（修饰键精确匹配）。"""
    tok = event_token(key_char, keypad)
    for spec in specs:
        if spec.key == tok and not spec.held \
                and spec.mods() == (bool(ctrl), bool(shift), bool(alt), bool(meta)):
            return spec
    return None


# ======================================================================
# 记号说明（设置对话框 / 帮助页用）
# ======================================================================
def notation_help() -> str:
    """一行速查（设置对话框顶部 / 帮助表脚注）。"""
    return ("写法：^=Ctrl  +=Shift  !=Alt  #=Win（一个符号就是一个修饰键）；"
            "多个备用键用 | 隔开；小写字母 / 数字 / 单个符号 = 它本身；"
            "具名键用「大写开头 + 小写」写，最长匹配 —— Enter Esc Tab Space Bksp "
            "Ins Del Home End PgUp PgDn Up Down Left Right F1…F24 N0…N9 "
            "Nplus Nminus Ntimes Ndivide Lctrl Rctrl Lshift Rshift Lwin Rwin …；"
            "要写 ^ ! # + | 这五个符号**本身**，得连 Shift 一起写：+6 +1 +3 += +\\；"
            "具名键后面还能接一个键表示组合：Enterr = Enter+r。"
            "例：^!+h = Ctrl+Shift+Alt+H，^N1 = Ctrl+小键盘1，#F11 = Win+F11。")


def notation_rows() -> List[Tuple[str, str]]:
    """(写法, 含义) 小表 —— 帮助表 / 对话框脚注。"""
    return [
        ("^o", "Ctrl+O"),
        ("+F5", "Shift+F5"),
        ("!Up", "Alt+↑"),
        ("#F11", "Win+F11"),
        ("^N1", "Ctrl+小键盘 1"),
        ("^+!h", "Ctrl+Shift+Alt+H"),
        ("+6", "^ 这个键本身（Shift+6）"),
        ("+1 / +3", "! / # 这两个键本身"),
        ("+=", "+ 这个键本身（Shift+=）"),
        ("+\\", "| 这个键本身（Shift+\\）"),
        ("^b | F9", "Ctrl+B 或 F9，两个备用键"),
        ("Enterr", "Enter 和 r 一起按（组合）"),
        ("^Del", "Ctrl+Del"),
    ]


#: 按键写法总表：[(分组, [(写法, 说明), ...]), ...] —— 帮助页 / 设置对话框都拿它
KEY_GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("修饰键（一个符号）", ("^", "+", "!", "#")),
    ("分隔符", ("|",)),
    ("普通键", ("a", "z", "0", "9", "-", "=", ",", ".", "/", ";", "'",
              "[", "]", "\\", "`")),
    ("上符号要连 Shift 一起写", ("+6", "+1", "+3", "+=", "+\\")),
    ("编辑 / 控制键", ("Enter", "Esc", "Tab", "Space", "Bksp", "Ins", "Del",
                   "Home", "End", "PgUp", "PgDn", "Menu", "Pause", "PrtSc",
                   "ScrLk", "Caps", "NumLk", "SysRq", "Help")),
    ("方向键", ("Up", "Down", "Left", "Right")),
    ("功能键", tuple("F%d" % i for i in range(1, 25))),
    ("小键盘", ("N0", "N1", "N2", "N5", "N9", "Nplus", "Nminus", "Ntimes",
              "Ndivide", "Ndot", "Nenter", "Nequal")),
    ("左右修饰键（只作说明）", ("Lctrl", "Rctrl", "Lshift", "Rshift",
                        "Lalt", "Ralt", "Lwin", "Rwin")),
    ("多媒体 / 系统键", ("Mute", "VolUp", "VolDown", "Play", "Stop", "Prev",
                    "Next", "Mail", "Calc", "BrightUp", "BrightDown")),
)

#: 上面每一条的说明文字
KEY_NOTES: Dict[str, str] = {
    "^": "Ctrl", "+": "Shift", "!": "Alt", "#": "Win（Meta）",
    "|": "多个备用键之间的分隔符（如 ^o | ^n）",
    "a": "字母键：直接写小写", "z": "字母键：直接写小写",
    "0": "数字键：直接写数字", "9": "数字键：直接写数字",
    "-": "符号键：直接写它本身",
    "=": "符号键：直接写它本身", ",": "逗号键",
    ".": "句点键", "/": "斜杠键", ";": "分号键", "'": "引号键",
    "[": "左方括号", "]": "右方括号", "\\": "反斜杠", "`": "反引号",
    "+6": "^ 这个键本身（Shift+6）", "+1": "! 这个键本身（Shift+1）",
    "+3": "# 这个键本身（Shift+3）", "+=": "+ 这个键本身（Shift+=）",
    "+\\": "| 这个键本身（Shift+\\）",
    "Enter": "主回车", "Nenter": "小键盘回车",
    "Esc": "取消 / Esc", "Tab": "制表", "Space": "空格",
    "Bksp": "退格", "Ins": "插入", "Del": "删除",
    "Home": "行首 / 文档头", "End": "行尾 / 文档尾",
    "PgUp": "上一页", "PgDn": "下一页", "Menu": "菜单键（右键菜单）",
    "Pause": "暂停 / Break", "PrtSc": "打印屏幕", "ScrLk": "滚动锁定",
    "Caps": "大写锁定", "NumLk": "数字锁定", "SysRq": "系统请求",
    "Help": "帮助键",
    "Up": "上（显示成 ↑）", "Down": "下（↓）", "Left": "左（←）", "Right": "右（→）",
    "N0": "小键盘数字", "N1": "小键盘数字", "N2": "小键盘数字",
    "N5": "小键盘数字", "N9": "小键盘数字",
    "Nplus": "小键盘 +", "Nminus": "小键盘 -", "Ntimes": "小键盘 *",
    "Ndivide": "小键盘 /", "Ndot": "小键盘 .", "Nequal": "小键盘 =",
    "Lctrl": "左 Ctrl（单按；组合请用 ^）", "Rctrl": "右 Ctrl",
    "Lshift": "左 Shift（组合请用 +）", "Rshift": "右 Shift",
    "Lalt": "左 Alt（组合请用 !）", "Ralt": "右 Alt",
    "Lwin": "左 Win（组合请用 #）", "Rwin": "右 Win",
    "Mute": "静音", "VolUp": "音量 +", "VolDown": "音量 -",
    "Play": "播放 / 暂停", "Stop": "停止", "Prev": "上一曲", "Next": "下一曲",
    "Mail": "邮件", "Calc": "计算器",
    "BrightUp": "屏幕变亮", "BrightDown": "屏幕变暗",
}


def key_table_rows() -> List[Tuple[str, List[Tuple[str, str]]]]:
    """按键写法总表：[(分组, [(写法, 说明), ...]), ...]。"""
    out: List[Tuple[str, List[Tuple[str, str]]]] = []
    for group, keys in KEY_GROUPS:
        rows: List[Tuple[str, str]] = []
        for key in keys:
            if key.startswith("F") and key[1:].isdigit():
                note = "F%d 功能键" % int(key[1:])
            elif key.startswith("N") and key[1:].isdigit():
                note = "小键盘数字"
            else:
                note = KEY_NOTES.get(key, "")
            rows.append((key, note))
        out.append((group, rows))
    return out


def key_table_text() -> str:
    """总表的纯文本版（测试 / 终端速查）。"""
    lines: List[str] = []
    for group, rows in key_table_rows():
        lines.append("【%s】%s" % (group, "  ".join(
            "%s=%s" % (k, n) if n else k for k, n in rows)))
    return "\n".join(lines)


def notation_rules() -> List[str]:
    """完整规则（帮助页「功能」里当小节用），每条一句。"""
    return [
        "<b>一个符号 = 一个修饰键</b>：<code>^</code>=Ctrl、<code>+</code>=Shift、"
        "<code>!</code>=Alt、<code>#</code>=Win；<code>|</code> 是多个备用键之间的"
        "<b>分隔符</b>（<code>^o | ^n</code> 表示 Ctrl+O 或 Ctrl+N 都行）。",
        "<b>普通键</b>直接写它本来的样子：小写字母 <code>a</code>…<code>z</code>、"
        "数字 <code>0</code>…<code>9</code>、单个符号 <code>, . / ; ' [ ] - = \\ `</code>。"
        "逗号也是普通键，所以才不用逗号做分隔符。",
        "<b>具名键</b>用「大写字母开头 + 后面跟小写字母」写，解析时<b>最长匹配</b>："
        "<code>Enter</code>、<code>Esc</code>、<code>Tab</code>、<code>Space</code>、"
        "<code>Bksp</code>、<code>Ins</code>、<code>Del</code>、<code>Home</code>、"
        "<code>End</code>、<code>PgUp</code>、<code>PgDn</code>、"
        "<code>Up</code>/<code>Down</code>/<code>Left</code>/<code>Right</code>、"
        "<code>F1</code>…<code>F24</code>、小键盘 <code>N0</code>…<code>N9</code> / "
        "<code>Nplus</code> / <code>Nminus</code> / <code>Ntimes</code> / "
        "<code>Ndivide</code> / <code>Nenter</code>、左右修饰键 "
        "<code>Lctrl</code> / <code>Rctrl</code> / <code>Lshift</code> / "
        "<code>Rshift</code> / <code>Lalt</code> / <code>Ralt</code> / "
        "<code>Lwin</code> / <code>Rwin</code>、多媒体 "
        "<code>Mute</code> / <code>VolUp</code> / <code>Play</code> …。",
        "因为是最长匹配，<code>Enterr</code> 会切成 <code>Enter</code> + <code>r</code>"
        "（= 两个键<b>一起按</b>的组合），而不会切成 <code>En</code> 加一堆字母。",
        "<b>上符号要连 Shift 一起写</b>：<code>^ ! # + |</code> 这五个符号本身也是"
        "键盘上的键，但它们是「上符号」（按着 Shift 才打得出来），所以写它们本体要"
        "把 Shift 写出来：<code>+6</code>=<code>^</code>、<code>+1</code>=<code>!</code>、"
        "<code>+3</code>=<code>#</code>、<code>+=</code>=<code>+</code>、"
        "<code>+\\</code>=<code>|</code>。"
        "正因为记号里的这几个符号永远只当修饰键 / 分隔符用，才不会有歧义。",
        "组合（<code>Enterr</code> 这种）认得出来、写得出来、也显示得对，但 Qt 只支持"
        "「修饰键 + 一个主键」，所以<b>装不上</b> —— 设置对话框会当场标红。真要用"
        "组合请改用修饰键符号。",
    ]
