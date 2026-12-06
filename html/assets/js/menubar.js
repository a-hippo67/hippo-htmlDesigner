/* ==========================================================================
   menubar.js — 页头菜单（结构照抄 README 的四大项）
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD;

  HD.MENUS = [
    {
      label: '文件', items: [
        { label: '打开…', cmd: 'file.open' },
        { label: '另存为…', cmd: 'file.saveAs' },
        { label: '保存', cmd: 'file.save', tip: '支持的浏览器（Chrome/Edge）直接写回磁盘；不支持时用「另存为」' },
        { divider: true },
        { label: '新建', cmd: 'file.new' },
        { divider: true },
        { label: '关闭当前标签页', cmd: 'tab.close' },
        { label: '全部关闭', cmd: 'tab.closeAll' }
      ]
    },
    {
      label: '编辑', items: [
        { label: '撤销', cmd: 'edit.undo' },
        { label: '重做', cmd: 'edit.redo' },
        { divider: true },
        { label: '添加在内部…', cmd: 'edit.addInside' },
        { label: '添加在前方…', cmd: 'edit.addBefore' },
        { label: '添加在后方…', cmd: 'edit.addAfter' },
        { divider: true },
        { label: '编辑属性', cmd: 'edit.attrs' },
        { label: '编辑文本', cmd: 'edit.text' },
        { label: '设置代码', cmd: 'edit.setCode', disabled: true, tip: '事件绑定面板，下一阶段实现' },
        { label: '细节编辑（表格）', cmd: 'edit.detail' },
        { divider: true },
        { label: '删除元素', cmd: 'edit.delete' },
        { label: '清除历史记录（限当前文件）', cmd: 'edit.clearHistory' },
        { divider: true },
        { label: '快捷键设置…', cmd: 'code.shortcuts' }
      ]
    },
    {
      label: '常规代码', items: [
        { label: '样式表', cmd: 'code.css' },
        { label: 'JS 代码', cmd: 'code.js' },
        { label: '预览', cmd: 'code.preview' },
        { label: '编辑代码', cmd: 'code.editCode' },
        { label: '显示元素树', cmd: 'code.tree' },
        { label: '编辑头标', cmd: 'code.head' },
        { divider: true },
        { label: '导出对象（JSON）', cmd: 'code.export' }
      ]
    },
    {
      label: '帮助', items: [
        { label: '关于', cmd: 'help.about' },
        { label: '功能', cmd: 'help.feature' },
        { label: '查询', cmd: 'help.search' },
        { label: '关键词库', cmd: 'help.keywords' }
      ]
    },
    /* 动态菜单：展开前现问 SBF 总管拿内容（开着的 SBF 是活的，不能预先写死） */
    { label: 'SBF', dynamic: 'sbf', items: [] }
  ];

  var openIndex = -1;
  /** 正开着的「SBF」菜单的重绘函数（SBF 状态一变立刻重画，不留旧快照） */
  var sbfRepaint = null;

  var Menubar = {
    init: function () {
      var host = HD.$('#menus');
      HD.MENUS.forEach(function (menu, i) {
        var btn = HD.el('button', { class: 'menu-btn', text: menu.label });
        btn.addEventListener('click', function (e) {
          e.stopPropagation();
          if (openIndex === i) closeAll(); else openMenu(i, btn);
        });
        btn.addEventListener('mouseenter', function () {
          if (openIndex >= 0 && openIndex !== i) openMenu(i, btn);
        });
        host.appendChild(btn);
      });

      document.addEventListener('mousedown', function (e) {
        if (openIndex < 0) return;
        if (e.target.closest('.menu-pop') || e.target.closest('.menu-btn')) return;
        closeAll();
      });
      document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape' && openIndex >= 0) closeAll();
      });

      // SBF 集合 / 显示位一变 → 开着的菜单立刻重画（不然是旧快照）
      HD.SBF.watch(function () { if (sbfRepaint) sbfRepaint(); });
    },
    /** 收起当前菜单（点同一个按钮是**切换**语义，程序化收菜单得走这里） */
    closeAll: function () { closeAll(); }
  };

  /**
   * 「SBF」菜单的内容：一条 (?) 说明 + 每个开着的 SBF 一行 `o 摘要 ✕`。
   *
   * 数据源只有一个 —— HD.SBF.entries()（总管）。以前是翻各面板的快照，面板一
   * 重建快照就是僵尸，于是出现「我关了它、菜单还显示着」「勾了却没反应」这类
   * 不同步。现在菜单和展示区说的是同一份状态，状态一变这里立刻重画。
   */
  function buildSbfPop() {
    var pop = HD.el('div', { class: 'menu-pop menu-pop-sbf' });
    var explain = HD.el('div', { class: 'menu-explain' });
    var listBox = HD.el('div', { class: 'sbf-menu-list' });
    pop.appendChild(explain);
    pop.appendChild(listBox);

    function paint() {
      explain.innerHTML = HD.SBF.explainHtml();
      listBox.innerHTML = '';
      var ents = HD.SBF.entries();
      if (!ents.length) {
        listBox.appendChild(HD.el('div', {
          class: 'menu-item is-disabled',
          text: '（还没有开着的 SBF —— 在细节表里右键格子、在元素树里右键/双击节点就能打开；'
            + '也可以按 Ctrl+Alt+Q / +A / +T）'
        }));
        return;
      }
      ents.forEach(function (e) { listBox.appendChild(sbfRow(e)); });
    }
    paint();
    sbfRepaint = paint;
    return pop;
  }

  /**
   * 一行：`o DE <h2> 论生活真美好…（细节编辑 · 来自 AE）  ✕`。
   *
   * 行里只记 key —— 状态每次都现问总管，所以不管中途面板有没有重建、菜单有
   * 没有被重画，这一行都不会指向虚空。**勾选 / ✕ 都只作用在这一行的 key
   * （目标）上**，跟它是谁叫出来的无关。
   */
  function sbfRow(e) {
    var key = e.key;
    var cb = HD.el('input', { type: 'checkbox' });
    cb.checked = !!e.shown;
    var lab = HD.el('label', { title: '勾 = 显示这个 SBF（覆盖显示位 —— 勾它 = 切到它）；'
      + '取消勾 = 最小化（收进管理器，SBF 还开着、内容不丢）' }, [
      cb, HD.el('span', { text: HD.SBF.rowText(e) })
    ]);
    cb.addEventListener('change', function () {
      if (!HD.SBF.isOpen(key)) { cb.checked = false; return; }   // 最后一次重画后它已经被关掉了
      if (cb.checked) {
        // 归属面板没在前台就切过去 —— 不然用户看不见显示效果
        var owner = HD.SBF.ownerOf(key);
        if (owner && HD.Panel.current() !== owner) HD.Panel.open(owner);
        HD.SBF.command('show', { key: key });
      } else {
        HD.SBF.command('hide', { key: key });
      }
    });
    var x = HD.el('button', {
      class: 'sbf-row-x', text: '✕', title: '彻底关闭这个 SBF（先落盘，管理器里也消失）'
    });
    x.addEventListener('click', function (ev) {
      ev.preventDefault();
      ev.stopPropagation();
      HD.SBF.command('close', { key: key });
    });
    // data-key = 这一行管的是哪个 SBF（目标）：菜单行的身份，别靠 label 反推
    return HD.el('div', { class: 'menu-sbf-row', dataset: { key: key } }, [lab, x]);
  }

  function openMenu(i, btn) {
    closeAll();
    var menu = HD.MENUS[i];
    var pop;
    if (menu.dynamic === 'sbf') {
      pop = buildSbfPop();          // 动态菜单：内容现问总管
    } else {
      // 加速键统一从 content/help.js 的 HD.SHORTCUTS 取，菜单里不再重复维护
      var items = menu.items.map(function (it) {
        if (it.divider || it.accel) return it;
        var a = HD.shortcutOf(it.cmd);
        return a ? { label: it.label, cmd: it.cmd, tip: it.tip, disabled: it.disabled, accel: a } : it;
      });
      pop = HD.buildMenu(items, function (cmd) { closeAll(); HD.app.cmd(cmd); });
    }
    pop.classList.add('floating');
    document.body.appendChild(pop);
    var r = btn.getBoundingClientRect();
    pop.style.left = Math.round(r.left) + 'px';
    pop.style.top = Math.round(r.bottom + 2) + 'px';
    // 右边界兜底
    var pr = pop.getBoundingClientRect();
    if (pr.right > window.innerWidth - 8) {
      pop.style.left = Math.round(window.innerWidth - pr.width - 8) + 'px';
    }
    btn.classList.add('is-open');
    openIndex = i;
    Menubar._pop = pop;
    Menubar._btn = btn;
  }

  function closeAll() {
    if (Menubar._pop) Menubar._pop.remove();
    if (Menubar._btn) Menubar._btn.classList.remove('is-open');
    Menubar._pop = null;
    Menubar._btn = null;
    sbfRepaint = null;          // 菜单关了就别再重画它
    openIndex = -1;
  }

  HD.Menubar = Menubar;

})(window);
