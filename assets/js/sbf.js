/* ==========================================================================
   sbf.js — 侧块功能（SBF, Side-Block-Function）容器 —— 右栏的「下格区」
   ==========================================================================
   元素树「右键看属性」、细节编辑「右键格子开文本编辑器」是同一套交互的两个
   实例：面板下半部拉出一块功能格。统一由 **Zone**（展示区）+ **Manager**
   （总管）管。规矩（2026-10-01 与用户定稿，2026-10-02 搬进 HTML 版）：

   **目标 ≠ 发起者（这两件事必须彻底分家）**

     · **目标** = `open(key, …)` 里的 `key` —— 「这次要开/要操作的是哪个 SBF」。
       命令打出去以后，**动作永远只落在目标身上**：显示位置给的是它、管理器里
       新建/更新的是它、✕ 关的也是它。
     · **发起者** = `origin` —— 「这条命令是谁发的」，**只影响摆位**，永远不
       参与「操作谁」。谁发的由调用方**显式**声明：SBF 内的按钮报来源 key，
       其余入口（主编辑器 / 工具篮 / 快捷键 / 菜单）一律 `null` = 外部。

     · 显示方式由总管按「发起者是谁」判定（发起方只报来源，不报策略）：

       发起者                                   → 显示
       ────────────────────────────────────────────────────────────
       外部（主编辑器 / 工具篮 / 快捷键 / 菜单勾选） → **覆盖**：新的独占
                                                显示位，原来显示着的全变
                                                「不可见」（还开着、内容不丢）
       某个开着的 SBF 内部互跳                   → **双开**：来源在上、新开的在下
       「双开」按钮                              → 显式两半（最后打开的两个）

     · SBF 可以**无限个**同时开着 —— 下格区顶栏的「管理条」和页头「SBF」菜单
       都能看到、管理；
     · 但**显示**最多 2 个（`MAX_SHOW`）：单显 = 1 个占满，双开 = 上下各半；
     · **每个 SBF 都带两个按钮**（管理条上那一块、以及它在显示位上的块头）：

         −  最小化：移出显示位，**SBF 还开着**（管理器里还在，勾回来就回前台）
         ✕  彻底关闭：先落盘（onCommit）再摘掉，管理器里也消失

     · 关掉正在显示的那个 → 回到上次打开的；全部关光才收起下格区。
     · 关闭**不销毁内容节点** —— 节点是面板造的、面板还要复用。

   面板侧用法：面板 render 时造好内容节点（**不挂进自己的 DOM**），交给
   `HD.SBF.open(key, node, {…owner, origin})`；面板重建前会由 Panel.open 走
   `rebuildBegin / sbfRebuild / rebuildEnd / restoreDisplay` 那套协议。
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD;

  /** 显示上限（开着的个数不设限 —— 菜单里全列出来管理） */
  var MAX_SHOW = 2;

  /** 挂在 SBF 内容节点上的数据属性（值 = 它的 key）——
      认「这条命令是谁发的」时沿 focus 的父链找它 */
  var ATTR = 'data-sbf-key';

  /* ------------------------------------------------------------------ */
  /* 类型码注册表：kind → {label, cmd, hint}                              */
  /* 加一种 SBF = 这里登记一次 + 面板侧 register 时声明 sbfKinds，          */
  /* 菜单说明行和快捷命令自动带上，不用再改菜单 / 快捷键代码。             */
  /* ------------------------------------------------------------------ */
  var KINDS = {};
  var KIND_LABELS = {};

  function registerKind(kind, label, cmd, hint) {
    KINDS[kind] = { label: label || '', cmd: cmd || '', hint: hint || '' };
    KIND_LABELS[kind] = label || kind;
  }

  function kindLabel(kind) { return KIND_LABELS[kind] || kind || '?'; }
  function kindCmd(kind) { return (KINDS[kind] || {}).cmd || ''; }

  /** 菜单 (?) 说明行用的一行行文字 */
  function kindLegend() {
    return Object.keys(KINDS).map(function (k) { return k + ' = ' + kindLabel(k); });
  }

  registerKind('DE', '细节编辑（表格格子文本）', 'sbf.quick.cellText',
    '在细节表里右键格子 / Ctrl+E');
  registerKind('AE', '属性编辑（属性速览）', 'sbf.quick.attrs',
    '在元素树里右键节点 / 在细节表里点「格子属性」');
  registerKind('TE', '文本编辑（元素文字）', 'sbf.quick.text',
    '在元素树属性里点「编辑文本」');

  /* ------------------------------------------------------------------ */
  /* 一条开着的 SBF                                                       */
  /* ------------------------------------------------------------------ */

  /**
   * `openedFrom` 记的是「上一次是谁把它叫出来的」（来源 key，空 = 外部入口）
   * —— 它**只**是管理信息（菜单里标「来自 AE」、测试断言「目标没被记成发起
   * 者」），不参与任何动作：动作永远按 `key`（目标）走。
   */
  function Item(key, title, node, opts) {
    opts = opts || {};
    this.key = key;
    this.title = title;
    this.node = node;
    this.onCommit = opts.onCommit || null;
    this.kind = opts.kind || '';
    this.point = opts.point || '';
    this.preview = opts.preview || '';
    /** 这个 SBF 是哪个面板开的（菜单里标注归属；面板重建时按它挑自己那份） */
    this.owner = opts.owner || '';
    this.openedFrom = '';
  }

  /** 菜单 / 提示用的一行摘要：`DE <h2> 论生活真美好…` */
  Item.prototype.label = function () {
    var parts = [];
    if (this.kind) parts.push(this.kind);
    if (this.point) parts.push(this.point);
    if (this.preview) parts.push(this.preview);
    return parts.length ? parts.join('  ') : this.title;
  };

  /* ------------------------------------------------------------------ */
  /* 展示区                                                              */
  /* ------------------------------------------------------------------ */

  function partsOf(slot) {
    return {
      root: slot,
      head: HD.$('.sbf-slot-head', slot),
      title: HD.$('.sbf-slot-title', slot),
      mini: HD.$('.sbf-mini', slot),
      kill: HD.$('.sbf-kill', slot),
      body: HD.$('.sbf-slot-body', slot),
      key: null
    };
  }

  /**
   * 下格区本体：顶栏「管理条」（每个 SBF 一块 `标题 − ✕`）+ 两块固定显示位。
   *
   * 显示位是**固定**的（slot0 = 上、slot1 = 下），SBF 节点按显示策略挂进去 ——
   * 这样「分半」时谁上谁下由我们说了算，不用跟打开顺序较劲。每个显示位自带
   * 一行块头（标题 + `−` + `✕`），所以「最小化 / 彻底关闭」这两颗按钮在
   * **管理条**和**显示中的块**上都有。
   */
  function Zone() {
    var self = this;
    this.root = HD.$('#sbfZone');
    this.chips = HD.$('#sbfChips');
    this.dualBtn = HD.$('#sbfDual');
    this.slotsBox = HD.$('#sbfSlots');
    this.slotParts = [partsOf(HD.$('#sbfSlot0')), partsOf(HD.$('#sbfSlot1'))];
    this._items = {};
    this._order = [];          // 打开顺序，旧的在前
    this._displayed = [];      // 显示中的，上→下（1 或 2 个）
    this._zoneOn = false;

    /* 回调：区出现/收起 · 前台换了 · 集合或显示位有任何变化 */
    this.onZone = null;
    this.onShown = null;
    this.onChanged = null;

    this.dualBtn.addEventListener('click', function () { self.toggleDual(); });
    this.slotParts.forEach(function (p) {
      p.mini.addEventListener('click', function () { if (p.key) self.minimize(p.key); });
      p.kill.addEventListener('click', function () { if (p.key) self.close(p.key); });
    });
  }

  /* ---------------------------------------------------------- 查询 */

  /** 开着的 SBF，按打开顺序 */
  Zone.prototype.keys = function () { return this._order.slice(); };

  /** 前台（最后选中的那个显示位）；没显示任何东西 → null */
  Zone.prototype.current = function () {
    return this._displayed.length ? this._displayed[this._displayed.length - 1] : null;
  };

  /** 显示中的 SBF，上→下 */
  Zone.prototype.displayed = function () { return this._displayed.slice(); };

  Zone.prototype.isDual = function () { return this._displayed.length >= MAX_SHOW; };

  Zone.prototype.get = function (key) {
    var it = this._items[key];
    return it ? it.node : null;
  };

  Zone.prototype.titleOf = function (key) {
    var it = this._items[key];
    return it ? it.title : null;
  };

  /** 菜单用的管理信息（kind / point / preview / label / owner / 来源） */
  Zone.prototype.metaOf = function (key) {
    var it = this._items[key];
    if (!it) return null;
    return {
      key: key, kind: it.kind, point: it.point, preview: it.preview,
      label: it.label(), title: it.title, owner: it.owner, opened_from: it.openedFrom
    };
  };

  Zone.prototype.openedFrom = function (key) {
    var it = this._items[key];
    return it ? it.openedFrom : '';
  };

  /** 这次显示位里，`key` 上面挂着的是谁（来源；没有 → 空串） */
  Zone.prototype.originOf = function (key) {
    var i = this._displayed.indexOf(key);
    return i > 0 ? this._displayed[i - 1] : '';
  };

  Zone.prototype.ownerOf = function (key) {
    var it = this._items[key];
    return it ? it.owner : '';
  };

  /** 某个面板开的 SBF（按打开顺序） */
  Zone.prototype.keysOf = function (owner) {
    var self = this;
    return this._order.filter(function (k) { return self.ownerOf(k) === owner; });
  };

  Zone.prototype.displayedOf = function (owner) {
    var self = this;
    return this._displayed.filter(function (k) { return self.ownerOf(k) === owner; });
  };

  /**
   * 摊平成菜单行的数据源：一条 SBF 一行。
   *
   * 菜单**只**认这个（以前是翻各面板的快照 —— 面板一重建就是僵尸引用，
   * 菜单显示的和实际开着的对不上，用户报的「不同步」就是这个）。
   * 存在 = 真开着，shown = 真显示着。
   */
  Zone.prototype.entries = function () {
    var self = this;
    return this._order.map(function (key) {
      var it = self._items[key];
      return {
        key: key, kind: it.kind, point: it.point, preview: it.preview,
        label: it.label(), title: it.title, owner: it.owner,
        shown: self._displayed.indexOf(key) >= 0, opened_from: it.openedFrom
      };
    });
  };

  /** 按类型找一个开着的 SBF（快捷打开用）：先看显示中的，再看最后开的 */
  Zone.prototype.find = function (kind, owner) {
    var pool = (owner == null) ? this._order.slice() : this.keysOf(owner);
    var i, k;
    for (i = this._displayed.length - 1; i >= 0; i--) {
      k = this._displayed[i];
      if (pool.indexOf(k) >= 0 && this._items[k].kind === kind) return k;
    }
    for (i = pool.length - 1; i >= 0; i--) {
      if (this._items[pool[i]].kind === kind) return pool[i];
    }
    return null;
  };

  Zone.prototype.setTitle = function (key, title) {
    var it = this._items[key];
    if (it && it.title !== title) {
      it.title = title;
      this._syncAll();          // 管理条的块 + 显示位块头都写着标题
    }
  };

  /* ---------------------------------------------------------- 开关 */

  /**
   * 打开（或切到）**目标 key** 这个 SBF。
   *
   * `key` = **目标**（这次要开/要操作的是谁）—— 动作只落在它身上。
   * key 已开着 → 只更新信息、换显示（内容原样保留）。
   *
   * `opts.origin` = **发起者**（只影响摆位，**不参与「操作谁」**）：
   *   来源是某个**正开着的别的** SBF（带 key）→ 分半：来源在上、目标在下；
   *   其余（null / 来源已关 / 来源就是自己）→ 覆盖：目标独占显示位。
   */
  Zone.prototype.open = function (key, node, opts) {
    if (!node) return null;
    opts = opts || {};
    var it = this._items[key];
    if (it) {
      if (it.node !== node) this._replaceNode(key, node);   // 同 key 换了节点（面板重建过）→ 换血
      it.title = opts.title || key;
      it.onCommit = opts.onCommit || it.onCommit;
      it.kind = opts.kind || it.kind;
      it.point = opts.point || it.point;
      it.preview = opts.preview || it.preview;
      it.owner = opts.owner || it.owner;
    } else {
      if (node.parentNode) node.parentNode.removeChild(node);   // 先摘出旧位置再登记
      this._items[key] = new Item(key, opts.title || key, node, opts);
      this._order.push(key);
    }
    this._focus(key, opts.origin);
    return this.current();
  };

  /**
   * 摆显示位的**唯一实现**（open / focus / reveal / switch 共用）—— 策略就在这。
   *
   * · `key` = **目标**，它**一定**占住显示位。
   * · 有来源 → `[来源, 目标]`（来源在上）；来源没开着 / 就是自己 → 不认。
   * · 没来源 → `[目标]`（覆盖显示位，旧的自动变「不可见」但仍开着）。
   */
  Zone.prototype._focus = function (key, origin) {
    if (!this._items[key]) return false;
    var src = (origin && origin !== key && this._items[origin]) ? origin : null;
    this._displayed = src ? [src, key] : [key];
    // 来源只记在「谁叫出来的」上，绝不动目标
    if (src) this._items[key].openedFrom = src;
    this._syncAll();
    if (this.onShown) this.onShown(this.current() || '');
    return true;
  };

  /** 把**已经开着**的 key（目标）摆到显示位（不重建内容） */
  Zone.prototype.focus = function (key, origin) {
    if (!this._items[key]) return false;
    return this._focus(key, origin);
  };

  /**
   * 当前焦点落在哪个 SBF 里？（没有 → null）
   *
   * **只读查询**，给「我现在在哪个 SBF 里」这类判断用。注意：**不要**拿它当
   * 目标，也不要拿它替调用方补发起者 —— 「由焦点反推发起者」会让一条外部命令
   * （快捷键 / 工具栏）在焦点恰好在某个 SBF 里时被误记成那个 SBF 发的。
   */
  Zone.prototype.originFromFocus = function () {
    var el = document.activeElement, hops = 0;
    while (el && hops < 64) {                      // 防环
      var k = el.getAttribute && el.getAttribute(ATTR);
      if (k && this._items[k]) return k;
      el = el.parentElement;
      hops++;
    }
    return null;
  };

  /** 顶栏标签点击：key 独占显示（= 覆盖显示位，退出双开） */
  Zone.prototype.switchTo = function (key) {
    if (!this._items[key]) { this._syncAll(); return false; }
    this._displayed = [key];
    this._syncAll();
    if (this.onShown) this.onShown(key);
    return true;
  };

  /* ---- 「SBF」菜单 / 管理条 的显示管理 ---- */

  /**
   * 「SBF」菜单勾选 / 管理条点击 → **覆盖显示位**（把当前显示的换成它）。
   *
   * 不是「加一个」：勾选 = 切到它，跟外部入口同义。想要两个同屏只有两条路
   * —— SBF 内互跳（自动双开）、「双开」按钮。
   */
  Zone.prototype.requestShow = function (key) {
    if (!this._items[key]) return false;
    if (!(this._displayed.length === 1 && this._displayed[0] === key)) this._displayed = [key];
    this._syncAll();
    if (this.onShown) this.onShown(key);
    return true;
  };

  /** 菜单取消勾选 / 管理条的 `−` → 移出显示（SBF 还开着，只是不显示） */
  Zone.prototype.requestHide = function (key) {
    var i = this._displayed.indexOf(key);
    if (i < 0) return false;
    this._displayed.splice(i, 1);
    this._syncAll();
    if (this.onShown) this.onShown(this.current() || '');
    return true;
  };

  /**
   * **最小化**（`−` 按钮）：收进管理器，SBF 还开着、内容不丢。
   * 跟 ✕（`close` = 彻底关闭，先落盘再从管理器消失）是两回事。
   */
  Zone.prototype.minimize = function (key) { return this.requestHide(key); };

  /**
   * **彻底关闭**（✕ 按钮 / 菜单行的 ✕）：先落盘，再回「上次打开的」。
   *
   * 「回上次打开的」只在**关掉的是显示中的那个**时发生 —— 从菜单 ✕ 删一个
   * 本来就隐藏着的 SBF，不该把别的 SBF 顶上来（不可见 = 用户不想看，别自作主张）。
   */
  Zone.prototype.close = function (key) {
    if (key == null) {
      key = this.current() || (this._order.length ? this._order[this._order.length - 1] : null);
    }
    if (key == null || !this._items[key]) return false;
    var wasShown = this._displayed.indexOf(key) >= 0;
    this._drop(key, true);
    if (wasShown && !this._displayed.length && this._order.length) {
      this._displayed = [this._order[this._order.length - 1]];
    }
    this._syncAll();
    if (this.onShown) this.onShown(this.current() || '');
    return true;
  };

  /**
   * 丢弃一个 SBF（**不落盘、不碰内容**）。
   *
   * 专用在「节点已经随面板销毁」时：这时候再调 onCommit 等于伸手去摸已经没了的
   * 控件。用户感知是「面板重建后那个 SBF 自然消失」。
   */
  Zone.prototype.drop = function (key) {
    if (!this._items[key]) return false;
    this._drop(key, false);
    if (!this._displayed.length && this._order.length) {
      this._displayed = [this._order[this._order.length - 1]];
    }
    this._syncAll();
    if (this.onShown) this.onShown(this.current() || '');
    return true;
  };

  /** 把某个面板的 SBF 未落盘内容先提交（面板重建前调），**不关** */
  Zone.prototype.commitOwner = function (owner) {
    var self = this, n = 0;
    this.keysOf(owner).forEach(function (key) {
      var it = self._items[key];
      try {
        if (it && typeof it.onCommit === 'function') { it.onCommit(); n += 1; }
      } catch (e) { /* 落盘失败不该挡住重建 */ }
    });
    return n;
  };

  /* ---------------------------------------------------------- 双开 */

  Zone.prototype.toggleDual = function () {
    if (this.isDual()) {
      this._displayed = this._displayed.slice(-1);
      this._syncAll();
      if (this.onShown) this.onShown(this.current() || '');
      return false;
    }
    return this.setDual(true);
  };

  /** 双开 = 最后打开的两个同时可见（各占一半）。只剩一个时开不了。 */
  Zone.prototype.setDual = function (on) {
    if (on) {
      if (this._order.length < MAX_SHOW) { this._syncAll(); return false; }
      this._displayed = this._order.slice(-MAX_SHOW);
    } else if (this._displayed.length) {
      this._displayed = this._displayed.slice(-1);
    }
    this._syncAll();
    if (this._displayed.length && this.onShown) this.onShown(this.current());
    return this.isDual();
  };

  Zone.prototype.closeAll = function () {
    var self = this;
    this._order.slice().forEach(function (k) { self._drop(k, true); });
    this._displayed = [];
    this._syncAll();
    if (this.onShown) this.onShown('');
  };

  /**
   * 面板重建恢复 SBF 后，按记录摆显示位（0 / 1 / 2 个）。
   *
   * 记录里怎么写的就怎么摆 —— **空数组 = 用户当时一个都没显示**（下格区保持
   * 收起），别自作主张替他打开一个：恢复出来的显示位一变，接着的「勾选显示」
   * 就全错位。
   */
  Zone.prototype.restoreDisplay = function (keys) {
    var self = this;
    this._displayed = (keys || []).filter(function (k) { return !!self._items[k]; })
      .slice(0, MAX_SHOW);
    this._syncAll();
    if (this._displayed.length && this.onShown) this.onShown(this.current());
  };

  /* ------------------------------------------------------ 内部（DOM） */

  Zone.prototype._setZone = function (on) {
    if (on !== this._zoneOn) {
      this._zoneOn = on;
      this.root.hidden = !on;
      if (this.onZone) this.onZone(on);
    } else if (on) {
      this.root.hidden = false;
    }
  };

  /** 面板重建后内容节点换了血：老节点退场，新节点顶上（位置不变） */
  Zone.prototype._replaceNode = function (key, node) {
    var it = this._items[key];
    if (!it) return;
    var old = it.node;
    it.node = node;
    if (old && old.parentNode) old.parentNode.removeChild(old);
    if (old) { old.removeAttribute(ATTR); old.hidden = true; }
  };

  /** 落盘 + 摘除（节点留着给面板复用，理由见 close()） */
  Zone.prototype._drop = function (key, commit) {
    var it = this._items[key];
    if (!it) return;
    delete this._items[key];
    var i = this._order.indexOf(key);
    if (i >= 0) this._order.splice(i, 1);
    if (commit && typeof it.onCommit === 'function') {
      try { it.onCommit(); } catch (e) { /* 同上：落盘失败不挡关 */ }
    }
    var n = it.node;
    if (n && n.parentNode) n.parentNode.removeChild(n);
    if (n) { n.removeAttribute(ATTR); n.hidden = true; }
    var d = this._displayed.indexOf(key);
    if (d >= 0) this._displayed.splice(d, 1);
  };

  Zone.prototype._syncAll = function () {
    this._syncBar();
    this._syncBody();
    if (this.onChanged) this.onChanged();     // 集合 / 显示位有变 → 菜单、状态栏刷新
  };

  /**
   * 把**目标 key** 的内容节点挂进显示位的正文格，并点亮块头。
   * 块头上的 `−` / `✕` 按「此刻显示位里是谁」动作 —— 记在 parts.key 上。
   */
  Zone.prototype._mount = function (idx, key) {
    var it = this._items[key];
    if (!it) return;
    var p = this.slotParts[idx];
    var node = it.node;
    p.key = key;
    p.title.textContent = it.title;
    p.title.title = it.label();
    p.head.hidden = false;
    if (!node) return;
    if (node.parentNode !== p.body) p.body.appendChild(node);
    node.setAttribute(ATTR, key);     // 打标：查「焦点在哪个 SBF 里」时沿父链找它
    node.hidden = false;
  };

  /**
   * 顶栏**管理条**：每个开着的 SBF 一块 `[标题] [−] [✕]`。
   *
   * 用户要的两条就在这：**后面带 ✕ 彻底关闭**（✕ = 落盘后从管理器消失）、
   * **前面一个 − 最小化**（收进管理器，SBF 还开着）。块里的标题点击 = 切到它
   * （覆盖显示位）。显示中的块按下去（is-on）以便一眼看出谁在台前。
   */
  Zone.prototype._syncBar = function () {
    var self = this;
    this.chips.innerHTML = '';
    this._order.forEach(function (key) {
      var it = self._items[key];
      var on = self._displayed.indexOf(key) >= 0;
      self.chips.appendChild(HD.el('span', { class: 'sbf-chip', dataset: { key: key } }, [
        HD.el('button', {
          class: 'sbf-tab' + (on ? ' is-on' : ''), text: it.title,
          title: '切到「' + it.title + '」' + (it.openedFrom ? '（来自 ' + it.openedFrom + '）' : ''),
          onclick: function () { self.switchTo(key); }
        }),
        HD.el('button', {
          class: 'sbf-mini', text: '−', disabled: !on,
          title: '最小化「' + it.title + '」：收进管理器（还开着，点标题回来）',
          onclick: function () { self.minimize(key); }
        }),
        HD.el('button', {
          class: 'sbf-kill', text: '✕',
          title: '彻底关闭「' + it.title + '」（先落盘）',
          onclick: function () { self.close(key); }
        })
      ]));
    });
    this.dualBtn.disabled = this._order.length < MAX_SHOW;
    this.dualBtn.classList.toggle('is-on', this.isDual());
  };

  /**
   * 按单显 / 双开摆正文：单显 = 上格占满；双开 = 上下各半。
   *
   * 摆之前把两个显示位都清空，免得换显时旧节点还挂在里面继续可见。
   */
  Zone.prototype._syncBody = function () {
    this._setZone(this._displayed.length > 0);
    this._clearSlot(0);
    this._clearSlot(1);
    var dual = this._displayed.length >= MAX_SHOW;
    this.slotParts[1].root.hidden = !dual;
    if (!this._displayed.length) return;
    this._mount(0, this._displayed[0]);
    if (dual) this._mount(1, this._displayed[1]);
    var f = this._splitFrac == null ? 0.5 : this._splitFrac;
    this.slotParts[0].root.style.flex = (dual ? f : 1) + ' 1 0';
    if (dual) this.slotParts[1].root.style.flex = (1 - f) + ' 1 0';
  };

  Zone.prototype._clearSlot = function (idx) {
    var p = this.slotParts[idx];
    p.key = null;
    p.head.hidden = true;
    var body = p.body;
    while (body.firstChild) {
      var n = body.firstChild;
      body.removeChild(n);
      if (n.nodeType === 1) {
        n.removeAttribute(ATTR);     // 摘了就不算「在 SBF 里」
        n.hidden = true;
      }
    }
  };

  Zone.prototype.setSplitFrac = function (f) {
    this._splitFrac = HD.clamp(f, 0.15, 0.85);
    this._syncBody();
  };

  /* ------------------------------------------------------------------ */
  /* 总管                                                                */
  /* ------------------------------------------------------------------ */

  /**
   * SBF 总管：**唯一的真相源 + 唯一的创建入口 + 唯一的命令入口**。
   *
   * 为什么不让面板各管各的：以前每个面板自己持一个下格区，于是「菜单显示什么」
   * 得去翻各面板的快照 —— 面板一重建快照就是僵尸，用户看到的就是「我明明关了
   * DE，工具篮还显示 DE」「勾了却什么都没发生」。现在：
   *
   *   · 全窗口只有一个展示区（右栏的下格区），状态就在它身上；
   *   · 面板开 SBF 只调 `open()`（= 工厂：登记归属 + 报来源）；
   *   · 菜单/快捷键/状态栏只调 `command()`（= 总控：一个入口分发）；
   *   · `entries()` 就是菜单的唯一数据源 —— 存在 = 真开着，shown = 真显示。
   *
   * 重建协议（面板重建会连自己的内容节点一起丢掉，节点是面板造的）：
   *
   *     keys = mgr.rebuildBegin('detail')    # 先落盘、记住开着哪些
   *     …   面板重建，重新 open(…) 交上新节点 …
   *     mgr.rebuildEnd('detail')             # 没交上来的（死节点）丢掉
   */
  function Manager() {
    this._zone = null;
    this._pending = {};
    /** 调过的命令名（调试 / 测试用） */
    this.log = [];
    /** 每条命令的 (命令, 目标, 发起者) —— 断言「动作落在目标身上」用 */
    this.trace = [];
    /** 状态变化监听（页头「SBF」菜单 / 状态栏） */
    this._watchers = [];
  }

  Manager.prototype.attach = function (zone) {
    var self = this;
    this._zone = zone;
    zone.onChanged = function () { self._fire(); };
    this._fire();
  };

  Manager.prototype.host = function () { return this._zone; };
  Manager.prototype.ready = function () { return !!this._zone; };

  Manager.prototype.watch = function (fn) { this._watchers.push(fn); };

  Manager.prototype._fire = function () {
    var self = this;
    this._watchers.forEach(function (fn) {
      try { fn(); } catch (e) { console.error(e); }
    });
  };

  /* ------------------------------------------------------ 工厂 / 总控 */

  /**
   * 造一个 SBF 并摆到显示位 —— 面板侧**只该调这一个**。
   * `key` = 目标（全局唯一；同一个 key 再调 = 换节点 / 换目标，不新建）。
   * `opts.origin` = 发起者（见 Zone.open；只影响摆位）。
   */
  Manager.prototype.open = function (key, node, opts) {
    var z = this._zone;
    if (!z) return null;
    opts = opts || {};
    this.trace.push(['open', key, opts.origin || '']);
    if (!node) return z.focus(key, opts.origin) ? key : null;
    var got = z.open(key, node, opts);
    if (opts.owner) {
      var pend = this._pending[opts.owner];
      if (pend) {
        var i = pend.indexOf(key);
        if (i >= 0) pend.splice(i, 1);
      }
    }
    return got;
  };

  /** 已开着的 key 摆到显示位（origin 语义同 open） */
  Manager.prototype.reveal = function (key, origin) {
    var z = this._zone;
    if (!z) return false;
    this.trace.push(['reveal', key, origin || '']);
    return z.focus(key, origin);
  };

  /**
   * 外部入口（快捷键 / 主编辑器 / 工具栏）打开某种 SBF —— **总管挑面板**。
   *
   * 以前这一步直接问「当前前台面板」，于是前台面板造不出这种 SBF 时（元素树里
   * 没有「格子文本编辑」、细节编辑里没有「元素文本」）命令就**静悄悄什么也没开**，
   * 用户看到的是「按了快捷键没反应」。现在按「谁能造」挑：面板用 `sbfFit(kind)`
   * 报分（>0 = 能造，越大越优先；前台面板记 +2 的优先权，能不换就不换），总管把
   * **那个面板**换上来，再让它开。
   *
   * 无论选中哪个面板，**目标都是 kind 对应的那个 SBF**，发起者一律外部
   * （`origin=null` → 覆盖）—— 不猜、不借当前焦点。
   */
  Manager.prototype.quickOpen = function (kind) {
    var panels = HD.Panel.registry();
    var current = HD.Panel.current();
    var cands = [];
    var i = 0;
    Object.keys(panels).forEach(function (name) {
      var def = panels[name];
      var fit = 0;
      try { fit = parseInt(def.sbfFit ? def.sbfFit(kind) : 0, 10) || 0; } catch (e) { fit = 0; }
      if (fit > 0) cands.push({ score: fit + (name === current ? 2 : 0), i: i, name: name });
      i += 1;
    });
    cands.sort(function (a, b) { return (b.score - a.score) || (a.i - b.i); });
    for (var j = 0; j < cands.length; j++) {
      var def2 = panels[cands[j].name];
      var nm = cands[j].name;
      if (HD.Panel.current() !== nm) HD.Panel.open(nm);
      this.trace.push(['quick_open', kind + '@' + nm, '']);
      try { if (def2.quickOpen(kind)) return true; } catch (e) { console.error(e); }
      // 面板可能是在「上下文还没有」时建的（比如打开细节编辑时还没选中表格）
      // → 刷新一次再问。只重试一次，免得来回打转。
      try {
        if (HD.Panel.current() === nm) {
          HD.Panel.refresh();
          this.trace.push(['quick_open-retry', kind + '@' + nm, '']);
          if (def2.quickOpen(kind)) return true;
        }
      } catch (e2) { console.error(e2); }
    }
    return false;
  };

  /** 菜单勾选 = 显示这个（**覆盖显示位**，语义同外部入口） */
  Manager.prototype.show = function (key) {
    return !!(this._zone && this._zone.requestShow(key));
  };

  /** 菜单取消勾选 / 管理条 `−` = 最小化（还开着，只是不显示） */
  Manager.prototype.hide = function (key) {
    return !!(this._zone && this._zone.requestHide(key));
  };

  Manager.prototype.minimize = function (key) { return this.hide(key); };

  /** **彻底关闭**一个（默认前台那个）。owner 给了就只关这个面板的 SBF。 */
  Manager.prototype.close = function (key, owner) {
    var z = this._zone;
    if (!z) return false;
    if (key == null && owner) {
      var pool = z.displayedOf(owner).length ? z.displayedOf(owner) : z.keysOf(owner);
      key = pool.length ? pool[pool.length - 1] : null;
    }
    this.trace.push(['close', key || '', '']);
    return z.close(key);
  };

  Manager.prototype.closeAll = function (owner) {
    var z = this._zone;
    if (!z) return false;
    if (owner == null) { z.closeAll(); return true; }
    z.keysOf(owner).slice().forEach(function (k) { z.close(k); });
    return true;
  };

  Manager.prototype.setDual = function (on) {
    return !!(this._zone && this._zone.setDual(on !== false));
  };

  Manager.prototype.toggleDual = function () {
    return !!(this._zone && this._zone.toggleDual());
  };

  /** 在前台轮换显示下一个 / 上一个开着的 SBF（一键翻 SBF） */
  Manager.prototype.cycle = function (step) {
    var z = this._zone;
    if (!z) return false;
    var keys = z.keys();
    if (!keys.length) return false;
    var cur = z.current();
    var idx = keys.indexOf(cur);
    var n = keys.length;
    var next = ((idx < 0 ? 0 : idx) + (step || 1)) % n;
    if (next < 0) next += n;
    return z.switchTo(keys[next]);
  };

  Manager.prototype.restoreDisplay = function (keys) {
    var z = this._zone;
    if (!z) return false;
    z.restoreDisplay(keys || []);
    return true;
  };

  /* ---- 重建协议 ---- */

  /** 面板要重建了：先把它那份 SBF 的未落盘内容提交，并记下开着的 key */
  Manager.prototype.rebuildBegin = function (owner) {
    var z = this._zone;
    if (!z) return [];
    var keys = z.keysOf(owner);
    this._pending[owner] = keys.slice();
    z.commitOwner(owner);
    return keys;
  };

  /** 面板重建完：没被重新 open 的（节点已随面板消失）→ 丢掉，返回丢掉的 */
  Manager.prototype.rebuildEnd = function (owner) {
    var pend = this._pending[owner] || [];
    delete this._pending[owner];
    var z = this._zone;
    if (!z) return [];
    var dropped = [];
    var live = z.keys();
    pend.slice().sort().forEach(function (key) {
      if (live.indexOf(key) >= 0) { z.drop(key); dropped.push(key); }
    });
    return dropped;
  };

  Manager.prototype.commitOwner = function (owner) {
    return this._zone ? this._zone.commitOwner(owner) : 0;
  };

  /* ---- 统一命令入口（菜单 / 快捷键 / 面板同一套） ---- */

  Manager.prototype.command = function (name, kw) {
    kw = kw || {};
    var fn = this._dispatch()[name];
    if (!fn) return false;
    this.log.push(name);
    return !!fn.call(this, kw);
  };

  Manager.prototype.commands = function () {
    return Object.keys(this._dispatch()).sort();
  };

  Manager.prototype._dispatch = function () {
    var self = this;
    return {
      open: function (kw) { return self.open(kw.key, kw.node || null, kw); },
      reveal: function (kw) { return self.reveal(kw.key, kw.origin); },
      quick_open: function (kw) { return self.quickOpen(kw.kind); },
      show: function (kw) { return self.show(kw.key); },
      hide: function (kw) { return self.hide(kw.key); },
      minimize: function (kw) { return self.minimize(kw.key); },
      close: function (kw) { return self.close(kw.key, kw.owner); },
      close_all: function (kw) { return self.closeAll(kw.owner); },
      dual: function (kw) { return self.setDual(kw.on); },
      toggle_dual: function () { return self.toggleDual(); },
      cycle: function (kw) { return self.cycle(kw.step); },
      restore_display: function (kw) { return self.restoreDisplay(kw.keys); },
      rebuild_begin: function (kw) { return self.rebuildBegin(kw.owner); },
      rebuild_end: function (kw) { return self.rebuildEnd(kw.owner); },
      commit_owner: function (kw) { return self.commitOwner(kw.owner); }
    };
  };

  /* ---- 查询 ---- */

  Manager.prototype.entries = function (owner) {
    if (!this._zone) return [];
    var rows = this._zone.entries();
    return owner == null ? rows : rows.filter(function (r) { return r.owner === owner; });
  };

  Manager.prototype.keys = function (owner) {
    if (!this._zone) return [];
    return owner == null ? this._zone.keys() : this._zone.keysOf(owner);
  };

  Manager.prototype.displayed = function (owner) {
    if (!this._zone) return [];
    return owner == null ? this._zone.displayed() : this._zone.displayedOf(owner);
  };

  Manager.prototype.current = function () { return this._zone ? this._zone.current() : null; };

  Manager.prototype.isOpen = function (key) { return this.keys().indexOf(key) >= 0; };

  Manager.prototype.ownerOf = function (key) { return this._zone ? this._zone.ownerOf(key) : ''; };

  Manager.prototype.metaOf = function (key) { return this._zone ? this._zone.metaOf(key) : null; };

  Manager.prototype.titleOf = function (key) { return this._zone ? this._zone.titleOf(key) : null; };

  Manager.prototype.get = function (key) { return this._zone ? this._zone.get(key) : null; };

  Manager.prototype.find = function (kind, owner) {
    return this._zone ? this._zone.find(kind, owner) : null;
  };

  /** 状态栏 / 提示用的一行摘要 */
  Manager.prototype.describe = function () {
    var z = this._zone;
    if (!z || !z.keys().length) return '';
    var shown = z.displayed();
    return 'SBF: ' + z.keys().map(function (key) {
      var meta = z.metaOf(key) || {};
      var tag = meta.kind || meta.title || key;
      return shown.indexOf(key) >= 0 ? '[' + tag + ']' : tag;
    }).join(' ');
  };

  /* ------------------------------------------------------------------ */
  /* 「SBF」菜单行（页头第 5 个菜单用；纯数据 + 现问总管）                 */
  /* ------------------------------------------------------------------ */

  /** 一行的显示文字：`DE  <h2> 论生活真美好…（细节编辑 · 来自 AE）` */
  Manager.prototype.rowText = function (e) {
    var label = e.label || e.title || e.key || '';
    var who = e.owner ? (HD.Panel.titleOf(e.owner) || e.owner) : '';
    if (e.opened_from) {
      var meta = this.metaOf(e.opened_from) || {};
      who = (who ? who + ' · ' : '') + '来自 ' + (meta.kind || e.opened_from);
    }
    return who ? label + '　（' + who + '）' : label;
  };

  /** (?) 说明行：SBF 是什么 + 类型码含义 + 快捷键 */
  Manager.prototype.explainLines = function () {
    var lines = [
      '开着的侧块功能（SBF）：勾选 = 显示它（覆盖显示位，原来的变「不可见」但仍开着）；' +
      '勾掉（或 SBF 上的「−」）= 最小化，还开着只是不显示；✕ = 彻底关闭（先落盘）。',
      '同时显示最多两个：SBF 内互跳（属性 ⇄ 文本）会自动上下分半，' +
      '也可以按「双开」把最后打开的两个摆成两半。',
      '每行末尾的「来自 X」= 它是被哪个 SBF 叫出来的（发起者）；' +
      '这一行本身是**目标** —— 勾选 / ✕ 都只作用在它身上。'
    ];
    Object.keys(KINDS).forEach(function (kind) {
      var info = KINDS[kind];
      var accel = info.cmd ? HD.shortcutOf(info.cmd) : '';
      lines.push('  ' + kind + ' = ' + info.label + (accel ? '（' + accel + '）' : ''));
    });
    var ops = [];
    [['sbf.dual', '双开'], ['sbf.close', '关闭当前'], ['sbf.next', '下一个'], ['sbf.prev', '上一个']]
      .forEach(function (pair) {
        var a = HD.shortcutOf(pair[0]);
        if (a) ops.push(a + ' ' + pair[1]);
      });
    if (ops.length) lines.push('快捷键：' + ops.join(' · '));
    return lines;
  };

  Manager.prototype.explainHtml = function () {
    return this.explainLines().map(function (s) { return HD.esc(s); }).join('<br>');
  };

  /* ------------------------------------------------------------------ */

  var manager = new Manager();

  HD.SBF = manager;
  HD.SBFZone = Zone;
  HD.SBF_MAX_SHOW = MAX_SHOW;
  HD.sbfKinds = KINDS;
  HD.registerSbfKind = registerKind;
  HD.sbfKindLabel = kindLabel;
  HD.sbfKindCmd = kindCmd;
  HD.sbfKindLegend = kindLegend;

  /** 造展示区并交给总管 —— 由 Panel.init 调一次 */
  HD.createSbfZone = function () {
    var zone = new Zone();
    manager.attach(zone);
    return zone;
  };

})(window);
