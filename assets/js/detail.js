/* ==========================================================================
   detail.js — 细节编辑面板（表格编辑器，尽量贴近 Excel 的手感）
   --------------------------------------------------------------------------
   设计要点：
     · 直接改真实 DOM（所见即所得），画布和表格网格同步高亮，不重载 iframe
     · 行列用「占位矩阵」模型处理 rowspan / colspan，合并与拆分的数学都在这里
     · 每次结构性改动后 doc.commit() 入库，撤销/重做照常可用
     · 选中用的类名统一带 hd- 前缀，序列化时会被剥掉，不会写进用户文件
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD;

  /* 画布上标选区的运行时类（序列化时由 doc.js 统一剔除） */
  var CLS_SEL = 'hd-cell-sel';
  var CLS_ANCHOR = 'hd-cell-anchor';

  var S = null;          // 当前会话状态
  var busy = 0;          // 自己改文档时不要触发面板重建

  /* ---- SBF（下格区）：本面板能造的两块 ----
       · cellText（DE）格子文本编辑    · cellAttr（AE）格子属性速览
     LB / CB 是这两块内容节点上的引用束（每次 render 重建、交给 HD.SBF 管）；
     sbfAnchor 记它们各自指向**哪个格子**（面板重建后靠它开回来），换文档才清。 */
  var LB = null, CB = null;
  var sbfAnchor = { cellText: null, cellAttr: null };
  var sbfDoc = null;

  /* ==================================================================== */
  /* 一、矩阵模型：把 <table> 摊成带 rowspan/colspan 占位的格子          */
  /* ==================================================================== */

  function intOf(v) { var n = parseInt(v, 10); return (isNaN(n) || n < 1) ? 1 : n; }

  function matrix(table) {
    var trs = Array.prototype.slice.call(table.rows || []);
    var grid = [], nCols = 0;
    trs.forEach(function (tr, r) {
      if (!grid[r]) grid[r] = [];
      var c = 0;
      Array.prototype.forEach.call(tr.cells, function (cell) {
        while (grid[r][c]) c++;
        var rs = intOf(cell.rowSpan), cs = intOf(cell.colSpan);
        for (var i = 0; i < rs; i++) {
          if (!grid[r + i]) grid[r + i] = [];
          for (var j = 0; j < cs; j++) {
            grid[r + i][c + j] = { el: cell, rs: rs, cs: cs, r: r, c: c, origin: (i === 0 && j === 0) };
          }
        }
        c += cs;
        if (c > nCols) nCols = c;
      });
    });
    for (var r2 = 0; r2 < grid.length; r2++) {
      if (grid[r2] && grid[r2].length > nCols) nCols = grid[r2].length;
    }
    return { trs: trs, grid: grid, nRows: trs.length, nCols: nCols };
  }

  /** 矩阵里某个格子的原始位置（左上角） */
  function originOf(m, el, r) {
    var row = m.grid[r];
    if (!row) return null;
    for (var c = 0; c < row.length; c++) {
      if (row[c] && row[c].el === el && row[c].origin) return c;
    }
    return null;
  }

  function cellAt(m, r, c) {
    var row = m.grid[r];
    return (row && row[c]) ? row[c] : null;
  }

  function colName(i) {
    var s = '';
    i = i + 1;
    while (i > 0) {
      var rem = (i - 1) % 26;
      s = String.fromCharCode(65 + rem) + s;
      i = Math.floor((i - 1) / 26);
    }
    return s;
  }

  function rect() {
    return {
      r0: Math.min(S.anchor.r, S.focus.r), r1: Math.max(S.anchor.r, S.focus.r),
      c0: Math.min(S.anchor.c, S.focus.c), c1: Math.max(S.anchor.c, S.focus.c)
    };
  }

  function rangeText() {
    var q = rect();
    var a = colName(q.c0) + (q.r0 + 1), b = colName(q.c1) + (q.r1 + 1);
    return a === b ? a : a + ':' + b;
  }

  /** 选区里的原始单元格（去重，按行列顺序）；没有表格时退化成「选中的那一个元素」 */
  function selectedCells() {
    if (!S) return [];
    if (!S.table) return S.single ? [S.single] : [];
    var m = matrix(S.table), q = rect(), out = [], seen = [];
    for (var r = q.r0; r <= q.r1; r++) {
      for (var c = q.c0; c <= q.c1; c++) {
        var g = cellAt(m, r, c);
        if (!g || seen.indexOf(g.el) >= 0) continue;
        seen.push(g.el);
        out.push(g.el);
      }
    }
    return out;
  }

  function anchorCell() {
    if (!S) return null;
    if (!S.table) return S.single || null;
    var m = matrix(S.table);
    var g = cellAt(m, S.anchor.r, S.anchor.c);
    return g ? g.el : null;
  }

  /* ==================================================================== */
  /* 二、结构操作                                                         */
  /* ==================================================================== */

  function makeCell(d, sample) {
    var tag = (sample && sample.tagName === 'TH') ? 'th' : 'td';
    return d.createElement(tag);
  }

  /** 在第 at 行之前插入一行 */
  function insertRow(d, table, m, at) {
    var tr = d.createElement('tr');
    var refTr = m.trs[at] || null;
    var host = refTr ? refTr.parentNode : (table.tBodies[0] || table);
    if (refTr) host.insertBefore(tr, refTr); else host.appendChild(tr);

    var above = at > 0 ? m.grid[at - 1] : null;
    var spans = [], need = [];
    for (var c = 0; c < m.nCols; c++) {
      var up = above ? above[c] : null;
      if (up && (up.r + up.rs) > at) { if (spans.indexOf(up.el) < 0) spans.push(up.el); }
      else need.push(c);
    }
    spans.forEach(function (el) { el.rowSpan = intOf(el.rowSpan) + 1; });
    need.forEach(function (c) {
      var sample = null, mm = matrix(table);
      for (var r = 0; r < mm.nRows && !sample; r++) {
        var g = cellAt(mm, r, c);
        if (g && g.origin) sample = g.el;
      }
      tr.appendChild(makeCell(d, sample));
    });
  }

  function deleteRow(d, table, m, at) {
    var seen = [];
    for (var c = 0; c < m.nCols; c++) {
      var g = cellAt(m, at, c);
      if (!g || seen.indexOf(g.el) >= 0) continue;
      seen.push(g.el);
      if (g.rs > 1) {
        if (g.rs - 1 <= 1) g.el.removeAttribute('rowspan');
        else g.el.rowSpan = g.rs - 1;
      } else if (g.origin) {
        g.el.remove();
      }
    }
    var tr = m.trs[at];
    if (tr && !tr.cells.length && tr.parentNode) tr.parentNode.removeChild(tr);
  }

  /** 在第 at 列之前插入一列 */
  function insertCol(d, table, m, at) {
    for (var r = 0; r < m.nRows; r++) {
      var left = at > 0 ? cellAt(m, r, at - 1) : null;
      if (left && (left.c + left.cs) > at) { left.el.colSpan = intOf(left.el.colSpan) + 1; continue; }
      var tr = m.trs[r];
      if (!tr) continue;
      var cur = cellAt(m, r, at);
      var cell = makeCell(d, cur ? cur.el : (tr.cells[0] || null));
      var pos = null;
      Array.prototype.forEach.call(tr.cells, function (x) {
        if (pos) return;
        var oc = originOf(m, x, r);
        if (oc != null && oc >= at) pos = x;
      });
      if (pos) tr.insertBefore(cell, pos); else tr.appendChild(cell);
    }
  }

  function deleteCol(d, table, m, at) {
    for (var r = 0; r < m.nRows; r++) {
      var g = cellAt(m, r, at);
      if (!g) continue;
      if (g.cs > 1) {
        if (g.cs - 1 <= 1) g.el.removeAttribute('colspan');
        else g.el.colSpan = g.cs - 1;
      } else if (g.origin) {
        g.el.remove();
      }
    }
  }

  /** 合并 [r0,c0]-[r1,c1]；超出选区的部分一并吃进来，避免留下空洞 */
  function mergeRange(d, table, m, r0, c0, r1, c1) {
    var g0 = cellAt(m, r0, c0);
    if (!g0) return null;
    var el = g0.el, ar = g0.r, ac = g0.c;
    var kill = [], er = r1, ec = c1;
    for (var r = r0; r <= er; r++) {
      for (var c = c0; c <= ec; c++) {
        var g = cellAt(m, r, c);
        if (!g || g.el === el) continue;
        if (!g.origin) { er = Math.max(er, g.r + g.rs - 1); ec = Math.max(ec, g.c + g.cs - 1); continue; }
        if (kill.indexOf(g.el) < 0) {
          kill.push(g.el);
          er = Math.max(er, g.r + g.rs - 1);
          ec = Math.max(ec, g.c + g.cs - 1);
        }
      }
    }
    kill.forEach(function (x) { if (x.parentNode) x.parentNode.removeChild(x); });
    var rs = er - ar + 1, cs = ec - ac + 1;
    if (rs <= 1) el.removeAttribute('rowspan'); else el.rowSpan = rs;
    if (cs <= 1) el.removeAttribute('colspan'); else el.colSpan = cs;
    return { r: ar, c: ac, rs: rs, cs: cs };
  }

  /**
   * 拆开一个合并单元格，把空缺补回普通格子。
   *
   * 关键点：必须在**原来的**矩阵上算列序。先把 rowspan/colspan 摘掉的话，
   * 浏览器重排后后面那些格子会整体左移，原本的空位就找不到了（曾把首行拆成 2 格）。
   * 另外 el 只有当它原本就是某一行的子节点时才留在那一行；被 rowspan 盖住的
   * 那些行里它没有节点，那些列要全部补新格。
   */
  function splitCell(d, table, el) {
    var m = matrix(table);
    var self = null;
    for (var r = 0; r < m.nRows && !self; r++) {
      var row = m.grid[r];
      for (var c = 0; c < (row || []).length; c++) {
        if (row[c] && row[c].el === el && row[c].origin) { self = row[c]; break; }
      }
    }
    if (!self) return false;

    var rs = self.rs, cs = self.cs, r0 = self.r, c0 = self.c;
    if (cs > 1) el.removeAttribute('colspan');
    if (rs > 1) el.removeAttribute('rowspan');
    if (cs <= 1 && rs <= 1) return true;                 // 本来就没合并

    for (var rr = r0; rr < r0 + rs; rr++) {
      var tr = m.trs[rr];
      if (!tr) continue;
      var src = m.grid[rr] || [];
      var n = Math.max(m.nCols, src.length);

      /* 这一行按原始列序「应该」有哪些节点；null 表示要补一个新格子 */
      var want = [];
      for (var cc = 0; cc < n; cc++) {
        var g = src[cc];
        if (!g) { want.push(null); continue; }
        if (g.el === el) {
          want.push((rr === r0 && cc === c0) ? el : null);
        } else if (g.el.parentNode === tr) {
          if (want.indexOf(g.el) < 0) want.push(g.el);
        }
        /* 从上面 rowspan 下来的格子不属于这一行，跳过 */
      }

      var now = Array.prototype.slice.call(tr.cells);
      var final = want.map(function (x) { return x || makeCell(d, el); });
      var same = final.length === now.length &&
        final.every(function (x, i) { return x === now[i]; });
      if (same) continue;                                // 没变化就别搬 DOM

      now.forEach(function (x) { x.parentNode.removeChild(x); });
      final.forEach(function (x) { tr.appendChild(x); });
    }
    return true;
  }

  /* 复制行 / 列：拷贝「值」而不是拷贝合并结构，结果可预期 */
  function rowValues(r) {
    var tr = S.table.rows[r], out = [];
    if (tr) Array.prototype.forEach.call(tr.cells, function (x) { out.push(x.innerHTML); });
    return out;
  }

  function colValues(c) {
    var m = matrix(S.table), out = [];
    for (var r = 0; r < m.nRows; r++) {
      var g = cellAt(m, r, c);
      out.push(g ? g.el.innerHTML : '');
    }
    return out;
  }

  function writeRow(r, values) {
    var tr = S.table.rows[r];
    if (!tr) return 0;
    var n = 0;
    Array.prototype.forEach.call(tr.cells, function (x, i) {
      if (i >= values.length) return;
      x.innerHTML = values[i];
      n++;
    });
    return n;
  }

  function writeCol(c, values) {
    var m = matrix(S.table), n = 0;
    for (var r = 0; r < m.nRows && r < values.length; r++) {
      var g = cellAt(m, r, c);
      if (!g || !g.origin) continue;
      g.el.innerHTML = values[r];
      n++;
    }
    return n;
  }

  /* ==================================================================== */
  /* 三、格式操作                                                         */
  /* ==================================================================== */

  function setStyle(cells, prop, value) {
    cells.forEach(function (el) {
      if (value == null || value === '') el.style.removeProperty(prop);
      else el.style.setProperty(prop, value);
    });
    return cells.length;
  }

  function toggleStyle(cells, prop, on, off) {
    var cur = cells.length ? cells[0].style.getPropertyValue(prop) : '';
    var next = (cur && cur !== off) ? (off || '') : on;
    return setStyle(cells, prop, next);
  }

  function decoOf(el) {
    return String(el.style.getPropertyValue('text-decoration-line') ||
      el.style.getPropertyValue('text-decoration') || '').split(/\s+/).filter(Boolean);
  }

  function setDecoration(cells, part, on) {
    cells.forEach(function (el) {
      var parts = decoOf(el);
      var has = parts.indexOf(part) >= 0;
      if (on && !has) parts.push(part);
      if (!on && has) parts.splice(parts.indexOf(part), 1);
      if (!parts.length) el.style.removeProperty('text-decoration-line');
      else el.style.setProperty('text-decoration-line', parts.join(' '));
    });
    return cells.length;
  }

  function toggleDecoration(cells, part) {
    return setDecoration(cells, part, decoOf(cells[0] || document.body).indexOf(part) < 0);
  }

  function clearFormat(cells) {
    cells.forEach(function (el) {
      el.removeAttribute('style');
      el.removeAttribute('align');
      el.removeAttribute('bgcolor');
    });
    return cells.length;
  }

  /* ==================================================================== */
  /* 四、写入 + 重绘                                                      */
  /* ==================================================================== */

  function commit(label) {
    busy++;
    try { S.doc.commit(label); } finally { busy--; }
  }

  function repaint(keepScroll) {
    if (!S) return;
    if (!S.gridEl) {                       // 单元素模式：只刷新工具条状态
      if (S.afterRepaint) S.afterRepaint();
      return;
    }
    var wrap = S.gridEl.parentNode;
    var sx = wrap.scrollLeft, sy = wrap.scrollTop;
    paintGrid();
    if (keepScroll) { wrap.scrollLeft = sx; wrap.scrollTop = sy; }
    paintStatus();
    syncCanvas();
    if (S.afterRepaint) S.afterRepaint();
  }

  /** 把表格结构变化同步到画布高亮 + 状态栏 */
  function syncCanvas() {
    if (!S || !S.doc || !S.table) return;
    var d = S.doc.contentDoc();
    if (!d) return;
    HD.$$('.' + CLS_SEL + ', .' + CLS_ANCHOR, d).forEach(function (n) {
      n.classList.remove(CLS_SEL); n.classList.remove(CLS_ANCHOR);
    });
    selectedCells().forEach(function (el) { el.classList.add(CLS_SEL); });
    var a = cellAt(matrix(S.table), S.anchor.r, S.anchor.c);
    if (a) a.el.classList.add(CLS_ANCHOR);
  }

  function clearCanvasHighlight() {
    if (!S || !S.doc) return;
    var d = S.doc.contentDoc();
    if (!d) return;
    HD.$$('.' + CLS_SEL + ', .' + CLS_ANCHOR, d).forEach(function (n) {
      n.classList.remove(CLS_SEL); n.classList.remove(CLS_ANCHOR);
    });
  }

  /* ==================================================================== */
  /* 五、渲染：网格                                                        */
  /* ==================================================================== */

  var colWidths = {};        // 列宽（同一个文档会话内记住）

  function paintGrid() {
    var m = matrix(S.table);
    S.matrix = m;
    var grid = S.gridEl;
    grid.innerHTML = '';
    grid.style.gridTemplateColumns = '36px repeat(' + Math.max(1, m.nCols) + ', minmax(72px, 1fr))';

    var q = rect();

    // 左上角：点它全选
    var corner = HD.el('div', { class: 'xl-corner', title: '全选（Ctrl+A）' });
    corner.addEventListener('click', function () { act('select-all'); });
    grid.appendChild(corner);

    // 列头
    for (var c = 0; c < m.nCols; c++) {
      (function (cc) {
        var hi = cc >= q.c0 && cc <= q.c1;
        var h = HD.el('div', {
          class: 'xl-colhead' + (hi ? ' is-hi' : ''), text: colName(cc),
          style: { gridRow: 1, gridColumn: cc + 2 }
        });
        h.addEventListener('click', function () { act('select-col', { c: cc }); });
        grid.appendChild(h);
      })(c);
    }

    // 行头
    for (var r = 0; r < m.nRows; r++) {
      (function (rr) {
        var hi = rr >= q.r0 && rr <= q.r1;
        var h = HD.el('div', {
          class: 'xl-rowhead' + (hi ? ' is-hi' : ''), text: String(rr + 1),
          style: { gridRow: rr + 2, gridColumn: 1 }
        });
        h.addEventListener('click', function () { act('select-row', { r: rr }); });
        grid.appendChild(h);
      })(r);
    }

    // 单元格
    for (var r2 = 0; r2 < m.nRows; r2++) {
      for (var c2 = 0; c2 < m.nCols; c2++) {
        var g = cellAt(m, r2, c2);
        if (!g || !g.origin) continue;
        var inSel = g.r >= q.r0 && g.r <= q.r1 && g.c >= q.c0 && g.c <= q.c1;
        var isAnchor = (g.r === S.anchor.r && g.c === S.anchor.c);
        var isTh = g.el.tagName === 'TH';
        var cell = HD.el('div', {
          class: 'xl-cell' + (isTh ? ' is-th' : '') + (inSel ? ' is-sel' : '') + (isAnchor ? ' is-anchor' : ''),
          dataset: { r: g.r, c: g.c },
          title: g.el.textContent,
          style: {
            gridRow: (g.r + 2) + ' / span ' + g.rs,
            gridColumn: (g.c + 2) + ' / span ' + g.cs
          }
        }, [HD.el('span', { class: 'xl-cell-in', text: g.el.textContent })]);
        bindCellEvents(cell, g);
        grid.appendChild(cell);
      }
    }
    if (S.editing) reopenEditor();
  }

  function bindCellEvents(cell, g) {
    cell.addEventListener('mousedown', function (e) {
      e.preventDefault();
      if (S.editing && S.editing.r === g.r && S.editing.c === g.c) return;
      commitEditor();
      if (e.shiftKey) S.focus = { r: g.r, c: g.c };
      else { S.anchor = { r: g.r, c: g.c }; S.focus = { r: g.r, c: g.c }; }
      S.dragging = true;
      selectCanvasCell(g);
      repaint(true);
      S.gridEl.focus({ preventScroll: true });
    });
    cell.addEventListener('mouseover', function () {
      if (!S.dragging) return;
      if (S.focus.r === g.r && S.focus.c === g.c) return;
      S.focus = { r: g.r, c: g.c };
      repaint(true);
    });
    cell.addEventListener('dblclick', function () { startEdit(g.r, g.c); });
    /* 右键格子 → 下格区（SBF）开这一格的文本编辑器（DE）；里面能跳「格子属性」 */
    cell.addEventListener('contextmenu', function (e) {
      e.preventDefault();
      S.anchor = { r: g.r, c: g.c };
      S.focus = { r: g.r, c: g.c };
      selectCanvasCell(g);
      repaint(true);
      openCellEditor(g.r, g.c);
    });
  }

  /** 让画布也选中这个单元格（所见即所得） */
  function selectCanvasCell(g) {
    if (!S.doc) return;
    var d = S.doc.contentDoc();
    if (!d || !d.documentElement) return;
    var path = HD.pathOf(g.el, d.documentElement);
    if (path) S.doc.select(path);
  }

  function paintStatus() {
    if (!S.statusEl) return;
    var m = matrix(S.table);
    var q = rect();
    var count = (q.r1 - q.r0 + 1) * (q.c1 - q.c0 + 1);
    S.statusEl.textContent = '选区 ' + rangeText() + '（' + count + ' 格） · 表格 ' +
      m.nRows + ' 行 × ' + m.nCols + ' 列 · 值：' + shortText(anchorCell());
  }

  function shortText(el) {
    if (!el) return '';
    var t = el.textContent.replace(/\s+/g, ' ').trim();
    return t.length > 34 ? t.slice(0, 34) + '…' : (t || '（空）');
  }

  /* ==================================================================== */
  /* 六、就地编辑（contenteditable 富文本：能选中部分文字做加粗等）        */
  /* ==================================================================== */

  function startEdit(r, c, initial) {
    var g = cellAt(matrix(S.table), r, c);
    if (!g) return;
    S.anchor = { r: g.r, c: g.c };
    S.focus = { r: g.r, c: g.c };
    S.editing = { r: g.r, c: g.c, initial: initial == null ? null : initial };
    repaint(true);
  }

  /* ---------- 富文本：编辑器里选中一段文字，格式只作用于这段 ---------- */

  var RICH_CMD = { bold: 'bold', italic: 'italic', underline: 'underline', strike: 'strikeThrough' };

  function isRichAct(name) {
    return !!(RICH_CMD[name] || name === 'color' || name === 'fill' || name === 'font' || name === 'size');
  }

  /** 编辑器里当前的选区（不在编辑器里就返回 null） */
  function editorRange() {
    if (!S || !S.editing || !S.editing.input) return null;
    var sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) return null;
    var rg = sel.getRangeAt(0);
    var node = rg.commonAncestorContainer;
    var host = node.nodeType === 1 ? node : node.parentNode;
    if (!host || !S.editing.input.contains(host)) return null;
    return rg;
  }

  function saveEditorSelection() {
    var rg = editorRange();
    if (rg && S) S.savedSel = rg.cloneRange();
  }

  /** 焦点被取色器/字体下拉抢走后，把暂存的选区还原回编辑器 */
  function restoreEditorSelection() {
    if (!S || !S.editing || !S.editing.input) return null;
    var rg = S.savedSel;
    S.savedSel = null;
    if (!rg) return null;
    S.editing.input.focus();
    var sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(rg);
    return rg;
  }

  /**
   * 对编辑器里的选中文字套格式。已有 <b>/<em> 时浏览器按「在不在同一种
   * 格式里」自动判定加还是拆 —— 这正是 Word/Excel 的原生手感。
   */
  function applyRich(name, opts) {
    var v = (opts || {}).value;
    /* b/i/u/s 走语义标签（styleWithCSS=false）；颜色字体字号才要 CSS span */
    var wantCss = name === 'color' || name === 'fill' || name === 'font' || name === 'size';
    try { document.execCommand('styleWithCSS', false, wantCss); } catch (e) {}
    var cmd = RICH_CMD[name];
    if (cmd) { document.execCommand(cmd, false, null); return; }
    if (name === 'color') { if (v) document.execCommand('foreColor', false, v); return; }
    if (name === 'fill') {
      if (v && !document.execCommand('hiliteColor', false, v))
        document.execCommand('backColor', false, v);
      return;
    }
    if (name === 'font') { if (v) document.execCommand('fontName', false, v); return; }
    if (name === 'size') {
      /* execCommand('fontSize') 只认 1~7：先落一个 <font size=7> 标记，再换成带 px 的 span */
      document.execCommand('fontSize', false, '7');
      var fonts = S.editing.input.querySelectorAll('font[size="7"]');
      Array.prototype.forEach.call(fonts, function (f) {
        var span = document.createElement('span');
        if (v) span.style.fontSize = v;
        while (f.firstChild) span.appendChild(f.firstChild);
        f.parentNode.replaceChild(span, f);
      });
    }
  }

  function reopenEditor() {
    var cell = HD.$('.xl-cell[data-r="' + S.editing.r + '"][data-c="' + S.editing.c + '"]', S.gridEl);
    if (!cell) { S.editing = null; return; }
    var g = cellAt(matrix(S.table), S.editing.r, S.editing.c);
    var ed = S.editing;
    if (ed.orig == null) ed.orig = g ? g.el.innerHTML : '';
    var inp = HD.el('div', { class: 'xl-edit', contenteditable: 'true', spellcheck: 'false' });
    if (ed.input) inp.innerHTML = ed.input.innerHTML;        // 重绘不打断正在编辑的内容
    else if (ed.initial == null) inp.innerHTML = ed.orig;    // 带上 <b>/<em> 等富文本
    else inp.textContent = ed.initial;
    cell.innerHTML = '';
    cell.appendChild(inp);
    inp.focus();
    var sel = window.getSelection();
    sel.removeAllRanges();
    var rg = document.createRange();
    rg.selectNodeContents(inp);
    if (ed.initial != null || ed.input) rg.collapse(false);  // 新打字 / 续编辑：光标到末尾
    sel.addRange(rg);
    inp.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.altKey) { e.preventDefault(); commitEditor(); moveFocus(1, 0, true); }
      else if (e.key === 'Enter' && e.altKey) { e.preventDefault(); try { document.execCommand('insertLineBreak'); } catch (err) { } }
      else if (e.key === 'Escape') {
        e.preventDefault();
        S.editing = null; S.holdEdit = false; S.savedSel = null;
        repaint(true);
      }
      else if (e.key === 'Tab') {
        e.preventDefault();
        var d = e.shiftKey ? -1 : 1;
        commitEditor(); moveFocus(0, d, true);
      }
      e.stopPropagation();
    });
    inp.addEventListener('blur', function () {
      if (S && S.holdEdit) { saveEditorSelection(); return; }  // 取色/选字体：只暂存选区，不提交
      commitEditor();
    });
    /* 单元格里粘贴只收纯文本，别把外部 HTML 带进文档（Excel 同款） */
    inp.addEventListener('paste', function (e) {
      e.preventDefault();
      var t = e.clipboardData ? e.clipboardData.getData('text/plain') : '';
      document.execCommand('insertText', false, t);
    });
    ed.input = inp;
  }

  function commitEditor() {
    if (!S || !S.editing) return;
    var ed = S.editing;
    var g = cellAt(matrix(S.table), ed.r, ed.c);
    var inp = ed.input;
    S.editing = null;
    S.holdEdit = false;
    S.savedSel = null;
    if (!g || !inp) return;
    var html = inp.innerHTML;
    if (html !== ed.orig) {
      g.el.innerHTML = html;
      commit('细节编辑：写入单元格 ' + colName(g.c) + (g.r + 1));
    }
    repaint(true);
  }

  function moveFocus(dr, dc, absolute) {
    var m = matrix(S.table);
    var r = HD.clamp(S.focus.r + dr, 0, Math.max(0, m.nRows - 1));
    var c = HD.clamp(S.focus.c + dc, 0, Math.max(0, m.nCols - 1));
    S.focus = { r: r, c: c };
    if (absolute !== false) S.anchor = { r: r, c: c };
    repaint(true);
    scrollCellIntoView(r, c);
  }

  function scrollCellIntoView(r, c) {
    var cell = HD.$('.xl-cell[data-r="' + r + '"][data-c="' + c + '"]', S.gridEl);
    if (cell && cell.scrollIntoView) cell.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }

  /* ==================================================================== */
  /* 七、剪贴板：TSV 复制 / 粘贴（能和 Excel 直接互转）                    */
  /* ==================================================================== */

  function selectionTSV() {
    var q = rect(), lines = [];
    for (var r = q.r0; r <= q.r1; r++) {
      var row = [];
      for (var c = q.c0; c <= q.c1; c++) {
        var g = cellAt(matrix(S.table), r, c);
        row.push(g ? g.el.textContent.replace(/\t/g, ' ').replace(/\r?\n/g, ' ') : '');
      }
      lines.push(row.join('\t'));
    }
    return lines.join('\n');
  }

  function copySelection() {
    var text = selectionTSV();
    S.clip = text;
    var done = function (ok) {
      HD.toast(ok ? '已复制 ' + rangeText() + '（TSV，可直接粘进 Excel）' : '已放进内部剪贴板，可用「粘贴」');
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(false); });
    } else { done(false); }
    return text;
  }

  function pasteText(text, anchorR, anchorC) {
    if (!text || !S || !S.table) return 0;
    var rows = String(text).replace(/\r\n?/g, '\n').replace(/\n$/, '').split('\n')
      .map(function (l) { return l.split('\t'); });
    var q = rect();
    var startR = anchorR == null ? q.r0 : anchorR;
    var startC = anchorC == null ? q.c0 : anchorC;
    var m = matrix(S.table), n = 0;
    var maxR = rows.length, maxC = rows.reduce(function (a, b) { return Math.max(a, b.length); }, 0);
    // 越界就自动补行补列，像 Excel 一样不丢数据
    while (m.nRows < startR + maxR) { insertRow(S.doc.contentDoc(), S.table, m, m.nRows); m = matrix(S.table); }
    while (m.nCols < startC + maxC) { insertCol(S.doc.contentDoc(), S.table, m, m.nCols); m = matrix(S.table); }
    rows.forEach(function (cols, i) {
      cols.forEach(function (v, j) {
        var g = cellAt(m, startR + i, startC + j);
        if (!g) return;
        g.el.textContent = v;
        n++;
      });
    });
    S.anchor = { r: startR, c: startC };
    S.focus = { r: startR + maxR - 1, c: startC + maxC - 1 };
    commit('细节编辑：粘贴 ' + maxR + '×' + maxC);
    repaint(true);
    return n;
  }

  /* ==================================================================== */
  /* 八、动作表（按钮与快捷键都走这里，测试也调它）                        */
  /* ==================================================================== */

  function needCell() {
    if (!S || (!S.table && !S.single)) { HD.toast('先把光标放到表格里', 'warn'); return false; }
    if (!selectedCells().length) { HD.toast('先选中一个单元格', 'warn'); return false; }
    return true;
  }

  var ACTIONS = {
    /* --- 文字格式 --- */
    bold: function () { setStyle(selectedCells(), 'font-weight', (selectedCells()[0].style.fontWeight === '700') ? '' : '700'); },
    italic: function () { setStyle(selectedCells(), 'font-style', (selectedCells()[0].style.fontStyle === 'italic') ? '' : 'italic'); },
    underline: function () { toggleDecoration(selectedCells(), 'underline'); },
    strike: function () { toggleDecoration(selectedCells(), 'line-through'); },
    align: function (o) { setStyle(selectedCells(), 'text-align', o.value); },
    color: function (o) { setStyle(selectedCells(), 'color', o.value); },
    fill: function (o) { setStyle(selectedCells(), 'background-color', o.value); },
    font: function (o) { setStyle(selectedCells(), 'font-family', o.value); },
    size: function (o) { setStyle(selectedCells(), 'font-size', o.value); },
    'clear-format': function () { clearFormat(selectedCells()); },
    'vertical-top': function () { setStyle(selectedCells(), 'vertical-align', 'top'); },
    'vertical-middle': function () { setStyle(selectedCells(), 'vertical-align', 'middle'); },

    /* --- 行 --- */
    'row-above': function () { insertRow(S.doc.contentDoc(), S.table, matrix(S.table), rect().r0); },
    'row-below': function () { insertRow(S.doc.contentDoc(), S.table, matrix(S.table), rect().r1 + 1); },
    'row-append': function () { var m = matrix(S.table); insertRow(S.doc.contentDoc(), S.table, m, m.nRows); },
    'row-copy': function () {
      var d = S.doc.contentDoc(), q = rect();
      for (var r = q.r1; r >= q.r0; r--) {
        var values = rowValues(r);
        insertRow(d, S.table, matrix(S.table), r + 1);
        writeRow(r + 1, values);
      }
    },
    'row-delete': function () {
      var d = S.doc.contentDoc(), q = rect();
      for (var r = q.r1; r >= q.r0; r--) deleteRow(d, S.table, matrix(S.table), r);
      S.anchor = { r: Math.max(0, q.r0 - 1), c: S.anchor.c };
      S.focus = { r: S.anchor.r, c: S.anchor.c };
    },

    /* --- 列 --- */
    'col-left': function () { insertCol(S.doc.contentDoc(), S.table, matrix(S.table), rect().c0); },
    'col-right': function () { insertCol(S.doc.contentDoc(), S.table, matrix(S.table), rect().c1 + 1); },
    'col-append': function () { var m = matrix(S.table); insertCol(S.doc.contentDoc(), S.table, m, m.nCols); },
    'col-copy': function () {
      var d = S.doc.contentDoc(), q = rect();
      for (var c = q.c1; c >= q.c0; c--) {
        var values = colValues(c);
        insertCol(d, S.table, matrix(S.table), c + 1);
        writeCol(c + 1, values);
      }
    },
    'col-delete': function () {
      var d = S.doc.contentDoc(), q = rect();
      for (var c = q.c1; c >= q.c0; c--) deleteCol(d, S.table, matrix(S.table), c);
      S.anchor = { r: S.anchor.r, c: Math.max(0, q.c0 - 1) };
      S.focus = { r: S.anchor.r, c: S.anchor.c };
    },

    /* --- 合并 --- */
    'merge-selection': function () {
      var q = rect();
      if (q.r0 === q.r1 && q.c0 === q.c1) { HD.toast('选一块区域再合并', 'warn'); return false; }
      var res = mergeRange(S.doc.contentDoc(), S.table, matrix(S.table), q.r0, q.c0, q.r1, q.c1);
      if (!res) return false;
      S.anchor = { r: res.r, c: res.c };
      S.focus = { r: res.r, c: res.c };
    },
    'merge-up': function () {
      var q = rect();
      if (q.r0 === 0) { HD.toast('已经是最上面一行了', 'warn'); return false; }
      mergeRange(S.doc.contentDoc(), S.table, matrix(S.table), q.r0 - 1, q.c0, q.r1, q.c1);
      S.anchor = { r: q.r0 - 1, c: q.c0 };
      S.focus = { r: q.r1, c: q.c1 };
    },
    'merge-left': function () {
      var q = rect();
      if (q.c0 === 0) { HD.toast('已经是最左一列了', 'warn'); return false; }
      mergeRange(S.doc.contentDoc(), S.table, matrix(S.table), q.r0, q.c0 - 1, q.r1, q.c1);
      S.anchor = { r: q.r0, c: q.c0 - 1 };
      S.focus = { r: q.r1, c: q.c1 };
    },
    split: function () {
      var cells = selectedCells().filter(function (el) {
        return intOf(el.rowSpan) > 1 || intOf(el.colSpan) > 1;
      });
      if (!cells.length) { HD.toast('选区里没有合并单元格', 'warn'); return false; }
      cells.forEach(function (el) { splitCell(S.doc.contentDoc(), S.table, el); });
    },

    /* --- 单元格 --- */
    select: function () { /* 选中本身就是动作，留着给测试和快捷键复用 */ },
    'select-all': function () {
      var m = matrix(S.table);
      S.anchor = { r: 0, c: 0 };
      S.focus = { r: Math.max(0, m.nRows - 1), c: Math.max(0, m.nCols - 1) };
    },
    'select-row': function (o) {
      var m = matrix(S.table);
      S.anchor = { r: o.r, c: 0 };
      S.focus = { r: o.r, c: Math.max(0, m.nCols - 1) };
    },
    'select-col': function (o) {
      var m = matrix(S.table);
      S.anchor = { r: 0, c: o.c };
      S.focus = { r: Math.max(0, m.nRows - 1), c: o.c };
    },
    copy: function () { copySelection(); },
    cut: function () { copySelection(); ACTIONS.clear(); },
    paste: function (o) {
      if (o && o.text != null) { pasteText(o.text, rect().r0, rect().c0); return true; }
      if (S.clip) { pasteText(S.clip, rect().r0, rect().c0); return true; }
      if (navigator.clipboard && navigator.clipboard.readText) {
        navigator.clipboard.readText().then(function (t) {
          if (t) pasteText(t, rect().r0, rect().c0);
          else HD.toast('剪贴板是空的', 'warn');
        }, function () { HD.toast('浏览器不给读剪贴板，请用 Ctrl+V 粘贴', 'warn'); });
        return true;
      }
      HD.toast('请用 Ctrl+V 粘贴', 'warn');
      return false;
    },
    'fill-selection': function () {
      var cells = selectedCells();
      if (cells.length < 2) { HD.toast('选一块区域再填充', 'warn'); return false; }
      var v = cells[0].textContent;
      cells.forEach(function (el) { el.textContent = v; });
    },
    'fill-down': function () {
      var q = rect();
      if (q.r1 === q.r0) { HD.toast('选区至少要两行', 'warn'); return false; }
      var m = matrix(S.table);
      for (var c = q.c0; c <= q.c1; c++) {
        var src = cellAt(m, q.r0, c);
        if (!src) continue;
        var v = src.el.textContent;
        for (var r = q.r0 + 1; r <= q.r1; r++) {
          var g = cellAt(m, r, c);
          if (g && g.el !== src.el) g.el.textContent = v;
        }
      }
    },
    'fill-right': function () {
      var q = rect();
      if (q.c1 === q.c0) { HD.toast('选区至少要两列', 'warn'); return false; }
      var m = matrix(S.table);
      for (var r = q.r0; r <= q.r1; r++) {
        var src = cellAt(m, r, q.c0);
        if (!src) continue;
        var v = src.el.textContent;
        for (var c = q.c0 + 1; c <= q.c1; c++) {
          var g = cellAt(m, r, c);
          if (g && g.el !== src.el) g.el.textContent = v;
        }
      }
    },
    clear: function () {
      selectedCells().forEach(function (el) { el.textContent = ''; });
    },
    'cell-delete': function () {
      var d = S.doc.contentDoc(), q = rect();
      var m = matrix(S.table);
      for (var r = q.r0; r <= q.r1; r++) {
        for (var c = q.c0; c <= q.c1; c++) {
          var g = cellAt(m, r, c);
          if (g && g.origin && g.el.parentNode) g.el.remove();
        }
      }
      var mm = matrix(S.table);
      for (var i = mm.trs.length - 1; i >= 0; i--) {
        if (!mm.trs[i].cells.length) mm.trs[i].remove();
      }
    }
  };

  var LABELS = {
    bold: '加粗', italic: '斜体', underline: '下划线', strike: '删除线',
    align: '对齐', color: '文字颜色', fill: '填充颜色', font: '字体', size: '字号',
    'clear-format': '清除格式', 'vertical-top': '内容靠上', 'vertical-middle': '内容垂直居中',
    'row-above': '上方插入行', 'row-below': '下方插入行', 'row-append': '新增行',
    'row-copy': '复制行', 'row-delete': '删除行',
    'col-left': '左侧插入列', 'col-right': '右侧插入列', 'col-append': '新增列',
    'col-copy': '复制列', 'col-delete': '删除列',
    'merge-selection': '选中合并', 'merge-up': '向上合并', 'merge-left': '向左合并', split: '取消合并',
    'fill-selection': '填充选区', 'fill-down': '向下填充', 'fill-right': '向右填充',
    clear: '清空内容', 'cell-delete': '删除单元格', copy: '复制选区', cut: '剪切选区', paste: '粘贴'
  };

  /* 这些动作必须真的有一张表格 */
  var TABLE_ONLY = ['row-', 'col-', 'merge', 'split', 'cell-delete', 'fill-down',
    'fill-right', 'fill-selection', 'select-row', 'select-col', 'select-all'];

  function needsTable(name) {
    for (var i = 0; i < TABLE_ONLY.length; i++) {
      if (name.indexOf(TABLE_ONLY[i]) === 0) return true;
    }
    return false;
  }

  /** 执行一个动作：改结构 → 提交历史 → 重绘 */
  function act(name, opts) {
    if (!S || (!S.table && !S.single)) { HD.toast('先在编辑区选中一个元素', 'warn'); return false; }
    var fn = ACTIONS[name];
    if (!fn) { HD.toast('未知操作：' + name, 'warn'); return false; }
    if (needsTable(name) && !S.table) { HD.toast('这一组操作需要先把内容变成表格', 'warn'); return false; }
    var isSelect = name.indexOf('select') === 0;
    if (!isSelect && name !== 'copy' && name !== 'paste' && !needCell()) return false;

    /* 编辑态下的文字格式：只作用于编辑器里选中的文字。
       例：B2 是「123456」，鼠标/Shift+方向键选中「45」再点加粗 → 只粗「45」。 */
    if (S.editing && isRichAct(name)) {
      var rg = editorRange();
      if (!rg) rg = restoreEditorSelection();   // 焦点被取色器/下拉抢走时，用暂存的选区
      if (rg) {
        applyRich(name, opts || {});
        S.holdEdit = false;
        return true;                             // 不提交、不重绘，编辑继续
      }
    }

    commitEditor();
    busy++;
    try {
      var r = fn(opts || {});
      if (r === false) return false;
    } catch (err) {
      console.error('[htmlDesigner] 细节编辑出错：', err);
      HD.toast('操作失败：' + err.message, 'warn');
      return false;
    } finally {
      busy--;
    }
    if (name.indexOf('select') !== 0 && name !== 'copy') {
      commit('细节编辑：' + (LABELS[name] || name));
    }
    repaint(true);
    return true;
  }

  /* ==================================================================== */
  /* 九、工具条                                                            */
  /* ==================================================================== */

  function btn(tagText, name, opts, title) {
    var b = HD.el('button', {
      class: 'xl-btn', text: tagText, title: title || (LABELS[name] || name),
      dataset: { act: name }
    });
    b.addEventListener('click', function () {
      act(name, opts || {});
      closeMenus();
    });
    return b;
  }

  function closeMenus() {
    HD.$$('.xl-drop.open').forEach(function (d) { d.classList.remove('open'); });
  }

  /** 一组操作收进一个下拉菜单：页头从一长排变成几个「文字 ▾」按钮 */
  function dropdown(label, kids) {
    var drop = HD.el('div', { class: 'xl-drop' });
    kids.forEach(function (k) { drop.appendChild(k); });
    var t = HD.el('button', { class: 'xl-menu-btn', title: label }, [
      HD.el('span', { text: label }),
      HD.el('span', { class: 'xl-caret', text: '▾' })
    ]);
    t.addEventListener('click', function () {
      var open = drop.classList.contains('open');
      closeMenus();
      if (!open) drop.classList.add('open');
    });
    return HD.el('div', { class: 'xl-menu' }, [t, drop]);
  }

  /** 取色器 / 字体下拉会抢走焦点 —— 编辑态先挂起提交，保住编辑器与选区 */
  function holdEditor(el) {
    el.addEventListener('mousedown', function () {
      if (S && S.editing) S.holdEdit = true;
    });
  }

  function colorPick(name, icon, title) {
    var inp = HD.el('input', { class: 'xl-color', type: 'color', value: '#2f6fed', title: title });
    holdEditor(inp);
    inp.addEventListener('change', function () {
      act(name, { value: inp.value });
      if (S) S.holdEdit = false;
      closeMenus();
    });
    var wrap = HD.el('label', { class: 'xl-colorwrap', title: title }, [
      HD.el('span', { class: 'xl-btn xl-colorbtn', text: icon }),
      inp
    ]);
    return wrap;
  }

  function fontSelect() {
    var opts = [
      ['', '字体'], ['system-ui, sans-serif', '系统默认'], ['"Microsoft YaHei", sans-serif', '微软雅黑'],
      ['SimSun, serif', '宋体'], ['SimHei, sans-serif', '黑体'], ['KaiTi, serif', '楷体'],
      ['Consolas, monospace', '等宽'], ['Arial, sans-serif', 'Arial'], ['Georgia, serif', 'Georgia']
    ];
    var sel = HD.el('select', { class: 'xl-select', title: '字体' });
    opts.forEach(function (o) { sel.appendChild(HD.el('option', { value: o[0], text: o[1] })); });
    holdEditor(sel);
    sel.addEventListener('change', function () {
      act('font', { value: sel.value });
      if (S) S.holdEdit = false;
    });
    return sel;
  }

  function sizeSelect() {
    var sel = HD.el('select', { class: 'xl-select xl-select-sm', title: '字号' });
    [['', '字号'], ['12px', '12'], ['14px', '14'], ['16px', '16'], ['18px', '18'],
      ['20px', '20'], ['24px', '24'], ['28px', '28'], ['32px', '32'], ['40px', '40']]
      .forEach(function (o) { sel.appendChild(HD.el('option', { value: o[0], text: o[1] })); });
    holdEditor(sel);
    sel.addEventListener('change', function () {
      act('size', { value: sel.value });
      if (S) S.holdEdit = false;
    });
    return sel;
  }

  function buildTools(hasTable) {
    var bar = HD.el('div', { class: 'xl-tools' });
    bar.appendChild(dropdown('文字', [
      btn('B', 'bold', {}, '加粗（Ctrl+B）'),
      btn('I', 'italic', {}, '斜体（Ctrl+I）'),
      btn('U', 'underline', {}, '下划线（Ctrl+U）'),
      btn('S', 'strike', {}, '删除线'),
      colorPick('color', 'A', '文字颜色'),
      colorPick('fill', '▨', '填充颜色（背景色）'),
      fontSelect(),
      sizeSelect(),
      btn('⠿', 'clear-format', {}, '清除单元格格式')
    ]));
    bar.appendChild(dropdown('对齐', [
      btn('⇤', 'align', { value: 'left' }, '左对齐'),
      btn('⇔', 'align', { value: 'center' }, '居中'),
      btn('⇥', 'align', { value: 'right' }, '右对齐'),
      btn('⤒', 'vertical-top', {}, '内容靠上'),
      btn('⇕', 'vertical-middle', {}, '内容垂直居中')
    ]));
    bar.appendChild(dropdown('行', [
      btn('↑＋', 'row-above', {}, '在上方插入行'),
      btn('↓＋', 'row-below', {}, '在下方插入行'),
      btn('＋', 'row-append', {}, '在末尾新增一行'),
      btn('⧉', 'row-copy', {}, '复制行（插到下方）'),
      btn('✕', 'row-delete', {}, '删除所选行')
    ]));
    bar.appendChild(dropdown('列', [
      btn('←＋', 'col-left', {}, '在左侧插入列'),
      btn('→＋', 'col-right', {}, '在右侧插入列'),
      btn('＋', 'col-append', {}, '在末尾新增一列'),
      btn('⧉', 'col-copy', {}, '复制列（插到右侧）'),
      btn('✕', 'col-delete', {}, '删除所选列')
    ]));
    bar.appendChild(dropdown('合并', [
      btn('⬆', 'merge-up', {}, '向上合并（并入上一行）'),
      btn('⬅', 'merge-left', {}, '向左合并（并入左一列）'),
      btn('▣', 'merge-selection', {}, '合并选中的单元格'),
      btn('◫', 'split', {}, '取消合并（拆成普通格子）')
    ]));
    bar.appendChild(dropdown('单元格', [
      btn('⧉', 'copy', {}, '复制选区（TSV，可直接粘进 Excel）'),
      btn('📋', 'paste', {}, '粘贴（从 Excel 复制过来即可）'),
      btn('⬇', 'fill-down', {}, '用首行向下填充'),
      btn('➡', 'fill-right', {}, '用首列向右填充'),
      btn('▤', 'fill-selection', {}, '用锚点值填满选区'),
      btn('⌫', 'clear', {}, '清空内容（Delete）'),
      btn('✕', 'cell-delete', {}, '删除单元格本身')
    ]));
    if (!hasTable) {
      HD.$$('.xl-menu', bar).slice(2).forEach(function (m) { m.classList.add('is-off'); });
    }
    /* 编辑态下点工具条不抢焦点：选区留在格子里，格式只作用于选中文字 */
    bar.addEventListener('mousedown', function (e) {
      if (!(S && S.editing)) return;
      if (e.target.closest('input') || e.target.closest('select')) return;
      e.preventDefault();
    });
    return bar;
  }

  /** 点到菜单外 / Esc：收起所有下拉（全局只挂一次） */
  var menuAwayBound = false;
  function bindMenuAway() {
    if (menuAwayBound) return;
    menuAwayBound = true;
    document.addEventListener('mousedown', function (e) {
      if (!e.target.closest || !e.target.closest('.xl-menu')) closeMenus();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') closeMenus();
    });
  }

  /* ==================================================================== */
  /* 十、面板                                                              */
  /* ==================================================================== */

  function findTable(doc) {
    var el = doc && doc.getSelected();
    if (!el || !doc.contentDoc()) return null;
    if (el.tagName === 'TABLE') return el;
    return el.closest ? el.closest('table') : null;
  }

  function tabularize(doc, el) {
    var d = doc.contentDoc();
    var kids = Array.prototype.slice.call(el.children);
    var table = d.createElement('table');
    table.setAttribute('border', '1');
    var tbody = d.createElement('tbody');
    kids.forEach(function (child) {
      var tr = d.createElement('tr');
      var td = d.createElement('td');
      td.innerHTML = child.innerHTML;
      tr.appendChild(td);
      tbody.appendChild(tr);
    });
    if (!kids.length) {
      var tr = d.createElement('tr'), td = d.createElement('td');
      tr.appendChild(td); tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    el.innerHTML = '';
    el.appendChild(table);
    busy++;
    try { doc.commit('细节编辑：转为表格'); } finally { busy--; }
    var path = HD.pathOf(table, d.documentElement);
    if (path) doc.select(path);
    return table;
  }

  /* ==================================================================== */
  /* 十之二、SBF（下格区）：格子文本（DE）+ 格子属性（AE）                 */
  /* ==================================================================== */
  /*
    这两个是「右下那一格」的两个实例：内容节点由本面板造，**不挂进面板 DOM**，
    交给 HD.SBF（总管）摆到显示位。好处是：
      · DE 与别的面板开的 SBF（比如元素树的 TE）能上下分半同显；
      · 状态只有一份 —— 页头「SBF」菜单不会再和实际对不上。

    显示方式由**总管按发起者**判（这里只报 `origin`）：
      · 主编辑器入口（右键格子 / Ctrl+E / 快捷键）→ origin 空 → **覆盖**显示；
      · 文本里点「格子属性」→ origin='cellText' → **双开**（文本在上、属性在下）。
  */

  /** 造两块 SBF 的内容节点（每个面板 render 造一套，旧的随 render 一起被丢） */
  function buildSbfNodes(doc) {
    /* ---- DE：格子文本编辑 ---- */
    var lt = HD.el('span', { class: 'sbf-box-title', text: '文本' });
    var richBtn = HD.el('button', { class: 'sbf-btn is-on', text: '富文本', title: '用富文本编辑（可局部加粗等）' });
    var plainBtn = HD.el('button', { class: 'sbf-btn', text: '纯文本', title: '只看纯文字，写入时丢掉格式' });
    var cellAttrBtn = HD.el('button', { class: 'sbf-btn', text: '格子属性', title: '切到这一格的属性速览（SBF 互跳）' });
    var writeBtn = HD.el('button', { class: 'sbf-btn is-primary', text: '写入文本', title: '把内容写回这一格（Ctrl+Enter 也行）' });

    var richBar = HD.el('div', { class: 'sbf-bar' });
    [['加粗', 'bold'], ['斜体', 'italic'], ['下划线', 'underline'], ['删除线', 'strike']]
      .forEach(function (pair) {
        var b = HD.el('button', { class: 'sbf-btn', text: pair[0], title: pair[0] + '（' + 'Ctrl+' + pair[1][0].toUpperCase() + '）' });
        b.addEventListener('mousedown', function (e) { e.preventDefault(); execRich(pair[1]); });
        richBar.appendChild(b);
      });

    var rich = HD.el('div', { class: 'sbf-rte', contenteditable: 'true', spellcheck: 'false' });
    var plain = HD.el('textarea', { class: 'attr-input sbf-text', spellcheck: 'false' });
    var richPane = HD.el('div', { class: 'sbf-pane' }, [rich]);
    var plainPane = HD.el('div', { class: 'sbf-pane', hidden: true }, [plain]);
    var lnode = HD.el('div', { class: 'sbf-box' }, [
      HD.el('div', { class: 'sbf-bar' }, [lt, richBtn, plainBtn, cellAttrBtn, writeBtn]),
      richBar, richPane, plainPane,
      HD.el('p', { class: 'sbf-note', text: '改的是这一格的文字（富文本档写回 HTML，纯文本档丢掉格式）· Ctrl+Enter 写入' })
    ]);

    /* ---- AE：格子属性速览（只读）---- */
    var ct = HD.el('span', { class: 'sbf-box-title', text: '属性' });
    var cellTextBtn = HD.el('button', { class: 'sbf-btn', text: '格子文本', title: '切到这一格的文本编辑器（SBF 互跳）' });
    var clist = HD.el('div', { class: 'attr-list av-list' });
    var cnode = HD.el('div', { class: 'sbf-box' }, [
      HD.el('div', { class: 'sbf-bar' }, [ct, cellTextBtn]),
      HD.el('div', { class: 'av-legend-wrap', html: HD.attrview.legendHtml() }),
      clist
    ]);

    LB = { node: lnode, title: lt, rich: rich, plain: plain, richPane: richPane,
           plainPane: plainPane, richBtn: richBtn, plainBtn: plainBtn, mode: 'rich', cell: null };
    CB = { node: cnode, title: ct, list: clist };

    function setMode(mode) {
      LB.mode = mode;
      LB.richPane.hidden = mode !== 'rich';
      LB.plainPane.hidden = mode !== 'plain';
      LB.richBtn.classList.toggle('is-on', mode === 'rich');
      LB.plainBtn.classList.toggle('is-on', mode === 'plain');
      if (mode === 'plain') LB.plain.value = LB.rich.textContent || '';
    }
    richBtn.addEventListener('click', function () { setMode('rich'); rich.focus(); });
    plainBtn.addEventListener('click', function () { setMode('plain'); plain.focus(); });
    rich.addEventListener('keydown', function (e) {
      if ((e.ctrlKey || e.metaKey) && !e.altKey) {
        /* 局部键（sbfkey.RICH.*）从总线取 —— 设置对话框改完键这里自动跟 */
        var action = HD.Commands.matchLocal('RICH', e);
        if (action) { e.preventDefault(); execRich(action); return; }
      }
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        if (commitLower()) HD.toast('已写入这一格');
      }
      e.stopPropagation();          // 别让窗口快捷键把格子编辑吃掉
    });
    plain.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        if (commitLower()) HD.toast('已写入这一格');
      }
    });
    writeBtn.addEventListener('click', function () {
      if (commitLower()) HD.toast('已写入这一格');
    });
    cellAttrBtn.addEventListener('click', function () {
      var a = sbfAnchor.cellText;
      if (a) openCellAttrs(a.r, a.c, 'cellText');
    });
    cellTextBtn.addEventListener('click', function () {
      var a = sbfAnchor.cellAttr;
      if (a) openCellEditor(a.r, a.c, 'cellAttr');
    });
  }

  /** 富文本动作（只在 LB.rich 里跑；用语义标签，跟格内编辑同一套手感） */
  function execRich(name) {
    if (!LB || !LB.rich) return;
    try { document.execCommand('styleWithCSS', false, false); } catch (e) { /* 老浏览器 */ }
    var cmd = { bold: 'bold', italic: 'italic', underline: 'underline', strike: 'strikeThrough' }[name];
    if (cmd) document.execCommand(cmd, false, null);
  }

  /** 这一格**活 DOM** 上的属性（带 CSS 来源）；拿不准就返回 []。
      带 rowspan/colspan 时 DOM 子下标未必等于网格下标，所以取回来先用**文本**
      比一次 —— 对不上就宁可少显示，也不给用户看错格子的样式。 */
  function cellProps(g) {
    if (!S || !S.doc) return [];
    var cd = S.doc.contentDoc();
    if (!cd || !cd.documentElement) return [];
    var tp = HD.pathOf(S.table, cd.documentElement);
    if (!tp) return [];
    var el;
    try { el = HD.elAtPath(cd.documentElement, tp.concat([g.r, g.c])); } catch (e) { return []; }
    if (!el || (el.textContent || '').trim() !== (g.el.textContent || '').trim()) return [];
    try { return HD.collectProps(cd, el); } catch (e2) { return []; }
  }

  function tablePoint() {
    return (S && S.table) ? '<' + S.table.tagName.toLowerCase() + '>' : '';
  }

  /**
   * 属性速览里的一行：`名字 = "值"`。
   *
   * 类名跟 `HD.attrview` 吐出来的行**一模一样**（`.av-row > .av-k/.av-eq/.av-v`），
   * 这样「标签属性 + CSS 来源」那几行和补上的「文本内容」行看起来是一张表，
   * 不再是两种样式拼在一起。
   */
  function attrRow(key, value, kind) {
    return HD.el('div', {
      class: 'av-row' + (kind === 'text' ? ' is-text' : ''),
      dataset: { name: key, src: kind || 'attr' }
    }, [
      HD.el('span', { class: 'av-k', text: key }),
      HD.el('span', { class: 'av-eq', text: '=' }),
      HD.el('span', { class: 'av-v', text: '"' + value + '"' })
    ]);
  }

  /**
   * 落盘：把下格区里正在编的内容写回**它记着的那一格**。
   * 没改过 / 目标格子没了 / 已经不是当前文档 → 什么都不做（返回 false）。
   */
  function commitLower() {
    if (!LB || !S || !S.doc || !LB.cell) return false;
    if (S.doc !== HD.app.activeDoc()) return false;
    var g = cellAt(matrix(S.table), LB.cell.r, LB.cell.c);
    if (!g) return false;
    if (LB.mode === 'plain') {
      if (g.el.textContent === LB.plain.value) return false;
      g.el.textContent = LB.plain.value;
    } else {
      if (g.el.innerHTML === LB.rich.innerHTML) return false;
      g.el.innerHTML = LB.rich.innerHTML;
    }
    commit('细节编辑：写入单元格 ' + colName(g.c) + (g.r + 1));
    repaint(true);
    return true;
  }

  /**
   * 下格区打开**这一格**的「文本编辑」SBF（DE）。右键格子 / Ctrl+E / 快捷键都走这。
   * `via` 只报**发起者**，显示方式归总管判（空 = 覆盖，'cellAttr' = 双开）。
   */
  function openCellEditor(r, c, via) {
    if (!S || !S.table || !LB) return false;
    var m = matrix(S.table);
    if (r == null || c == null) { r = S.anchor.r; c = S.anchor.c; }
    var g = cellAt(m, r, c);
    if (!g) return false;
    commitLower();                      // 旧内容先落盘
    S.anchor = { r: g.r, c: g.c };
    S.focus = { r: g.r, c: g.c };
    selectCanvasCell(g);
    repaint(true);
    LB.cell = { r: g.r, c: g.c };
    sbfAnchor.cellText = { r: g.r, c: g.c };
    var addr = colName(g.c) + (g.r + 1);
    LB.title.textContent = '单元格 ' + addr + ' · 文本';
    LB.rich.innerHTML = g.el.innerHTML || '';
    LB.plain.value = g.el.textContent || '';
    HD.SBF.command('open', {
      key: 'cellText', node: LB.node, title: addr + ' · 文本',
      onCommit: commitLower, kind: 'DE', point: tablePoint(),
      preview: (g.el.textContent || '').trim().slice(0, 12),
      owner: 'detail', origin: via || null
    });
    var ed = LB.mode === 'plain' ? LB.plain : LB.rich;
    setTimeout(function () { try { ed.focus({ preventScroll: true }); } catch (e) { ed.focus(); } }, 0);
    return true;
  }

  /** 下格区打开**这一格**的「属性」SBF（AE，只读速览）。入口 = 文本里点「格子属性」 */
  function openCellAttrs(r, c, via) {
    if (!S || !S.table || !CB) return false;
    var m = matrix(S.table);
    if (r == null || c == null) { r = S.anchor.r; c = S.anchor.c; }
    var g = cellAt(m, r, c);
    if (!g) return false;
    var addr = colName(g.c) + (g.r + 1);
    var props = cellProps(g);
    CB.list.innerHTML = '';
    if (props.length) {
      // 活 DOM 拿得到 → 按「标签属性 + CSS 来源」合并显示（一个名字一行）
      CB.list.innerHTML = HD.attrview.rowsHtml(props);
    } else {
      // 拿不准是哪一格（合并单元格错位）→ 退回模型里那一格的标签名，别显示错样式
      CB.list.appendChild(HD.el('div', { class: 'av-row' }, [
        HD.el('span', { class: 'av-k', text: '标签' }),
        HD.el('span', { class: 'av-eq', text: '=' }),
        HD.el('span', { class: 'av-v', text: '"' + g.el.tagName.toLowerCase() + '"' })
      ]));
    }
    if (g.el.textContent.trim()) {
      CB.list.appendChild(attrRow('文本内容', g.el.textContent.trim().slice(0, 200), 'text'));
    }
    CB.title.textContent = '单元格 ' + addr + ' · 属性';
    sbfAnchor.cellAttr = { r: g.r, c: g.c };
    HD.SBF.command('open', {
      key: 'cellAttr', node: CB.node, title: addr + ' · 属性', kind: 'AE',
      point: tablePoint(), preview: (g.el.textContent || '').trim().slice(0, 12),
      owner: 'detail', origin: via || null
    });
    return true;
  }

  HD.Panel.register('detail', {
    title: function () {
      if (S && S.table) {
        var m = matrix(S.table);
        return '细节编辑 · 表格 ' + m.nRows + '×' + m.nCols;
      }
      return '细节编辑';
    },
    /* 这个面板能造的 SBF：DE = 格子文本编辑、AE = 格子属性速览 */
    sbfKinds: ['DE', 'AE'],

    /**
     * 能不能造 kind —— 关键看「现在选中的东西落在表格里吗」。
     *
     * 选中的是（表格里的）元素 → 这个面板才是 DE / AE 的正当提供者（快捷打开
     * 要的是「当前格子」）。选中的是普通元素（h2 / div…）→ 返回 0，让总管把
     * 命令转给元素树 —— 不然「选中 h2 按 Ctrl+Alt+A」会莫名其妙弹出某张老表格
     * 的格子属性（目标被错认）。
     *
     * 这段**不能依赖 S**：总管问「谁能造」时面板可能还没建过。
     */
    sbfFit: function (kind) {
      if (this.sbfKinds.indexOf(kind) < 0) return 0;
      var doc = HD.app.activeDoc();
      if (!doc || !doc.selectedPath) return 0;
      try { if (!findTable(doc)) return 0; } catch (e) { return 1; }
      return kind === 'DE' ? 2 : 1;
    },

    /** 快捷打开（工具篮 / 快捷键 → Ctrl+Alt+Q / +A）：目标是**当前那一格** */
    quickOpen: function (kind) {
      if (!S || !S.table) return false;
      if (kind === 'DE') return openCellEditor(S.anchor.r, S.anchor.c);
      if (kind === 'AE') return openCellAttrs(S.anchor.r, S.anchor.c);
      return false;
    },

    /** 面板重建后，把本面板的 SBF 用**新节点**交回给总管 */
    sbfRebuild: function (keys) {
      keys.forEach(function (key) {
        var a = sbfAnchor[key];
        if (!a) return;
        if (key === 'cellText') openCellEditor(a.r, a.c);
        else if (key === 'cellAttr') openCellAttrs(a.r, a.c);
      });
    },
    saveable: false,
    render: function (body, c) {
      var doc = c.doc;
      if (!doc || !doc.contentDoc()) {
        body.appendChild(HD.el('div', { class: 'rp-empty', text: '还没有打开的文件。' }));
        S = null;
        return;
      }
      var table = findTable(doc);
      var el = doc.getSelected();

      // 换了文档才清 SBF 锚点（同文档重建要留着给 sbfRebuild 用）
      if (sbfDoc !== doc) { sbfAnchor = { cellText: null, cellAttr: null }; sbfDoc = doc; }
      LB = null; CB = null;

      /* --- 没有表格：给通用格式工具 + 转换入口 --- */
      if (!table) {
        S = null;
        bindMenuAway();
        body.appendChild(HD.el('div', { class: 'rp-sec-head' }, [
          HD.el('span', { class: 'rp-el-name', text: el ? HD.describeEl(el) : '未选中元素' })
        ]));
        var hint = el
          ? '选中的 <' + el.tagName.toLowerCase() + '> 不是表格。可以先把它的子元素整成一个表格，再行列编辑；'
          + '下面这排格式按钮也能直接作用在它身上。'
          : '先在编辑区点一个表格（或表格里的任意格子），再打开细节编辑。';
        body.appendChild(HD.el('p', { class: 'rp-note', text: hint }));
        body.appendChild(buildTools(false));

        if (el) {
          /* 临时会话：只为了复用格式动作 */
          S = {
            doc: doc, table: null, gridEl: null, statusEl: null,
            anchor: { r: 0, c: 0 }, focus: { r: 0, c: 0 },
            single: el, dragging: false, clip: (S && S.clip) || ''
          };
          var conv = HD.el('button', {
            class: 'btn btn-primary', text: '把子元素转成表格（' + el.children.length + ' 行）'
          });
          conv.addEventListener('click', function () {
            if (!el.children.length) { HD.toast('这个元素里没有子元素，转不出表格', 'warn'); return; }
            tabularize(doc, el);
            HD.Panel.refresh();
            HD.toast('已转成表格，可以开始行列编辑了');
          });
          body.appendChild(HD.el('div', { class: 'rp-actions' }, [conv]));
          body.appendChild(HD.el('p', {
            class: 'rp-note',
            text: '转换会替换该元素的内部内容（子元素的内容各成为一行）。浏览器无法原地保存，做完记得另存为。'
          }));
        }
        return;
      }

      /* --- 有表格：完整编辑器 --- */
      S = {
        doc: doc, table: table, gridEl: null, statusEl: null,
        anchor: { r: 0, c: 0 }, focus: { r: 0, c: 0 }, clip: S && S.clip ? S.clip : ''
      };
      var m0 = matrix(table);
      S.anchor = { r: 0, c: 0 };
      S.focus = { r: 0, c: 0 };

      /* 如果选中的就是某个格子，直接定位过去 */
      if (el && el.tagName !== 'TABLE' && el.tagName !== 'TR' && table.contains(el)) {
        for (var r = 0; r < m0.nRows; r++) {
          for (var cc = 0; cc < m0.nCols; cc++) {
            var g = cellAt(m0, r, cc);
            if (g && g.origin && g.el === el) { S.anchor = { r: r, c: cc }; S.focus = { r: r, c: cc }; }
          }
        }
      }

      body.appendChild(HD.el('div', { class: 'rp-sec-head' }, [
        HD.el('span', { class: 'rp-el-name', text: '表格 ' + m0.nRows + '×' + m0.nCols }),
        HD.el('span', { class: 'rp-count', text: HD.describeEl(table) })
      ]));
      body.appendChild(buildTools(true));

      /* 公式栏 */
      var addr = HD.el('span', { class: 'xl-addr', text: 'A1' });
      var expr = HD.el('input', { class: 'attr-input xl-expr', placeholder: '单元格内容（回车写入）' });
      expr.addEventListener('keydown', function (e) {
        if (e.key !== 'Enter') return;
        e.preventDefault();
        var g = cellAt(matrix(S.table), S.anchor.r, S.anchor.c);
        if (!g) return;
        commitEditor();
        g.el.textContent = expr.value;
        commit('细节编辑：写入单元格 ' + rangeText());
        repaint(true);
      });
      body.appendChild(HD.el('div', { class: 'xl-bar' }, [addr, expr]));

      /* 网格 */
      S.gridEl = HD.el('div', { class: 'xl-grid', tabindex: '0' });
      var wrap = HD.el('div', { class: 'xl-wrap' }, [S.gridEl]);
      body.appendChild(wrap);

      /* 状态行 */
      S.statusEl = HD.el('div', { class: 'xl-status' });
      body.appendChild(S.statusEl);
      body.appendChild(HD.el('p', {
        class: 'rp-note',
        text: '点格子选中 · 拖框或多按 Shift 选一片 · 双击或直接打字改内容 · 方向键移动 · Ctrl+C/V 与 Excel 互通 TSV · Delete 清空'
      }));

      bindGridDrag();
      bindGridKeys(S.gridEl);
      bindGridPaste(S.gridEl);
      bindMenuAway();
      /* SBF 内容节点：造好交给总管（不挂进面板 DOM）—— 右键格子 / Ctrl+E 开 DE */
      buildSbfNodes(doc);
      /* 公式栏跟着选区走（编辑时不打断输入） */
      S.afterRepaint = function () {
        var g = cellAt(matrix(S.table), S.anchor.r, S.anchor.c);
        addr.textContent = rangeText();
        if (document.activeElement !== expr) expr.value = g ? g.el.textContent : '';
      };
      /* 走完整的 repaint：它顺带跑 afterRepaint，地址栏/公式栏第一次就对上 */
      repaint();
    },
    onClose: function () {
      clearCanvasHighlight();
      S = null;
    }
  });
  /* ==================================================================== */
  /* 十一、键盘与粘贴                                                      */
  /* ==================================================================== */

  /**
   * 拖框选：起点是每个格子的 mousedown（在 bindCellEvents 里置 S.dragging），
   * 经过的格子靠 mouseover 扩选（也在那边）。这里只补一个终点 ——
   * 鼠标在哪里松开都得把 dragging 关掉，否则离开网格后还一直扩选。
   * 全局只挂一次，面板反复重建也不叠加监听。
   */
  var dragBound = false;

  function bindGridDrag() {
    if (dragBound) return;
    dragBound = true;
    document.addEventListener('mouseup', function () {
      if (S && S.dragging) S.dragging = false;
    });
  }

  function bindGridKeys(grid) {
    grid.addEventListener('keydown', function (e) {
      if (S && S.editing) return;                 // 编辑态交给输入框自己处理
      var mod = e.ctrlKey || e.metaKey;
      if (mod) {
        var k = e.key.toLowerCase();
        if (k === 'c') { e.preventDefault(); act('copy'); return; }
        if (k === 'x') { e.preventDefault(); act('cut'); return; }
        if (k === 'b') { e.preventDefault(); act('bold'); return; }
        if (k === 'i') { e.preventDefault(); act('italic'); return; }
        if (k === 'u') { e.preventDefault(); act('underline'); return; }
        if (k === 'a') { e.preventDefault(); act('select-all'); return; }
        /* Ctrl+E 归网格：开这一格的「格子文本」SBF。stopPropagation 是必须的
           —— 窗口快捷键在 document 上，不拦住它「编辑属性」会跟着一起开。 */
        if (k === 'e' && !e.altKey && !e.shiftKey) {
          e.preventDefault(); e.stopPropagation();
          openCellEditor(S.anchor.r, S.anchor.c);
          return;
        }
        return;                                      // Ctrl+V 交给 paste 事件
      }
      switch (e.key) {
        case 'ArrowUp': e.preventDefault(); shiftMove(-1, 0, e.shiftKey); break;
        case 'ArrowDown': e.preventDefault(); shiftMove(1, 0, e.shiftKey); break;
        case 'ArrowLeft': e.preventDefault(); shiftMove(0, -1, e.shiftKey); break;
        case 'ArrowRight': e.preventDefault(); shiftMove(0, 1, e.shiftKey); break;
        case 'Tab': e.preventDefault(); shiftMove(0, e.shiftKey ? -1 : 1, false); break;
        case 'Enter': e.preventDefault(); startEdit(S.anchor.r, S.anchor.c); break;
        case 'F2': e.preventDefault(); startEdit(S.anchor.r, S.anchor.c); break;
        case 'Delete': case 'Backspace': e.preventDefault(); act('clear'); break;
        case 'Escape': S.focus = { r: S.anchor.r, c: S.anchor.c }; repaint(true); break;
        default:
          if (e.key && e.key.length === 1 && !e.altKey) {
            e.preventDefault();
            startEdit(S.anchor.r, S.anchor.c, e.key);   // 像 Excel：直接打字即覆盖重写
          }
      }
    });
  }

  function shiftMove(dr, dc, extend) {
    var m = matrix(S.table);
    var r = HD.clamp(S.focus.r + dr, 0, Math.max(0, m.nRows - 1));
    var c = HD.clamp(S.focus.c + dc, 0, Math.max(0, m.nCols - 1));
    S.focus = { r: r, c: c };
    if (!extend) S.anchor = { r: r, c: c };
    repaint(true);
    scrollCellIntoView(r, c);
  }

  function bindGridPaste(grid) {
    grid.addEventListener('paste', function (e) {
      if (S && S.editing) return;                 // 编辑态让输入框自己吃
      var t = e.clipboardData && e.clipboardData.getData('text/plain');
      if (!t) return;
      e.preventDefault();
      busy++;
      try { pasteText(t, S.anchor.r, S.anchor.c); } finally { busy--; }
      repaint(true);
    });
  }

  /* ==================================================================== */
  /* 十二、对外接口（面板与测试用）                                        */
  /* ==================================================================== */

  HD.Detail = {
    act: act,
    matrix: matrix,
    colName: colName,
    /** 当前状态快照（测试与调试用） */
    state: function () {
      return S ? {
        hasTable: !!S.table, rows: S.table ? matrix(S.table).nRows : 0,
        cols: S.table ? matrix(S.table).nCols : 0,
        range: rangeText(), anchor: { r: S.anchor.r, c: S.anchor.c },
        focus: { r: S.focus.r, c: S.focus.c },
        editing: !!S.editing, clip: S.clip || ''
      } : null;
    },
    /** 选区里每个格子的文本（测试断言用） */
    texts: function () {
      return selectedCells().map(function (el) { return el.textContent; });
    },
    /** 整张表的文本矩阵（含合并展开） */
    dump: function () {
      if (!S || !S.table) return [];
      var m = matrix(S.table), out = [];
      for (var r = 0; r < m.nRows; r++) {
        var row = [];
        for (var c = 0; c < m.nCols; c++) {
          var g = cellAt(m, r, c);
          row.push(g ? g.el.textContent : null);
        }
        out.push(row);
      }
      return out;
    },
    /** 自用：当前是否正在由面板自身改文档（避免面板被自己的改动重建） */
    busy: function () { return busy > 0; },
    setSelection: function (r0, c0, r1, c1) {
      S.anchor = { r: r0, c: c0 };
      S.focus = { r: r1 == null ? r0 : r1, c: c1 == null ? c0 : c1 };
      repaint(true);
    },
    /** 画布上点了单元格时，把网格选区跟过去 */
    syncFromDoc: function (doc) {
      if (!S || !S.table || !doc) return false;
      var el = doc.getSelected();
      if (!el || !S.table.contains(el)) return false;
      var m = matrix(S.table);
      for (var r = 0; r < m.nRows; r++) {
        for (var c = 0; c < m.nCols; c++) {
          var g = cellAt(m, r, c);
          if (g && g.origin && g.el === el) {
            if (S.anchor.r === r && S.anchor.c === c) return false;
            S.anchor = { r: r, c: c };
            S.focus = { r: r, c: c };
            repaint(true);
            return true;
          }
        }
      }
      return false;
    }
  };

})(window);
