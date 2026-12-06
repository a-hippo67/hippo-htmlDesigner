/* ==========================================================================
   attrview.js — 属性视图：配色、来源短标、合并规则、渲染，**唯一一处**。

   ## 为什么会有「同一个 display 出现两次」

   因为那本来就是两样东西，浏览器也是分开看的：

     · **标签属性（attr）**：元素标签上直接写的。`display="none"` 写在这儿
       **不生效** —— 浏览器不把 HTML 属性当 CSS 用，它只是一份惰性数据
       （除非脚本自己 getAttribute('display') 去读）。
     · **CSS 声明**：浏览器真正拿来渲染的那份。内联(inline) > #id 规则 >
       .class 规则 > 标签选择器(tag)，同名按这个优先级**只留一条**。

   ## 按浏览器规则显示

   `合并后一个名字只出现一行`，留下的是**浏览器实际会用的那个值**：

     · 名字只出现在标签上（onclick / href …）→ 原样显示，来源「标签」
     · 名字只出现在 CSS 里 → 显示 CSS 值 + 来源色
     · 两边都有（display="none" vs .btn{display:block}）→ 显示 CSS 那条，
       标签上那条降级成行尾小字「标签上另有 display="none"（浏览器忽略）」

   悬浮提示、元素树 AE、格子 AE、属性面板都从这里取配色与渲染 ——
   别在各自的地方再调一遍色。
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD;

  /* 来源 → 行首色（面板是浅底，取中等亮度） */
  var SRC_COLOR = {
    attr: '#2f6fed',      // 标签属性
    inline: '#b26a00',    // 内联 style
    id: '#8b3fd0',        // #id 规则
    class: '#0f8a5f',     // .class 规则
    tag: '#5b6b7f'        // 标签选择器规则
  };

  /* 悬浮提示是深色气泡，同一套来源要亮一档 */
  var SRC_COLOR_TIP = {
    attr: '#8fb6ff',
    inline: '#ffd479',
    id: '#c9a2ff',
    class: '#9ae6b4',
    tag: '#9fb3c8'
  };

  /* 来源 → 短标（跟在值后面） */
  var SRC_TAG = {
    attr: '标签',
    inline: '内联',
    id: '#id',
    class: '.class',
    tag: '标签选择器'
  };

  var VALUE_COLOR = '#8a5a00';
  var NOTE_COLOR = '#8a94a3';
  var TAG_COLOR = '#98a3b3';

  /* CSS 命名空间的层叠优先级（和 doc.js 的 collectProps 一致） */
  var CSS_RANK = { inline: 4, id: 3, class: 2, tag: 1 };

  /** 合并后的一行：一个名字只有一行。 */
  function Row(name, value, src, shadow) {
    this.name = name;
    this.value = value;
    this.src = src;
    this.shadow = shadow || '';   // 被 CSS 顶掉的标签属性原值（空 = 没有）
  }

  /**
   * 把「标签属性 + CSS 声明」合成一张表：**一个名字只留一行**。
   *
   * 留下的是浏览器真正会用的值（CSS 优先 —— 它不把 HTML 属性当样式用）；
   * 被顶掉的标签属性收进 `row.shadow`，渲染时降级成行尾小字。
   * 顺序：先按标签上的书写顺序，再补上只在 CSS 里出现的。
   */
  function merge(props) {
    var rows = (props || []).filter(function (r) { return r && r.length >= 3; });

    var css = {};
    rows.forEach(function (r) {
      var name = r[0], value = r[1], src = r[2];
      if (src === 'attr') return;
      var cur = css[name];
      if (!cur || (CSS_RANK[src] || 0) > (CSS_RANK[cur[1]] || 0)) css[name] = [value, src];
    });

    var out = [];
    var used = {};
    rows.forEach(function (r) {
      var name = r[0], value = r[1], src = r[2];
      if (src !== 'attr') return;
      var hit = css[name];
      if (!hit) out.push(new Row(name, value, 'attr'));
      else out.push(new Row(name, hit[0], hit[1], value));
      used[name] = true;
    });
    rows.forEach(function (r) {
      var name = r[0], value = r[1], src = r[2];
      if (src === 'attr' || used[name]) return;
      used[name] = true;
      out.push(new Row(name, value, src));
    });
    return out;
  }

  /** 拆成（标签属性, CSS 声明）两组，各自保持原顺序。（少数地方还要分栏） */
  function split(props) {
    var attrs = [], css = [];
    (props || []).forEach(function (r) {
      if (!r || r.length < 3) return;
      (r[2] === 'attr' ? attrs : css).push([r[0], r[1], r[2]]);
    });
    return { attrs: attrs, css: css };
  }

  function pal(palette) { return palette || SRC_COLOR; }

  /**
   * 一行 → HTML 字符串（**一个名字一行**）。
   *
   * 值走 `HD.encodeValue`：换行 / 制表写成 \n \t，一行显示得下，也和「编辑属性」
   * 里看到的一模一样（那边是单行输入框，本来就只能是这种写法）。
   */
  function rowHtml(row, o) {
    o = o || {};
    var p = pal(o.palette);
    var q = o.quotes !== false;
    var valueColor = o.valueColor || VALUE_COLOR;
    var noteColor = o.noteColor || NOTE_COLOR;
    var tagColor = o.tagColor || TAG_COLOR;
    var valueMax = o.valueMax == null ? 120 : o.valueMax;

    var val = HD.esc(HD.encodeValue(String(row.value).slice(0, valueMax)));
    if (q) val = '&quot;' + val + '&quot;';
    var html = '<span class="av-k" style="color:'
      + (p[row.src] || '#5b6b7f') + '">' + HD.esc(row.name) + '</span>'
      + '<span class="av-eq">=</span>'
      + '<span class="av-v" style="color:' + valueColor + '">' + val + '</span>'
      + '<span class="av-src" style="color:' + tagColor + '">['
      + HD.esc(SRC_TAG[row.src] || row.src) + ']</span>';

    if (row.shadow) {
      html += '<span class="av-note" style="color:' + noteColor + '">（标签上另有 '
        + HD.esc(row.name) + '=&quot;'
        + HD.esc(HD.encodeValue(String(row.shadow).slice(0, 60))) + '&quot;，浏览器忽略）</span>';
    }
    return '<div class="av-row" data-name="' + HD.esc(row.name) + '" data-src="'
      + HD.esc(row.src) + '">' + html + '</div>';
  }

  /**
   * 渲染成一段 HTML：**一个名字一行**。
   *
   * `maxRows` 全局限条数；`maxAttr` / `maxCss` 是旧的按组限条数（保留兼容）。
   */
  function rowsHtml(props, o) {
    o = o || {};
    var rows = merge(props);
    if (o.maxAttr != null || o.maxCss != null) {
      var kept = [], na = 0, nc = 0;
      rows.forEach(function (r) {
        if (r.src === 'attr') {
          na += 1;
          if (o.maxAttr != null && na > o.maxAttr) return;
        } else {
          nc += 1;
          if (o.maxCss != null && nc > o.maxCss) return;
        }
        kept.push(r);
      });
      rows = kept;
    }
    if (o.maxRows != null) rows = rows.slice(0, o.maxRows);
    return rows.map(function (r) { return rowHtml(r, o); }).join('');
  }

  /** 一行图例：哪种颜色 = 哪种来源（AE 顶部用）。 */
  function legendHtml(palette, tagColor) {
    var p = pal(palette);
    var parts = ['attr', 'inline', 'id', 'class', 'tag'].map(function (src) {
      return '<span style="color:' + (p[src] || '#5b6b7f') + '">'
        + HD.esc(SRC_TAG[src]) + '</span>';
    });
    return '<div class="av-legend"><span style="color:'
      + (tagColor || TAG_COLOR) + '">来源：</span>' + parts.join(' · ') + '</div>';
  }

  /** 纯文本摘要，给 toast / SBF 行标题用。 */
  function summary(props) {
    var rows = merge(props);
    if (!rows.length) return '没有属性';
    return rows.slice(0, 4).map(function (r) { return r.name + '=' + r.value; }).join('、');
  }

  /** 合并后的 (名字, 值, 来源) 列表 —— 测试与非富文本场合用。 */
  function plainRows(props) {
    return merge(props).map(function (r) { return [r.name, r.value, r.src]; });
  }

  HD.attrview = {
    SRC_COLOR: SRC_COLOR,
    SRC_COLOR_TIP: SRC_COLOR_TIP,
    SRC_TAG: SRC_TAG,
    VALUE_COLOR: VALUE_COLOR,
    NOTE_COLOR: NOTE_COLOR,
    CSS_RANK: CSS_RANK,
    Row: Row,
    merge: merge,
    split: split,
    rowHtml: rowHtml,
    rowsHtml: rowsHtml,
    legendHtml: legendHtml,
    summary: summary,
    plainRows: plainRows
  };

})(window);
