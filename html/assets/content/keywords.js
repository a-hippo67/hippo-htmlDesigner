/* ==========================================================================
   content/keywords.js — 内容层：关键词库的编译与检索
   把 kw-html.js / kw-css.js / kw-js.js 里的紧凑行编译成词条对象：

     { k, desc, ins, cat, lang, vals[], params, ret, kind }

   · k      词条名 / 函数签名
   · desc   一句话释义
   · ins    插入模板，$ 表示插入后光标落点
   · vals   取值列表（CSS 属性）
   · params 参数规范（JS）/ 关键属性（HTML 元素）
   · ret    返回值或备注

   本文件只做数据变换与检索，不碰 DOM、不依赖 js/ 里的任何对象。
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD || (global.HD = {});

  /* ------------------------------------------------------------------ */
  /* 编译                                                                */
  /* ------------------------------------------------------------------ */

  /** 空元素：插入模板不带闭合标签 */
  var VOID_TAGS = ('area base br col embed hr img input link meta param source track wbr ' +
    'command keygen menuitem').split(' ');

  function isCategory(line) { return line.charAt(0) === '#' && line.indexOf('|') < 0; }

  /** 把 $ 插到第一个括号里（"arr.map(cb)" → "arr.map($cb)"） */
  function caretInParens(sig) {
    var i = sig.indexOf('(');
    if (i < 0) return sig;
    return sig.slice(0, i + 1) + '$' + sig.slice(i + 1);
  }

  /** 多个写法并列时只取第一个（"el.children / childNodes" → "el.children"） */
  function firstVariant(k) {
    return String(k).split(' / ')[0].trim();
  }

  /** 含中文的是「概念词条」，不能直接当代码插入 */
  function hasCJK(s) { return /[\u4e00-\u9fff]/.test(String(s)); }

  /** 模板整条就是中文词条名 —— 这种模板插进去是废的 */
  function isRawCJK(s) { return /^\s*[\u4e00-\u9fff]/.test(String(s)); }

  /** CSS：属性名取第一个（"width / height" → "width"），并判断是不是纯属性名 */
  function cssFirstProp(name) {
    return String(name).split('/')[0].trim();
  }

  /** 取第一个取值：逗号分隔时只取首段，括号没配平就当没有（如 repeat(3, 1fr)） */
  function firstValue(rawValues) {
    var seg = String(rawValues || '').split(',')[0].trim();
    var open = (seg.match(/\(/g) || []).length, close = (seg.match(/\)/g) || []).length;
    return open === close ? seg : '';
  }

  function compileHtml(raw) {
    var out = [], cat = '';
    raw.forEach(function (line) {
      if (isCategory(line)) { cat = line.slice(1); return; }
      var f = line.split('|');
      var kind = (f[0] || '').trim();
      if (kind === 'E') {
        var tag = f[1], desc = f[2] || '', attrs = f[3] || '', tpl = f[4];
        var isVoid = VOID_TAGS.indexOf(tag) >= 0;
        var auto = isVoid ? '<' + tag + '>' : '<' + tag + '>$</' + tag + '>';
        out.push({
          lang: 'html', kind: 'el', k: '<' + tag + '>', tag: tag, desc: desc,
          params: attrs.replace(/,/g, '、'),
          ins: tpl ? tpl : auto,
          cat: cat
        });
      } else if (kind === 'A') {
        var name = f[1] || '', bool = false;
        if (name.charAt(0) === '!') { bool = true; name = name.slice(1); }
        // f[3] 是示例（形如 ` id="$myId"`），它本身就是插入模板：光标落在引号里，直接敲值
        out.push({
          lang: 'html', kind: 'attr', k: name + ' 属性', attr: name, bool: bool,
          desc: f[2] || '', params: bool ? '布尔属性（写上即生效）' : (f[3] || ''),
          ins: f[3] ? f[3] : (bool ? ' ' + name : ' ' + name + '="$"'),
          cat: cat
        });
      }
    });
    return out;
  }

  function compileCss(raw) {
    var out = [], cat = '';
    raw.forEach(function (line) {
      if (isCategory(line)) { cat = line.slice(1); return; }
      var f = line.split('|');
      var name = (f[0] || '').trim();
      if (!name) return;
      var rawVals = f[2] || '';
      var vals = rawVals.split(',').map(function (s) { return s.trim(); })
        .filter(function (s) { return s && s !== '—'; });
      var ins;
      if (f[3]) {
        ins = f[3];
      } else {
        var first = cssFirstProp(name);
        if (/^[a-zA-Z-]+$/.test(first)) {
          // 光标落在取值开头：`color: $#333;` —— 直接敲就把示例值替换掉
          ins = first + ': $' + firstValue(rawVals) + ';';
        } else {
          ins = caretInParens(name);
        }
      }
      out.push({
        lang: 'css', kind: vals.length ? 'prop' : 'syntax',
        k: name, desc: f[1] || '', vals: vals, ins: ins, cat: cat
      });
    });
    return out;
  }

  function compileJs(raw) {
    var out = [], cat = '';
    raw.forEach(function (line) {
      if (isCategory(line)) { cat = line.slice(1); return; }
      var f = line.split('|');
      var k = (f[0] || '').trim();
      if (!k) return;
      var ins, params = '', ret = '';
      if (f.length >= 5 && f[4]) { params = f[2] || ''; ret = f[3] || ''; ins = f[4]; }
      else if (f.length === 4) { params = f[2] || ''; ret = f[3] || ''; ins = caretInParens(firstVariant(k)); }
      else { ins = f[2] || caretInParens(firstVariant(k)); }
      // 推导出来只是个裸名字、而第三段本身就是一句可用代码（如 `new FormData(form)`）→ 用它
      if (!/[()[\]'"]/.test(ins) && /\(/.test(params) && !/^[\w$.[\]]+\s*\??:/.test(params)) ins = params;
      if (hasCJK(ins) && isRawCJK(ins)) ins = caretInParens(firstVariant(k));   // 概念词条兜底，别把中文当代码插
      out.push({
        lang: 'js', kind: k.indexOf('(') >= 0 ? 'api' : 'syntax',
        k: k, desc: f[1] || '', params: params, ret: ret, ins: ins, cat: cat
      });
    });
    return out;
  }

  /* ------------------------------------------------------------------ */
  /* 组装                                                                */
  /* ------------------------------------------------------------------ */
  var RAW = HD.KW_RAW || {};
  var KEYWORDS = {
    html: compileHtml(RAW.html || []),
    css: compileCss(RAW.css || []),
    js: compileJs(RAW.js || [])
  };

  /** 分类顺序表：面板按它分组显示 */
  HD.KW_CATS = {
    html: uniqueCats(KEYWORDS.html),
    css: uniqueCats(KEYWORDS.css),
    js: uniqueCats(KEYWORDS.js)
  };

  function uniqueCats(list) {
    var seen = {}, out = [];
    list.forEach(function (it) {
      if (!it.cat || seen[it.cat]) return;
      seen[it.cat] = 1;
      out.push(it.cat);
    });
    return out;
  }

  HD.KEYWORDS = KEYWORDS;

  /* ------------------------------------------------------------------ */
  /* 检索                                                                */
  /* ------------------------------------------------------------------ */
  HD.LANG_LABEL = { html: 'HTML', css: 'CSS', js: 'JS' };

  /** 一条词条的全文（用于匹配） */
  function haystack(it) {
    return (it.k + ' ' + it.desc + ' ' + (it.params || '') + ' ' +
      (it.ret || '') + ' ' + (it.vals && it.vals.length ? it.vals.join(' ') : ''))
      .toLowerCase();
  }

  /**
   * 搜索：词条名 + 释义 + 参数 + 取值都参与匹配。
   * 排序：以词条名开头的排前面，再看出现位置。
   */
  HD.searchKeywords = function (lang, q) {
    var list = KEYWORDS[lang] || [];
    q = String(q == null ? '' : q).trim().toLowerCase();
    if (!q) return list;
    var hits = [];
    list.forEach(function (it, i) {
      var k = it.k.toLowerCase();
      var at = k.indexOf(q);
      var inBody = haystack(it).indexOf(q);
      if (at < 0 && inBody < 0) return;
      hits.push({ it: it, score: (at === 0 ? 0 : at > 0 ? 1 : 2) * 1000 + i });
    });
    hits.sort(function (a, b) { return a.score - b.score; });
    return hits.map(function (h) { return h.it; });
  };

  /** 取某语言的分类分层数据：[{ cat, items: [] }] */
  HD.keywordsByCat = function (lang) {
    var list = KEYWORDS[lang] || [];
    var order = HD.KW_CATS[lang] || [];
    var map = {};
    list.forEach(function (it) { (map[it.cat] = map[it.cat] || []).push(it); });
    return order.filter(function (c) { return map[c]; })
      .map(function (c) { return { cat: c, items: map[c] }; });
  };

  /** 词条详情（给「右键查看说明」用）：纯数据，不带 DOM */
  HD.kwDetail = function (it) {
    return {
      title: it.k,
      lines: [
        { label: '释义', value: it.desc },
        it.params ? { label: it.lang === 'js' ? '参数' : '关键属性', value: it.params } : null,
        it.ret ? { label: it.lang === 'js' ? '返回值' : '取值', value: it.ret } : null,
        it.vals && it.vals.length ? { label: '常用取值', value: it.vals.join(' · ') } : null,
        { label: '分类', value: it.cat }
      ].filter(Boolean),
      code: it.ins.replace('$', '')
    };
  };

  /** 统计（面板顶部的「N 条」） */
  HD.kwCount = function (lang) { return (KEYWORDS[lang] || []).length; };

  /* ------------------------------------------------------------------ */
  /* 自检：找出「插入模板没推导对」的可疑词条（开发与回归测试用）           */
  /* ------------------------------------------------------------------ */
  /** 自检：找出一看就有问题的词条（开发与回归测试用） */
  HD.kwAudit = function () {
    var bad = [];
    ['html', 'css', 'js'].forEach(function (lang) {
      (KEYWORDS[lang] || []).forEach(function (it) {
        var ins = String(it.ins == null ? '' : it.ins);
        if (!it.k || !it.desc) bad.push(lang + ' 缺字段: ' + it.k);
        else if (!ins.trim()) bad.push(lang + ' 空模板: ' + it.k);
        else if (isRawCJK(ins)) bad.push(lang + ' 模板未定制: ' + it.k);
      });
    });
    return bad;
  };

})(window);
