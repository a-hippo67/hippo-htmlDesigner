/* ==========================================================================
   keysettings.js — 快捷键设置对话框（对齐 code=py/designer/shell.py 的
   ShortcutSettingsDialog）

   · 每行 = 一条命令；写法用记号，多个备用键用 | 隔开；nav.* 四行排在最后。
   · 认不出 / 装不上（组合键、单按修饰键）/ 两个命令撞同一个键 → 那行标红，
     且「确定」按不下去（宁可拦住，也别造出「按了没反应」的歧义键）。
   · 「恢复初始设置」把整张表（含导航键）退回默认 —— 只动键位，不碰文档。
   · 顶部「按键写法说明…」弹出全量按键表。
   ========================================================================== */
(function (global) {
  'use strict';
  var HD = global.HD;
  var K = HD.keys;

  /* 某行现在的写法串（记号，备用键用 | 连） */
  function rowText(cmd) {
    return HD.Commands.accelsOf(cmd).join(K.SEP);
  }

  /* 默认写法串：nav 用 NAV_DEFAULT，其余用 KEY_DEFAULTS 的 keys 字段 */
  function defaults() {
    var d = {};
    HD.KEY_DEFAULTS.forEach(function (r) {
      /* 同一命令可以有多行（主键 + 备用键）：攒成一行 'a|b' */
      d[r.cmd] = d[r.cmd] ? d[r.cmd] + K.SEP + r.keys : r.keys;
    });
    return d;
  }

  /* 校验整张表：返回 {bad:{cmd:true}, problems:[文字]} */
  function validate(values) {
    var bad = {};
    var problems = [];
    /* 每行自身：认得出 + 装得上 */
    for (var cmd in values) {
      var segs = values[cmd].split(K.SEP).map(function (s) { return s.trim(); })
        .filter(function (s) { return s; });
      if (!segs.length) { bad[cmd] = true; problems.push(cmd + '：不能是空的'); continue; }
      var ok = segs.every(function (seg) {
        var specs = K.parse(seg);
        return specs && specs.length === 1 && K.installable(specs[0]);
      });
      if (!ok) { bad[cmd] = true; problems.push(cmd + '：写法认不出或装不上'); }
    }
    /* 撞键：窗口级命令（含 nav，不含局部键）之间不许共用一个键 */
    var seen = {};
    for (cmd in values) {
      if (cmd.indexOf('sbfkey.') === 0) continue;      // 局部键各装各的控件
      values[cmd].split(K.SEP).map(function (s) { return s.trim(); })
        .filter(Boolean).forEach(function (seg) {
          (seen[seg] = seen[seg] || []).push(cmd);
        });
    }
    for (var seg in seen) {
      if (seen[seg].length > 1) {
        seen[seg].forEach(function (cmd) { bad[cmd] = true; });
        problems.push(seg + '：被 ' + seen[seg].join('、') + ' 同时占用');
      }
    }
    return { bad: bad, problems: problems };
  }

  function keysHelpDialog() {
    var rows = K.describeRows().map(function (r) {
      return '<tr><td class="sc-key">' + HD.esc(r[0]) + '</td><td><code>' +
        HD.esc(r[1]) + '</code></td><td>' + HD.esc(r[2]) + '</td></tr>';
    }).join('');
    return HD.modal({
      title: '按键写法说明',
      wide: true,
      body: '<div class="sc-keys-dialog"><table class="sc-table">' +
        '<tr><th>类别</th><th>写法</th><th>说明</th></tr>' + rows + '</table>' +
        '<p class="rp-note">多个备用键用 <code>|</code> 隔开；设置对话框里每个格子一行，' +
        '认不出的写法会标红并拦住「确定」。</p></div>',
      buttons: [{ label: '关闭', primary: true }]
    });
  }

  function open() {
    var cmds = HD.Commands.names();                    // nav.* 也在里头，排最后
    var ordered = cmds.filter(function (c) { return c.indexOf('nav.') !== 0; })
      .concat(cmds.filter(function (c) { return c.indexOf('nav.') === 0; }));

    var inputs = {};                                   // cmd → input
    var status = HD.el('div', { class: 'rp-note sc-status', id: 'scStatus' });

    function collect() {
      var values = {};
      for (var cmd in inputs) values[cmd] = inputs[cmd].value;
      return values;
    }

    function repaint() {
      var res = validate(collect());
      for (var cmd in inputs) {
        var tr = inputs[cmd].closest('tr');
        if (tr) tr.classList.toggle('is-bad', !!res.bad[cmd]);
      }
      status.textContent = res.problems.length ? res.problems.join('；') : '';
      if (okBtn) okBtn.disabled = res.problems.length > 0;
      return res;
    }

    function save() {
      var v = collect();
      var res = validate(v);
      if (res.problems.length) return false;
      var dft = defaults();
      var ov = {}, nv = {};
      for (var cmd in v) {
        var segs = v[cmd].split(K.SEP).map(function (s) { return s.trim(); })
          .filter(Boolean);
        if (dft[cmd] === segs.join(K.SEP)) continue;   // 和默认一样 = 清覆盖
        if (cmd.indexOf('nav.') === 0) nv[cmd.split('.')[1]] = segs;
        else ov[cmd] = segs;
      }
      HD.setKeyOverrides(ov, { noNav: true });
      HD.setNavKeys(nv);
      HD.store.set('shortcutKeys', HD.keyOverrides());
      HD.store.set('navKeys', HD.navKeys());
      HD.toast('快捷键已更新，立刻生效');
      return true;
    }

    function doReset() {
      HD.resetKeys();
      HD.store.del('shortcutKeys');
      HD.store.del('navKeys');
      var dft = defaults();
      for (var cmd in inputs) inputs[cmd].value = dft[cmd];
      repaint();
      HD.toast('已恢复默认快捷键');
      return false;                                    // 告诉 modal：别关
    }

    /* 先建行 */
    var table = HD.el('table', { class: 'sc-table sc-edit', id: 'scTable' });
    table.appendChild(HD.el('tr', {}, [
      HD.el('th', { text: '分组' }), HD.el('th', { text: '命令' }),
      HD.el('th', { text: '写法（多个键用 | 隔开）' })
    ]));
    ordered.forEach(function (cmd) {
      var row = HD.shortcutsLive().filter(function (r) { return r.cmd === cmd; })[0];
      var inp = HD.el('input', { type: 'text', value: rowText(cmd) });
      inp.setAttribute('data-cmd', cmd);
      inputs[cmd] = inp;
      table.appendChild(HD.el('tr', { dataset: { cmd: cmd } }, [
        HD.el('td', { text: row.groupLabel }),
        HD.el('td', { text: HD.Commands.labelOf(cmd) }),
        HD.el('td', {}, [inp])
      ]));
    });

    var okBtn = null;                                  // modal 建好后回填
    var wrap = HD.el('div', { class: 'sc-dialog' });
    wrap.appendChild(HD.el('div', { class: 'sc-dialog-head' }, [
      HD.el('div', { class: 'rp-note', text:
        '写法：^=Ctrl  +=Shift  !=Alt  #=Win  |=备用键分隔；具名键如 Enter / PgUp / F11。' +
        '认不出的写法会标红并拦住「确定」。' }),
      HD.el('button', { class: 'btn', id: 'scKeysBtn', text: '按键写法说明…',
        onclick: keysHelpDialog })
    ]));
    wrap.appendChild(HD.el('div', { class: 'sc-scroll' }, [table]));
    wrap.appendChild(status);

    var dlg = HD.modal({
      title: '快捷键设置',
      wide: true,
      body: wrap,
      buttons: [
        { label: '取消' },
        { label: '恢复初始设置', onClick: doReset },
        { label: '确定', primary: true, onClick: function () { return save(); } }
      ]
    });
    okBtn = dlg.el.querySelector('.modal-foot .btn-primary');
    Object.keys(inputs).forEach(function (cmd) {
      inputs[cmd].addEventListener('input', repaint);
    });
    repaint();
    return dlg;
  }

  HD.KeySettings = { open: open, validate: validate, keysHelpDialog: keysHelpDialog };

})(window);
