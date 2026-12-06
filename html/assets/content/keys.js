/* ==========================================================================
   content/keys.js — 快捷键记号（对齐 code=py/designer/content/keys.py）

   记号规则（用户 2026-10-01 定稿）：
     ^ = Ctrl   + = Shift   ! = Alt   # = Win   | = 备用键分隔
   这五个都是「上符号」（要按着 Shift 才打得出来），所以想写符号本体就
   连 Shift 一起写：+6 = ^  +1 = !  +3 = #  += = +  +\ = |  ——
   记号里的 ^ 永远不会跟「按了 ^ 这个键」混淆。

   普通键：小写字母、数字、以及 - = , . / ; ' [ ] \ ` 这些不带上档的符号。
   具名键：大写字母开头+后面小写（Enter / PgUp / F11 / Nplus / Lctrl …），
   解析时**最长匹配**，Enterr 切成 Enter + r（组合键，装不上）。
   ========================================================================== */
(function (global) {
  'use strict';
  var HD = global.HD || (global.HD = {});

  var MODS = [['^', 'ctrl'], ['+', 'shift'], ['!', 'alt'], ['#', 'meta']];
  var MOD_NAMES = { ctrl: 'Ctrl', shift: 'Shift', alt: 'Alt', meta: 'Meta' };
  var SEP = '|';

  /* 「上符号」→ 它本体所在的主键 */
  var SHIFTED = { '!': '1', '@': '2', '#': '3', '$': '4', '%': '5', '^': '6',
    '&': '7', '*': '8', '(': '9', ')': '0', '_': '-', '+': '=', '{': '[',
    '}': ']', '|': '\\', ':': ';', '"': "'", '<': ',', '>': '.', '?': '/', '~': '`' };

  /* 具名键：规范名 → [事件 e.key, 显示名]。装不上的（单按修饰键）标 not_install */
  var NAMED = {
    Enter: ['Enter', 'Enter'], Esc: ['Escape', 'Esc'], Tab: ['Tab', 'Tab'],
    Space: [' ', 'Space'], Bksp: ['Backspace', 'Bksp'], Ins: ['Insert', 'Ins'],
    Del: ['Delete', 'Del'], Home: ['Home', 'Home'], End: ['End', 'End'],
    PgUp: ['PageUp', 'PgUp'], PgDn: ['PageDown', 'PgDn'],
    Menu: ['ContextMenu', 'Menu'], Pause: ['Pause', 'Pause'],
    PrtSc: ['PrintScreen', 'PrtSc'], ScrLk: ['ScrollLock', 'ScrLk'],
    Caps: ['CapsLock', 'Caps'], NumLk: ['NumLock', 'NumLk'],
    Up: ['ArrowUp', '↑'], Down: ['ArrowDown', '↓'],
    Left: ['ArrowLeft', '←'], Right: ['ArrowRight', '→']
  };
  for (var i = 1; i <= 24; i++) NAMED['F' + i] = ['F' + i, 'F' + i];
  for (i = 0; i <= 9; i++) NAMED['N' + i] = [String(i), 'Num+' + i];
  (function () {
    var pad = { Nplus: ['+', 'Num++'], Nminus: ['-', 'Num+-'], Ntimes: ['*', 'Num+*'],
      Ndivide: ['/', 'Num+/'], Ndot: ['.', 'Num+.'], Nenter: ['Enter', 'Num+Enter'],
      Nequal: ['=', 'Num+='] };
    for (var k in pad) NAMED[k] = pad[k];
  })();
  /* 单按修饰键：能写、能存，但装不上（谁也不会「单按 Ctrl」当快捷键） */
  var MODKEYS = ['Ctrl', 'Shift', 'Alt', 'Win', 'Lctrl', 'Rctrl', 'Lshift',
    'Rshift', 'Lalt', 'Ralt', 'Lwin', 'Rwin'];
  MODKEYS.forEach(function (n) { NAMED[n] = [n.toLowerCase(), n]; });

  var ALIASES = { Escape: 'Esc', Return: 'Enter', Backspace: 'Bksp', BackSpace: 'Bksp',
    Delete: 'Del', Insert: 'Ins', PageUp: 'PgUp', PageDown: 'PgDn',
    Pgdown: 'PgDn', Pgup: 'PgUp', PgDown: 'PgDn', CapsLock: 'Caps',
    NumLock: 'NumLk', ScrollLock: 'ScrLk', Print: 'PrtSc', PrtScn: 'PrtSc',
    Control: 'Ctrl', Meta: 'Win', Super: 'Win',
    Lcontrol: 'Lctrl', Rcontrol: 'Rctrl', LControl: 'Lctrl', RControl: 'Rctrl',
    VolumeMute: 'Mute', VolumeUp: 'VolUp', VolumeDown: 'VolDown',
    MediaPlay: 'Play', MediaStop: 'Stop', MediaNext: 'Next',
    MediaPrevious: 'Prev', MediaPrev: 'Prev' };
  ['Mute', 'VolUp', 'VolDown', 'Play', 'Stop', 'Prev', 'Next'].forEach(function (n) {
    NAMED[n] = [n.toLowerCase(), n];
  });

  /* 写法 → 规范名（含别名），解析时最长匹配 */
  var LOOKUP = {};
  for (var name in ALIASES) LOOKUP[name] = ALIASES[name];
  for (name in NAMED) if (!(name in LOOKUP)) LOOKUP[name] = name;
  var NAMES_BY_LEN = Object.keys(LOOKUP).sort(function (a, b) {
    return b.length - a.length || (a < b ? -1 : 1);
  });

  var PLAIN_SYMS = '-=,./;\'[]\\`';
  var NOT_INSTALLABLE = {};
  MODKEYS.forEach(function (n) { NOT_INSTALLABLE[n] = true; });
  var NUMPAD = {};
  for (i = 0; i <= 9; i++) NUMPAD['N' + i] = true;
  ['Nplus', 'Nminus', 'Ntimes', 'Ndivide', 'Ndot', 'Nenter', 'Nequal']
    .forEach(function (n) { NUMPAD[n] = true; });

  /* ---------- 解析 ---------- */

  /** 一段记号（不含 |）→ spec {ctrl,shift,alt,meta,name,combo}；认不出 → null */
  function parseOne(text) {
    var spec = { ctrl: false, shift: false, alt: false, meta: false, name: '', combo: false };
    var keys = [];
    var s = String(text == null ? '' : text).trim();
    if (!s) return null;
    var pos = 0;
    while (pos < s.length) {
      var c = s.charAt(pos);
      var mod = null;
      for (var m = 0; m < MODS.length; m++) if (MODS[m][0] === c) { mod = MODS[m][1]; break; }
      if (mod) { spec[mod] = true; pos++; continue; }
      /* 具名键：大写开头，最长匹配 */
      if (c >= 'A' && c <= 'Z') {
        var hit = null;
        for (var n = 0; n < NAMES_BY_LEN.length; n++) {
          var nm = NAMES_BY_LEN[n];
          if (s.substr(pos, nm.length) === nm) { hit = nm; break; }
        }
        if (!hit) return null;
        keys.push(LOOKUP[hit]);                        // 别名归一化：Escape → Esc
        pos += hit.length;
        continue;
      }
      /* 小写字母 / 数字 / 普通符号 */
      if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || PLAIN_SYMS.indexOf(c) >= 0) {
        keys.push(c); pos++; continue;
      }
      return null;                                   // 上档符号本体要用连 Shift 的写法
    }
    if (!keys.length) return null;
    spec.name = keys[0];
    if (keys.length > 1) spec.combo = true;          // Enterr 这类组合键
    return spec;
  }

  /** 全串（可用 | 分隔多个备用键）→ [spec]；有一段认不出 → null */
  function parse(text) {
    var parts = String(text == null ? '' : text).split(SEP);
    var out = [];
    for (var i = 0; i < parts.length; i++) {
      if (!parts[i].trim()) continue;
      var spec = parseOne(parts[i]);
      if (!spec) return null;
      out.push(spec);
    }
    return out.length ? out : null;
  }

  /** spec → 紧凑记号（给人看、给人改；再喂给 parse 要能还原） */
  function code(spec) {
    var s = (spec.ctrl ? '^' : '') + (spec.shift ? '+' : '') +
      (spec.alt ? '!' : '') + (spec.meta ? '#' : '');
    var name = spec.name;
    if (!/^[a-z0-9]$/.test(name) || spec.shift) {
      /* 符号本体：能直接写的直接写；其余走具名 */
      if (PLAIN_SYMS.indexOf(name) >= 0 && !spec.shift) s += name;
      else s += name;
    } else s += name;
    return s;
  }

  function codesOf(specs) { return specs.map(code); }

  /** spec → 显示文本（菜单 / 帮助表用）："Ctrl+Alt+↑" */
  function accel(spec) {
    var parts = [];
    if (spec.ctrl) parts.push('Ctrl');
    if (spec.shift) parts.push('Shift');
    if (spec.alt) parts.push('Alt');
    if (spec.meta) parts.push('Meta');
    var nm = NAMED[spec.name];
    var disp;
    if (nm) disp = nm[1];
    else if (/^[a-z]$/.test(spec.name)) disp = spec.name.toUpperCase();
    else disp = spec.name;
    parts.push(disp);
    return parts.join('+');
  }

  /** 记号串 → 显示文本（多个备用键用 " / " 连） */
  function accelText(text) {
    var specs = parse(text);
    if (!specs) return '';
    return specs.map(accel).join(' / ');
  }

  /** 装得上吗？组合键 / 单按修饰键装不上 */
  function installable(spec) {
    return !!spec && !spec.combo && !NOT_INSTALLABLE[spec.name];
  }

  /* ---------- 事件匹配 ---------- */

  /** 键盘事件 → 主键名（字母/数字/符号取本名；上档符号还原成主键） */
  function keyOfEvent(e) {
    var k = String(e.key == null ? '' : e.key);
    if (k.length === 1) {
      var lo = k.toLowerCase();
      if (SHIFTED[k] && (e.shiftKey || !/^[a-z]$/.test(lo))) return SHIFTED[k];
      if (k >= 'A' && k <= 'Z') return lo;
      return k;
    }
    /* 具名键：e.key → 规范名（Enter/PgUp 同名；Esc/箭头要翻） */
    if (k === 'Escape') return 'Esc';
    if (k === 'Backspace') return 'Bksp';
    if (k === 'Insert') return 'Ins';
    if (k === 'Delete') return 'Del';
    if (k === 'PageUp') return 'PgUp';
    if (k === 'PageDown') return 'PgDn';
    if (k === 'ArrowUp') return 'Up';
    if (k === 'ArrowDown') return 'Down';
    if (k === 'ArrowLeft') return 'Left';
    if (k === 'ArrowRight') return 'Right';
    if (k === 'ContextMenu') return 'Menu';
    if (k === ' ') return 'Space';
    if (/^F\d{1,2}$/.test(k)) return k;
    return k;                                        // 其余原样（少用）
  }

  /** spec 与事件对上吗？（Ctrl 在 mac 上用 Cmd 顶） */
  function match(spec, e) {
    if (!spec || spec.combo) return false;
    var mod = !!(e.ctrlKey || e.metaKey);
    if (mod !== !!spec.ctrl) return false;
    if (!!e.shiftKey !== !!spec.shift) return false;
    if (!!e.altKey !== !!spec.alt) return false;
    return keyOfEvent(e) === spec.name;
  }

  /* ---------- 按键写法说明（设置对话框的「按键写法说明…」） ---------- */
  function describeRows() {
    var rows = [];
    rows.push(['修饰键 / 分隔符', '^  +  !  #  |', 'Ctrl / Shift / Alt / Win / 备用键分隔']);
    rows.push(['上档符号', '+6 = ^   +1 = !   +3 = #   += = +   +\\ = |',
      '符号本体要连 Shift 一起写，记号里不会混淆']);
    rows.push(['普通键', 'a z 0 9 - = , . / ; \' [ ] \\ `', '写本来的样子']);
    var edit = ['Enter', 'Esc', 'Tab', 'Space', 'Bksp', 'Ins', 'Del', 'Home', 'End',
      'PgUp', 'PgDn', 'Menu', 'Pause', 'PrtSc', 'ScrLk', 'Caps', 'NumLk'];
    rows.push(['编辑键', edit.join(' '), '具名键，大写开头，最长匹配']);
    rows.push(['方向键', 'Up Down Left Right', '显示成箭头 ↑ ↓ ← →']);
    rows.push(['功能键', 'F1 … F24', '']);
    var pad = ['N0 … N9', 'Nplus', 'Nminus', 'Ntimes', 'Ndivide', 'Ndot', 'Nenter', 'Nequal'];
    rows.push(['小键盘', pad.join(' '), '']);
    rows.push(['修饰键（单按）', MODKEYS.join(' '), '只能当说明，装不上快捷键']);
    rows.push(['多媒体', 'Mute VolUp VolDown Play Stop Prev Next', '']);
    rows.push(['组合键', 'Enterr 这类', '两个非修饰键一起按 —— 认得出但装不上，设置里标红']);
    rows.push(['别名', 'Escape=Esc  Return=Enter  Backspace=Bksp  Delete=Del  Insert=Ins\nPageUp=PgUp  PageDown=PgDn  Control=Ctrl  Meta=Win …', '方便从别的写法搬过来']);
    return rows;
  }

  HD.keys = {
    SEP: SEP,
    parse: parse,
    parseOne: parseOne,
    code: code,
    codesOf: codesOf,
    accel: accel,
    accelText: accelText,
    installable: installable,
    keyOfEvent: keyOfEvent,
    match: match,
    describeRows: describeRows,
    isNamed: function (n) { return !!NAMED[n]; }
  };

})(window);
