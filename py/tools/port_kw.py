# -*- coding: utf-8 -*-
"""把 HTML 版的词条数据（assets/content/kw-*.js）转成 Python 模块。

1006 条词条没人手抄。这个脚本解析 JS 里的数组字面量（只认单引号字符串 +
转义 + 块注释，够用了），解码出真实字符串，再用 JSON 编码回写 —— JSON 的
字符串字面量在 Python 里同样合法，省得自己拼转义。

跑法：
  <venv>\\Scripts\\python.exe tools/port_kw.py
"""

import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
SRC = os.path.join(os.path.dirname(PY_ROOT), "code=html", "assets", "content")
DST = os.path.join(PY_ROOT, "designer", "content")

MAP = [
    ("kw-html.js", "html", "KW_RAW_HTML", "HTML 词条数据", "kw_html.py"),
    ("kw-css.js", "css", "KW_RAW_CSS", "CSS 词条数据", "kw_css.py"),
    ("kw-js.js", "js", "KW_RAW_JS", "JS 词条数据", "kw_js.py"),
]


def slice_array(text, name):
    """取出 HD.KW_RAW.<name> = [ ... ]; 中间那段。"""
    key = "HD.KW_RAW.%s = [" % name
    i = text.index(key) + len(key) - 1
    depth = 0
    in_s = False
    esc = False
    for j in range(i, len(text)):
        c = text[j]
        if in_s:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == "'":
                in_s = False
            continue
        if c == "'":
            in_s = True
        elif c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                return text[i + 1:j]
    raise ValueError("没找到数组结尾: %s" % name)


def decode_js_string(lit):
    """把 '...' 形式的 JS 字符串字面量解成真实字符串。

    JS 的 \\n \\t \\' \\" \\\\ \\uXXXX 与 JSON 基本一致，唯独 \\' 在 JSON 里非法；
    这里先换成 \\u0027 再交给 json 解。
    """
    assert lit[0] == "'" and lit[-1] == "'", lit[:40]
    body = lit[1:-1]
    body = body.replace("\\'", "\\u0027")
    # JS 里裸的 \/ 或非法转义很少见，这里按 JSON 严格解
    return json.loads('"' + body.replace('"', '\\"') + '"')


def split_items(chunk):
    """按顶层逗号切分数组元素，跳过块注释。"""
    out = []
    buf = []
    in_s = False
    esc = False
    i = 0
    n = len(chunk)
    while i < n:
        c = chunk[i]
        if in_s:
            buf.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == "'":
                in_s = False
            i += 1
            continue
        if c == "'":
            in_s = True
            buf.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and chunk[i + 1] == "*":
            j = chunk.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == "/" and i + 1 < n and chunk[i + 1] == "/":
            j = chunk.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if c == ",":
            out.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(c)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        out.append(tail)
    return [x for x in out if x]


def main():
    os.makedirs(DST, exist_ok=True)
    total = 0
    report = []
    for fname, arr_name, const, title, out_name in MAP:
        path = os.path.join(SRC, fname)
        with io.open(path, encoding="utf-8") as fh:
            text = fh.read()
        items = split_items(slice_array(text, arr_name))
        lines = [decode_js_string(x) for x in items]
        total += len(lines)

        out = [
            "# -*- coding: utf-8 -*-",
            '"""内容层：%s。' % title,
            "",
            "本文件由 tools/port_kw.py 从 HTML 版的 assets/content/%s 自动转换，" % fname,
            "格式与语义完全一致（紧凑行格式，解析规则见 keywords.py）：",
            "",
            '    "#分类名"    → 切换当前分类',
            '    数据行        → 用 | 分段的具体词条',
            "",
            "改词条只改这里，不要碰 keywords.py / 面板代码。",
            '"""',
            "",
            "%s = (" % const,
        ]
        for ln in lines:
            out.append("    %s," % json.dumps(ln, ensure_ascii=False))
        out.append(")")
        out.append("")
        with io.open(os.path.join(DST, out_name),
                     "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(out))
        report.append("%-12s -> %-12s %d 行" % (fname, out_name, len(lines)))

    print("\n".join(report))
    print("合计 %d 行数据" % total)


if __name__ == "__main__":
    sys.exit(main())
