/* ==========================================================================
   commands.js — 命令总线（对齐 code=py/designer/commands.py 的 CommandBus）

   命令登记 + 执行入口 + 按键翻译。权威键位在 content/help.js 的
   KEY_DEFAULTS/SHORTCUTS（覆盖也在那边派生），这层只管：
     translate(事件) → 命令名；run(命令)；conflicts() 撞键表；
     install(document) 唯一安装点；matchLocal(组, 事件) 局部键。
   装不上的记号（组合键 / 单按修饰键）记进 skipped，设置对话框拿它标红。
   ========================================================================== */
(function (global) {
  'use strict';
  var HD = global.HD;
  var K = HD.keys;

  var bus = {
    log: [],                 // 最近执行过的命令名（调试 / 测试用）
    skipped: [],             // [[命令名, 记号]] 认得出但装不上的
    _listeners: [],
    _installed: null
  };

  /* 订阅：活表一变（改键 / 恢复默认）菜单、帮助表跟着刷 */
  bus.watch = function (fn) { bus._listeners.push(fn); return fn; };
  bus.changed = function () { bus._listeners.forEach(function (fn) { fn(); }); };

  /** 全部命令名（按默认表顺序，去重） */
  bus.names = function () {
    var seen = [], rows = HD.shortcutsLive();
    rows.forEach(function (r) { if (seen.indexOf(r.cmd) < 0) seen.push(r.cmd); });
    return seen;
  };

  bus.rowsOf = function (cmd) {
    return HD.shortcutsLive().filter(function (r) { return r.cmd === cmd; });
  };

  bus.labelOf = function (cmd) {
    var rows = bus.rowsOf(cmd);
    return rows.length ? rows[0].label : cmd;
  };

  /** 命令的加速键（记号数组；覆盖优先 —— 覆盖派生在 help.js） */
  bus.accelsOf = function (cmd) {
    var out = [];
    bus.rowsOf(cmd).forEach(function (r) {
      r.keys.forEach(function (c) { if (out.indexOf(c) < 0) out.push(c); });
    });
    return out;
  };

  /** 运行时改键（设置对话框落在这里；空数组 = 清掉，回到默认） */
  bus.bind = function (cmd, codes) {
    var map = HD.keyOverrides();
    if (codes && codes.length) map[cmd] = codes.slice();
    else delete map[cmd];
    HD.setKeyOverrides(map);
  };

  /** 运行时改导航键位 */
  bus.bindNav = function (dir, codes) {
    var map = HD.navKeys();
    if (codes && codes.length) map[dir] = codes.slice();
    else delete map[dir];
    HD.setNavKeys(map);
  };

  /** 撞键表：记号 → 命令们（只列窗口级、>1 个的；局部键各装各的控件，不算） */
  bus.conflicts = function () {
    var seen = {};
    HD.shortcutsLive().forEach(function (r) {
      if (r.local || r.nav) return;
      r.keys.forEach(function (c) {
        (seen[c] = seen[c] || []).push(r.cmd);
      });
    });
    var out = {};
    for (var c in seen) if (seen[c].length > 1) out[c] = seen[c];
    return out;
  };

  /** 按键 → 命令名（这一层的核心）。找不到返回 null。 */
  bus.translate = function (e) {
    var rows = HD.shortcutsLive();
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      if (r.local) continue;
      for (var j = 0; j < r.keys.length; j++) {
        var specs = K.parse(r.keys[j]);
        if (specs && K.match(specs[0], e)) return r.cmd;
      }
    }
    return null;
  };

  /** 执行一条命令：先问登记的处理器，没有就交给 App.cmd。没处去 → false */
  bus.run = function (name, arg) {
    var h = bus.handlers && bus.handlers[name];
    if (h) { bus.log.push(name); h(arg); return true; }
    if (HD.app && HD.app.cmd) { bus.log.push(name); HD.app.cmd(name); return true; }
    return false;
  };

  /** 局部键：某组（"RICH"）的 [{action, codes}] */
  bus.localBindings = function (group) {
    var prefix = 'sbfkey.' + group + '.';
    var out = {};
    HD.shortcutsLive().forEach(function (r) {
      if (r.cmd.indexOf(prefix) !== 0) return;
      out[r.cmd.slice(prefix.length)] = r.keys;
    });
    return out;
  };

  /** 局部键匹配：事件落在某组的键上 → 动作名（bold / italic …）；否则 null */
  bus.matchLocal = function (group, e) {
    var bind = bus.localBindings(group);
    for (var action in bind) {
      var codes = bind[action];
      for (var i = 0; i < codes.length; i++) {
        var specs = K.parse(codes[i]);
        if (specs && K.match(specs[0], e)) return action;
      }
    }
    return null;
  };

  /* ---------- 元素导航（nav.* 的处理器；方向键不走 QAction 那套） ---------- */
  function navTarget(doc, dir) {
    var cd = doc.contentDoc();
    if (!cd || !cd.documentElement) return null;
    var el = doc.getSelected();
    if (!el) return null;
    if (dir === 'left') {
      return (el.parentElement && el.parentElement !== cd.documentElement)
        ? el.parentElement : null;
    }
    if (dir === 'right') {
      var kids = el.children;
      return kids && kids.length ? kids[0] : null;
    }
    var p = el.parentElement;
    if (!p) return null;
    var sibs = [];
    for (var n = p.firstElementChild; n; n = n.nextElementSibling) sibs.push(n);
    if (sibs.length < 2) return null;
    var i = sibs.indexOf(el);
    if (i < 0) return null;
    return dir === 'up' ? sibs[(i - 1 + sibs.length) % sibs.length]
      : sibs[(i + 1) % sibs.length];
  }

  /* ---------- 安装（唯一安装点；幂等） ---------- */
  function onKey(e) {
    /* 输入框里敲字：只有带修饰键 / 功能键的才归总线（免得打字被吃） */
    var t = e.target;
    var typing = t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' ||
      t.isContentEditable);
    var cmd = bus.translate(e);
    if (!cmd) return;
    if (typing && cmd.indexOf('nav.') === 0) return;  // 文本里 Shift+方向是选字
    /* 细节网格自己用 Shift+方向扩选 —— 网格里的导航键让给网格（py 版：
       外壳事件过滤器看到焦点在网格里就不接导航键，同一规矩） */
    if (cmd.indexOf('nav.') === 0 && t && t.closest &&
        t.closest('.xl-grid')) return;
    e.preventDefault();
    bus.run(cmd, e);
  }

  bus.install = function (root) {
    bus.uninstall();
    root = root || document;
    /* 先把装不上的挑出来记档（设置对话框标红用） */
    bus.skipped = [];
    var bad = bus.conflicts();
    for (var c in bad) {
      bad[c].forEach(function (name) {
        bus.skipped.push([name, c]);
      });
    }
    bus.rowsOfAll().forEach(function (r) {
      r.keys.forEach(function (code) {
        var specs = K.parse(code);
        if (!specs || !K.installable(specs[0])) bus.skipped.push([r.cmd, code]);
      });
    });
    root.addEventListener('keydown', onKey);
    bus._installed = { root: root, fn: onKey };
    return bus;
  };

  bus.rowsOfAll = function () { return HD.shortcutsLive(); };

  bus.uninstall = function () {
    if (bus._installed) {
      bus._installed.root.removeEventListener('keydown', bus._installed.fn);
      bus._installed = null;
    }
  };

  bus.registerHandler = function (name, fn) {
    bus.handlers = bus.handlers || {};
    bus.handlers[name] = fn;
  };

  HD.Commands = bus;

})(window);
