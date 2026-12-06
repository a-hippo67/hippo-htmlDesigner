/* ==========================================================================
   content/help.js — 内容层：快捷键表 + 帮助文案（关于 / 功能 / 查询）
   快捷键在这里统一定义，菜单栏的加速键提示和键盘监听都从这一份取 —— 改一处，三处生效。
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD || (global.HD = {});

  /* ------------------------------------------------------------------ */
  /* 快捷键（权威表）—— 写法用记号，解析在 content/keys.js                */
  /*                                                                      */
  /*   DEFAULTS 永远不动，是「恢复初始设置」的底；SHORTCUTS 是活表          */
  /*   （默认 + 用户覆盖 + 导航键位派生出来的）。                          */
  /*   nav.* 四行 = 元素导航（默认 Shift+方向），由总线装、处理器选元素。    */
  /*   sbfkey.<组>.<动作> = SBF 控件局部键（控件级作用域，跟窗口键不撞）。   */
  /* ------------------------------------------------------------------ */
  function sc(cmd, keys, label) { return { cmd: cmd, keys: keys, label: label }; }

  HD.KEY_DEFAULTS = [
    sc('file.open', '^o', '打开文件'),
    sc('file.new', '^n', '新建空白页'),
    sc('file.save', '^s', '保存（Chrome/Edge 写回磁盘，其余用另存为）'),
    sc('file.saveAs', '^+s', '另存为'),
    sc('edit.undo', '^z', '撤销'),
    sc('edit.redo', '^+z', '重做'),
    sc('edit.redo', '^y', '重做（备用键）'),
    /* 「编辑属性」的 Ctrl+E 让给细节网格的局部键（开格子文本）：
       同一个键窗口级和控件级都装会「按了没反应」，跟 py 版同一处理。 */
    sc('edit.attrs', '^!e', '编辑属性'),
    sc('edit.attrs', '^1', '编辑属性（备用键）'),
    sc('edit.text', 'F2', '编辑文本'),
    sc('edit.detail', '^+e', '细节编辑（表格）'),
    sc('edit.detail', '^3', '细节编辑（备用键）'),
    sc('edit.setCode', '^+j', '设置代码（事件绑定）'),
    sc('edit.addInside', '^+i', '添加在内部'),
    sc('edit.addBefore', '^+b', '添加在前方'),
    sc('edit.addAfter', '^+f', '添加在后方'),
    sc('edit.delete', '^Del', '删除元素'),
    sc('code.tree', '^t', '显示元素树'),
    sc('code.tree', '^4', '显示元素树（备用键）'),
    sc('code.editCode', '^5', '编辑代码'),
    sc('code.css', '^6', '样式表'),
    sc('code.js', '^7', 'JS 代码'),
    sc('code.head', '^8', '编辑头标'),
    sc('code.preview', '^9', '预览（执行页面 js）'),
    sc('code.export', '^+x', '导出对象（JSON）'),
    sc('code.shortcuts', '^!k', '快捷键设置…'),
    sc('help.keywords', '^k', '关键词库'),
    sc('help.keywords', '^0', '关键词库（备用键）'),
    sc('help.about', 'F1', '帮助 / 关于'),
    sc('tab.close', '^w', '关闭当前标签页'),
    sc('tab.closeAll', '^+w', '全部关闭'),
    sc('tab.refresh', 'F5', '重新加载当前文件'),
    /* ---- SBF 侧块功能（下格区）：快捷键一律 Ctrl+Alt+X，跟上面错开 ---- */
    sc('sbf.quick.attrs', '^!a', '打开「属性」SBF（AE）'),
    sc('sbf.quick.text', '^!t', '打开「元素文本」SBF（TE）'),
    sc('sbf.quick.cellText', '^!q', '打开「格子文本」SBF（DE）'),
    sc('sbf.dual', '^!2', 'SBF 双开 / 单显切换'),
    sc('sbf.next', '^!n', '显示下一个开着的 SBF'),
    sc('sbf.prev', '^!p', '显示上一个开着的 SBF'),
    sc('sbf.close', '^!w', '关闭当前显示的 SBF（先落盘）'),
    /* ---- 局部键：SBF 富文本编辑专用（控件级作用域，允许与窗口键同键） ---- */
    sc('sbfkey.RICH.bold', '^b', '富文本编辑：加粗（选中文字才作用于选区）'),
    sc('sbfkey.RICH.italic', '^i', '富文本编辑：斜体'),
    sc('sbfkey.RICH.underline', '^u', '富文本编辑：下划线'),
    sc('sbfkey.RICH.strike', '^d', '富文本编辑：删除线'),
    /* ---- 元素导航：键位不写死，由 _derive() 按当前导航键位填 ---- */
    sc('nav.up', '+Up', '选到上一个同级元素（到顶就绕到最后一个）'),
    sc('nav.down', '+Down', '选到下一个同级元素（到底就绕回第一个）'),
    sc('nav.left', '+Left', '选到父元素'),
    sc('nav.right', '+Right', '选到第一个子元素')
  ];

  var NAV_DIRECTIONS = ['up', 'down', 'left', 'right'];
  var NAV_DEFAULT = { up: '+Up', down: '+Down', left: '+Left', right: '+Right' };
  var NAV_LABELS = { up: '上一个同级', down: '下一个同级', left: '父元素', right: '第一个子元素' };

  /* 分组：设置对话框按它排 / 标 */
  HD.KEY_GROUPS = [
    ['file', '文件'], ['edit', '编辑'], ['code', '常规代码'], ['help', '帮助'],
    ['tab', '标签页'], ['sbf', 'SBF 侧块功能'], ['sbfkey', 'SBF 内专用键'],
    ['nav', '元素导航']
  ];
  function groupOf(cmd) {
    if (cmd.indexOf('sbfkey.') === 0) return 'sbfkey';
    var head = cmd.split('.')[0];
    if (head === 'nav') return 'nav';
    return head;
  }
  function groupLabel(cmd) {
    var g = groupOf(cmd);
    for (var i = 0; i < HD.KEY_GROUPS.length; i++) {
      if (HD.KEY_GROUPS[i][0] === g) return HD.KEY_GROUPS[i][1];
    }
    return g;
  }

  HD.NAV_DIRECTIONS = NAV_DIRECTIONS;
  HD.NAV_LABELS = NAV_LABELS;

  /* 当前用户覆盖：{cmd: [code,...]}（空 = 全用默认）；
     导航键位单独一份（持久化时也分开存 shortcutKeys / navKeys）。 */
  var overrides = {};
  var navKeys = {};

  function navCode(dir) {
    return (navKeys[dir] && navKeys[dir].length) ? navKeys[dir][0] : NAV_DEFAULT[dir];
  }

  /** 按默认表 + 覆盖 + 导航键位重算活表（accel 等派生字段也在这算好） */
  function derive() {
    var rows = [];
    HD.KEY_DEFAULTS.forEach(function (d) {
      var codes;
      if (d.cmd.indexOf('nav.') === 0) {
        codes = [navCode(d.cmd.split('.')[1])];
      } else if (overrides[d.cmd] && overrides[d.cmd].length) {
        codes = overrides[d.cmd].slice();
      } else {
        codes = d.keys.split(HD.keys.SEP).map(function (s) { return s.trim(); })
          .filter(function (s) { return s; });
      }
      var accels = [];
      codes.forEach(function (c) {
        var specs = HD.keys.parse(c);
        if (specs) accels.push(HD.keys.accel(specs[0]));
        else accels.push(c);                          // 认不出就原样亮出来（设置里标红）
      });
      rows.push({
        cmd: d.cmd, label: d.label, keys: codes,
        accel: accels[0], accels: accels,
        group: groupOf(d.cmd), groupLabel: groupLabel(d.cmd),
        local: d.cmd.indexOf('sbfkey.') === 0,
        nav: d.cmd.indexOf('nav.') === 0
      });
    });
    return rows;
  }

  /** 设用户覆盖（null/undefined 的 cmd 保留原覆盖；传 {} 只清覆盖） */
  HD.setKeyOverrides = function (map, opts) {
    overrides = {};
    for (var cmd in (map || {})) {
      var v = map[cmd];
      if (v && v.length) overrides[cmd] = v.slice();
    }
    if (!(opts && opts.noNav)) refresh();
    if (HD.Commands && HD.Commands.changed) HD.Commands.changed();
  };

  /** 设导航键位 {up:'^+Up', ...} */
  HD.setNavKeys = function (map) {
    navKeys = {};
    for (var dir in (map || {})) {
      if (NAV_DIRECTIONS.indexOf(dir) < 0) continue;
      var v = map[dir];
      if (typeof v === 'string') v = [v];
      if (v && v.length) navKeys[dir] = v.slice();
    }
    refresh();
    if (HD.Commands && HD.Commands.changed) HD.Commands.changed();
  };

  /** 现在的覆盖 / 导航键位（持久化用） */
  HD.keyOverrides = function () {
    var out = {};
    for (var cmd in overrides) out[cmd] = overrides[cmd].slice();
    return out;
  };
  HD.navKeys = function () {
    var out = {};
    NAV_DIRECTIONS.forEach(function (dir) {
      if (navKeys[dir]) out[dir] = navKeys[dir].slice();
    });
    return out;
  };
  HD.resetKeys = function () {
    overrides = {};
    navKeys = {};
    refresh();
    if (HD.Commands && HD.Commands.changed) HD.Commands.changed();
  };

  var SHORTCUTS = derive();
  function refresh() { SHORTCUTS = derive(); }
  HD.SHORTCUTS = SHORTCUTS;
  /* 读活表的地方（菜单 / 帮助 / 总线）都过这一层，覆盖一改就同步 */
  HD.shortcutsLive = function () {
    SHORTCUTS = derive();
    return SHORTCUTS;
  };

  /** 取某个命令的快捷键显示文本（菜单栏用） */
  HD.shortcutOf = function (cmd) {
    var rows = HD.shortcutsLive();
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].cmd === cmd) return rows[i].accel;
    }
    return '';
  };

  /**
   * 键盘事件 → 活表里的一行（窗口级命令）。
   * Ctrl（macOS 上 Cmd）必须对上；Shift / Alt 都要精确匹配 —— 不然
   * Ctrl+O 和 Ctrl+Alt+O 会撞在一起。局部键（sbfkey.*）不在这层，
   * 由控件自己的 keydown 走 HD.Commands.matchLocal。
   */
  HD.shortcutMatch = function (e) {
    var rows = HD.shortcutsLive();
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      if (r.local) continue;
      for (var j = 0; j < r.keys.length; j++) {
        var specs = HD.keys.parse(r.keys[j]);
        if (specs && HD.keys.match(specs[0], e)) return r;
      }
    }
    return null;
  };

  HD.HELP = {

    /* ---------------- 关于 ---------------- */
    about: [
      '<h3>htmlDesigner</h3>',
      '<p>一个「所见即所得」的 HTML 图形化编辑器。打开一个 .html 文件，直接在渲染结果上点选元素、',
      '改属性、改文本、改样式 —— 不用对着源码数标签。</p>',
      '<p>编辑区<b>不执行</b>页面里的 js（不会被脚本改乱，也安全）；要跑脚本请用「常规代码 › 预览」。</p>',
      '<p>导出、另存都为干净源码：编辑器注入的高亮样式与临时类会被全部剔除。</p>',
      '<p class="rp-note">纯本地运行：一个 html + css/js 静态资源，没有任何后端依赖。</p>',
      '<h4 class="help-h4">快捷键</h4>',
      '<!--shortcuts-->'
    ].join(''),

    /* ---------------- 功能（使用指南） ---------------- */
    feature: [
      '<h3>使用指南</h3>',
      '<ol class="help-list">',
      '<li><b>打开</b>：文件 › 打开（Ctrl+O）选一个 .html；也可以直接把文件拖进窗口。</li>',
      '<li><b>看元素</b>：鼠标悬浮 → 显示属性与样式，元素轻微放大；单击 → 蓝框选中（同时只有一个）。</li>',
      '<li><b>改文本</b>：对着已选中的元素再点一次，右栏直接开「编辑文本」。</li>',
      '<li><b>右键元素</b>：编辑属性 / 细节编辑 / 编辑文本 / 选中。</li>',
      '<li><b>改结构</b>：编辑 › 添加在内部 / 前方 / 后方；删除有子元素的节点会先问一次。</li>',
      '<li><b>编表格</b>：编辑 › 细节编辑（Ctrl+Shift+E）。选中表格里的任意格子打开，就是一块',
      'Excel 式的网格：点选 / 拖框 / Shift 扩选，方向键与 Tab 移动，双击或直接打字改内容，',
      '<code>Enter</code> 确认、<code>Esc</code> 取消。工具条收成「文字 / 对齐 / 行 / 列 / 合并 / 单元格」六个下拉菜单：',
      '加粗斜体下划线删除线、字体字号、字色填充色；上下左右插行列、复制行列、删行列、末尾追加；',
      '向左合并 / 向上合并 / 合并选区 / 取消合并；复制、粘贴、向下填充、向右填充、填充选区、',
      '清空内容、删除单元格。<b>编辑格子里时用鼠标或 Shift+方向键选中一段文字再点加粗，',
      '格式只作用于这段</b>（已经粗过/斜过的再点一次就是拆掉）；不进编辑、直接选中整格时作用于整个格子。',
      '<b>右键格子 → 下格区开「格子文本」</b>（长内容用大编辑区，富文本 / 纯文本两档），',
      '里面还能点「格子属性」跳过去看这一格的样式。',
      '选中非表格元素时会提示「转成表格」，一键把子元素整成表再编。</li>',
      '<li><b>改代码</b>：常规代码 › 样式表 / JS 代码 / 编辑代码。面板顶部「⌨ 手册」是速查抽屉；',
      '在输入框里打字符会弹出候选，按大键盘 <b>1~9</b> 插入（esc 关掉）。候选右侧的灰字是',
      '参数规范/常用取值，<b>右键词条</b>看完整说明。</li>',
      '<li><b>元素树</b>：左键选中并高亮，<b>右键 / 双击</b>把右栏下半拉出一格看属性，默认不自动展开。</li>',
      '<li><b>侧块功能（SBF）</b>：右栏下半那一格就是「下格区」—— 元素属性速览（AE）、元素文本（TE）、',
      '表格格子文本（DE）都开在这里。<b>可以开任意多个，同时最多显示两个</b>：',
      '从外面开（右键 / 快捷键 / 页头「SBF」菜单勾选）是<b>覆盖</b>显示位，原来显示着的变「不可见」但仍开着；',
      '在某个 SBF 里点互跳按钮（属性 ⇄ 文本、格子文本 ⇄ 格子属性）会自动<b>上下分半</b>；',
      '顶栏每个块后面 <b>−</b> 是最小化（还开着、内容不丢）、<b>✕</b> 是彻底关闭（先落盘）。',
      '页头第 5 个菜单「<b>SBF</b>」把开着的全列出来：勾 = 显示它，✕ = 删掉它。</li>',
      '<li><b>历史</b>：Ctrl+Z / Ctrl+Shift+Z，每个文件一份独立历史；标签悬浮能看到条数。</li>',
      '<li><b>存盘</b>：另存为下载一份 .html。浏览器不允许覆盖本地原文件，「保存」是灰的。</li>',
      '<li><b>快捷键</b>：编辑 › 快捷键设置（Ctrl+Alt+K）逐条改，认不出的写法标红拦「确定」，' +
      '改完立刻生效。元素导航默认 Shift+方向键（同级绕圈 / 父 / 第一个子）。</li>',
      '<li><b>右栏</b>：正常隐藏，需要时出现，宽度可拖（20%~80%），每种面板各记一份宽度。</li>',
      '</ol>'
    ].join(''),

    /* ---------------- 查询（FAQ） ---------------- */
    search: [
      '<h3>常见问题</h3>',
      '<div class="faq">',
      '<p><b>打开没反应？</b>只接受 .html / .htm，其它后缀会被拒绝并提示。</p>',
      '<p><b>悬浮时元素被放大了，会影响布局吗？</b>不会。用的是 transform，不参与文档流重排，',
      '移开就复原。</p>',
      '<p><b>导出的文件里有编辑器残留吗？</b>没有。序列化时会剔除 <code>hd-injected</code> 样式表和',
      '<code>hd-hover</code> / <code>hd-sel</code> / <code>hd-cell-sel</code> / <code>hd-cell-anchor</code>',
      '这些临时类（集中由 <code>HD.cleanClass</code> 处理）。</p>',
      '<p><b>细节编辑怎么用？</b>先点中一个 <code>&lt;table&gt;</code>（或它里面的任意格子），再开「细节编辑」。',
      '整块网格和画布是联动的：网格里改完，上面画布立刻同步；点画布上的格子，网格选区也会跟过去。',
      '单元格合并会真的写成 <code>rowspan</code> / <code>colspan</code>，不是视觉假合并。</p>',
      '<p><b>能把 Excel 的内容贴进来吗？</b>能。复制 Excel 的一片单元格（是 TSV 文本），',
      '在网格上按 <code>Ctrl+V</code> 就从锚点格子往右下铺开，行列不够会自动补。',
      '反向也行：<code>Ctrl+C</code> 复制选区，直接粘回 Excel。</p>',
      '<p><b>关键词库有多少词条？</b>覆盖 HTML 元素与全部可用属性（含全局属性、ARIA、事件处理器）、',
      'CSS 全部属性与取值单位/颜色/函数/选择器/at 规则、JS 全部常用 API 及参数与返回值，',
      '合计 1000+ 条。面板里按分类铺开，搜框支持中文描述与英文名混搜。</p>',
      '<p><b>单元格的背景色和填充色有什么区别？</b>「填充颜色」写的是单元格自身的',
      '<code>background-color</code>（格子底色）；「单元格 › 填充」是把某个格子的值复制到整片选区，',
      '两个「填充」不是一回事。</p>',
      '<p><b>为什么「保存」点了没写文件？</b>「保存」用的是 File System Access API：',
      'Chrome / Edge 支持第一次选位置后直接覆盖；Firefox 等不支持时请用',
      '「另存为 (Ctrl+Shift+S)」导出一份。</p>',
      '<p><b>为什么编辑区里 js 不跑？</b>故意的 —— 编辑区 iframe 只给 allow-same-origin，',
      '不给 allow-scripts。需要执行环境请开「预览」面板。</p>',
      '<p><b>中文文件乱码？</b>读取时先看 meta charset，gbk/gb2312 会走 GBK 解码，',
      '否则按 UTF-8 严格解码，失败了再退回 GBK。</p>',
      '<p><b>撤销会撤销哪些操作？</b>所有进历史的动作：改属性、改文本、插入、删除、',
      '代码/样式/JS/头标的保存。「清除历史记录」只作用于当前文件。</p>',
      '</div>'
    ].join(''),

    /* ---------------- 快捷键表格 ---------------- */
    shortcutTable: function () {
      var rows = HD.SHORTCUTS.map(function (s) {
        return '<tr><td class="sc-key">' + s.accel + '</td><td>' + s.label + '</td></tr>';
      }).join('');
      return '<table class="sc-table">' + rows + '</table>';
    }
  };

})(window);
