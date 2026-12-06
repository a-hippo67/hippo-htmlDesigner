/* ==========================================================================
   assets/canvas.js — 画布侧的交互脚本（跑在包装页里，不跑在用户文档里）
   --------------------------------------------------------------------------
   为什么是「包装页 + 沙箱 iframe」：
     用户文档塞进 sandbox="allow-same-origin"（**不给** allow-scripts）的
     srcdoc iframe 里 —— 浏览器自己就会拦下文档里的 <script>，不需要我们
     去改写用户的代码；同时父页仍在同一 origin 上，能自由读写子文档 DOM。
     这条链路和 HTML 版完全一致，只是由 Chromium 内核原样执行。

   一份文档一个 iframe，注册在 docs 表里。切标签是 attach/detach（iframe
   摘下来但文档还活着），滚动位置与展开状态不丢。
   ========================================================================== */
window.HDCanvas = (function () {
  'use strict';

  var INJECT_ID = 'hd-injected';
  var INJECT_CSS = [
    '.hd-hover{outline:2px dashed rgba(47,111,237,.9)!important;outline-offset:1px!important;',
    'transform:scale(1.02)!important;transition:transform .12s ease,outline-color .12s ease!important;',
    'cursor:default!important;}',
    '.hd-sel{outline:2px solid #2f6fed!important;outline-offset:1px!important;',
    'transition:outline-color .12s ease!important;}',
    '.hd-cell-sel{background-color:rgba(47,111,237,.14)!important;}',
    '.hd-cell-anchor{outline:2px solid #2f6fed!important;outline-offset:-2px!important;}'
  ].join('');

  var docs = {};          // id -> 文档会话
  var order = [];         // 与 Python 侧标签顺序同步，只为 attach 时插对位置
  var stage = null;
  var bridge = null;
  var callSeq = 0;
  var pendingCalls = {};

  /* ---------------------------------------------------------------- 工具 */

  function jsonable(v) { return JSON.stringify(v === undefined ? null : v); }

  function guard(label, fn) {
    return function (e) {
      try {
        return fn.call(this, e);
      } catch (err) {
        if (bridge) bridge.log('error', label + ': ' + err.message, 0, 'canvas.js');
        return false;
      }
    };
  }

  function pathOf(el, root) {
    var path = [], cur = el;
    while (cur && cur !== root && cur.parentNode) {
      path.unshift(Array.prototype.indexOf.call(cur.parentNode.children, cur));
      cur = cur.parentNode;
    }
    return cur === root ? path : null;
  }

  function elAtPath(root, path) {
    if (!root || !path || !path.length) return null;
    var cur = root;
    for (var i = 0; i < path.length; i++) {
      if (!cur || !cur.children || !cur.children[path[i]]) return null;
      cur = cur.children[path[i]];
    }
    return cur === root ? null : cur;
  }

  /** JSON.parse 的宽容版：拿不到就用兜底值，别让一个坏参数把整条链炸掉。 */
  function parseJson(text, dft) {
    if (text == null) return dft;
    if (typeof text !== 'string') return text;
    if (!text.length) return dft;
    try { return JSON.parse(text); } catch (e) { return dft; }
  }

  /** 按路径取元素。路径拿不到、节点不存在都返回 null —— 调用方一律当「没拿到」处理。 */
  function elOf(id, pathJson) {
    return elAtPath(rootOf(id), parseJson(pathJson, null));
  }

  function isEditableTarget(t, doc) {
    if (!t || t.nodeType !== 1) return false;
    if (t === doc.documentElement || t === doc.head || t === doc.body) return false;
    if (t.id === INJECT_ID) return false;
    if (t.tagName === 'HTML' || t.tagName === 'HEAD') return false;
    return true;
  }

  function samePath(a, b) {
    if (!a || !b || a.length !== b.length) return false;
    for (var i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
    return true;
  }

  function intOf(v) { var n = parseInt(v, 10); return (isNaN(n) || n < 1) ? 1 : n; }

  /** 把 <table> 摊成占位矩阵：grid[r][c] = {el, r, c, rs, cs}。
      细节编辑的槽位高亮要用它 —— 算法与 Python 侧 TableModel.matrix 对齐。 */
  function tableMatrix(t) {
    var grid = [], nCols = 0;
    Array.prototype.forEach.call(t.rows || [], function (tr, r) {
      if (!grid[r]) grid[r] = [];
      var c = 0;
      Array.prototype.forEach.call(tr.cells, function (cell) {
        while (grid[r][c]) c++;
        var rs = intOf(cell.getAttribute('rowspan'));
        var cs = intOf(cell.getAttribute('colspan'));
        for (var i = 0; i < rs; i++) {
          if (!grid[r + i]) grid[r + i] = [];
          for (var j = 0; j < cs; j++) {
            grid[r + i][c + j] = { el: cell, r: r, c: c, rs: rs, cs: cs };
          }
        }
        c += cs;
        if (c > nCols) nCols = c;
      });
    });
    for (var k = 0; k < grid.length; k++) {
      if (grid[k] && grid[k].length > nCols) nCols = grid[k].length;
    }
    return { grid: grid, nRows: (t.rows || []).length, nCols: nCols };
  }

  /* ---------------------------------------------------------------- 会话 */

  function session(id) { return docs[id] || null; }

  function contentDoc(id) {
    var s = session(id);
    return s && s.frame ? s.frame.contentDocument : null;
  }

  function rootOf(id) {
    var d = contentDoc(id);
    return d ? d.documentElement : null;
  }

  function injectStyle(d) {
    var s = d.getElementById(INJECT_ID);
    if (!s) {
      s = d.createElement('style');
      s.id = INJECT_ID;
      s.setAttribute('data-hd', 'injected');   // 序列化时靠它剔除
      (d.head || d.documentElement).appendChild(s);
    }
    s.textContent = INJECT_CSS;
  }

  /* 就地替换 DOM：不重载 iframe —— 画布不闪、滚动位置不丢，
     也不会出现 contentDocument 短暂是空壳的窗口期让面板操作踩空。 */
  function replaceDom(d, html) {
    var parsed;
    try { parsed = new DOMParser().parseFromString(html, 'text/html'); }
    catch (e) { parsed = null; }
    if (!parsed || !parsed.documentElement) return false;

    var cur = d.documentElement, src = parsed.documentElement;
    Array.prototype.slice.call(cur.attributes).forEach(function (a) {
      cur.removeAttribute(a.name);
    });
    Array.prototype.slice.call(src.attributes).forEach(function (a) {
      cur.setAttribute(a.name, a.value);
    });
    while (cur.firstChild) cur.removeChild(cur.firstChild);
    Array.prototype.slice.call(src.childNodes).forEach(function (n) {
      cur.appendChild(d.importNode(n, true));
    });
    return true;
  }

  function applySel(s) {
    var d = contentDoc(s.id);
    if (!d) return;
    Array.prototype.slice.call(d.querySelectorAll('.hd-sel'))
      .forEach(function (n) { n.classList.remove('hd-sel'); });
    var el = curSelected(s);
    if (el) el.classList.add('hd-sel');
  }

  function curSelected(s) {
    var d = contentDoc(s.id);
    if (!d || !d.documentElement || !s.selectedPath) return null;
    return elAtPath(d.documentElement, s.selectedPath);
  }

  function setHover(s, el) {
    if (s.hoverEl === el) return;
    if (s.hoverEl) s.hoverEl.classList.remove('hd-hover');
    s.hoverEl = el;
    if (el) el.classList.add('hd-hover');
  }

  /* 首次渲染走 srcdoc，加载完在这里收尾。 */
  function afterLoad(s) {
    // 标签可能在本帧加载完成前就被关掉了 —— 此时会话已经不在表里
    if (!docs[s.id]) return;
    var d = s.frame.contentDocument;
    if (!d) return;
    injectStyle(d);
    bind(s);
    s.rendered = true;
    s.ready = true;
    applySel(s);
    if (bridge) bridge.docReady(s.id);
  }

  /* ---------------------------------------------------------------- 事件 */

  function bind(s) {
    var d = s.frame.contentDocument;
    if (!d) return;

    d.addEventListener('mouseover', guard('mouseover', function (e) {
      var t = e.target;
      if (!isEditableTarget(t, d)) return;
      setHover(s, t);
      report(s, t, e);
    }), true);

    d.addEventListener('mouseout', guard('mouseout', function (e) {
      var t = e.target;
      if (s.hoverEl === t) {
        t.classList.remove('hd-hover');
        s.hoverEl = null;
        if (bridge) bridge.hoverChanged(s.id, '');
      }
    }), true);

    d.addEventListener('click', guard('click', function (e) {
      var t = e.target;
      e.preventDefault();
      e.stopPropagation();
      if (!isEditableTarget(t, d)) return;      // 点空白 → 什么都不做，选中不取消
      var path = pathOf(t, d.documentElement);
      if (!path) return;
      if (s.selectedPath && samePath(s.selectedPath, path)) {
        if (bridge) bridge.requestEditText(s.id, jsonable(path));
      } else {
        s.selectedPath = path;
        applySel(s);
        if (bridge) bridge.selectionChanged(s.id, jsonable(path));
      }
    }), true);

    d.addEventListener('contextmenu', guard('contextmenu', function (e) {
      var t = e.target;
      e.preventDefault();
      e.stopPropagation();
      if (!isEditableTarget(t, d)) return;
      var path = pathOf(t, d.documentElement);
      if (!path) return;
      var f = s.frame.getBoundingClientRect();
      if (bridge) bridge.contextMenu(s.id, jsonable(path),
        Math.round(f.left + e.clientX), Math.round(f.top + e.clientY));
    }), true);

    // 表单控件在编辑态不该真的提交 / 跳转
    d.addEventListener('submit', function (e) { e.preventDefault(); }, true);
  }

  /* ---------------------------------------------------- 属性「来源」收集
     一个元素的「属性」其实来自两个命名空间，混在一起看必然自相矛盾
     （`display="none"` 是标签上的 HTML 属性，浏览器根本不当 CSS 用；
      真正生效的 display 来自 .btn 规则）—— 所以这里分开收，并且各自去重：

        · 标签属性（source=attr）——元素标签上直接写的，同名只留一条
        · CSS 声明（source=inline|id|class|tag）——按层叠优先级去重：
          内联 style > #id 规则 > .class 规则 > 标签选择器规则

     返回 [[name, value, source], ...]；`style` 属性本身不列（它拆成了 inline 声明）。 */
  var PROP_RANK = { inline: 4, id: 3, class: 2, tag: 1 };

  //: 编辑器自己挂的高亮类 —— 和 util / serialize 里那份是同一套。
  //: 它们绝不能被当成「用户的 class」或「用户的样式」露出去（选中一个元素
  //: 就会因为 `.hd-sel` 多出一串 outline-* / transition-*）。
  var RUNTIME_CLASS = /^(hd-sel|hd-hover|hd-cell-sel|hd-cell-anchor)$/;

  function cleanClass(value) {
    return String(value == null ? '' : value).split(/\s+/).filter(function (c) {
      return c && !RUNTIME_CLASS.test(c);
    }).join(' ');
  }

  function cssSourceOf(selector) {
    if (selector.indexOf('#') >= 0) return 'id';
    if (selector.indexOf('.') >= 0) return 'class';
    return 'tag';
  }

  function collectProps(el, d) {
    var best = {};                       // CSS 命名空间：name -> [value, source]
    function put(name, value, source) {
      name = String(name == null ? '' : name).trim().toLowerCase();
      if (!name) return;
      var cur = best[name];
      if (!cur || PROP_RANK[source] > PROP_RANK[cur[1]]) best[name] = [value, source];
    }
    function walk(rules) {
      for (var r = 0; r < rules.length; r++) {
        var rule = rules[r];
        if (rule.cssRules && !rule.selectorText) { walk(rule.cssRules); continue; }
        if (!rule.selectorText || !rule.style) continue;
        var hit = false;
        try { hit = el.matches(rule.selectorText); } catch (e) { hit = false; }
        if (!hit) continue;
        var src = cssSourceOf(rule.selectorText);
        for (var i = 0; i < rule.style.length; i++) {
          var p = rule.style[i];
          put(p, rule.style.getPropertyValue(p), src);
        }
      }
    }
    var sheets = (d && d.styleSheets) || [];
    for (var s = 0; s < sheets.length; s++) {
      var sheet = sheets[s];
      var owner = sheet.ownerNode;
      // 跳过编辑器注入的高亮样式表（`<style data-hd="injected">`）——
      // 那是画布自己的选中 / 悬停描边，不是用户写的规则。
      if (owner && owner.getAttribute
          && owner.getAttribute('data-hd') === 'injected') continue;
      var rules = null;
      try { rules = sheet.cssRules; } catch (e) { rules = null; }   // 跨域表跳过
      if (rules) walk(rules);
    }
    var st = el.style;                   // 内联 style 比任何规则都高
    if (st) {
      for (var j = 0; j < st.length; j++) {
        var q = st[j];
        put(q, st.getPropertyValue(q), 'inline');
      }
    }
    var out = [];
    Array.prototype.forEach.call(el.attributes || [], function (a) {
      if (a.name.indexOf('data-hd') === 0 || a.name === 'style') return;
      var v = a.value;
      if (a.name === 'class') {
        v = cleanClass(v);               // 去掉 hd-sel / hd-hover 之类
        if (!v) return;                  // 只剩编辑器临时类 → 当它没有
      }
      out.push([a.name, v, 'attr']);
    });
    Object.keys(best).forEach(function (k) {
      out.push([k, best[k][0], best[k][1]]);
    });
    return out;
  }

  function report(s, el, e) {
    var d = contentDoc(s.id);
    if (!d) return;
    var f = s.frame.getBoundingClientRect();
    var props = [];
    try { props = collectProps(el, d); } catch (err) { props = []; }
    if (bridge) {
      bridge.hoverChanged(s.id, jsonable({
        tag: el.tagName.toLowerCase(),
        props: props,
        x: Math.round(f.left + e.clientX),
        y: Math.round(f.top + e.clientY),
        w: Math.round(f.width),
        h: Math.round(f.height)
      }));
    }
  }

  /* --------------------------------------------------- 属性值里的控制字符
     DOM 序列化会把属性值里的换行 / 制表符**原样**写出来 —— 源码里就成了
     「折行的属性」，看着乱，别的工具读着也容易散。这里先把它们换成私有区
     哨兵，序列化完再换回字符引用（`&#10;` / `&#9;`）—— 属性值还是同一个
     字符，源码却是单行的。

     为什么绕这一圈而不用正则扫属性：正则分不清「属性值」和「正文 / 样式表
     里的同形文字」，而 `<style>` / `<script>` 里的字符引用**不会被解码**，
     误改一下就是把样式写坏。走 DOM 就只碰得到真正的属性。

     哨兵用的是 Unicode 私有区（U+E009/E00A/E00D），正常文档里不会出现；
     万一出现了（计数对不上），就整个不动 —— 宁可留着原样，也不乱改。 */
  var VAL_SENT = {
    from: { '\n': '\uE00A', '\r': '\uE00D', '\t': '\uE009' },
    map: { '\uE00A': '&#10;', '\uE00D': '&#13;', '\uE009': '&#9;' },
    re: /[\uE00A\uE00D\uE009]/g
  };

  function swapValueControls(root) {
    var originals = [];
    var nodes = [root].concat(Array.prototype.slice.call(root.querySelectorAll('*')));
    nodes.forEach(function (n) {
      Array.prototype.slice.call(n.attributes || []).forEach(function (a) {
        var v = a.value, hit = false, out = '';
        for (var i = 0; i < v.length; i++) {
          var ch = v.charAt(i);
          if (VAL_SENT.from[ch]) {
            out += VAL_SENT.from[ch];
            originals.push(ch);
            hit = true;
          } else {
            out += ch;
          }
        }
        if (hit) n.setAttribute(a.name, out);
      });
    });
    return originals;
  }

  function escapeValueControls(html, originals) {
    if (!originals.length) return html;
    var found = html.match(VAL_SENT.re) || [];
    if (found.length !== originals.length) {
      // 文档里本来就有这几个私有区字符 —— 不敢混着换，把哨兵原样还回去
      for (var i = 0; i < originals.length; i++) {
        var sent = VAL_SENT.from[originals[i]];
        html = html.split(sent).join(originals[i]);
      }
      return html;
    }
    return html.replace(VAL_SENT.re, function (m) { return VAL_SENT.map[m]; });
  }

  /* ---------------------------------------------------------------- 桥 */

  function post(name, args, cb) {
    if (!bridge || typeof bridge[name] !== 'function') { if (cb) cb(null); return; }
    bridge[name].apply(bridge, args.concat(cb ? [function (v) { cb(v); }] : []));
  }

  /* ---------------------------------------------------------------- 公开 */

  var API = {

    /* ---- 生命周期 ---- */
    boot: function (arg) {
      stage = document.getElementById('stage');
      if (window.qt && qt.webChannelTransport) {
        new QWebChannel(qt.webChannelTransport, function (ch) {
          bridge = ch.objects.hd;
          bridge.ready('canvas');
        });
      } else {
        bridge = null;
      }
      return 'ok';
    },

    ping: function (arg) { return 'pong'; },

    mount: function (id, name, doctype) {
      if (docs[id]) return 'ok';
      var f = document.createElement('iframe');
      f.className = 'hd-canvas';
      f.setAttribute('sandbox', 'allow-same-origin');   // 关键：不执行 js
      f.setAttribute('title', name || id);
      var s = {
        id: id, frame: f, ready: false, rendered: false,
        hoverEl: null, selectedPath: null, pending: [],
        doctype: doctype || '<!DOCTYPE html>'
      };
      docs[id] = s;
      f.addEventListener('load', function () { afterLoad(s); });
      stage.appendChild(f);
      return 'ok';
    },

    unmount: function (id) {
      var s = docs[id];
      if (!s) return 'ok';
      if (s.frame.parentNode) s.frame.parentNode.removeChild(s.frame);
      delete docs[id];
      var i = order.indexOf(id);
      if (i >= 0) order.splice(i, 1);
      return 'ok';
    },

    activate: function (id) {
      Object.keys(docs).forEach(function (k) {
        docs[k].frame.classList.toggle('is-active', k === id);
      });
      if (order.indexOf(id) < 0) order.push(id);
      API.welcome(!!(id && docs[id]));
      return 'ok';
    },

    /** 空态提示的显隐。单独一个口子，方便外壳在「有没有文档」变化时直接同步。 */
    welcome: function (hasDoc) {
      var welcome = document.getElementById('welcome');
      if (welcome) welcome.style.display = hasDoc ? 'none' : 'flex';
      return 'ok';
    },

    reorder: function (idsJson) {
      order = parseJson(idsJson, []) || [];
      return 'ok';
    },

    /** 强制整页重画（标签右键 › 刷新）：丢弃运行时状态，**用当前源码**重来。
        注意 srcdoc 只在 mount 时设过一次，之后改 DOM 都不会同步它 ——
        所以这里必须显式接收 html，否则刷新会倒回打开时的旧版本。 */
    reload: function (id, html, doctype) {
      var s = docs[id];
      if (!s) return 'err:no-session';
      if (doctype) s.doctype = doctype;
      s.ready = false;
      s.rendered = false;
      s.hoverEl = null;
      s.selectedPath = null;
      s.frame.srcdoc = html;
      return 'ok';
    },

    /** 首次渲染走 srcdoc（要有独立文档 + load 事件才能挂交互）；
        之后一律就地替换 DOM —— 画布不闪、滚动位置不丢。
        doctype 可以一起传：源码里改了它，序列化时也要跟着变。 */
    setHtml: function (id, html, doctype) {
      var s = docs[id];
      if (!s) return 'err:no-session';
      if (doctype) s.doctype = doctype;
      var d = s.frame.contentDocument;
      if (!s.rendered || !d || !d.documentElement || !d.body) {
        s.ready = false;
        s.frame.srcdoc = html;
        return 'srcdoc';
      }
      if (!replaceDom(d, html)) {
        s.ready = false;
        s.frame.srcdoc = html;
        return 'srcdoc';
      }
      s.hoverEl = null;
      injectStyle(d);
      s.ready = true;
      applySel(s);
      return 'inplace';
    },

    isReady: function (id) {
      var s = docs[id];
      return s && s.ready ? '1' : '0';
    },

    /* ---- 选中 ---- */
    select: function (id, pathJson) {
      var s = docs[id];
      if (!s) return 'err:no-session';
      s.selectedPath = parseJson(pathJson, null);
      applySel(s);
      return 'ok';
    },

    clearSelection: function (id) {
      var s = docs[id];
      if (!s) return 'err:no-session';
      s.selectedPath = null;
      applySel(s);
      return 'ok';
    },

    selectedPath: function (id) {
      var s = docs[id];
      return jsonable(s ? s.selectedPath : null);
    },

    /** 数一数内容文档里匹配某个 CSS 选择器的元素有几个。
        测试用：确认 hd-sel 之类的运行时类没有越贴越多。 */
    countNodes: function (id, selector) {
      var d = contentDoc(id);
      if (!d || !selector) return 0;
      try { return d.querySelectorAll(selector).length; }
      catch (e) { return -1; }
    },

    /** 在元素上派发一次真点击，走完整的鼠标事件链（测试 / 自动化用）。
        和用户真点一下完全同路：绑定在内容文档上的监听器 → bridge → Python。 */
    click: function (id, pathJson) {
      var el = elOf(id, pathJson);
      var d = contentDoc(id);
      if (!el || !d) return 'err:no-element';
      el.dispatchEvent(new (d.defaultView.MouseEvent)('click', {
        bubbles: true, cancelable: true, clientX: 40, clientY: 40
      }));
      return 'ok';
    },

    /** 在元素上派发一次真 mouseover（测试用，让悬浮浮层走真实链路）。 */
    hover: function (id, pathJson) {
      var el = elOf(id, pathJson);
      var d = contentDoc(id);
      if (!el || !d) return 'err:no-element';
      el.dispatchEvent(new (d.defaultView.MouseEvent)('mouseover', {
        bubbles: true, cancelable: true, clientX: 40, clientY: 40
      }));
      return 'ok';
    },

    /** 派发 mouseout 收掉悬浮（模拟鼠标移开）。 */
    unhover: function (id, pathJson) {
      var el = elOf(id, pathJson);
      var d = contentDoc(id);
      if (!el || !d) return 'err:no-element';
      el.dispatchEvent(new (d.defaultView.MouseEvent)('mouseout', {
        bubbles: true, cancelable: true, clientX: 40, clientY: 40
      }));
      return 'ok';
    },

    /* ---- 读取 ---- */
    serialize: function (id) {
      var s = docs[id];
      var d = contentDoc(id);
      if (!s || !d || !d.documentElement) return '';
      var clone = d.documentElement.cloneNode(true);
      Array.prototype.slice.call(clone.querySelectorAll('[data-hd="injected"]'))
        .forEach(function (n) { n.remove(); });
      Array.prototype.slice.call(clone.querySelectorAll('[class]')).forEach(function (n) {
        var v = cleanClass(n.getAttribute('class'));
        if (v) n.setAttribute('class', v); else n.removeAttribute('class');
      });
      // 结尾**不加**换行：这串文本还会被送回 srcdoc / DOMParser，
      // 而 </html> 之后的换行会被解析器塞进 <body>，每刷新一次就多一个空行。
      var sent = swapValueControls(clone);
      var html = (s.doctype || '<!DOCTYPE html>') + '\n' + clone.outerHTML;
      return escapeValueControls(html, sent);
    },

    stats: function (id) {
      var d = contentDoc(id);
      var n = d ? d.getElementsByTagName('*').length : 0;
      return jsonable({ elements: Math.max(0, n - 1), nodes: n });
    },

    describe: function (id, pathJson) {
      return API.describeEl(rootOf(id) ? elOf(id, pathJson) : null);
    },

    /** 元素的可读标签。编辑器自己的临时高亮类要剔掉 ——
        否则状态栏会显示成 `body.hd-sel`，那是编辑器自己造成的噪声。 */
    describeEl: function (el) {
      if (!el) return '';
      var tag = el.tagName ? el.tagName.toLowerCase() : '?';
      var cls = (el.className && typeof el.className === 'string')
        ? el.className.split(/\s+/).filter(function (c) {
            return c && !/^hd-(sel|hover|cell-sel|cell-anchor)$/.test(c);
          }).join(' ') : '';
      var label;
      if (el.id) label = tag + '#' + el.id;
      else if (cls) label = tag + '.' + cls.split(/\s+/)[0];
      else {
        var txt = '';
        for (var i = 0; i < el.childNodes.length; i++) {
          if (el.childNodes[i].nodeType === 3) txt += el.childNodes[i].nodeValue;
        }
        txt = txt.replace(/\s+/g, ' ').trim();
        label = txt ? tag + ' 「' + txt.slice(0, 12) + '」' : tag;
      }
      return label;
    },

    attrsOf: function (id, pathJson) {
      var el = elOf(id, pathJson);
      if (!el) return '[]';
      var out = [];
      Array.prototype.forEach.call(el.attributes || [], function (a) {
        if (a.name === 'data-hd') return;
        out.push([a.name, a.value]);
      });
      return jsonable(out);
    },

    /** 属性「三来源」：标签属性 / #id 规则 / .class 规则（+ 内联、标签选择器）。
        每行 [名字, 值, 来源]，两个命名空间各自去重 —— 详见 collectProps。 */
    propsOf: function (id, pathJson) {
      var el = elOf(id, pathJson);
      var d = contentDoc(id);
      if (!el || !d) return '[]';
      return jsonable(collectProps(el, d));
    },

    textOf: function (id, pathJson) {
      var el = elOf(id, pathJson);
      if (!el) return jsonable({ text: '', html: '' });
      return jsonable({ text: el.textContent, html: el.innerHTML });
    },

    childCount: function (id, pathJson) {
      var el = elOf(id, pathJson);
      return el ? String(el.children.length) : '0';
    },

    tagOf: function (id, pathJson) {
      var el = elOf(id, pathJson);
      return el ? el.tagName.toLowerCase() : '';
    },

    /** 取某个元素的计算样式里的一项（页面上真算出来的值，不是声明的）。 */
    computedStyle: function (id, pathJson, prop) {
      var el = elOf(id, pathJson);
      if (!el) return '';
      var d = contentDoc(id);
      var w = d && d.defaultView;
      if (!w || !w.getComputedStyle) return '';
      var v = w.getComputedStyle(el).getPropertyValue(prop);
      return v == null ? '' : String(v);
    },

    /** 读内容文档里的一个全局变量。编辑区里页面脚本不执行，正常就是 undefined；
        预览面板才执行 —— 测试靠它证明「脚本被沙箱拦了」。 */
    getGlobal: function (id, name) {
      var d = contentDoc(id);
      if (!d || !d.defaultView) return 'undefined';
      try {
        var v = d.defaultView[name];
        if (typeof v === 'undefined') return 'undefined';
        if (v === null) return 'null';
        return String(v);
      } catch (e) { return 'undefined'; }
    },

    /* ---- 元素树 ---- */
    tree: function (id) {
      var root = rootOf(id);
      if (!root) return '[]';
      function walk(el, depth) {
        var kids = [];
        Array.prototype.forEach.call(el.children, function (ch) {
          if (ch.id === INJECT_ID) return;
          kids.push(walk(ch, depth + 1));
        });
        return {
          label: API.describe(id, jsonable(pathOf(el, root))),
          path: pathOf(el, root),
          tag: el.tagName.toLowerCase(),
          kids: kids
        };
      }
      var out = [];
      Array.prototype.forEach.call(root.children, function (ch) {
        if (ch.id === INJECT_ID) return;
        out.push(walk(ch, 0));
      });
      return jsonable(out);
    },

    /* ---- 写入 ---- */
    setAttr: function (id, pathJson, name, value) {
      var el = elOf(id, pathJson);
      if (!el) return 'err:no-el';
      if (value === '') el.removeAttribute(name);
      else el.setAttribute(name, value);
      return 'ok';
    },

    removeAttr: function (id, pathJson, name) {
      var el = elOf(id, pathJson);
      if (!el) return 'err:no-el';
      el.removeAttribute(name);
      return 'ok';
    },

    setText: function (id, pathJson, text) {
      var el = elOf(id, pathJson);
      if (!el) return 'err:no-el';
      el.textContent = text;
      applySel(session(id));
      return 'ok';
    },

    setInnerHtml: function (id, pathJson, html) {
      var el = elOf(id, pathJson);
      if (!el) return 'err:no-el';
      el.innerHTML = html;   // 沙箱里 importNode/innerHTML 都不会执行脚本
      applySel(session(id));
      return 'ok';
    },

    deleteEl: function (id, pathJson) {
      var el = elOf(id, pathJson);
      if (!el || !el.parentNode) return 'err:no-el';
      el.parentNode.removeChild(el);
      return 'ok';
    },

    insertHtml: function (id, pathJson, mode, html) {
      var d = contentDoc(id);
      var el = elOf(id, pathJson);
      if (!d || !el) return jsonable({ ok: false });
      var tpl = d.createElement('template');
      tpl.innerHTML = html;
      var frag = d.createDocumentFragment();
      var first = null;
      while (tpl.content.firstChild) {
        var n = tpl.content.firstChild;
        if (!first && n.nodeType === 1) first = n;
        frag.appendChild(n);
      }
      if (mode === 'inside') el.appendChild(frag);
      else if (mode === 'before') el.parentNode.insertBefore(frag, el);
      else el.parentNode.insertBefore(frag, el.nextSibling);
      var s = session(id);
      if (first) {
        s.selectedPath = pathOf(first, d.documentElement);
        applySel(s);
      }
      return jsonable({ ok: true, path: s.selectedPath });
    },

    /* ---- 头标 ---- */
    headInfo: function (id) {
      var d = contentDoc(id);
      if (!d) return jsonable({ title: '', metas: [], links: [] });
      var t = d.querySelector('title');
      var metas = [], links = [];
      Array.prototype.forEach.call(d.querySelectorAll('head meta'), function (m) {
        metas.push({
          name: m.getAttribute('name') || m.getAttribute('charset') ||
                m.getAttribute('property') || '',
          content: m.getAttribute('content') || ''
        });
      });
      Array.prototype.forEach.call(d.querySelectorAll('head link'), function (l) {
        links.push({ rel: l.getAttribute('rel') || '', href: l.getAttribute('href') || '' });
      });
      return jsonable({ title: t ? t.textContent : '', metas: metas, links: links });
    },

    applyHead: function (id, json) {
      var d = contentDoc(id);
      if (!d) return 'err:no-doc';
      var info = parseJson(json, {}) || {};
      var head = d.head || d.querySelector('head');
      if (!head) {
        head = d.createElement('head');
        d.documentElement.insertBefore(head, d.documentElement.firstChild);
      }
      var t = head.querySelector('title');
      if (!t) { t = d.createElement('title'); head.appendChild(t); }
      t.textContent = info.title || '';
      Array.prototype.slice.call(head.querySelectorAll('meta')).forEach(function (m) { m.remove(); });
      (info.metas || []).forEach(function (m) {
        if (!m.name || !String(m.name).trim()) return;
        var node = d.createElement('meta');
        node.setAttribute('name', String(m.name).trim());
        node.setAttribute('content', m.content || '');
        head.appendChild(node);
      });
      Array.prototype.slice.call(head.querySelectorAll('link')).forEach(function (l) { l.remove(); });
      (info.links || []).forEach(function (l) {
        if (!l.rel || !String(l.rel).trim()) return;
        var node = d.createElement('link');
        node.setAttribute('rel', String(l.rel).trim());
        node.setAttribute('href', l.href || '');
        head.appendChild(node);
      });
      return 'ok';
    },

    /* ---- 样式 / 脚本 ---- */
    cssText: function (id) {
      var d = contentDoc(id);
      if (!d) return '';
      var s = d.querySelector('style:not([data-hd="injected"])');
      return s ? s.textContent : '';
    },

    setCssText: function (id, text) {
      var d = contentDoc(id);
      if (!d) return 'err:no-doc';
      var s = d.querySelector('style:not([data-hd="injected"])');
      if (!s) {
        s = d.createElement('style');
        (d.head || d.documentElement).appendChild(s);
      }
      s.textContent = text;
      return 'ok';
    },

    jsText: function (id) {
      var d = contentDoc(id);
      if (!d) return jsonable({ text: '', count: 0 });
      var list = Array.prototype.slice.call(d.querySelectorAll('script:not([src])'));
      return jsonable({
        text: list.map(function (s) { return s.textContent; })
          .join('\n/* ---- 下一个 script ---- */\n'),
        count: list.length
      });
    },

    setJsText: function (id, text) {
      var d = contentDoc(id);
      if (!d) return 'err:no-doc';
      var list = Array.prototype.slice.call(d.querySelectorAll('script:not([src])'));
      var s;
      if (!list.length) {
        s = d.createElement('script');
        (d.body || d.documentElement).appendChild(s);
      } else {
        s = list[0];
        list.slice(1).forEach(function (x) { x.remove(); });
      }
      s.textContent = text;
      return 'ok';
    },

    /* ---- 导出对象（关注点 6） ---- */
    exportJson: function (id) {
      var root = rootOf(id);
      if (!root) return 'null';
      function node(el) {
        if (!el || el.nodeType !== 1) return null;
        if (el.id === INJECT_ID) return null;
        var o = { tag: el.tagName.toLowerCase() }, attrs = {}, i, a;
        for (i = 0; i < el.attributes.length; i++) {
          a = el.attributes[i];
          if (a.name === 'data-hd') continue;
          var v = a.name === 'class' ? a.value.split(/\s+/).filter(function (c) {
            return c && !/^hd-(sel|hover|cell-sel|cell-anchor)$/.test(c);
          }).join(' ') : a.value;
          if (v) attrs[a.name] = v;
        }
        if (Object.keys(attrs).length) o.attributes = attrs;
        var kids = [], text = '';
        Array.prototype.forEach.call(el.childNodes, function (n) {
          if (n.nodeType === 1) { var j = node(n); if (j) kids.push(j); }
          else if (n.nodeType === 3) text += n.nodeValue;
          else if (n.nodeType === 8) (o.comments = o.comments || []).push(n.nodeValue.trim());
        });
        if (text.trim()) o.text = text.replace(/\s+/g, ' ').trim();
        if (kids.length) o.children = kids;
        return o;
      }
      return jsonable(node(root));
    },

    /* ---- 表格：只做 DOM 读写，矩阵与合并数学在 Python 侧 ---- */
    findTable: function (id, pathJson) {
      var el = elOf(id, pathJson);
      if (!el) return jsonable(null);
      var t = el.tagName === 'TABLE' ? el : (el.closest ? el.closest('table') : null);
      if (!t) return jsonable(null);
      return jsonable(pathOf(t, rootOf(id)));
    },

    tableRead: function (id, pathJson) {
      var t = elOf(id, pathJson);
      if (!t) return jsonable(null);
      var rows = [];
      Array.prototype.forEach.call(t.rows, function (tr) {
        var cells = [];
        Array.prototype.forEach.call(tr.cells, function (td) {
          var attrs = {};
          for (var i = 0; i < td.attributes.length; i++) {
            attrs[td.attributes[i].name] = td.attributes[i].value;
          }
          cells.push({
            tag: td.tagName.toLowerCase(),
            rs: parseInt(td.getAttribute('rowspan') || '1', 10) || 1,
            cs: parseInt(td.getAttribute('colspan') || '1', 10) || 1,
            html: td.innerHTML,
            text: td.textContent,
            attrs: attrs,
            section: tr.parentNode && tr.parentNode.tagName === 'THEAD' ? 'thead'
              : (tr.parentNode && tr.parentNode.tagName === 'TFOOT' ? 'tfoot' : 'tbody')
          });
        });
        rows.push({ cells: cells });
      });
      return jsonable({
        rows: rows,
        attrs: (function () {
          var o = {};
          for (var i = 0; i < t.attributes.length; i++) {
            o[t.attributes[i].name] = t.attributes[i].value;
          }
          return o;
        })()
      });
    },

    /** 整表重写：Python 把算好的矩阵写回来。
        表级 rowspan/colspan 之外的行内联样式也按传入的 attrs.style 复原。 */
    tableWrite: function (id, pathJson, modelJson) {
      var d = contentDoc(id);
      var old = elOf(id, pathJson);
      if (!d || !old) return jsonable({ ok: false });
      var model = parseJson(modelJson, {}) || {};

      // 用「模板表」保证 tbody/thead 结构和浏览器一致，再整体换掉
      var host = d.createElement('div');
      var html = '<table';
      Object.keys(model.attrs || {}).forEach(function (k) {
        html += ' ' + k + '="' + String(model.attrs[k]).replace(/"/g, '&quot;') + '"';
      });
      html += '>';
      var lastSection = null, trOpen = false;
      (model.rows || []).forEach(function (row) {
        var section = row.section || 'tbody';
        if (section !== lastSection) {
          if (trOpen) { html += '</tr>'; trOpen = false; }
          if (lastSection) html += '</' + lastSection + '>';
          html += '<' + section + '>';          // 显式写出，省得靠浏览器补 tbody
          lastSection = section;
        }
        if (!trOpen) { html += '<tr>'; trOpen = true; }
        (row.cells || []).forEach(function (c) {
          if (c === null || c === undefined) return;
          var a = [];
          if (c.rs > 1) a.push('rowspan="' + c.rs + '"');
          if (c.cs > 1) a.push('colspan="' + c.cs + '"');
          Object.keys(c.attrs || {}).forEach(function (k) {
            if (k === 'rowspan' || k === 'colspan') return;
            a.push(k + '="' + String(c.attrs[k]).replace(/"/g, '&quot;') + '"');
          });
          var tag = c.tag || 'td';
          html += '<' + tag + (a.length ? ' ' + a.join(' ') : '') + '>'
            + (c.html == null ? '' : c.html) + '</' + tag + '>';
        });
        html += '</tr>';
        trOpen = false;
      });
      if (trOpen) html += '</tr>';
      if (lastSection) html += '</' + lastSection + '>';
      html += '</table>';
      host.innerHTML = html;
      var fresh = host.firstChild;
      if (!fresh) return jsonable({ ok: false });

      old.parentNode.replaceChild(fresh, old);
      applySel(session(id));
      return jsonable({ ok: true, path: pathOf(fresh, rootOf(id)) });
    },

    /* ---- 表格选区高亮（细节编辑用；Python 侧算好槽位，这里只负责上色） ---- */

    clearTableHighlight: function (id) {
      var d = contentDoc(id);
      if (!d) return 'err:no-doc';
      Array.prototype.slice.call(d.querySelectorAll('.hd-cell-sel, .hd-cell-anchor'))
        .forEach(function (n) {
          n.classList.remove('hd-cell-sel');
          n.classList.remove('hd-cell-anchor');
        });
      return 'ok';
    },

    /** selJson = {cells: [[r,c],...], anchor: [r,c]}；槽位按占位矩阵算 */
    tableHighlight: function (id, pathJson, selJson) {
      var d = contentDoc(id);
      var t = elOf(id, pathJson);
      if (!d || !t) return 'err:no-table';
      API.clearTableHighlight(id);
      var sel = parseJson(selJson, {}) || {};
      var m = tableMatrix(t);
      (sel.cells || []).forEach(function (rc) {
        var g = (m.grid[rc[0]] || [])[rc[1]];
        if (g) g.el.classList.add('hd-cell-sel');
      });
      var a = sel.anchor ? (m.grid[sel.anchor[0]] || [])[sel.anchor[1]] : null;
      if (a) a.el.classList.add('hd-cell-anchor');
      return 'ok';
    },

    /** 把某个元素的子元素整成一个表格（细节编辑的转换入口） */
    toTable: function (id, pathJson) {
      var d = contentDoc(id);
      var el = elOf(id, pathJson);
      if (!d || !el) return jsonable({ ok: false });
      var kids = Array.prototype.slice.call(el.children);
      var rows = kids.map(function (child) {
        return { section: 'tbody', cells: [{ tag: 'td', rs: 1, cs: 1, html: child.innerHTML, text: '', attrs: {} }] };
      });
      if (!rows.length) {
        rows = [{ section: 'tbody', cells: [{ tag: 'td', rs: 1, cs: 1, html: '', text: '', attrs: {} }] }];
      }
      var t = d.createElement('table');
      t.setAttribute('border', '1');
      el.innerHTML = '';
      el.appendChild(t);
      // tableWrite 会拿一张新表把 t 换掉（t 就脱离文档了），
      // 所以新路径得用它返回的那个 —— 别再拿旧节点去算 path。
      var wrote = parseJson(API.tableWrite(id, jsonable(pathOf(t, rootOf(id))),
                                           jsonable({ rows: rows, attrs: { border: '1' } })), {}) || {};
      var s = session(id);
      s.selectedPath = wrote.path || null;
      applySel(s);
      return jsonable({ ok: true, path: s.selectedPath });
    }
  };

  return API;
})();

window.addEventListener('load', function () { window.HDCanvas.boot('boot'); });
