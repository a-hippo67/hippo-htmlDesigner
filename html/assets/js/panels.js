/* ==========================================================================
   panels.js — 右栏（默认隐藏，占编辑区 20%~80%，同种面板宽度各自独立存储）
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD;
  var registry = {};
  var host = null;            // { root, splitter, title, saveBtn, closeBtn, body }
  var currentName = null;
  var currentDef = null;
  var dirty = false;
  var editors = {};           // 当前打开面板里的代码编辑器实例（关键词库插入时要用）

  var MIN_W = 20, MAX_W = 80, DEF_W = 40;

  /* 代码提示（候选）摆哪儿 —— 持久化在 store 的 suggestMode：
       cursor 光标处（浮层，原样） / bottom 底部（取代代码手册区） / off 从不 */
  var SUGGEST_CHOICES = [['cursor', '光标处'], ['bottom', '底部'], ['off', '从不']];
  var SUGGEST_VALUES = SUGGEST_CHOICES.map(function (c) { return c[0]; });
  var SUGGEST_DEFAULT = 'cursor';
  var SUGGEST_STORE_KEY = 'suggestMode';

  /** 读用户偏好；认不出的值退回默认 */
  function suggestPref() {
    var v = HD.store.get(SUGGEST_STORE_KEY, SUGGEST_DEFAULT);
    return SUGGEST_VALUES.indexOf(v) >= 0 ? v : SUGGEST_DEFAULT;
  }

  /* ==================================================================== */
  /* 壳子                                                                  */
  /* ==================================================================== */
  function init() {
    var root = HD.$('#rightPanel');
    var splitter = HD.$('#splitter');
    host = {
      root: root,
      splitter: splitter,
      title: HD.$('#rpTitle'),
      saveBtn: HD.$('#rpSave'),
      closeBtn: HD.$('#rpClose'),
      body: HD.$('#rpBody')
    };

    host.closeBtn.addEventListener('click', function () { Panel.close(); });
    host.saveBtn.addEventListener('click', function () {
      if (currentDef && currentDef.onSave) {
        currentDef.onSave(ctx());
        dirty = false;
        refreshChrome();
      }
    });

    bindSplitter();

    /* ---- 下格区（SBF）：**全窗口唯一**的一块，挂在右栏上 ---- */
    zone = HD.createSbfZone();
    zone.onZone = onSbfZone;
    bindSbfSplit();
    HD.SBF.watch(refreshSbfChrome);
  }

  /* ---------- 下格区（SBF）的高度：出现 = 对半开，可拖 ---- */
  var zone = null;
  var zoneRatio = 50;          // 下格区占右栏的比例（%）

  function onSbfZone(visible) {
    var bar = HD.$('#sbfBetween');
    if (!host || !zone) return;
    if (bar) bar.hidden = !visible;
    if (!visible) {
      host.body.style.flex = '';
      zone.root.style.flex = '';
      return;
    }
    host.body.style.flex = '1 1 ' + (100 - zoneRatio) + '%';
    zone.root.style.flex = '1 1 ' + zoneRatio + '%';
  }

  function bindSbfSplit() {
    var bar = HD.$('#sbfBetween');
    if (!bar) return;
    var dragging = false;
    bar.addEventListener('mousedown', function (e) {
      dragging = true; e.preventDefault();
      document.body.classList.add('is-resizing');
    });
    window.addEventListener('mousemove', function (e) {
      if (!dragging || !host) return;
      var r = host.root.getBoundingClientRect();
      if (!r.height) return;
      zoneRatio = HD.clamp((r.bottom - e.clientY) / r.height * 100, 20, 80);
      onSbfZone(true);
    });
    window.addEventListener('mouseup', function () {
      if (!dragging) return;
      dragging = false;
      document.body.classList.remove('is-resizing');
    });
  }

  /** 状态栏那一行「SBF: [DE] AE」—— 交给装配层的 syncChrome 统一渲染 */
  function refreshSbfChrome() {
    if (HD.app && HD.app.syncChrome) HD.app.syncChrome();
  }

  function ctx() {
    return { app: HD.app, doc: HD.app && HD.app.activeDoc(), opts: currentOpts };
  }
  var currentOpts = {};

  /* ---------- 宽度：每个面板类型一份 ---------- */
  function widthKey(name) { return 'panelWidth.' + name; }

  function applyWidth(name) {
    var pct = HD.clamp(HD.store.get(widthKey(name), DEF_W), MIN_W, MAX_W);
    host.root.style.flexBasis = pct + '%';
    host.root.style.width = pct + '%';
  }

  function bindSplitter() {
    var dragging = false;
    host.splitter.addEventListener('mousedown', function (e) {
      dragging = true;
      document.body.classList.add('is-resizing');
      e.preventDefault();
    });
    window.addEventListener('mousemove', function (e) {
      if (!dragging || !currentName) return;
      var main = HD.$('#main').getBoundingClientRect();
      var pct = (main.right - e.clientX) / main.width * 100;
      pct = HD.clamp(pct, MIN_W, MAX_W);
      host.root.style.flexBasis = pct + '%';
      host.root.style.width = pct + '%';
      host.root.dataset.widthPct = pct;
    });
    window.addEventListener('mouseup', function () {
      if (!dragging) return;
      dragging = false;
      document.body.classList.remove('is-resizing');
      if (currentName) {
        var pct = parseFloat(host.root.dataset.widthPct || DEF_W);
        HD.store.set(widthKey(currentName), Math.round(pct * 10) / 10);
      }
    });
  }

  /* ---------- 开关 ---------- */
  /**
   * 登记一个面板。
   *
   * SBF 相关的三个口子（都可选）：
   *   · `sbfKinds`  这个面板能造哪几种侧块功能（kind 码；空 = 不产 SBF）
   *   · `sbfFit(kind)` 「现在」能不能造（0 = 不能，越大越优先）—— 默认按 sbfKinds 给 1
   *   · `quickOpen(kind)` 快捷打开（快捷键 / 工具篮）时按当前上下文开对应的那种
   *   · `sbfRebuild(keys)` 面板重建后，用**新节点**把它开的 SBF 重新交上来
   *     （重建会连 SBF 内容节点一起丢掉，不重新交一遍用户的 SBF 会话就没了）
   */
  function register(name, def) {
    def.name = name;
    if (!def.sbfKinds) def.sbfKinds = [];
    if (typeof def.sbfFit !== 'function') {
      def.sbfFit = function (kind) {
        return (def.sbfKinds || []).indexOf(kind) >= 0 ? 1 : 0;
      };
    }
    if (typeof def.quickOpen !== 'function') def.quickOpen = function () { return false; };
    registry[name] = def;
  }

  function open(name, opts) {
    var def = registry[name];
    if (!def) { HD.toast('面板「' + name + '」不存在', 'warn'); return; }
    currentName = name;
    currentDef = def;
    currentOpts = opts || {};
    dirty = false;

    /* 重建会连面板自己开的 SBF 内容节点一起丢掉 —— 先落盘 + 记下哪些开着，
       重建后由面板用新节点重新交上来（sbfRebuild），没交的收尾丢掉。 */
    var supported = typeof def.sbfRebuild === 'function';
    var sbfKeys = [], sbfShown = [];
    if (supported && HD.SBF.ready()) {
      sbfKeys = HD.SBF.rebuildBegin(name);
      // 记的是**全窗口**显示位（不是本面板的）：重建过程里面板重新 open 自己的
      // SBF 会顺带改显示位（那是「覆盖」语义），恢复时得照原样摆回来，否则
      // 「面板一重建，前台 SBF 就换了个人」。
      sbfShown = HD.SBF.displayed();
    }

    host.root.hidden = false;
    host.splitter.hidden = false;
    host.title.textContent = typeof def.title === 'function' ? def.title(ctx()) : def.title;
    host.body.innerHTML = '';
    host.body.scrollTop = 0;

    applyWidth(name);
    refreshChrome();

    try {
      def.render(host.body, ctx());
    } catch (err) {
      host.body.innerHTML = '<div class="rp-error">面板渲染失败：' + HD.esc(err.message) + '</div>';
      // 带上调用栈：只打 err 的话控制台只说「哪一类错」，不给行号，
      // 面板渲染是深调用，没栈等于没线索。
      console.error((err && err.stack) || err);
    }

    if (supported) {
      if (sbfKeys.length) {
        try { def.sbfRebuild(sbfKeys); } catch (e) { console.error(e); }
      }
      HD.SBF.rebuildEnd(name);
      // 照实摆（空数组 = 一个都不显示）—— 别替用户打开最后一个
      HD.SBF.restoreDisplay(sbfShown);
    }
    onSbfZone(!!zone && !zone.root.hidden);

    // render 可能改了状态（比如细节编辑刚解析出表格尺寸）—— 标题再取一次，别留旧的
    if (typeof def.title === 'function' && !host.body.querySelector('.rp-error')) {
      host.title.textContent = def.title(ctx());
    }
  }

  function refreshChrome() {
    var saveable = !!(currentDef && currentDef.saveable);
    host.saveBtn.hidden = !saveable;
    host.saveBtn.classList.toggle('is-dirty', dirty);
    host.saveBtn.textContent = dirty ? '保存 •' : '保存';
  }

  function close(force) {
    if (!currentName) return;
    // 未保存先点叉 → 自动保存再关
    if (!force && dirty && currentDef && currentDef.onSave) {
      try { currentDef.onSave(ctx()); } catch (e) { console.error(e); }
      HD.toast('已自动保存并关闭');
    }
    if (currentDef && currentDef.onClose) { try { currentDef.onClose(ctx()); } catch (e) { console.error(e); } }
    host.root.hidden = true;
    host.splitter.hidden = true;
    host.body.innerHTML = '';
    currentName = null;
    currentDef = null;
    dirty = false;
    editors = {};
  }

  function refresh() { if (currentName) open(currentName, currentOpts); }

  function markDirty() { dirty = true; refreshChrome(); }

  var Panel = {
    MIN_W: MIN_W, MAX_W: MAX_W, DEF_W: DEF_W,
    init: init, register: register, open: open, close: close,
    refresh: refresh, markDirty: markDirty,
    current: function () { return currentName; },
    isOpen: function (n) { return currentName === n; },
    host: function () { return host; },
    /** SBF 总管挑面板时要看全部登记项（HD.SBF.quickOpen） */
    registry: function () { return registry; },
    def: function (n) { return registry[n] || null; },
    /** 共享的下格区（展示区本体；状态在 HD.SBF 里） */
    sbfZone: function () { return zone; },
    /** 面板标题（「SBF」菜单里标归属用；不依赖当前面板的参数） */
    titleOf: function (n) {
      var d = registry[n];
      if (!d) return '';
      if (typeof d.title !== 'function') return d.title;
      try { return d.title({ app: HD.app, doc: HD.app && HD.app.activeDoc(), opts: {} }); }
      catch (e) { return n; }
    },
    setEditor: function (n, ed) { editors[n] = ed; },
    getEditor: function (n) { return editors[n] || null; },
    /** 关键词库 / 手册面板往代码面板里插片段 */
    maskInsert: function (ed, ins) {
      insertSnippet(ed.textarea, ins, 0);
      if (ed.refreshStat) ed.refreshStat();
      markDirty();
    }
  };
  HD.Panel = Panel;

  /* ==================================================================== */
  /* 小部件                                                                */
  /* ==================================================================== */

  /** 代码编辑器：textarea + 关键词下拉（大键盘 1~9 选择）+ 顶部手册抽屉 */
  function codeEditor(container, o) {
    var lang = o.lang || 'html';
    var wrap = HD.el('div', { class: 'code-wrap' });

    /* --- 手册抽屉 --- */
    var manualOpen = false;
    var manual = HD.el('div', { class: 'manual', hidden: true });
    var manualBar = HD.el('div', { class: 'manual-bar' }, [
      HD.el('span', { class: 'manual-hint', text: '点击词条 → 插入光标处 · 右键查看说明' })
    ]);
    var kwFilter = HD.el('input', { class: 'manual-filter', placeholder: '筛选关键词…' });
    var manualList = HD.el('div', { class: 'manual-list' });
    var manualToggle = HD.el('button', {
      class: 'chip', title: '显示 / 隐藏 API 手册（占面板高度 80%）',
      text: '⌨ 手册'
    });

    var ta = HD.el('textarea', { class: 'code-area', spellcheck: 'false', wrap: 'off' });
    ta.value = o.value || '';

    /* --- 关键词自动下拉 --- */
    /* 候选摆哪儿（持久化在 hd.suggestMode）：
         cursor 光标处 —— 浮层跟光标（原样）
         bottom 底部   —— 不弹浮层，候选铺到手册区（不再盖住代码）
         off    从不   —— 一条候选都不弹，只留手册                       */
    var suggestMode = suggestPref();
    var manualHint = HD.$('.manual-hint', manualBar);
    var suggest = HD.el('div', { class: 'suggest', hidden: true });
    var sugItems = [], sugActive = -1;
    var manualWasOpen = false;

    function currentWord() {
      var pos = ta.selectionStart;
      var before = ta.value.slice(0, pos);
      var m = before.match(/[A-Za-z0-9_.<#:@-]+$/);
      return m ? m[0] : '';
    }

    /** 收浮层 —— 连候选节点一起清掉，别留一堆藏起来的旧行 */
    function hideFloat() { suggest.hidden = true; suggest.innerHTML = ''; }

    /** 候选是不是正铺在手册区里 */
    function manualHasCandidates() { return !!manualList.querySelector('.sug-manual-row'); }

    /** 底部档：候选铺进手册区（顺便把手册摊开，但**不抢焦点**） */
    function showBottomCandidates() {
      if (!manualHasCandidates()) manualWasOpen = manualOpen;   // 记下「原来开着没」
      if (!manualOpen) {
        manualOpen = true;
        manual.hidden = false;
        manualToggle.classList.add('on');
      }
      manualHint.textContent = '候选（大键盘 1~9 插入 · Esc 关掉）';
      manualList.innerHTML = '';
      sugItems.forEach(function (it, i) {
        var row = kwRow(it);
        row.classList.add('sug-manual-row');
        row.insertBefore(HD.el('span', { class: 'sug-idx', text: String(i + 1) }), row.firstChild);
        row.addEventListener('click', function () { applySuggestion(i); });
        row.addEventListener('contextmenu', function (e) { e.preventDefault(); showKw(it); });
        manualList.appendChild(row);
      });
    }

    /**
     * 候选收摊：候选节点一律清掉（别留一堆藏起来的旧行），
     * 手册区恢复原样 —— 原来开着就继续开着，原来没开就关掉。
     */
    function clearBottomCandidates() {
      if (!manualHasCandidates()) return;
      manualHint.textContent = '点击词条 → 插入光标处 · 右键查看说明';
      manualList.innerHTML = '';
      if (manualWasOpen) {
        if (!manualOpen) {
          manualOpen = true;
          manual.hidden = false;
          manualToggle.classList.add('on');
        }
        renderManual('');
      } else if (manualOpen) {
        manualOpen = false;
        manual.hidden = true;
        manualToggle.classList.remove('on');
      }
    }

    function updateSuggest() {
      var w = currentWord();
      if (o.suggest === false || suggestMode === 'off' || !w) { hideSuggest(); return; }
      var hits = HD.searchKeywords(lang, w).slice(0, 9);
      if (!hits.length || (hits.length === 1 && hits[0].k.toLowerCase() === w.toLowerCase())) {
        hideSuggest(); return;
      }
      sugItems = hits;
      sugActive = -1;
      if (suggestMode === 'bottom') {
        hideFloat();
        showBottomCandidates();
        return;
      }
      clearBottomCandidates();
      suggest.innerHTML = '';
      hits.forEach(function (it, i) {
        var row = HD.el('div', { class: 'sug-item' }, [
          HD.el('span', { class: 'sug-idx', text: String(i + 1) }),
          HD.el('span', { class: 'sug-k', text: it.k }),
          HD.el('span', { class: 'sug-d', text: it.desc }),
          it.params ? HD.el('span', { class: 'sug-extra', text: it.params }) : null
        ]);
        row.addEventListener('mousedown', function (e) {
          e.preventDefault();
          applySuggestion(i);
        });
        row.addEventListener('contextmenu', function (e) {
          e.preventDefault();
          showKw(it);
        });
        suggest.appendChild(row);
      });
      suggest.hidden = false;
    }

    function hideSuggest() {
      hideFloat();
      sugItems = [];
      sugActive = -1;
      clearBottomCandidates();
    }

    function applySuggestion(i) {
      var it = sugItems[i];
      if (!it) return;
      insertSnippet(ta, it.ins, currentWord().length);
      sugItems = [];
      sugActive = -1;
      // 底部档插完接着跟（光标处的词变了，候选要跟着刷新）
      if (suggestMode === 'bottom') updateSuggest();
      else hideSuggest();
      if (o.onInput) o.onInput();
    }

    ta.addEventListener('input', function () { updateSuggest(); if (o.onInput) o.onInput(); });
    ta.addEventListener('blur', function () {
      setTimeout(function () {
        // 底部档只收浮层，候选留在手册区（别一失焦就没了）
        if (suggestMode === 'bottom') hideFloat();
        else hideSuggest();
      }, 120);
    });
    ta.addEventListener('keydown', function (e) {
      // 判据是「有没有候选」，不是「浮层开着没」—— 底部档也要能按 1~9
      if (sugItems.length && /^[1-9]$/.test(e.key)) {
        e.preventDefault();
        applySuggestion(parseInt(e.key, 10) - 1);
        return;
      }
      if (e.key === 'Escape') { hideSuggest(); return; }
      if (e.key === 'Tab') {                                    // Tab 缩进而不是跳焦点
        e.preventDefault();
        var s = ta.selectionStart, t = ta.selectionEnd;
        ta.value = ta.value.slice(0, s) + '  ' + ta.value.slice(t);
        ta.selectionStart = ta.selectionEnd = s + 2;
        if (o.onInput) o.onInput();
      }
    });
    ta.addEventListener('contextmenu', function (e) {
      var w = currentWord();
      if (!w) return;
      var hit = HD.searchKeywords(lang, w)[0];
      if (hit) { e.preventDefault(); HD.toast(hit.k + ' — ' + hit.desc); }
    });

    /* --- 手册渲染 --- */
    function renderManual(q) {
      var list = HD.searchKeywords(lang, q || kwFilter.value);
      fillKwList(manualList, list, q || kwFilter.value, function (it) {
        insertSnippet(ta, it.ins, 0);
        if (o.onInput) o.onInput();
      });
    }
    kwFilter.addEventListener('input', function () { renderManual(kwFilter.value); });

    manualToggle.addEventListener('click', function () {
      manualOpen = !manualOpen;
      manual.hidden = !manualOpen;
      manualToggle.classList.toggle('on', manualOpen);
      if (manualOpen) renderManual('');
    });

    manualBar.insertBefore(kwFilter, manualBar.firstChild);
    manual.appendChild(manualBar);
    manual.appendChild(manualList);

    /* 提示档位下拉（写进 store，重开面板还是这档） */
    var modeSel = HD.el('select', { class: 'chip-select suggest-mode', title: '代码提示显示方式' });
    SUGGEST_CHOICES.forEach(function (ch) {
      modeSel.appendChild(HD.el('option', { value: ch[0], text: ch[1] }));
    });
    modeSel.value = suggestMode;
    modeSel.addEventListener('change', function () { setSuggestMode(modeSel.value); });

    function setSuggestMode(mode) {
      suggestMode = SUGGEST_VALUES.indexOf(mode) >= 0 ? mode : SUGGEST_DEFAULT;
      modeSel.value = suggestMode;
      HD.store.set(SUGGEST_STORE_KEY, suggestMode);
      updateSuggest();
    }

    var tools = HD.el('div', { class: 'code-tools' }, [
      manualToggle,
      HD.el('span', { class: 'code-lang', text: '提示' }),
      modeSel,
      HD.el('span', { class: 'code-lang', text: lang.toUpperCase() }),
      HD.el('span', { class: 'code-stat', text: '' })
    ]);
    var stat = HD.$('.code-stat', tools);

    function refreshStat() {
      var lines = ta.value.split('\n').length;
      stat.textContent = lines + ' 行 · ' + ta.value.length + ' 字符';
    }
    ta.addEventListener('input', refreshStat);
    refreshStat();

    wrap.appendChild(tools);
    wrap.appendChild(manual);
    var areaBox = HD.el('div', { class: 'code-box' }, [ta, suggest]);
    wrap.appendChild(areaBox);
    container.appendChild(wrap);
    setTimeout(function () { ta.focus({ preventScroll: true }); }, 40);

    return {
      textarea: ta,
      getValue: function () { return ta.value; },
      refreshStat: refreshStat,
      suggestMode: function () { return suggestMode; },
      setSuggestMode: setSuggestMode,
      suggestModeBox: modeSel
    };
  }

  /** 把片段插入 textarea 光标处；$ 标出插入后光标落点；headDrop 表示要吃掉光标前已输入的关键词长度 */
  function insertSnippet(ta, ins, headDrop) {
    var s = ta.selectionStart, e = ta.selectionEnd;
    var text = ta.value;
    if (headDrop) { s = Math.max(0, s - headDrop); }
    var caretInIns = ins.indexOf('$');
    var clean = ins.replace('$', '');
    ta.value = text.slice(0, s) + clean + text.slice(e);
    var pos = s + (caretInIns >= 0 ? caretInIns : clean.length);
    ta.selectionStart = ta.selectionEnd = pos;
    ta.focus();
  }

  /** 属性行：key = "value" */
  function attrRow(key, value, kind) {
    return HD.el('div', {
      class: 'attr-row' + (kind === 'text' ? ' is-text' : ''),
      dataset: { key: key }
    }, [
      HD.el('span', { class: 'attr-key', text: key }),
      HD.el('span', { class: 'attr-eq', text: '=' }),
      HD.el('span', { class: 'attr-val', text: '"' + value + '"' })
    ]);
  }

  function emptyState(text) {
    return HD.el('div', { class: 'rp-empty' }, [HD.el('p', { text: text })]);
  }

  /** 词条行：词条名 + 释义 +（参数规范 / 常用取值） */
  function kwRow(it) {
    var row = HD.el('div', { class: 'manual-item' }, [
      HD.el('span', { class: 'mi-k', text: it.k }),
      HD.el('span', { class: 'mi-d', text: it.desc })
    ]);
    var extra = it.params || (it.vals && it.vals.length ? it.vals.join(' · ') : '');
    if (extra) row.appendChild(HD.el('span', { class: 'mi-extra', text: extra }));
    return row;
  }

  /** 词条详情：释义 / 参数 / 返回值 / 取值 / 可直接插入的写法 */
  function showKw(it) {
    var d = HD.kwDetail(it);
    var html = '<p class="kw-big">' + HD.esc(d.title) + '</p>';
    d.lines.forEach(function (l) {
      html += '<p class="kw-line"><b>' + HD.esc(l.label) + '</b>' + HD.esc(l.value) + '</p>';
    });
    html += '<pre class="kw-ins">' + HD.esc(d.code) + '</pre>';
    HD.modal({ title: '词条说明', body: html, wide: true });
  }

  /** 按分类铺词条：有关键词时不再插分类头，省得把结果切碎 */
  function fillKwList(box, list, q, onPick) {
    box.innerHTML = '';
    if (!list.length) {
      box.appendChild(HD.el('div', { class: 'manual-empty', text: '没有匹配的词条' }));
      return;
    }
    var lastCat = null;
    list.forEach(function (it) {
      if (!q && it.cat !== lastCat) {
        lastCat = it.cat;
        box.appendChild(HD.el('div', { class: 'kw-cat', text: it.cat }));
      }
      var row = kwRow(it);
      row.addEventListener('click', function () { onPick(it); });
      row.addEventListener('contextmenu', function (e) { e.preventDefault(); showKw(it); });
      box.appendChild(row);
    });
  }

  /** 取输入框的值；元素不在了就返回空串，别让 null 一路传下去 */
  function valOf(sel, root) {
    var n = HD.$(sel, root);
    return n && typeof n.value === 'string' ? n.value : '';
  }

  /** 面板要动文档 DOM 时的统一入口：文档重载期间排队，就绪后执行 */
  function withDoc(ctx2, fn) {
    var doc = ctx2 && ctx2.doc;
    if (!doc) return;
    doc.whenReady(function () {
      var d = doc.contentDoc();
      if (!d || !d.documentElement) return;
      fn(doc, d);
    });
  }

  /* ==================================================================== */
  /* 一、编辑属性                                                          */
  /* ==================================================================== */
  register('attrs', {
    title: '编辑属性',
    saveable: false,
    render: function (body, c) {
      var doc = c.doc, el = doc && doc.getSelected();
      if (!doc || !el) { body.appendChild(emptyState('先在编辑区选中一个元素，再打开属性面板。')); return; }

      var selKey = null;
      var swatch = HD.el('div', { class: 'swatch', hidden: true });  // 蓝色主标
      var list = HD.el('div', { class: 'attr-list' });
      var keywordBox = HD.el('div', { class: 'attr-suggest', hidden: true });

      function rowsData() {
        var out = [];
        if (!el) return out;
        Array.prototype.forEach.call(el.attributes || [], function (a) {
          var v = a.value;
          if (a.name === 'class') {
            // 剔除编辑器自己的临时类，别让它们污染属性面板
            v = HD.cleanClass(v);
            if (!v) return;
          }
          // 值走单行写法：换行/制表写成 \n \t（单行框里本来就只能这么编）
          out.push({ key: a.name, value: HD.encodeValue(v), kind: 'attr' });
        });
        out.push({ key: '文本内容',
          value: HD.encodeValue(el.textContent.trim().slice(0, 120)), kind: 'text' });
        return out;
      }

      function paint() {
        list.innerHTML = '';
        rowsData().forEach(function (r) {
          var row = attrRow(r.key, r.value, r.kind);
          row.addEventListener('click', function () {
            if (selKey === r.key) { editRow(r); return; }
            selKey = r.key;
            swatch.hidden = true;
            HD.$$('.attr-row', list).forEach(function (n) { n.classList.remove('is-active'); });
            row.classList.add('is-active');
          });
          if (selKey === r.key) row.classList.add('is-active');
          list.appendChild(row);
        });
      }

      function editRow(r) {
        HD.$$('.attr-row', list).forEach(function (n) {
          if (n.dataset.key === r.key) n.classList.add('is-editing');
        });
        var row = HD.$('.attr-row[data-key="' + cssEsc(r.key) + '"]', list);
        if (!row) return;
        row.innerHTML = '';
        row.appendChild(HD.el('span', { class: 'attr-key', text: r.key }));
        row.appendChild(HD.el('span', { class: 'attr-eq', text: '=' }));
        var inp = HD.el('input', { class: 'attr-input', value: r.value });
        row.appendChild(inp);
        inp.focus();
        inp.select();
        inp.addEventListener('keydown', function (e) {
          if (e.key === 'Enter') { inp.blur(); commitAttr(r.key, inp.value); }
          if (e.key === 'Escape') paint();
        });
        inp.addEventListener('blur', function () { commitAttr(r.key, inp.value); });
      }

      function commitAttr(key, value) {
        // 单行写法 → 真值（\n 变回真换行，\d 这种认不出的原样留着）
        var real = HD.decodeValue(value);
        if (key === '文本内容') el.textContent = real;
        else if (real === '') el.removeAttribute(key);
        else el.setAttribute(key, real);
        doc.commit('编辑属性');
        Panel.refresh();
      }

      /* ---- 下半屏：CSS 声明（只读，按来源上色） ---- */
      var cssBox = HD.el('div', { class: 'av-cssbox' });

      function paintCss() {
        cssBox.innerHTML = '';
        var cd = doc.contentDoc();
        var props = [];
        try { props = HD.collectProps(cd, el); } catch (e4) { props = []; }
        var cssOnly = props.filter(function (r) { return r[2] !== 'attr'; });

        cssBox.appendChild(HD.el('div', { class: 'rp-sec-head' }, [
          HD.el('span', { text: 'CSS 声明（只读）' })
        ]));
        if (!cssOnly.length) {
          cssBox.appendChild(HD.el('p', {
            class: 'rp-note',
            text: '这个元素没有内联 style，也没有命中任何 CSS 规则 —— '
              + '所以下面这些属性只有「标签」这一种来源。'
          }));
          return;
        }
        cssBox.appendChild(HD.el('div', { class: 'av-legend-wrap', html: HD.attrview.legendHtml() }));
        cssBox.appendChild(HD.el('div', {
          class: 'attr-list av-list', html: HD.attrview.rowsHtml(cssOnly)
        }));
      }
      paintCss();

      function cssEsc(s) { return String(s).replace(/"/g, '\\"'); }

      /* ---- 底部：新建 / 编辑 / 删除 ---- */
      var btnNew = HD.el('button', { class: 'btn', text: '新建' });
      var btnEdit = HD.el('button', { class: 'btn', text: '编辑' });
      var btnDel = HD.el('button', { class: 'btn btn-danger', text: '删除' });

      btnNew.addEventListener('click', function () {
        var row = HD.el('div', { class: 'attr-row is-editing is-new' });
        row.appendChild(HD.el('span', { class: 'attr-key', text: '新属性' }));
        row.appendChild(HD.el('span', { class: 'attr-eq', text: '=' }));
        var k = HD.el('input', { class: 'attr-input attr-input-key', placeholder: '属性名' });
        var v = HD.el('input', { class: 'attr-input', placeholder: '属性值' });
        row.appendChild(k); row.appendChild(v);
        list.prepend(row);
        k.focus();

        k.addEventListener('input', function () {
          var hits = HD.searchKeywords('html', k.value).slice(0, 6);
          keywordBox.innerHTML = '';
          if (!hits.length || !k.value) { keywordBox.hidden = true; return; }
          hits.forEach(function (it) {
            var opt = HD.el('div', { class: 'attr-sug-item' }, [
              HD.el('b', { text: it.k }),
              HD.el('span', { text: it.desc })
            ]);
            opt.addEventListener('mousedown', function (e) {
              e.preventDefault();
              var name = it.k.replace(/\s*属性$/, '').replace(/[<>]/g, '').trim();
              k.value = name;
              keywordBox.hidden = true;
              v.focus();
            });
            keywordBox.appendChild(opt);
          });
          keywordBox.hidden = false;
        });
        var apply = function () {
          if (!k.value.trim()) { row.remove(); keywordBox.hidden = true; return; }
          commitAttr(k.value.trim(), v.value);
          keywordBox.hidden = true;
        };
        v.addEventListener('keydown', function (e) { if (e.key === 'Enter') apply(); });
        v.addEventListener('blur', apply);
      });

      btnEdit.addEventListener('click', function () {
        var r = rowsData().filter(function (x) { return x.key === selKey; })[0];
        if (!r) { HD.toast('先点选一个属性', 'warn'); return; }
        editRow(r);
      });

      btnDel.addEventListener('click', function () {
        if (!selKey) { HD.toast('先点选一个属性', 'warn'); return; }
        if (selKey === '文本内容') { el.textContent = ''; }
        else el.removeAttribute(selKey);
        selKey = null;
        doc.commit('删除属性');
        Panel.refresh();
      });

      /* ---- 组装 ---- */
      body.appendChild(HD.el('div', { class: 'rp-sec-head' }, [
        HD.el('span', { class: 'rp-el-name', text: HD.describeEl(el) })
      ]));
      body.appendChild(HD.el('div', { class: 'rp-sec-head' }, [
        HD.el('span', { text: '标签属性（可编辑）' })
      ]));
      body.appendChild(list);
      body.appendChild(keywordBox);
      body.appendChild(HD.el('div', { class: 'rp-actions' }, [btnNew, btnEdit, btnDel]));
      body.appendChild(HD.el('p', {
        class: 'rp-note',
        text: '点一下选中（蓝标），再点一下直接编辑。值的写法：\\n 换行、\\t 制表、\\\\ 反斜杠、\\" 双引号。'
      }));
      body.appendChild(cssBox);
      paint();
    }
  });

  /* ==================================================================== */
  /* 二、编辑文本                                                          */
  /* ==================================================================== */
  register('text', {
    title: '编辑文本',
    saveable: true,
    render: function (body, c) {
      var doc = c.doc, el = doc && doc.getSelected();
      if (!doc || !el) { body.appendChild(emptyState('先在编辑区选中一个元素。')); return; }

      var mode = 'text';
      var wrap = HD.el('div', { class: 'stack' });
      var tabs = HD.el('div', { class: 'seg' }, [
        HD.el('button', { class: 'seg-btn on', text: '纯文本', dataset: { m: 'text' } }),
        HD.el('button', { class: 'seg-btn', text: '内部 HTML', dataset: { m: 'html' } })
      ]);
      var ta = HD.el('textarea', { class: 'code-area', spellcheck: 'false' });
      ta.value = el.innerHTML.trim();

      function setMode(m) {
        mode = m;
        ta.value = m === 'html' ? el.innerHTML.trim() : el.textContent.trim();
        HD.$$('.seg-btn', tabs).forEach(function (b) { b.classList.toggle('on', b.dataset.m === m); });
      }
      tabs.addEventListener('click', function (e) {
        var b = e.target.closest('.seg-btn');
        if (b) setMode(b.dataset.m);
      });
      setMode('text');
      ta.addEventListener('input', function () { Panel.markDirty(); });

      wrap.appendChild(HD.el('div', { class: 'rp-sec-head' }, [
        HD.el('span', { class: 'rp-el-name', text: HD.describeEl(el) })
      ]));
      wrap.appendChild(tabs);
      wrap.appendChild(ta);
      body.appendChild(wrap);

      this._apply = function (ctx2) {
        withDoc(ctx2, function (doc) {
          var e2 = doc.getSelected();
          if (!e2) return;
          if (mode === 'html') e2.innerHTML = ta.value;
          else e2.textContent = ta.value;
          doc.commit('编辑文本');
        });
      };
    },
    onSave: function (ctx2) { if (this._apply) this._apply(ctx2); HD.toast('文本已保存'); }
  });

  /* ==================================================================== */
  /* 二b、设置代码（给元素绑事件 JS + class 快捷行）                        */
  /* ==================================================================== */
  register('setCode', {
    title: '设置代码',
    saveable: false,
    render: function (body, c) {
      var doc = c.doc, el = doc && doc.getSelected();
      if (!doc || !el) { body.appendChild(emptyState('先在编辑区选中一个元素。')); return; }

      var EVENTS = ['click', 'dblclick', 'mouseover', 'mouseout', 'mouseenter', 'mouseleave',
        'mousedown', 'mouseup', 'mousemove', 'keydown', 'keyup', 'keypress',
        'focus', 'blur', 'change', 'input', 'submit', 'reset', 'contextmenu',
        'load', 'error', 'scroll', 'touchstart', 'touchend'];

      var wrap = HD.el('div', { class: 'stack' });
      wrap.appendChild(HD.el('div', { class: 'rp-sec-head' }, [
        HD.el('span', { class: 'rp-el-name', text: HD.describeEl(el) })
      ]));

      /* ---------- 已绑定的 on* 事件 ---------- */
      function boundList() {
        var box = HD.el('div', { class: 'setcode-list' });
        var attrs = Array.prototype.filter.call(el.attributes, function (a) {
          return /^on[a-z]+$/i.test(a.name);
        });
        if (!attrs.length) {
          box.appendChild(HD.el('div', { class: 'rp-note', text: '还没有绑定任何事件。' }));
          return box;
        }
        attrs.forEach(function (a) {
          var code = HD.encodeValue(String(a.value));   // 换行写成 \n，一行看得完
          var row = HD.el('div', { class: 'setcode-row' }, [
            HD.el('span', { class: 'setcode-ev', text: a.name.toLowerCase() }),
            HD.el('span', { class: 'setcode-src', title: a.value, text: code.length > 60 ? code.slice(0, 60) + '…' : code })
          ]);
          var del = HD.el('button', { class: 'mini-x', title: '解除 ' + a.name, text: '✕' });
          del.addEventListener('click', function () {
            el.removeAttribute(a.name);
            doc.commit('设置代码：解除 ' + a.name);
            HD.toast('已解除 ' + a.name);
            Panel.refresh();
          });
          row.appendChild(del);
          box.appendChild(row);
        });
        return box;
      }

      /* ---------- 新增 / 修改绑定 ---------- */
      var sel = HD.el('select', { class: 'xl-select setcode-evsel' });
      sel.appendChild(HD.el('option', { value: '', text: '选事件…' }));
      EVENTS.forEach(function (ev) { sel.appendChild(HD.el('option', { value: ev, text: 'on' + ev })); });
      var ta = HD.el('textarea', {
        class: 'code-area setcode-code', spellcheck: 'false',
        placeholder: '例如：this.style.background = "#ffec99"'
      });
      ta.rows = 4;

      /* 打开面板就把「第一个已绑事件」挑好并把已有代码读进代码框 ——
         这样 SBF / 面板都能直接拿到元素上**已经有**的数据，不用用户再挑一遍。 */
      var boundNames = Array.prototype.filter.call(el.attributes, function (a) {
        return /^on[a-z]+$/i.test(a.name);
      }).map(function (a) { return a.name.toLowerCase().slice(2); });
      if (boundNames.length) {
        sel.value = boundNames[0];
        ta.value = HD.encodeValue(el.getAttribute('on' + boundNames[0]) || '');
      }

      var applyBtn = HD.el('button', { class: 'btn btn-primary', text: '绑定到元素' });
      var clearBtn = HD.el('button', { class: 'btn', text: '清空该事件' });

      sel.addEventListener('change', function () {
        if (!sel.value) return;
        // 值走单行写法（换行 → \n），和「编辑属性」里看到的一致
        ta.value = HD.encodeValue(el.getAttribute('on' + sel.value) || '');
      });
      applyBtn.addEventListener('click', function () {
        var ev = sel.value;
        if (!ev) { HD.toast('先选一个事件', 'warn'); return; }
        if (!String(ta.value).trim()) { HD.toast('代码是空的', 'warn'); return; }
        el.setAttribute('on' + ev, HD.decodeValue(String(ta.value).trim()));
        doc.commit('设置代码：绑定 on' + ev);
        HD.toast('已绑定 on' + ev + '（在「预览」里触发执行）');
        Panel.refresh();
      });
      clearBtn.addEventListener('click', function () {
        var ev = sel.value;
        if (!ev) { HD.toast('先选一个事件', 'warn'); return; }
        if (!el.hasAttribute('on' + ev)) { HD.toast('该元素没有绑定过 on' + ev); return; }
        el.removeAttribute('on' + ev);
        doc.commit('设置代码：解除 on' + ev);
        HD.toast('已解除 on' + ev);
        Panel.refresh();
      });

      wrap.appendChild(HD.el('div', { class: 'rp-sec-head' }, [
        HD.el('span', { text: '事件绑定（JS）' })
      ]));
      wrap.appendChild(boundList());
      wrap.appendChild(HD.el('div', { class: 'setcode-pick' }, [sel, applyBtn, clearBtn]));
      wrap.appendChild(ta);

      /* ---------- class 快捷行（配合样式表写 :hover 等触发样式） ---------- */
      wrap.appendChild(HD.el('div', { class: 'rp-sec-head' }, [
        HD.el('span', { text: 'class（配合样式表做触发样式）' })
      ]));
      var clsInput = HD.el('input', {
        class: 'attr-input setcode-cls', spellcheck: 'false',
        placeholder: '空格分隔，如 btn card active',
        value: HD.cleanClass(el.getAttribute('class'))
      });
      var clsBtn = HD.el('button', { class: 'btn', text: '写入 class' });
      clsBtn.addEventListener('click', function () {
        var v = HD.cleanClass(clsInput.value);
        if (v) el.setAttribute('class', v);
        else el.removeAttribute('class');
        doc.commit('设置代码：设置 class');
        HD.toast(v ? 'class 已写入：' + v : 'class 已清空');
      });
      wrap.appendChild(HD.el('div', { class: 'setcode-pick' }, [clsInput, clsBtn]));

      wrap.appendChild(HD.el('p', {
        class: 'rp-note',
        text: '编辑区出于安全不给脚本执行权，绑定的 on* 事件要用「常规代码 › 预览」看效果；'
          + '导出文件后也是正常的网页代码。CSS 触发效果（:hover 等）在这里写 class，规则写到「样式表」里。'
      }));
      body.appendChild(wrap);
    }
  });

  /* ==================================================================== */
  /* 三、元素树（左键选中 · 右键/双击 → 下格区开 SBF「属性」「元素文本」）   */
  /* ==================================================================== */
  /* 下格区是**右栏共享**的那一块（不归本面板所有）：本面板只造「属性」「元素
     文本」两块内容节点，经 HD.SBF 交上去。所以树里开的 SBF 能和细节表的
     DE 上下分半同显，页头「SBF」菜单的状态也永远和实际一致。 */
  register('tree', {
    title: '元素树',
    saveable: false,
    /* 这个面板能造的 SBF：AE = 元素属性速览、TE = 元素文本编辑 */
    sbfKinds: ['AE', 'TE'],

    /**
     * 能造 kind —— 前提是主编辑器里选中了元素（AE / TE 都要目标元素）。
     * 前几轮踩过的坑：面板不能凭「我是元素树」就报能造，得看**现在**的上下文，
     * 否则快捷键会开到一个没有目标的 SBF 上。
     */
    sbfFit: function (kind) {
      if (this.sbfKinds.indexOf(kind) < 0) return 0;
      var doc = HD.app.activeDoc();
      if (!doc || !doc.selectedPath) return 0;
      return kind === 'AE' ? 2 : 1;
    },

    /** 快捷打开（工具篮 / 快捷键 → Ctrl+Alt+A / Ctrl+Alt+T）：目标是**当前选中的元素** */
    quickOpen: function (kind) {
      var doc = HD.app.activeDoc();
      var path = doc ? doc.selectedPath : null;
      if (!path) return false;
      if (kind === 'AE') return !!(this._showAttrs && this._showAttrs(path));
      if (kind === 'TE') return !!(this._showText && this._showText(path));
      return false;
    },

    /** 面板重建后，把本面板的 SBF 用**新节点**交回给总管（Panel.open 调） */
    sbfRebuild: function (keys) {
      var self = this;
      keys.forEach(function (key) {
        if (key === 'attrs' && self._attrPath) self._showAttrs(self._attrPath);
        else if (key === 'text' && self._textPath) self._showText(self._textPath);
      });
    },

    render: function (body, c) {
      var doc = c.doc;
      var def = this;
      if (!doc) { body.appendChild(emptyState('还没有打开的文件。')); return; }
      /* 换文档 / 重载期间 contentDocument 会短暂是个**空壳**（documentElement 为 null）
         —— 这时爬树会一路 null.children 炸掉（T52c 就是这么红的）。宁可先说一句
         「还没渲染完」，等文档稳定了应用会再渲染一次。 */
      if (!doc.isStable()) { body.appendChild(emptyState('文档还没渲染完。')); return; }

      // 换了文档才清 SBF 锚点（同文档重建要留着给 sbfRebuild 用）
      if (def._doc !== doc) { def._attrPath = null; def._textPath = null; }
      def._doc = doc;

      var top = HD.el('div', { class: 'tree-top' });

      function elOf(path) {
        var cd = doc.contentDoc();
        if (!cd || !cd.documentElement || !path) return null;
        try { return HD.elAtPath(cd.documentElement, path); } catch (e) { return null; }
      }

      function pointOf(path) {
        var el = elOf(path);
        return el ? '<' + el.tagName.toLowerCase() + '>' : '';
      }

      /* -- SBF「attrs」：属性速览（只读）-- */
      var attrTitle = HD.el('span', { class: 'sbf-box-title', text: '属性' });
      var editTextBtn = HD.el('button', {
        class: 'sbf-btn', text: '编辑文本', title: '切到该元素的文本编辑器（SBF 互跳）'
      });
      var attrBox = HD.el('div', { class: 'attr-list av-list' });
      var attrW = HD.el('div', { class: 'sbf-box' }, [
        HD.el('div', { class: 'sbf-bar' }, [attrTitle, editTextBtn]),
        HD.el('div', { class: 'av-legend-wrap', html: HD.attrview.legendHtml() }),
        attrBox
      ]);

      /* -- SBF「text」：元素文本编辑（落盘 = 写回该元素的纯文本）-- */
      var textTitle = HD.el('span', { class: 'sbf-box-title', text: '文本' });
      var showAttrBtn = HD.el('button', {
        class: 'sbf-btn', text: '看属性', title: '切到该元素的属性速览（SBF 互跳）'
      });
      var writeBtn = HD.el('button', {
        class: 'sbf-btn is-primary', text: '写入文本', title: '把文本写回该元素（Ctrl+Enter 也行）'
      });
      var textEdit = HD.el('textarea', {
        class: 'attr-input sbf-text', spellcheck: 'false',
        placeholder: '这个元素的纯文本：只改文字，格式不动'
      });
      var textW = HD.el('div', { class: 'sbf-box' }, [
        HD.el('div', { class: 'sbf-bar' }, [textTitle, showAttrBtn, writeBtn]),
        textEdit,
        HD.el('p', { class: 'sbf-note', text: '只改文字，标签内部结构不动 · Ctrl+Enter 写入' })
      ]);

      function commitText() {
        if (def._textPath == null) return false;
        if (doc !== HD.app.activeDoc()) return false;      // 切走了标签：别写进别人的文档
        var el = elOf(def._textPath);
        if (!el) return false;
        if (el.textContent === textEdit.value) return false;
        el.textContent = textEdit.value;
        doc.commit('元素树：写入文本');
        return true;
      }

      /**
       * 属性速览 = 「标签属性 + CSS 声明」合并视图（一个名字一行），颜色区分来源
       * —— 以前只看得到标签上的属性，`.btn` / `#id` 里定的样式一条都看不见。
       *
       * `via` = 发起者：主编辑器（右键 / 双击）不带 → 覆盖显示；
       * 文本 SBF 里点「看属性」带 'text' → 总管摆双开（来源在上）。
       */
      function showAttrs(path, via) {
        var el = elOf(path);
        if (!el) return false;
        var cd = doc.contentDoc();
        var props = [];
        try { props = HD.collectProps(cd, el); } catch (e2) { props = []; }
        attrBox.innerHTML = HD.attrview.rowsHtml(props);
        if (el.textContent.trim()) {
          attrBox.appendChild(attrRow('文本内容', el.textContent.trim().slice(0, 200), 'text'));
        }
        if (!props.length && !el.textContent.trim()) {
          attrBox.appendChild(HD.el('div', { class: 'rp-empty', text: '这个元素没有任何属性。' }));
        }
        var who = HD.describeEl(el);
        attrTitle.textContent = '属性 · ' + who;
        def._attrPath = path;
        HD.SBF.command('open', {
          key: 'attrs', node: attrW, title: '属性 · ' + who, kind: 'AE',
          point: pointOf(path), preview: el.textContent.trim().slice(0, 12),
          owner: 'tree', origin: via || null
        });
        return true;
      }

      function showText(path, via) {
        var el = elOf(path);
        if (!el) return false;
        def._textPath = path;
        textEdit.value = el.textContent;
        var who = HD.describeEl(el);
        textTitle.textContent = '文本 · ' + who;
        // 属性 SBF 里点「编辑文本」带 'attrs' → 总管摆双开（属性在上、文本在下）
        HD.SBF.command('open', {
          key: 'text', node: textW, title: '文本 · ' + who,
          onCommit: commitText, kind: 'TE', point: pointOf(path),
          preview: el.textContent.trim().slice(0, 12),
          owner: 'tree', origin: via || null
        });
        return true;
      }

      // SBF 打开动作挂到 def 上（sbfRebuild / quickOpen 在重建后要靠它们开回来）
      def._showAttrs = showAttrs;
      def._showText = showText;

      editTextBtn.addEventListener('click', function () {
        var el = elOf(def._attrPath);
        if (el) showText(def._attrPath, 'attrs');
      });
      showAttrBtn.addEventListener('click', function () {
        var el = elOf(def._textPath);
        if (el) showAttrs(def._textPath, 'text');
      });
      writeBtn.addEventListener('click', function () {
        if (commitText()) HD.toast('已写入文本');
        textEdit.focus();
      });
      textEdit.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
          e.preventDefault();
          if (commitText()) HD.toast('已写入文本');
        }
      });

      function build(el, depth, into) {
        var hasKids = el.children.length > 0;
        var node = HD.el('div', { class: 'tree-node' });
        var row = HD.el('div', {
          class: 'tree-row',
          style: { paddingLeft: (6 + depth * 14) + 'px' }
        }, [
          HD.el('span', { class: hasKids ? 'tree-arrow' : 'tree-arrow is-leaf', text: hasKids ? '▸' : '·' }),
          HD.el('span', { class: 'tree-label', text: HD.describeEl(el) })
        ]);
        node.appendChild(row);

        var kids = HD.el('div', { class: 'tree-kids', hidden: true });
        node.appendChild(kids);

        if (hasKids) {
          Array.prototype.forEach.call(el.children, function (ch) {
            if (ch.id === 'hd-injected') return;
            build(ch, depth + 1, kids);
          });
        }
        // 默认不自动展开（关注点 4）
        HD.$('.tree-arrow', row).addEventListener('click', function (e) {
          e.stopPropagation();
          if (!hasKids) return;
          kids.hidden = !kids.hidden;
          HD.$('.tree-arrow', row).textContent = kids.hidden ? '▸' : '▾';
        });
        row.addEventListener('click', function () {
          doc.select(pathOfEl(el));
          HD.$$('.tree-row', top).forEach(function (n) { n.classList.remove('is-active'); });
          row.classList.add('is-active');
        });
        // 右键 / 双击 = 快捷打开：下格区开「属性」SBF（外部入口 → 覆盖显示）
        row.addEventListener('contextmenu', function (e) {
          e.preventDefault();
          showAttrs(pathOfEl(el));
        });
        row.addEventListener('dblclick', function () {
          showAttrs(pathOfEl(el));
        });
        into.appendChild(node);
      }

      function pathOfEl(el) { return HD.pathOf(el, doc.contentDoc().documentElement); }

      var rootEl = doc.contentDoc().documentElement;
      Array.prototype.forEach.call(rootEl.children, function (ch) {
        if (ch.id === 'hd-injected') return;
        build(ch, 0, top);
      });

      body.appendChild(HD.el('p', {
        class: 'rp-note',
        text: '左键：选中并在编辑区高亮 · 右键 / 双击：下格看属性 · 下格可切「元素文本」直接改文字 · 点箭头展开。'
      }));
      body.appendChild(top);
    }
  });

  /* ==================================================================== */
  /* 四、代码类面板（编辑代码 / 样式表 / JS）                               */
  /* ==================================================================== */
  register('code', {
    title: '编辑代码',
    saveable: true,
    render: function (body, c) {
      if (!c.doc) { body.appendChild(emptyState('还没有打开的文件。')); return; }
      var ed = codeEditor(body, { lang: 'html', value: c.doc.serialize(), onInput: function () { Panel.markDirty(); } });
      Panel.setEditor('code', ed);
      this._apply = function (ctx2) { ctx2.doc.setHtml(ed.getValue(), { label: '编辑代码' }); };
    },
    onSave: function (ctx2) { if (this._apply) this._apply(ctx2); HD.toast('已保存并重新渲染'); }
  });

  register('css', {
    title: '样式表',
    saveable: true,
    render: function (body, c) {
      if (!c.doc) { body.appendChild(emptyState('还没有打开的文件。')); return; }
      var d = c.doc.contentDoc();
      var existing = d ? d.querySelector('style:not([data-hd="injected"])') : null;
      var ed = codeEditor(body, {
        lang: 'css',
        value: existing ? existing.textContent : '/* 这里写主体样式 */\n',
        onInput: function () { Panel.markDirty(); }
      });
      Panel.setEditor('css', ed);
      this._apply = function (ctx2) {
        withDoc(ctx2, function (doc, cd) {
          var s = cd.querySelector('style:not([data-hd="injected"])');
          if (!s) {
            s = cd.createElement('style');
            (cd.head || cd.documentElement).appendChild(s);
          }
          s.textContent = ed.getValue();
          doc.setHtml(doc.serialize(), { label: '编辑样式表' });
        });
      };
    },
    onSave: function (ctx2) { if (this._apply) this._apply(ctx2); HD.toast('样式表已保存'); }
  });

  register('js', {
    title: 'JS 代码',
    saveable: true,
    render: function (body, c) {
      if (!c.doc) { body.appendChild(emptyState('还没有打开的文件。')); return; }
      var d = c.doc.contentDoc();
      var scripts = d ? HD.$$('script:not([src])', d) : [];
      var joined = scripts.map(function (s) { return s.textContent; }).join('\n/* ---- 下一个 script ---- */\n');
      var ed = codeEditor(body, {
        lang: 'js',
        value: joined || '// 这里写主体脚本\n',
        onInput: function () { Panel.markDirty(); }
      });
      Panel.setEditor('js', ed);
      body.insertBefore(HD.el('p', {
        class: 'rp-note',
        text: scripts.length > 1
          ? '文档里有 ' + scripts.length + ' 段内联脚本，此处保存后会合并进第一段。'
          : '编辑区不执行脚本；要验证效果请用「常规代码 › 预览」。'
      }), body.firstChild);

      this._apply = function (ctx2) {
        withDoc(ctx2, function (doc, cd) {
          var list = HD.$$('script:not([src])', cd);
          var s;
          if (!list.length) {
            s = cd.createElement('script');
            (cd.body || cd.documentElement).appendChild(s);
          } else {
            s = list[0];
            list.slice(1).forEach(function (x) { x.remove(); });
          }
          s.textContent = ed.getValue();
          doc.setHtml(doc.serialize(), { label: '编辑 JS' });
        });
      };
    },
    onSave: function (ctx2) { if (this._apply) this._apply(ctx2); HD.toast('JS 已保存（合并内联段）'); }
  });

  /* ==================================================================== */
  /* 五、预览（执行 js）                                                   */
  /* ==================================================================== */
  register('preview', {
    title: '预览',
    saveable: false,
    render: function (body, c) {
      if (!c.doc) { body.appendChild(emptyState('还没有打开的文件。')); return; }
      var bar = HD.el('div', { class: 'preview-bar' }, [
        HD.el('span', { class: 'rp-note', text: '此面板会执行 js。' }),
        HD.el('button', { class: 'btn btn-sm', text: '刷新', onclick: function () {
          f.srcdoc = c.doc.serialize() + '\n<!--' + Date.now() + '-->';
        } })
      ]);
      var f = document.createElement('iframe');
      f.className = 'preview-canvas';
      f.setAttribute('sandbox', 'allow-scripts allow-same-origin');
      f.srcdoc = c.doc.serialize();
      body.appendChild(bar);
      body.appendChild(f);
    }
  });

  /* ==================================================================== */
  /* 六、编辑头标                                                          */
  /* ==================================================================== */
  register('head', {
    title: '编辑头标',
    saveable: true,
    render: function (body, c) {
      if (!c.doc) { body.appendChild(emptyState('还没有打开的文件。')); return; }
      var cd = c.doc.contentDoc();
      if (!cd) { body.appendChild(emptyState('文档还没渲染完。')); return; }

      var titleEl = cd.querySelector('title');
      var titleInp = HD.el('input', { class: 'attr-input wide', value: titleEl ? titleEl.textContent : '' });
      var metas = HD.$$('head meta', cd).map(function (m) {
        return { name: m.getAttribute('name') || m.getAttribute('charset') || m.getAttribute('property') || '', content: m.getAttribute('content') || '' };
      });
      var links = HD.$$('head link', cd).map(function (l) { return { rel: l.getAttribute('rel') || '', href: l.getAttribute('href') || '' }; });

      var metaBox = HD.el('div', { class: 'stack' });
      metas.forEach(function (m, i) {
        metaBox.appendChild(HD.el('div', { class: 'field-row' }, [
          HD.el('input', { class: 'attr-input', value: m.name, dataset: { role: 'meta-name', i: i }, placeholder: 'name' }),
          HD.el('input', { class: 'attr-input', value: m.content, dataset: { role: 'meta-content', i: i }, placeholder: 'content' })
        ]));
      });
      var linkBox = HD.el('div', { class: 'stack' });
      links.forEach(function (l, i) {
        linkBox.appendChild(HD.el('div', { class: 'field-row' }, [
          HD.el('input', { class: 'attr-input', value: l.rel, dataset: { role: 'link-rel', i: i }, placeholder: 'rel' }),
          HD.el('input', { class: 'attr-input', value: l.href, dataset: { role: 'link-href', i: i }, placeholder: 'href' })
        ]));
      });

      body.appendChild(HD.el('label', { class: 'field-label', text: '<title> 页面标题' }));
      body.appendChild(titleInp);
      body.appendChild(HD.el('label', { class: 'field-label', text: '<meta> 元信息' }));
      body.appendChild(metaBox);
      body.appendChild(HD.el('button', {
        class: 'btn btn-sm', text: '＋ 新增 meta',
        onclick: function () {
          var i = metaBox.children.length;
          metaBox.appendChild(HD.el('div', { class: 'field-row' }, [
            HD.el('input', { class: 'attr-input', dataset: { role: 'meta-name', i: i }, placeholder: 'name' }),
            HD.el('input', { class: 'attr-input', dataset: { role: 'meta-content', i: i }, placeholder: 'content' })
          ]));
          Panel.markDirty();
        }
      }));
      body.appendChild(HD.el('label', { class: 'field-label', text: '<link> 引用样式 / 图标' }));
      body.appendChild(linkBox);
      body.appendChild(HD.el('button', {
        class: 'btn btn-sm', text: '＋ 新增 link',
        onclick: function () {
          var i = linkBox.children.length;
          linkBox.appendChild(HD.el('div', { class: 'field-row' }, [
            HD.el('input', { class: 'attr-input', dataset: { role: 'link-rel', i: i }, placeholder: 'rel' }),
            HD.el('input', { class: 'attr-input', dataset: { role: 'link-href', i: i }, placeholder: 'href' })
          ]));
          Panel.markDirty();
        }
      }));
      body.addEventListener('input', function () { Panel.markDirty(); });

      this._apply = function (ctx2) {
        withDoc(ctx2, function (doc, d) {
          var head = d.head || d.querySelector('head');
          if (!head) {
            head = d.createElement('head');
            d.documentElement.insertBefore(head, d.documentElement.firstChild);
          }
          var t = head.querySelector('title');
          if (!t) { t = d.createElement('title'); head.appendChild(t); }
          t.textContent = titleInp.value;

          HD.$$('meta', head).forEach(function (m) { m.remove(); });
          HD.$$('[data-role="meta-name"]', body).forEach(function (inp) {
            if (!inp.value.trim()) return;
            var m = d.createElement('meta');
            m.setAttribute('name', inp.value.trim());
            m.setAttribute('content', valOf('[data-role="meta-content"][data-i="' + inp.dataset.i + '"]', body));
            head.appendChild(m);
          });
          HD.$$('link', head).forEach(function (l) { l.remove(); });
          HD.$$('[data-role="link-rel"]', body).forEach(function (inp) {
            if (!inp.value.trim()) return;
            var l = d.createElement('link');
            l.setAttribute('rel', inp.value.trim());
            l.setAttribute('href', valOf('[data-role="link-href"][data-i="' + inp.dataset.i + '"]', body));
            head.appendChild(l);
          });
          doc.setHtml(doc.serialize(), { label: '编辑头标' });
        });
      };
    },
    onSave: function (ctx2) { if (this._apply) this._apply(ctx2); HD.toast('头标已保存'); }
  });

  /* ==================================================================== */
  /* 七、帮助（关于 / 功能 / 查询 / 关键词库）                              */
  /* ==================================================================== */

  function helpPanel(body, key) {
    if (key === 'keywords') {
      var lang = 'html';
      var seg = HD.el('div', { class: 'seg' }, [
        HD.el('button', { class: 'seg-btn on', text: 'HTML', dataset: { l: 'html' } }),
        HD.el('button', { class: 'seg-btn', text: 'CSS', dataset: { l: 'css' } }),
        HD.el('button', { class: 'seg-btn', text: 'JS', dataset: { l: 'js' } })
      ]);
      var q = HD.el('input', { class: 'manual-filter', placeholder: '搜索词条、释义、参数、取值…' });
      var list = HD.el('div', { class: 'manual-list tall' });
      var count = HD.el('span', { class: 'rp-count', text: '' });

      function paint() {
        var hits = HD.searchKeywords(lang, q.value);
        count.textContent = (q.value ? hits.length + ' / ' : '') + HD.kwCount(lang) + ' 条 · ' +
          (HD.KW_CATS[lang] || []).length + ' 个分类';
        fillKwList(list, hits, q.value, function (it) {
          HD.app.insertToCodePanel(lang, it.ins);
        });
      }
      seg.addEventListener('click', function (e) {
        var b = e.target.closest('.seg-btn');
        if (!b) return;
        lang = b.dataset.l;
        HD.$$('.seg-btn', seg).forEach(function (x) { x.classList.toggle('on', x === b); });
        paint();
      });
      q.addEventListener('input', paint);
      body.appendChild(seg);
      body.appendChild(q);
      body.appendChild(HD.el('div', { class: 'rp-sec-head' }, [count]));
      body.appendChild(HD.el('p', {
        class: 'rp-note',
        text: '回车/点击词条：插入到对应代码面板的光标处 · 右键：看释义、参数、取值'
      }));
      body.appendChild(list);
      paint();
      return;
    }
    body.innerHTML = (HD.HELP[key] || '<p>暂无内容。</p>').replace('<!--shortcuts-->', HD.HELP.shortcutTable());
  }

  register('help', {
    title: function (c) {
      var map = { about: '关于', feature: '功能', search: '查询', keywords: '关键词库' };
      return map[(c.opts && c.opts.section) || 'about'] || '帮助';
    },
    saveable: false,
    render: function (body, c) { helpPanel(body, (c.opts && c.opts.section) || 'about'); }
  });

})(window);
