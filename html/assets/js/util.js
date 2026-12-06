/* ==========================================================================
   util.js — 通用小工具
   全局命名空间 HD（不用 ES module：本地 file:// 下 module 会被 CORS 拦掉）
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD || (global.HD = {});

  /* ---------- DOM ---------- */
  HD.$ = function (sel, root) { return (root || document).querySelector(sel); };
  HD.$$ = function (sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  };

  /** 创建元素：el('div', {class:'x', html:'hi'}, [child]) */
  HD.el = function (tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        var v = attrs[k];
        if (v == null || v === false) return;
        if (k === 'class') node.className = v;
        else if (k === 'text') node.textContent = v;
        else if (k === 'html') node.innerHTML = v;
        else if (k === 'style' && typeof v === 'object') Object.assign(node.style, v);
        else if (k.slice(0, 2) === 'on' && typeof v === 'function') node.addEventListener(k.slice(2), v);
        else if (k === 'dataset' && typeof v === 'object') Object.assign(node.dataset, v);
        else node.setAttribute(k, v === true ? '' : v);
      });
    }
    (children || []).forEach(function (c) {
      if (c == null) return;
      node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    });
    return node;
  };

  /* ---------- 杂项 ---------- */
  var seed = 0;
  HD.uid = function (prefix) { return (prefix || 'id') + '_' + (++seed) + '_' + Date.now().toString(36); };

  HD.clamp = function (v, min, max) { return Math.min(max, Math.max(min, v)); };

  /* ---------- 编辑器临时类 ---------- */
  /* 这些类只服务于「选中 / 悬浮 / 表格选区」的即时高亮，绝不能写进用户的文件 */
  var RUNTIME_CLASS = /^hd-(sel|hover|cell-sel|cell-anchor)$/;

  HD.isRuntimeClass = function (name) { return RUNTIME_CLASS.test(String(name)); };

  /** 把一串 class 里编辑器自己的临时类全部剔除 */
  HD.cleanClass = function (value) {
    return String(value == null ? '' : value).split(/\s+/).filter(function (c) {
      return c && !RUNTIME_CLASS.test(c);
    }).join(' ');
  };

  HD.esc = function (s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  };

  /* ---------- 属性值的写法 ----------
     属性值在**单行输入框**里怎么显示：控制字符写成看得见的转义序列。
     光靠浏览器的转义不够 —— `"` 会被序列化成 &quot;（对，但看不出原样），
     而换行是**真的换行**，在单行框里根本编不出来。所以统一一套写法：

         \n 换行    \r 回车    \t 制表符    \\ 反斜杠    \" 双引号

     存盘时再换回真字符（doc.serialize 会把属性值里的换行写成 &#10;，
     免得源码里出现「折行的属性」）。 */
  var VALUE_ESC = [['\\', '\\\\'], ['\n', '\\n'], ['\r', '\\r'], ['\t', '\\t']];

  /** 真值 → 单行输入框里的写法（控制字符转义）。 */
  HD.encodeValue = function (value) {
    var out = String(value == null ? '' : value);
    VALUE_ESC.forEach(function (pair) { out = out.split(pair[0]).join(pair[1]); });
    return out;
  };

  /* 认得的转义。不认识的（如正则里的 \d）原样留着 —— 别把用户写的东西吃掉。 */
  var UNESCAPE = { n: '\n', r: '\r', t: '\t', '\\': '\\', '"': '"', "'": "'" };

  /** 单行输入框里的写法 → 真值。 */
  HD.decodeValue = function (text) {
    var s = String(text == null ? '' : text);
    var out = '', i = 0, n = s.length;
    while (i < n) {
      var ch = s.charAt(i);
      if (ch === '\\' && i + 1 < n && Object.prototype.hasOwnProperty.call(UNESCAPE, s.charAt(i + 1))) {
        out += UNESCAPE[s.charAt(i + 1)];
        i += 2;
        continue;
      }
      out += ch;
      i += 1;
    }
    return out;
  };

  /** 字节数 → 人类可读 */
  HD.fmtBytes = function (n) {
    if (!n) return '0 B';
    var u = ['B', 'KB', 'MB', 'GB'], i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return (i === 0 ? n : n.toFixed(n < 10 ? 1 : 0)) + ' ' + u[i];
  };

  /** 估算字符串在内存中的占用（UTF-16 粗估 + 对象开销） */
  HD.estimateBytes = function (str) {
    if (!str) return 0;
    var bytes = 0;
    for (var i = 0; i < str.length; i++) bytes += str.charCodeAt(i) > 0xff ? 2 : 1;
    return bytes;
  };

  /** 防抖 */
  HD.debounce = function (fn, wait) {
    var t = 0;
    return function () {
      var self = this, args = arguments;
      clearTimeout(t);
      t = setTimeout(function () { fn.apply(self, args); }, wait || 120);
    };
  };

  /* ---------- 轻提示 ---------- */
  var toastTimer = 0;
  HD.toast = function (msg, kind) {
    var box = HD.$('#toast');
    if (!box) return;
    box.textContent = msg;
    box.className = 'toast show' + (kind ? ' toast-' + kind : '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { box.className = 'toast'; }, 2200);
  };

  /* ---------- 模态框（自己写的，免得被浏览器模态限制卡住） ---------- */
  HD.modal = function (opts) {
    opts = opts || {};
    var wrap = HD.el('div', { class: 'modal-mask' });
    var box = HD.el('div', { class: 'modal' + (opts.wide ? ' modal-wide' : '') });
    var head = HD.el('div', { class: 'modal-head' }, [
      HD.el('span', { class: 'modal-title', text: opts.title || '' }),
      HD.el('button', { class: 'modal-x', title: '关闭', onclick: close, text: '✕' })
    ]);
    var body = HD.el('div', { class: 'modal-body' });
    var foot = HD.el('div', { class: 'modal-foot' });

    if (typeof opts.body === 'string') body.innerHTML = opts.body;
    else if (opts.body) body.appendChild(opts.body);

    var buttons = opts.buttons || [{ label: '关闭', primary: true, onClick: close }];
    buttons.forEach(function (b) {
      foot.appendChild(HD.el('button', {
        class: 'btn' + (b.primary ? ' btn-primary' : ''),
        text: b.label,
        onclick: function () { if (!b.onClick || b.onClick(close) !== false) close(); }
      }));
    });

    box.appendChild(head);
    box.appendChild(body);
    if (buttons.length) box.appendChild(foot);
    wrap.appendChild(box);

    function onMask(e) { if (e.target === wrap && opts.maskClose !== false) close(); }
    function onKey(e) { if (e.key === 'Escape') close(); }
    function close() {
      wrap.classList.remove('show');
      setTimeout(function () { wrap.remove(); }, 140);
      document.removeEventListener('keydown', onKey, true);
    }
    wrap.addEventListener('mousedown', onMask);
    document.addEventListener('keydown', onKey, true);

    document.body.appendChild(wrap);
    requestAnimationFrame(function () { wrap.classList.add('show'); });
    if (opts.focus) {
      var f = HD.$('.modal input, .modal textarea, .modal select', wrap);
      if (f) setTimeout(function () { f.focus(); }, 60);
    }
    return { el: wrap, body: body, close: close };
  };

  /** 生成下拉菜单（`it.node` = 自带 DOM 的自定义行，动态菜单用） */
  function buildMenu(items, onPick) {
    var box = HD.el('div', { class: 'menu-pop' });
    items.forEach(function (it) {
      if (it.divider) { box.appendChild(HD.el('div', { class: 'menu-divider' })); return; }
      if (it.node) { box.appendChild(it.node); return; }
      var row = HD.el('div', {
        class: 'menu-item' + (it.disabled ? ' is-disabled' : ''),
        dataset: { cmd: it.cmd || '' },
        title: it.tip || ''
      }, [
        HD.el('span', { class: 'mi-label', text: it.label }),
        it.accel ? HD.el('span', { class: 'mi-accel', text: it.accel }) : null
      ]);
      if (!it.disabled && it.cmd) {
        row.addEventListener('click', function () { onPick(it.cmd); });
      } else if (it.disabled) {
        row.addEventListener('click', function () { HD.toast('「' + it.label + '」尚未实现', 'warn'); });
      }
      box.appendChild(row);
    });
    return box;
  }
  HD.buildMenu = buildMenu;

})(window);
