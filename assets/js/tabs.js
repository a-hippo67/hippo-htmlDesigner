/* ==========================================================================
   tabs.js — 标签栏：切换 / 关闭 / 拖动排序 / 悬浮信息 / 右键菜单
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD;
  var bar = null, tip = null;
  var tipTimer = 0;

  var Tabs = {
    docs: [],
    activeId: null,

    init: function () {
      bar = HD.$('#tabs');
      tip = HD.$('#tabTip');
    },

    activeDoc: function () {
      for (var i = 0; i < this.docs.length; i++) {
        if (this.docs[i].id === this.activeId) return this.docs[i];
      }
      return null;
    },

    get: function (id) {
      for (var i = 0; i < this.docs.length; i++) if (this.docs[i].id === id) return this.docs[i];
      return null;
    },

    add: function (doc, opts) {
      opts = opts || {};
      this.docs.push(doc);
      if (opts.activate !== false) this.activeId = doc.id;
      this.render();
      HD.app.attachDoc(doc);
      HD.app.syncChrome();
      // 标签多了自动滚到可见
      requestAnimationFrame(function () {
        var el = HD.$('.tab[data-id="' + doc.id + '"]', bar);
        if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      });
      return doc;
    },

    activate: function (id) {
      if (this.activeId === id) return;
      var prev = this.activeDoc();
      if (prev) HD.app.detachDoc(prev);
      this.activeId = id;
      var doc = this.get(id);
      if (doc) HD.app.attachDoc(doc);
      this.render();
      HD.app.syncChrome();
      HD.app.onDocSwitch(doc);
    },

    close: function (id) {
      var idx = -1;
      for (var i = 0; i < this.docs.length; i++) if (this.docs[i].id === id) idx = i;
      if (idx < 0) return;
      var doc = this.docs[idx];
      doc.unmount();
      this.docs.splice(idx, 1);

      if (this.activeId === id) {
        var next = this.docs[idx] || this.docs[idx - 1] || null;
        this.activeId = next ? next.id : null;
        if (next) HD.app.attachDoc(next);
        HD.app.onDocSwitch(next);
      }
      this.render();
      HD.app.syncChrome();
    },

    closeAll: function () {
      this.docs.forEach(function (d) { d.unmount(); });
      this.docs = [];
      this.activeId = null;
      this.render();
      HD.app.syncChrome();
      HD.app.onDocSwitch(null);
    },

    reorder: function (fromId, toId) {
      if (fromId === toId) return;
      var from = -1, to = -1;
      this.docs.forEach(function (d, i) { if (d.id === fromId) from = i; if (d.id === toId) to = i; });
      if (from < 0 || to < 0) return;
      this.docs.splice(to, 0, this.docs.splice(from, 1)[0]);
      this.render();
    },

    /* ---------------- 渲染 ---------------- */
    render: function () {
      if (!bar) return;
      bar.innerHTML = '';

      if (!this.docs.length) {
        bar.appendChild(HD.el('div', { class: 'tab-placeholder', text: '没有打开的文件 —— 文件 › 打开，或把 .html 拖进来' }));
        return;
      }

      var self = this;
      this.docs.forEach(function (doc) {
        var tab = HD.el('div', {
          class: 'tab' + (doc.id === self.activeId ? ' is-active' : ''),
          draggable: 'true',
          dataset: { id: doc.id }
        });
        tab.appendChild(HD.el('span', { class: 'tab-name', text: doc.name }));
        tab.appendChild(HD.el('span', { class: 'tab-close', title: '关闭标签页', text: '✕' }));

        tab.addEventListener('mousedown', function (e) {
          if (e.target.classList.contains('tab-close')) return;
          self.activate(doc.id);
        });
        tab.addEventListener('click', function (e) {
          if (e.target.classList.contains('tab-close')) {
            e.stopPropagation();
            self.close(doc.id);
          }
        });

        /* --- 悬浮信息 --- */
        tab.addEventListener('mouseenter', function () {
          clearTimeout(tipTimer);
          tipTimer = setTimeout(function () { showTip(tab, doc); }, 380);
        });
        tab.addEventListener('mouseleave', function () {
          clearTimeout(tipTimer);
          hideTip();
        });

        /* --- 拖动排序 --- */
        tab.addEventListener('dragstart', function (e) {
          e.dataTransfer.setData('text/plain', doc.id);
          e.dataTransfer.effectAllowed = 'move';
          tab.classList.add('is-dragging');
        });
        tab.addEventListener('dragend', function () { tab.classList.remove('is-dragging'); });
        tab.addEventListener('dragover', function (e) {
          e.preventDefault();
          tab.classList.add('is-dropTarget');
        });
        tab.addEventListener('dragleave', function () { tab.classList.remove('is-dropTarget'); });
        tab.addEventListener('drop', function (e) {
          e.preventDefault();
          tab.classList.remove('is-dropTarget');
          var fromId = e.dataTransfer.getData('text/plain');
          if (fromId) self.reorder(fromId, doc.id);
        });

        /* --- 右键菜单 --- */
        tab.addEventListener('contextmenu', function (e) {
          e.preventDefault();
          self.activate(doc.id);
          showTabMenu(e.clientX, e.clientY, doc);
        });

        bar.appendChild(tab);
      });
    }
  };

  /* ---------------- 悬浮信息 ---------------- */
  function showTip(anchor, doc) {
    var s = doc.stats();
    var r = anchor.getBoundingClientRect();
    tip.innerHTML = '';
    tip.appendChild(HD.el('div', { class: 'tip-title', text: (doc.fileName || doc.name) }));
    tip.appendChild(HD.el('div', { class: 'tip-row' }, [
      HD.el('span', { text: '元素数' }), HD.el('b', { text: String(s.elements) })
    ]));
    tip.appendChild(HD.el('div', { class: 'tip-row' }, [
      HD.el('span', { text: '历史记录' }), HD.el('b', { text: s.history + ' 条' })
    ]));
    tip.appendChild(HD.el('div', { class: 'tip-row' }, [
      HD.el('span', { text: '内存占用（估）' }), HD.el('b', { text: HD.fmtBytes(s.bytes) })
    ]));
    tip.appendChild(HD.el('div', { class: 'tip-row muted' }, [
      HD.el('span', { text: '打开于' }),
      HD.el('b', { text: new Date(doc.openedAt).toLocaleTimeString('zh-CN', { hour12: false }) })
    ]));
    tip.hidden = false;
    tip.style.left = Math.round(r.left) + 'px';
    tip.style.top = Math.round(r.bottom + 6) + 'px';
  }

  function hideTip() { if (tip) tip.hidden = true; }

  /* ---------------- 标签右键菜单 ---------------- */
  function showTabMenu(x, y) {
    var old = HD.$('.menu-pop.floating');
    if (old) old.remove();
    var menu = HD.buildMenu([
      { label: '刷新', cmd: 'tab.refresh', tip: '从当前源码整页重载（丢弃交互状态）' },
      { divider: true },
      { label: '另存为…', cmd: 'file.saveAs', accel: 'Ctrl+Shift+S' },
      { label: '预览', cmd: 'code.preview' },
      { label: '编辑代码', cmd: 'code.editCode' },
      { divider: true },
      { label: '关闭标签', cmd: 'tab.close' }
    ], function (cmd) { menu.remove(); HD.app.cmd(cmd); });
    menu.classList.add('floating');
    menu.style.left = x + 'px';
    menu.style.top = y + 'px';
    document.body.appendChild(menu);
    setTimeout(function () {
      document.addEventListener('mousedown', function onAway() {
        menu.remove();
        document.removeEventListener('mousedown', onAway);
      });
    }, 0);
  }

  HD.Tabs = Tabs;

})(window);
