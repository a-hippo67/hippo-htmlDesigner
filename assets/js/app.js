/* ==========================================================================
   app.js — 装配层：把菜单 / 标签 / 画布 / 右栏 / 快捷键串起来
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD;
  var canvasWrap = null;

  /* ==================================================================== */
  /* 文件编解码                                                            */
  /* ==================================================================== */
  function decodeText(buf) {
    var bytes = new Uint8Array(buf);
    var head = '';
    for (var i = 0; i < Math.min(bytes.length, 4096); i++) head += String.fromCharCode(bytes[i]);
    var m = head.match(/charset\s*=\s*["']?([\w-]+)/i);
    var enc = m ? m[1].toLowerCase() : '';
    if (enc === 'gbk' || enc === 'gb2312' || enc === 'gb18030') {
      try { return new TextDecoder('gbk').decode(bytes); } catch (e) { /* fallthrough */ }
    }
    try { return new TextDecoder('utf-8', { fatal: true }).decode(bytes); }
    catch (e) {
      try { return new TextDecoder('gbk').decode(bytes); }
      catch (e2) { return new TextDecoder('utf-8').decode(bytes); }
    }
  }

  function download(text, filename) {
    var blob = new Blob([text], { type: 'text/html;charset=utf-8' });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
  }

  function downloadJson(obj, filename) {
    var blob = new Blob([JSON.stringify(obj, null, 2)], { type: 'application/json;charset=utf-8' });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url; a.download = filename;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
  }

  function pickFile() {
    var inp = HD.$('#fileInput');
    inp.value = '';
    inp.click();
  }

  function readFile(file) {
    if (!/\.html?$/i.test(file.name)) {
      HD.toast('只支持 .html / .htm 文件', 'warn');
      return;
    }
    var fr = new FileReader();
    fr.onload = function () {
      var html = decodeText(fr.result);
      App.openHtml(file.name, html);
    };
    fr.onerror = function () { HD.toast('读文件失败', 'warn'); };
    fr.readAsArrayBuffer(file);
  }

  /* ==================================================================== */
  /* App                                                                  */
  /* ==================================================================== */
  var App = {
    /* ---------- 生命周期 ---------- */
    init: function () {
      canvasWrap = HD.$('#canvasWrap');
      HD.Tabs.init();
      HD.Menubar.init();
      HD.Panel.init();

      bindButtons();
      bindKeys();
      bindDrop();
      bindHoverFlip();
      syncChrome();
    },

    openHtml: function (fileName, html) {
      var doctype = (html.match(/^\s*<!doctype[^>]*>/i) || ['<!DOCTYPE html>'])[0];
      var shortName = fileName.replace(/\.html?$/i, '');
      var self = this;
      var doc = new HD.Doc({
        name: shortName,
        fileName: fileName,
        html: html,
        doctype: doctype,
        onChange: function (d) { self.onDocChange(d); },
        onSelect: function (d) { self.onSelect(d); },
        onHover: function (d, el, e) { self.onHover(d, el, e); },
        onContextMenu: function (d, el, e) { self.onElementMenu(d, el, e); },
        onEditText: function (d, el) { self.onEditText(d, el); }
      });
      HD.Tabs.add(doc);
      HD.toast('已打开 ' + fileName);
      return doc;
    },

    newDoc: function () {
      if (HD.Tabs.docs.length === 0) {
        this.openHtml('未命名.html', HD.BLANK_HTML);
      } else {
        this.openHtml('未命名-' + (HD.Tabs.docs.length + 1) + '.html', HD.BLANK_HTML);
      }
    },

    activeDoc: function () { return HD.Tabs.activeDoc(); },

    /* ---------- iframe 挂载 ---------- */
    attachDoc: function (doc) {
      if (!doc._iframe) doc.mount(canvasWrap);   // 第一次：创建 iframe 并渲染
      else doc.attach(canvasWrap);               // 切回来：复用原 iframe（滚动位置不丢）
    },

    detachDoc: function (doc) { doc.detach(); },

    onDocSwitch: function (doc) {
      syncChrome();
      var cur = HD.Panel.current();
      if (!doc) { if (cur) HD.Panel.close(true); return; }
      if (cur && ['attrs', 'tree', 'text', 'code', 'css', 'js', 'preview', 'head', 'detail'].indexOf(cur) >= 0) {
        HD.Panel.refresh();
      }
    },

    onDocChange: function (doc) {
      hideHover();
      syncChrome();
      if (HD.Panel.isOpen('tree')) HD.Panel.refresh();
      // 细节编辑自己改文档时不重建面板（否则选区、滚动位置全丢）
      if (HD.Panel.isOpen('detail') && !(HD.Detail && HD.Detail.busy())) HD.Panel.refresh();
    },

    onSelect: function (doc) {
      syncChrome();
      if (HD.Panel.isOpen('attrs')) HD.Panel.refresh();
      if (HD.Panel.isOpen('tree')) updateTreeActive(doc);
      // 在画布上点到表格单元格 → 网格选区跟过去
      if (HD.Panel.isOpen('detail') && HD.Detail) HD.Detail.syncFromDoc(doc);
    },

    /* ---------- 悬浮浮层 ---------- */
    onHover: function (doc, el, e) {
      if (!el) { hideHover(); return; }
      showHover(doc, el, e);
    },

    /* ---------- 元素右键菜单 ---------- */
    onElementMenu: function (doc, el, e) {
      hideHover();
      var r = doc._iframe.getBoundingClientRect();
      var menu = HD.buildMenu([
        { label: '编辑属性', cmd: 'el.attrs' },
        { label: '细节编辑', cmd: 'el.detail' },
        { label: '编辑文本', cmd: 'el.text' },
        { label: '选中', cmd: 'el.select' }
      ], function (cmd) {
        menu.remove();
        var path = HD.pathOf(el, doc.contentDoc().documentElement);
        if (cmd === 'el.attrs') { doc.select(path); HD.Panel.open('attrs'); }
        if (cmd === 'el.detail') { doc.select(path); HD.Panel.open('detail'); }
        if (cmd === 'el.text') { doc.select(path); HD.Panel.open('text'); }
        if (cmd === 'el.select') { doc.select(path); }
      });
      menu.classList.add('floating');
      menu.style.left = Math.round(r.left + e.clientX) + 'px';
      menu.style.top = Math.round(r.top + e.clientY) + 'px';
      document.body.appendChild(menu);
      setTimeout(function () {
        document.addEventListener('mousedown', function away() {
          menu.remove();
          document.removeEventListener('mousedown', away);
        });
      }, 0);
    },

    onEditText: function (doc, el) {
      doc.select(HD.pathOf(el, doc.contentDoc().documentElement));
      HD.Panel.open('text');
    },

    /* ---------- 关键词库 → 代码面板 ---------- */
    insertToCodePanel: function (lang, ins) {
      var name = { html: 'code', css: 'css', js: 'js' }[lang] || 'code';
      var ed = HD.Panel.getEditor(name);
      if (!ed) {
        HD.toast('先打开「' + (name === 'code' ? '编辑代码' : name === 'css' ? '样式表' : 'JS 代码') + '」面板，再点词条插入', 'warn');
        return;
      }
      HD.Panel.maskInsert(ed, ins);
    },

    /* ---------- 命令分发 ---------- */
    cmd: function (cmd) {
      var doc = this.activeDoc();
      var needDoc = ['file.save', 'file.saveAs', 'edit.undo', 'edit.redo', 'edit.attrs', 'edit.text',
        'edit.delete', 'edit.clearHistory', 'edit.addInside', 'edit.addBefore', 'edit.addAfter',
        'edit.detail', 'edit.setCode', 'code.css', 'code.js', 'code.preview', 'code.editCode', 'code.tree',
        'code.head', 'code.export', 'tab.close', 'tab.refresh'];
      if (needDoc.indexOf(cmd) >= 0 && !doc) { HD.toast('先打开一个文件', 'warn'); return; }

      switch (cmd) {
        /* 文件 */
        case 'file.open': pickFile(); break;
        case 'file.new': this.newDoc(); break;
        case 'file.save': this.saveNative(doc); break;
        case 'file.saveAs':
          download(doc.serialize(), doc.fileName || (doc.name + '.html'));
          HD.toast('已导出 ' + (doc.fileName || doc.name + '.html'));
          break;

        /* 标签 */
        case 'tab.close': HD.Tabs.close(HD.Tabs.activeId); break;
        case 'tab.closeAll': HD.Tabs.closeAll(); break;
        case 'tab.refresh':
          doc.reload();
          HD.toast('已重新加载 ' + (doc.fileName || doc.name));
          break;

        /* 编辑 */
        case 'edit.undo': doc.undo(); syncChrome(); break;
        case 'edit.redo': doc.redo(); syncChrome(); break;
        case 'edit.attrs':
          if (!doc.getSelected()) { HD.toast('先在编辑区选中一个元素', 'warn'); return; }
          HD.Panel.open('attrs'); break;
        case 'edit.text':
          if (!doc.getSelected()) { HD.toast('先在编辑区选中一个元素', 'warn'); return; }
          HD.Panel.open('text'); break;
        case 'edit.detail': HD.Panel.open('detail'); break;
        case 'edit.setCode':
          if (!doc.getSelected()) { HD.toast('先在编辑区选中一个元素', 'warn'); return; }
          HD.Panel.open('setCode'); break;
        case 'edit.addInside': this.addElement('inside'); break;
        case 'edit.addBefore': this.addElement('before'); break;
        case 'edit.addAfter': this.addElement('after'); break;
        case 'edit.delete': this.deleteSelected(); break;
        case 'edit.clearHistory':
          doc.clearHistory(); HD.toast('当前文件的历史记录已清除'); syncChrome(); break;

        /* 常规代码 */
        case 'code.css': HD.Panel.open('css'); break;
        case 'code.js': HD.Panel.open('js'); break;
        case 'code.preview': HD.Panel.open('preview'); break;
        case 'code.editCode': HD.Panel.open('code'); break;
        case 'code.tree': HD.Panel.open('tree'); break;
        case 'code.head': HD.Panel.open('head'); break;
        case 'code.export': this.exportObject(); break;

        /* 帮助 */
        case 'help.about': HD.Panel.open('help', { section: 'about' }); break;
        case 'help.feature': HD.Panel.open('help', { section: 'feature' }); break;
        case 'help.search': HD.Panel.open('help', { section: 'search' }); break;
        case 'help.keywords': HD.Panel.open('help', { section: 'keywords' }); break;
        case 'code.shortcuts': HD.KeySettings.open(); break;

        /* SBF 侧块功能（右栏下格区）—— 全部交给总管，这层只负责提示 */
        case 'sbf.quick.attrs': this.quickSbf('AE'); break;
        case 'sbf.quick.text': this.quickSbf('TE'); break;
        case 'sbf.quick.cellText': this.quickSbf('DE'); break;
        case 'sbf.dual': this.sbfDual(); break;
        case 'sbf.next': HD.SBF.command('cycle', { step: 1 }); break;
        case 'sbf.prev': HD.SBF.command('cycle', { step: -1 }); break;
        case 'sbf.close': this.sbfClose(); break;

        default: HD.toast('未知命令：' + cmd, 'warn');
      }
    },

    /* ---------- SBF 侧块功能 ---------- */

    /**
     * 快捷打开某种 SBF（Ctrl+Alt+A / +T / +Q）。
     *
     * **由总管按「谁能造」挑面板**（细节表造 DE/AE、元素树造 AE/TE），
     * 不是直接问当前前台面板 —— 否则前台造不出来时命令会静悄悄什么也不开，
     * 用户看到的是「按了快捷键没反应」。
     */
    quickSbf: function (kind) {
      if (HD.SBF.quickOpen(kind)) return;
      HD.toast('没找到「' + HD.sbfKindLabel(kind) + '」的目标：先在编辑区选中元素'
        + (kind === 'DE' ? '或表格里的格子' : ''), 'warn');
    },

    sbfDual: function () {
      var z = HD.SBF.host();
      if (!z || !HD.SBF.keys().length) { HD.toast('现在没有开着的 SBF', 'warn'); return; }
      if (!HD.SBF.command('dual', { on: !z.isDual() })) {
        HD.toast('要双开得先开着两个 SBF', 'warn');
      }
    },

    sbfClose: function () {
      if (!HD.SBF.keys().length) { HD.toast('现在没有开着的 SBF', 'warn'); return; }
      HD.SBF.command('close');
    },

    /* ---------- 添加元素 ---------- */
    addElement: function (mode) {
      var doc = this.activeDoc();
      var el = doc.getSelected();
      if (!el) { HD.toast('先选中一个元素，再添加', 'warn'); return; }

      var modeText = { inside: '添加到内部', before: '添加到前方', after: '添加到后方' }[mode];
      var byGroup = HD.elementLibByGroup();
      var listBox = HD.el('div', { class: 'pick-list' });
      var search = HD.el('input', { class: 'manual-filter', placeholder: '搜索元素…' });

      function paint(q) {
        listBox.innerHTML = '';
        q = String(q || '').trim().toLowerCase();
        Object.keys(byGroup).forEach(function (g) {
          var items = byGroup[g].filter(function (it) {
            return !q || it.label.toLowerCase().indexOf(q) >= 0 || it.tag.indexOf(q) >= 0;
          });
          if (!items.length) return;
          listBox.appendChild(HD.el('div', { class: 'pick-group', text: g }));
          items.forEach(function (it) {
            var row = HD.el('div', { class: 'pick-item' }, [
              HD.el('span', { class: 'pick-label', text: it.label }),
              HD.el('span', { class: 'pick-tag', text: '<' + it.tag + '>' })
            ]);
            row.addEventListener('click', function () {
              insertAt(doc, el, mode, it.html);
              m.close();
            });
            listBox.appendChild(row);
          });
        });
      }
      search.addEventListener('input', function () { paint(search.value); });
      paint('');

      var wrap = HD.el('div', {}, [
        HD.el('p', { class: 'rp-note', text: modeText + '：基准元素 ' + HD.describeEl(el) }),
        search, listBox
      ]);
      var m = HD.modal({ title: modeText, body: wrap, buttons: [{ label: '取消' }], wide: true, focus: true });
    },

    deleteSelected: function () {
      var doc = this.activeDoc();
      var el = doc.getSelected();
      if (!el) { HD.toast('先选中一个元素', 'warn'); return; }
      var hasKids = el.children.length > 0;
      var label = '<' + el.tagName.toLowerCase() + '>' + (el.id ? '#' + el.id : '');
      if (hasKids) {
        HD.modal({
          title: '删除元素',
          body: '<p>「' + HD.esc(label) + '」内部还有 ' + el.children.length + ' 个子元素，一并删除？</p>',
          buttons: [
            { label: '取消' },
            { label: '一并删除', primary: true, onClick: function () { doDelete(doc, el); } }
          ]
        });
      } else {
        doDelete(doc, el);
      }
    },

    /* ---------- 导出对象（关注点 6） ---------- */
    exportObject: function () {
      var doc = this.activeDoc();
      if (!doc || !doc.isStable()) { HD.toast('文档还没就绪，稍等一下再导出', 'warn'); return; }
      var cd = doc.contentDoc();
      if (!cd || !cd.documentElement) { HD.toast('文档还没就绪，稍等一下再导出', 'warn'); return; }
      var json = nodeToJson(cd.documentElement);
      downloadJson(json, doc.name + '.json');
      HD.toast('已导出 JSON 对象');
    },

    /* ---------- 保存（File System Access API：能写回磁盘就不下载第二份） ---------- */
    saveNative: function (doc) {
      if (!doc) return;
      if (!window.showSaveFilePicker) {
        HD.toast('当前浏览器不支持原地保存，请用「另存为」下载', 'warn');
        return;
      }
      var write = function (handle) {
        handle.createWritable().then(function (w) {
          return w.write(new Blob([doc.serialize()], { type: 'text/html' })).then(function () {
            return w.close();
          });
        }).then(function () {
          HD.toast('已保存到磁盘：' + (doc.fileName || doc.name));
        }, function (err) {
          if (err && err.name === 'AbortError') return;
          HD.toast('保存失败：' + (err && err.message ? err.message : '未知错误'), 'warn');
        });
      };
      if (doc._saveHandle) { write(doc._saveHandle); return; }      // 第二次以后直接覆盖
      window.showSaveFilePicker({
        suggestedName: doc.fileName || (doc.name + '.html'),
        types: [{ description: 'HTML 文档', accept: { 'text/html': ['.html', '.htm'] } }]
      }).then(function (handle) {
        doc._saveHandle = handle;
        write(handle);
      }, function (err) {
        if (err && err.name !== 'AbortError')
          HD.toast('保存失败：' + (err && err.message ? err.message : '未知错误'), 'warn');
      });
    },

    syncChrome: syncChrome
  };

  /* ==================================================================== */
  /* 一些自由函数                                                          */
  /* ==================================================================== */
  function doDelete(doc, el) {
    var parent = el.parentNode;
    var cd = doc.contentDoc();
    var path = HD.pathOf(el, cd.documentElement);
    el.remove();
    doc.commit('删除元素');
    doc.clearSelection();
    HD.toast('已删除 ' + HD.describeEl(el));
  }

  function insertAt(doc, el, mode, htmlStr) {
    var cd = doc.contentDoc();
    var tpl = cd.createElement('template');
    tpl.innerHTML = htmlStr;
    var frag = cd.createDocumentFragment();
    var first = null;
    while (tpl.content.firstChild) {
      var n = tpl.content.firstChild;
      if (!first && n.nodeType === 1) first = n;
      frag.appendChild(n);
    }
    if (mode === 'inside') el.appendChild(frag);
    else if (mode === 'before') el.parentNode.insertBefore(frag, el);
    else el.parentNode.insertBefore(frag, el.nextSibling);

    doc.commit('添加元素');
    if (first) {
      doc.select(HD.pathOf(first, cd.documentElement));
      HD.Panel.open('attrs');
    }
  }

  function nodeToJson(el) {
    if (!el || el.nodeType !== 1) return null;
    var o = { tag: el.tagName.toLowerCase() };
    var attrs = {};
    Array.prototype.forEach.call(el.attributes, function (a) {
      if (/^data-hd$/.test(a.name)) return;
      var v = a.name === 'class' ? HD.cleanClass(a.value) : a.value;
      if (v) attrs[a.name] = v;
    });
    if (Object.keys(attrs).length) o.attributes = attrs;
    var kids = [], text = '';
    Array.prototype.forEach.call(el.childNodes, function (n) {
      if (n.nodeType === 1) {
        var j = nodeToJson(n);
        if (j) kids.push(j);
      } else if (n.nodeType === 3) text += n.nodeValue;
      else if (n.nodeType === 8) (o.comments = o.comments || []).push(n.nodeValue.trim());
    });
    if (text.trim()) o.text = text.replace(/\s+/g, ' ').trim();
    if (kids.length) o.children = kids;
    return o;
  }

  /* ---------- 悬浮浮层 ---------- */
  function showHover(doc, el, e) {
    var box = HD.$('#hoverTip');
    var r = doc._iframe.getBoundingClientRect();
    box.innerHTML = '';

    box.appendChild(HD.el('div', { class: 'ht-tag', text: '<' + el.tagName.toLowerCase() + '>' }));

    // 属性来自两个命名空间（标签属性 / CSS 声明），交给 attrview 合并渲染 ——
    // 一个名字只留一行，颜色区分来源，被 CSS 顶掉的标签属性降级成行尾小字。
    var cd = doc.contentDoc();
    var props = [];
    try { props = HD.collectProps(cd, el); } catch (err) { props = []; }
    var rows = HD.attrview.rowsHtml(props, {
      palette: HD.attrview.SRC_COLOR_TIP, maxRows: 14
    });
    var ab = HD.el('div', { class: 'ht-attrs' });
    if (rows) {
      ab.innerHTML = rows;
    } else {
      ab.appendChild(HD.el('div', { class: 'ht-none', text: '没有属性，也没有命中的样式规则' }));
    }
    box.appendChild(ab);

    box.hidden = false;
    var x = r.left + e.clientX + 16;
    var y = r.top + e.clientY + 18;
    var bw = box.offsetWidth, bh = box.offsetHeight;
    if (x + bw > window.innerWidth - 8) x = r.left + e.clientX - bw - 10;
    if (y + bh > window.innerHeight - 8) y = r.top + e.clientY - bh - 10;
    box.style.left = Math.round(Math.max(4, x)) + 'px';
    box.style.top = Math.round(Math.max(4, y)) + 'px';
  }

  function hideHover() {
    var box = HD.$('#hoverTip');
    if (box) box.hidden = true;
  }

  /* ---------- 状态栏 ---------- */
  function syncChrome() {
    var doc = App.activeDoc();
    var welcome = HD.$('#welcome');
    var status = HD.$('#status');
    if (welcome) welcome.hidden = !!doc;
    if (canvasWrap) canvasWrap.classList.toggle('has-doc', !!doc);

    if (!status) return;
    if (!doc) { status.innerHTML = '<span class="st-muted">未打开文件</span>'; return; }
    var el = doc.getSelected();
    var s = doc.history;
    status.innerHTML = '';
    status.appendChild(HD.el('span', { class: 'st-name', text: doc.fileName || doc.name }));
    status.appendChild(HD.el('span', {
      class: 'st-sel',
      text: el ? '选中 ' + HD.describeEl(el) : '未选中元素'
    }));
    status.appendChild(HD.el('span', {
      class: 'st-muted',
      text: '历史 ' + s.index + '/' + (s.entries.length - 1) + (s.canUndo() ? '' : ' · 起点')
    }));
    var sbfTxt = HD.SBF ? HD.SBF.describe() : '';
    if (sbfTxt) status.appendChild(HD.el('span', { class: 'st-muted st-sbf', text: sbfTxt }));
  }

  function updateTreeActive(doc) {
    // 树面板内部自己维护高亮，这里只在选中被清掉时兜底
    if (!HD.Panel.isOpen('tree')) return;
    var sel = doc.getSelected();
    if (!sel) HD.$$('.tree-row.is-active').forEach(function (n) { n.classList.remove('is-active'); });
  }

  /* ---------- 按钮 / 键盘 / 拖放 ---------- */
  function bindButtons() {
    HD.$('#tabNew').addEventListener('click', function () { App.cmd('file.new'); });
    HD.$('#btnOpen').addEventListener('click', function () { App.cmd('file.open'); });
    HD.$('#btnNew').addEventListener('click', function () { App.cmd('file.new'); });
    HD.$('#fileInput').addEventListener('change', function (e) {
      var f = e.target.files && e.target.files[0];
      if (f) readFile(f);
    });
  }

  function bindKeys() {
    /* 持久化的键位覆盖先落回活表（shortcutKeys / navKeys 两份） */
    HD.setKeyOverrides(HD.store.get('shortcutKeys', {}), { noNav: true });
    HD.setNavKeys(HD.store.get('navKeys', {}));
    /* 元素导航：nav.* 四行由总线装，处理器在这 —— 用真选中路径算同级/父/子 */
    ['up', 'down', 'left', 'right'].forEach(function (dir) {
      HD.Commands.registerHandler('nav.' + dir, function () {
        var doc = App.activeDoc();
        if (!doc) { HD.toast('先打开一个文件', 'warn'); return; }
        var el = navTarget(doc, dir);
        if (!el) return;
        doc.select(HD.pathOf(el, doc.contentDoc().documentElement));
        syncChrome();
      });
    });
    /* 唯一安装点：总线在 document 上接 keydown（局部键各装各的控件） */
    HD.Commands.install(document);
  }

  /** 导航目标：同级上下（到头绕回）、父元素、第一个子元素 */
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
      return el.children && el.children.length ? el.children[0] : null;
    }
    var sibs = [];
    for (var n = el.parentElement && el.parentElement.firstElementChild; n;
         n = n.nextElementSibling) sibs.push(n);
    if (sibs.length < 2) return null;
    var i = sibs.indexOf(el);
    if (i < 0) return null;
    return dir === 'up' ? sibs[(i - 1 + sibs.length) % sibs.length]
      : sibs[(i + 1) % sibs.length];
  }

  function bindDrop() {
    ['dragenter', 'dragover'].forEach(function (t) {
      window.addEventListener(t, function (e) {
        if (e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') >= 0) {
          e.preventDefault();
          document.body.classList.add('is-dropping');
        }
      });
    });
    ['dragleave', 'dragend'].forEach(function (t) {
      window.addEventListener(t, function () { document.body.classList.remove('is-dropping'); });
    });
    window.addEventListener('drop', function (e) {
      document.body.classList.remove('is-dropping');
      if (!e.dataTransfer || !e.dataTransfer.files.length) return;
      e.preventDefault();
      var f = e.dataTransfer.files[0];
      readFile(f);
    });
  }

  function bindHoverFlip() {
    // 鼠标滚过编辑区时收起浮层，免得挡视线
    window.addEventListener('blur', hideHover);
  }

  HD.app = App;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { App.init(); });
  } else {
    App.init();
  }

})(window);
