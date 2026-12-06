# -*- coding: utf-8 -*-
"""内容层：空白模板 + 常用元素库（HTML 版 content/elements.js 的 Python 移植）。

只放数据，不放逻辑。改元素库不需要动任何 UI 代码。
"""

from __future__ import annotations

from typing import Dict, List

#: 新建文件时的空白模板
BLANK_HTML = "\n".join([
    "<!DOCTYPE html>",
    '<html lang="zh-CN">',
    "<head>",
    '  <meta charset="utf-8">',
    "  <title>新页面</title>",
    "</head>",
    "<body>",
    "  <h1>新页面</h1>",
    "  <p>从这里开始编辑。</p>",
    "</body>",
    "</html>",
    "",
])

#: 常用元素库（「添加在内部 / 前方 / 后方」对话框的数据源）
#: group 分组 / tag 标签名 / label 显示名 / html 插入片段
ELEMENT_LIB: List[Dict[str, str]] = [
    {"group": "结构", "tag": "div", "label": "<div> 块容器", "html": '<div class="box">内容</div>'},
    {"group": "结构", "tag": "section", "label": "<section> 区块",
     "html": "<section>\n  <h2>小节标题</h2>\n  <p>正文</p>\n</section>"},
    {"group": "结构", "tag": "header", "label": "<header> 页头",
     "html": "<header>\n  <h1>站点标题</h1>\n</header>"},
    {"group": "结构", "tag": "footer", "label": "<footer> 页脚",
     "html": "<footer>\n  <p>© 2026</p>\n</footer>"},
    {"group": "结构", "tag": "nav", "label": "<nav> 导航",
     "html": '<nav>\n  <a href="#">首页</a>\n  <a href="#">关于</a>\n</nav>'},
    {"group": "结构", "tag": "main", "label": "<main> 主内容",
     "html": "<main>\n  <p>主内容区</p>\n</main>"},
    {"group": "结构", "tag": "article", "label": "<article> 独立内容",
     "html": "<article>\n  <h2>标题</h2>\n  <p>正文</p>\n</article>"},
    {"group": "结构", "tag": "aside", "label": "<aside> 侧栏",
     "html": "<aside>\n  <p>侧栏内容</p>\n</aside>"},

    {"group": "文本", "tag": "h1", "label": "<h1> 一级标题", "html": "<h1>一级标题</h1>"},
    {"group": "文本", "tag": "h2", "label": "<h2> 二级标题", "html": "<h2>二级标题</h2>"},
    {"group": "文本", "tag": "h3", "label": "<h3> 三级标题", "html": "<h3>三级标题</h3>"},
    {"group": "文本", "tag": "p", "label": "<p> 段落", "html": "<p>一段文字</p>"},
    {"group": "文本", "tag": "span", "label": "<span> 行内文本", "html": "<span>行内文本</span>"},
    {"group": "文本", "tag": "strong", "label": "<strong> 加粗", "html": "<strong>加粗文字</strong>"},
    {"group": "文本", "tag": "em", "label": "<em> 斜体", "html": "<em>斜体文字</em>"},
    {"group": "文本", "tag": "blockquote", "label": "<blockquote> 引用",
     "html": "<blockquote>引用内容</blockquote>"},
    {"group": "文本", "tag": "pre", "label": "<pre> 预格式", "html": "<pre>预格式文本</pre>"},
    {"group": "文本", "tag": "code", "label": "<code> 行内代码", "html": "<code>code</code>"},
    {"group": "文本", "tag": "br", "label": "<br> 换行", "html": "<br>"},
    {"group": "文本", "tag": "hr", "label": "<hr> 分隔线", "html": "<hr>"},

    {"group": "列表", "tag": "ul", "label": "<ul> 无序列表",
     "html": "<ul>\n  <li>项目一</li>\n  <li>项目二</li>\n</ul>"},
    {"group": "列表", "tag": "ol", "label": "<ol> 有序列表",
     "html": "<ol>\n  <li>第一步</li>\n  <li>第二步</li>\n</ol>"},
    {"group": "列表", "tag": "li", "label": "<li> 列表项", "html": "<li>项目</li>"},
    {"group": "列表", "tag": "dl", "label": "<dl> 描述列表",
     "html": "<dl>\n  <dt>术语</dt>\n  <dd>解释</dd>\n</dl>"},

    {"group": "链接 / 媒体", "tag": "a", "label": "<a> 超链接",
     "html": '<a href="https://example.com">超链接</a>'},
    {"group": "链接 / 媒体", "tag": "img", "label": "<img> 图片",
     "html": '<img src="" alt="图片说明">'},
    {"group": "链接 / 媒体", "tag": "video", "label": "<video> 视频",
     "html": '<video src="" controls></video>'},
    {"group": "链接 / 媒体", "tag": "audio", "label": "<audio> 音频",
     "html": '<audio src="" controls></audio>'},
    {"group": "链接 / 媒体", "tag": "canvas", "label": "<canvas> 画布",
     "html": '<canvas id="cv" width="300" height="150"></canvas>'},
    {"group": "链接 / 媒体", "tag": "iframe", "label": "<iframe> 内嵌页",
     "html": '<iframe src="" title="内嵌"></iframe>'},

    {"group": "表格", "tag": "table", "label": "<table> 表格",
     "html": ('<table border="1">\n  <thead>\n    <tr><th>列 A</th><th>列 B</th></tr>\n'
              '  </thead>\n  <tbody>\n    <tr><td>1</td><td>2</td></tr>\n  </tbody>\n</table>')},
    {"group": "表格", "tag": "tr", "label": "<tr> 行", "html": "<tr>\n  <td>单元格</td>\n</tr>"},
    {"group": "表格", "tag": "td", "label": "<td> 单元格", "html": "<td>单元格</td>"},
    {"group": "表格", "tag": "th", "label": "<th> 表头格", "html": "<th>表头</th>"},

    {"group": "表单", "tag": "form", "label": "<form> 表单",
     "html": ('<form action="#">\n  <label>姓名 <input type="text" name="name"></label>\n'
              '  <button type="submit">提交</button>\n</form>')},
    {"group": "表单", "tag": "input", "label": "<input> 输入框",
     "html": '<input type="text" placeholder="请输入">'},
    {"group": "表单", "tag": "textarea", "label": "<textarea> 多行文本",
     "html": '<textarea rows="4" placeholder="请输入"></textarea>'},
    {"group": "表单", "tag": "select", "label": "<select> 下拉框",
     "html": "<select>\n  <option>选项一</option>\n  <option>选项二</option>\n</select>"},
    {"group": "表单", "tag": "button", "label": "<button> 按钮",
     "html": '<button type="button">按钮</button>'},
    {"group": "表单", "tag": "label", "label": "<label> 标签", "html": "<label>标签</label>"},
    {"group": "表单", "tag": "fieldset", "label": "<fieldset> 分组",
     "html": ("<fieldset>\n  <legend>分组名</legend>\n  <input type=\"text\">\n</fieldset>")},

    {"group": "代码 / 样式", "tag": "style", "label": "<style> 内联样式",
     "html": "<style>\n  .box { color: #333; }\n</style>"},
    {"group": "代码 / 样式", "tag": "script", "label": "<script> 脚本",
     "html": '<script>\n  console.log("hello");\n</script>'},
    {"group": "代码 / 样式", "tag": "link", "label": "<link> 外链样式",
     "html": '<link rel="stylesheet" href="style.css">'},
    {"group": "代码 / 样式", "tag": "meta", "label": "<meta> 元信息",
     "html": '<meta name="description" content="">'},
]


def by_group() -> Dict[str, List[Dict[str, str]]]:
    """按 group 分组返回，供对话框渲染（保持插入顺序）。"""
    out: Dict[str, List[Dict[str, str]]] = {}
    for it in ELEMENT_LIB:
        out.setdefault(it["group"], []).append(it)
    return out
