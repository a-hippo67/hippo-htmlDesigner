/* ==========================================================================
   doc.js — 一份「打开的文档」的全部状态
   职责：
     · 用 srcdoc + sandbox="allow-same-origin" 渲染 html（不给 allow-scripts → js 不执行）
     · 往渲染文档里注入高亮样式，并绑定 悬浮 / 点击 / 右键
     · 元素定位（路径）、序列化（干净地吐回 html 文本）、历史快照
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD;

  var INJECT_ID = 'hd-injected';
  var INJECT_CSS = [
    '.hd-hover{outline:2px dashed rgba(47,111,237,.9)!important;outline-offset:1px!important;',
    'transform:scale(1.02)!important;transition:transform .12s ease,outline-color .12s ease!important;',
    'cursor:default!important;}',
    '.hd-sel{outline:2px solid #2f6fed!important;outline-offset:1px!important;',
    'transition:outline-color .12s ease!important;}'
  ].join('');

  /* ------------------------------------------------------------------ */
  /* 路径工具：documentElement → 元素，用 children 下标链表示             */
  /* ------------------------------------------------------------------ */
  function pathOf(el, root) {
    var path = [], cur = el;
    while (cur && cur !== root && cur.parentNode) {
      var parent = cur.parentNode;
      path.unshift(Array.prototype.indexOf.call(parent.children, cur));
      cur = parent;
    }
    return cur === root ? path : null;
  }

  function elAtPath(root, path) {
    var cur = root;
    for (var i = 0; i < path.length; i++) {
      if (!cur || !cur.children || !cur.children[path[i]]) return null;
      cur = cur.children[path[i]];
    }
    return cur === root ? null : cur;
  }

  HD.pathOf = pathOf;
  HD.elAtPath = elAtPath;

  /* ------------------------------------------------------------------ */
  /* Doc                                                                */
  /* ------------------------------------------------------------------ */
  function Doc(opts) {
    opts = opts || {};
    this.id = HD.uid('doc');
    this.name = opts.name || '未命名';
    this.fileName = opts.fileName || '';        // 原文件名，含后缀
    this.html = opts.html || HD.BLANK_HTML;
    this.doctype = opts.doctype || '<!DOCTYPE html>';
    this.history = new HD.History(200);
    this.history.push(this.html, '打开');

    this.selectedPath = null;
    this._hoverEl = null;
    this._iframe = null;
    this._ready = false;
    this._rendered = false;      // 是否已经走过一次 srcdoc 渲染（决定后续能否就地替换）
    this._pending = [];          // 文档重载期间排队等就绪的活儿
    this.openedAt = Date.now();

    // 回调（由 app.js 注入）
    this.onChange = opts.onChange || function () {};
    this.onSelect = opts.onSelect || function () {};
    this.onHover = opts.onHover || function () {};
    this.onContextMenu = opts.onContextMenu || function () {};
    this.onEditText = opts.onEditText || function () {};
  }

  /* ---------- 挂载 / 渲染 ---------- */
  Doc.prototype.mount = function (container) {
    var self = this;
    var f = document.createElement('iframe');
    f.className = 'canvas';
    f.setAttribute('sandbox', 'allow-same-origin');   // 关键：不执行 js
    f.setAttribute('title', this.name);
    f.addEventListener('load', function () { self._afterLoad(); });
    container.appendChild(f);
    this._iframe = f;
    this._rendered = false;
    this._render(this.html);
    return f;
  };

  Doc.prototype.unmount = function () {
    if (this._iframe && this._iframe.parentNode) this._iframe.parentNode.removeChild(this._iframe);
    this._iframe = null;
  };

  /** 从画布容器里摘下来（保留 iframe，切回来时不丢滚动位置与展开状态） */
  Doc.prototype.detach = function () {
    if (this._iframe && this._iframe.parentNode) this._iframe.parentNode.removeChild(this._iframe);
  };

  Doc.prototype.attach = function (container) {
    if (this._iframe && !this._iframe.parentNode) container.appendChild(this._iframe);
  };

  Doc.prototype.isAttached = function () {
    return !!(this._iframe && this._iframe.parentNode);
  };

  /**
   * 重新渲染。
   * 首次必须走 srcdoc（要有独立的文档 + load 事件才能挂交互）。
   * 之后一律**就地替换 DOM**：不重载 iframe，画布不闪、滚动位置不丢，
   * 也不会出现 contentDocument 短暂是空壳的窗口期。
   */
  Doc.prototype._render = function (html) {
    if (!this._iframe) return;

    var d = this._iframe.contentDocument;
    if (!this._rendered || !d || !d.documentElement || !d.body) {
      this._ready = false;
      this._iframe.srcdoc = html;
      return;
    }

    var parsed = null;
    try { parsed = new DOMParser().parseFromString(html, 'text/html'); } catch (e) { parsed = null; }
    if (!parsed || !parsed.documentElement) {          // 解析不出来就退回重载
      this._ready = false;
      this._iframe.srcdoc = html;
      return;
    }

    var cur = d.documentElement, src = parsed.documentElement;

    // 根元素属性对齐
    Array.prototype.slice.call(cur.attributes).forEach(function (a) { cur.removeAttribute(a.name); });
    Array.prototype.slice.call(src.attributes).forEach(function (a) { cur.setAttribute(a.name, a.value); });

    // 子节点整体换掉（importNode 不会执行脚本 —— 编辑区本来也不给 allow-scripts）
    while (cur.firstChild) cur.removeChild(cur.firstChild);
    Array.prototype.slice.call(src.childNodes).forEach(function (n) {
      cur.appendChild(d.importNode(n, true));
    });

    this._hoverEl = null;
    this._injectStyle(d);                              // 注入的样式跟着没了，补回来
    this._ready = true;
    this._applySel();
    this.onChange(this);
  };

  /**
   * 强制刷新（标签右键 › 刷新）：丢弃 iframe 里的运行时状态，
   * 从当前源码整页重画（交互重新挂、高亮清零、选中重新套上）。
   */
  Doc.prototype.reload = function () {
    if (!this._iframe) return;
    this._ready = false;
    this._rendered = false;
    this._hoverEl = null;
    this._iframe.srcdoc = this.html;
  };

  /** 首次渲染走 srcdoc，加载完在这里收尾 */
  Doc.prototype._afterLoad = function () {
    // 标签可能在本帧加载完成前就被关掉了 —— 此时 _iframe 已被置空
    if (!this._iframe) return;
    var doc = this._iframe.contentDocument;
    if (!doc) return;
    this._injectStyle(doc);
    this._bind(doc);
    this._rendered = true;
    this._ready = true;
    this._applySel();
    this.onChange(this);

    // 排队的活儿现在可以干了
    var q = this._pending.splice(0);
    for (var i = 0; i < q.length; i++) {
      try { q[i](this); } catch (e) { console.error('[htmlDesigner] 排队任务出错：', e); }
    }
  };

  /** 文档当前处于「可以安全访问 DOM」的状态吗 */
  Doc.prototype.isStable = function () {
    var d = this._iframe && this._iframe.contentDocument;
    return !!(this._ready && d && d.documentElement);
  };

  /**
   * 等到文档就绪再干活。
   * srcdoc 重新加载期间 contentDocument 会短暂是个空壳（documentElement 为 null），
   * 这段时间里的面板操作一律排队，别硬上。
   */
  Doc.prototype.whenReady = function (fn) {
    if (this.isStable()) { fn(this); return; }
    this._pending.push(fn);
  };

  Doc.prototype._injectStyle = function (doc) {
    var s = doc.getElementById(INJECT_ID);
    if (!s) {
      s = doc.createElement('style');
      s.id = INJECT_ID;
      s.setAttribute('data-hd', 'injected');   // 序列化时靠它剔除
      var host = doc.head || doc.documentElement;
      host.appendChild(s);
    }
    s.textContent = INJECT_CSS;
  };

  /* ---------- 交互绑定（父页面监听子文档，sandbox 下同样有效） ---------- */

  /**
   * 事件守卫：单个元素上的怪异常不该把整个编辑器的交互链路带崩。
   * 出错时记进 __hdErrors，方便无头回归测试抓堆栈。
   */
  function guard(label, fn) {
    return function (e) {
      try {
        return fn.call(this, e);
      } catch (err) {
        var box = window.__hdErrors || (window.__hdErrors = []);
        box.push({ label: label, msg: err.message, stack: err.stack || '' });
        console.error('[htmlDesigner] ' + label + ' 处理出错：', err);
        return false;
      }
    };
  }
  HD.guard = guard;

  Doc.prototype._bind = function (doc) {
    var self = this;

    doc.addEventListener('mouseover', guard('mouseover', function (e) {
      var t = e.target;
      if (!isEditableTarget(t, doc)) return;
      self._setHover(t);
      self.onHover(self, t, e);
    }), true);

    doc.addEventListener('mouseout', guard('mouseout', function (e) {
      var t = e.target;
      if (self._hoverEl === t) {
        t.classList.remove('hd-hover');
        self._hoverEl = null;
        self.onHover(self, null, e);
      }
    }), true);

    doc.addEventListener('click', guard('click', function (e) {
      var t = e.target;
      e.preventDefault();
      e.stopPropagation();
      if (!isEditableTarget(t, doc)) return;    // 点空白 → 什么都不做，选中不取消
      var path = pathOf(t, doc.documentElement);
      if (!path) return;
      if (self.selectedPath && samePath(self.selectedPath, path)) {
        self.onEditText(self, t);               // 再次点击 → 编辑文本
      } else {
        self.select(path);
      }
    }), true);

    doc.addEventListener('contextmenu', guard('contextmenu', function (e) {
      var t = e.target;
      e.preventDefault();
      e.stopPropagation();
      if (!isEditableTarget(t, doc)) return;
      self.onContextMenu(self, t, e);
    }), true);

    // 表单控件在预览态不该真的提交 / 跳转
    doc.addEventListener('submit', function (e) { e.preventDefault(); }, true);
  };

  function isEditableTarget(t, doc) {
    if (!t || t.nodeType !== 1) return false;
    if (t === doc.documentElement || t === doc.head || t === doc.body) return false;
    if (t.id === INJECT_ID) return false;
    if (t.tagName === 'HTML' || t.tagName === 'HEAD') return false;
    return true;
  }

  function samePath(a, b) {
    if (a.length !== b.length) return false;
    for (var i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
    return true;
  }

  /* ---------- 悬浮 / 选中 ---------- */
  Doc.prototype._setHover = function (el) {
    if (this._hoverEl === el) return;
    if (this._hoverEl) this._hoverEl.classList.remove('hd-hover');
    this._hoverEl = el;
    if (el) el.classList.add('hd-hover');
  };

  Doc.prototype.select = function (path) {
    this.selectedPath = path;
    this._applySel();
    this.onSelect(this, this.getSelected());
  };

  Doc.prototype._applySel = function () {
    var doc = this.contentDoc();
    if (!doc) return;
    HD.$$('.hd-sel', doc).forEach(function (n) { n.classList.remove('hd-sel'); });
    var el = this.getSelected();
    if (el) el.classList.add('hd-sel');
  };

  Doc.prototype.getSelected = function () {
    var doc = this.contentDoc();
    if (!doc || !this.selectedPath) return null;
    return elAtPath(doc.documentElement, this.selectedPath);
  };

  Doc.prototype.contentDoc = function () {
    return this._iframe ? this._iframe.contentDocument : null;
  };

  Doc.prototype.clearSelection = function () {
    this.selectedPath = null;
    this._applySel();
    this.onSelect(this, null);
  };

  /* ---------- 序列化 ---------- */
  Doc.prototype.serialize = function () {
    var doc = this.contentDoc();
    if (!doc || !doc.documentElement) return this.html;
    var clone = doc.documentElement.cloneNode(true);
    // 剔除运行时注入物与临时高亮类，保证导出/存盘是干净的
    HD.$$('[' + 'data-hd="injected"' + ']', clone).forEach(function (n) { n.remove(); });
    HD.$$('[class]', clone).forEach(function (n) {
      var v = HD.cleanClass(n.getAttribute('class'));
      if (v) n.setAttribute('class', v); else n.removeAttribute('class');
    });
    // 属性值里的换行 / 制表：先换哨兵，序列化完再换回字符引用（源码不折行）
    var sent = swapValueControls(clone);
    var html = escapeValueControls(clone.outerHTML, sent);
    return (this.doctype || '<!DOCTYPE html>') + '\n' + html + '\n';
  };

  /* ---------- 编辑 / 历史 ---------- */
  /**
   * 用户在画布上就地改了 DOM（属性 / 文本 / 插入 / 删除）后入库。
   * 注意：这里**不重渲染** —— DOM 本来就是最新的，重渲染只会白闪一下，
   * 还会制造一段 documentElement 为空的窗口，让面板操作踩空。
   */
  Doc.prototype.commit = function (label) {
    var html = this.serialize();
    if (html === this.history.current()) return false;
    this.history.push(html, label || '编辑');
    this.html = html;
    this.onChange(this);
    return true;
  };

  /** 直接换整份 html 文本（代码编辑 / 撤销重做）—— 这个必须重渲染 */
  Doc.prototype.setHtml = function (html, opts) {
    opts = opts || {};
    if (opts.record !== false && html !== this.history.current()) {
      this.history.push(html, opts.label || '编辑代码');
    }
    this.html = html;
    this._render(html);
    this.onChange(this);
  };

  Doc.prototype.undo = function () {
    var r = this.history.undo();
    if (!r) { HD.toast('没有可撤销的步骤', 'warn'); return false; }
    this.setHtml(r.html, { record: false });
    HD.toast('撤销：' + r.label);
    return true;
  };

  Doc.prototype.redo = function () {
    var r = this.history.redo();
    if (!r) { HD.toast('没有可重做的步骤', 'warn'); return false; }
    this.setHtml(r.html, { record: false });
    HD.toast('重做：' + r.label);
    return true;
  };

  Doc.prototype.clearHistory = function () {
    this.history.clear();
    this.onChange(this);
  };

  /* ---------- 统计（标签悬浮信息用） ---------- */
  Doc.prototype.stats = function () {
    var doc = this.contentDoc();
    var nodes = doc ? doc.getElementsByTagName('*').length : 0;
    var hl = 0;
    this.history.entries.forEach(function (s) { hl += HD.estimateBytes(s); });
    // 历史字符串 + 当前 DOM 节点（每节点粗估 ~256B 开销）
    return {
      elements: Math.max(0, nodes - 1),           // 减掉注入的 <style>
      history: this.history.size(),
      bytes: hl + nodes * 256
    };
  };

  /* ---------- 元素描述（元素树 / 提示 / 属性面板共用） ---------- */
  HD.describeEl = function (el) {
    if (!el) return '';
    var tag = el.tagName ? el.tagName.toLowerCase() : '?';
    var label;
    if (el.id) label = tag + '#' + el.id;
    else if (el.className && typeof el.className === 'string' && el.className.trim()) {
      label = tag + '.' + el.className.trim().split(/\s+/)[0];
    } else {
      var txt = '';
      for (var i = 0; i < el.childNodes.length; i++) {
        var c = el.childNodes[i];
        if (c.nodeType === 3) txt += c.nodeValue;
      }
      txt = txt.replace(/\s+/g, ' ').trim();
      label = txt ? tag + ' 「' + txt.slice(0, 12) + '」' : tag;
    }
    return label;
  };

  /* ---------- 属性：两个命名空间，各收各的 ---------- */
  /*: CSS 命名空间的层叠优先级（和 attrview.js 那份一致） */
  var PROP_RANK = { inline: 4, id: 3, class: 2, tag: 1 };

  function cssSourceOf(selector) {
    if (selector.indexOf('#') >= 0) return 'id';
    if (selector.indexOf('.') >= 0) return 'class';
    return 'tag';
  }

  /**
   * 收一个元素的「属性」—— 其实来自两个命名空间，混在一起看必然自相矛盾
   * （`display="none"` 是标签上的 HTML 属性，浏览器根本不当 CSS 用；
   *  真正生效的 display 来自 .btn 规则）—— 所以分开收：CSS 侧按层叠优先级去重。
   *
   * 返回 [[name, value, source], ...]，source ∈ attr | inline | id | class | tag。
   * `style` 属性本身不列（它已经拆成了 inline 声明）。
   */
  HD.collectProps = function (doc, el) {
    if (!doc || !el || el.nodeType !== 1) return [];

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
        // 分组规则（@media / @supports…）没有 selectorText，钻进去继续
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

    var sheets = doc.styleSheets || [];
    for (var s = 0; s < sheets.length; s++) {
      var sheet = sheets[s];
      var owner = sheet.ownerNode;
      // 跳过编辑器注入的高亮样式表（<style data-hd="injected">）——
      // 那是画布自己的选中 / 悬停描边，不是用户写的规则。
      if (owner && owner.getAttribute && owner.getAttribute('data-hd') === 'injected') continue;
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
        v = HD.cleanClass(v);            // 去掉 hd-sel / hd-hover 之类
        if (!v) return;                  // 只剩编辑器临时类 → 当它没有
      }
      out.push([a.name, v, 'attr']);
    });
    Object.keys(best).forEach(function (k) { out.push([k, best[k][0], best[k][1]]); });
    return out;
  };

  /** 按路径取属性（面板只拿到路径时的方便口） */
  HD.propsAtPath = function (doc, path) {
    var d = doc && doc.contentDoc();
    if (!d || !d.documentElement || !path) return [];
    var el = elAtPath(d.documentElement, path);
    return el ? HD.collectProps(d, el) : [];
  };

  /* ------------------------------------------------------------------ */
  /* 属性值里的控制字符                                                    */
  /* ------------------------------------------------------------------ */
  /*
     DOM 序列化会把属性值里的换行 / 制表符**原样**写出来 —— 源码里就成了
     「折行的属性」，看着乱，别的工具读着也容易散。这里先把它们换成私有区
     哨兵，序列化完再换回字符引用（&#10; / &#9;）—— 属性值还是同一个字符，
     源码却是单行的。

     为什么绕这一圈而不用正则扫属性：正则分不清「属性值」和「正文 / 样式表
     里的同形文字」，而 <style> / <script> 里的字符引用**不会被解码**，
     误改一下就是把样式写坏。走 DOM 就只碰得到真正的属性。

     哨兵用的是 Unicode 私有区（U+E009/E00A/E00D），正常文档里不会出现；
     万一出现了（计数对不上），就整个不动 —— 宁可留着原样，也不乱改。
  */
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
        html = html.split(VAL_SENT.from[originals[i]]).join(originals[i]);
      }
      return html;
    }
    return html.replace(VAL_SENT.re, function (m) { return VAL_SENT.map[m]; });
  }

  HD.Doc = Doc;

})(window);
