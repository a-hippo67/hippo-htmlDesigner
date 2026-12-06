# htmlDesigner（Python 版）

用 **Python + PySide6（QtWebEngine / Chromium 140）** 重写的 HTML 可视化编辑器。
对应 `../code=html/` 里的 HTML 版，功能一致；HTML 版做不到的两件事，这里是真做到了：

1. **「保存」是真的写回磁盘**（Ctrl+S / 另存为，编码识别 + 原地覆盖）
2. **细节编辑里能只改选中那一段字**（一格文字里，加粗 / 字号 / 颜色只作用于选区）

需求原文见 `../code=html/docs/index.md`；本目录是 Python 版的实现。

---

## 跑起来

```bat
:: 推荐：直接跑根目录的 main.py（双击 / 命令行 / 别的目录都行）
python main.py

:: 等价写法
C:\Users\29328\.workbuddy\binaries\python\envs\default\Scripts\python.exe -m designer.main

:: 或者带一个文件起来
python main.py samples\demo.html

:: 无头调试 / CI
python main.py --offscreen
```

`main.py` 只干一件事：把工程根塞进 `sys.path`，再交给 `designer.main.main()`。
所以从哪个目录调它都不会踩 `No module named 'designer'`（T49 用子进程真跑过一遍）。

没有 PySide6 就先装：`pip install PySide6`（只用这一外部依赖）。

## 打包成 exe（独立运行版）

```bat
:: 在 code=py\packaging 下（需要 PyInstaller：pip install pyinstaller）
C:\Users\29328\.workbuddy\binaries\python\envs\default\Scripts\python.exe build.py
```

产物：`designer\code=final\designer.exe` + 同级 `_internal\`（约 554MB，
**两者必须待在一起**）。打完必须验货：

```bat
code=final\designer.exe --selfcheck 报告.json
:: 退出码 0 = 全过；JSON 里是逐项结论（样式表 / 画布资产 / 开文档 / 渲染就绪）
```

打包要点（每条都真踩过）：

- 资源定位只走 `designer/resources.py`（源码 / `sys._MEIPASS` 两态都对）；
  别处**不许**自己 `os.path.dirname(__file__)` 拼 —— 打包后纯 Python 模块
  冻进 PYZ，`__file__` 指的路径上没有真文件，样式表和画布页会静默 404。
- 打包后 PySide6 也冻进了 PYZ，Qt 找不到 QtWebEngineProcess.exe（报
  "could not find Qt WebEngine Process"）→ `boot._locate_webengine()` 在
  QApplication 之前把 `QTWEBENGINEPROCESS_PATH` / `QTWEBENGINE_RESOURCES_PATH` /
  `QTWEBENGINE_LOCALES_PATH` 指到解包目录的 `PySide6/`；源码运行它什么都不做。
- `build.py` 的 work / dist / parked 目录每次都挑**不存在的新目录**，绝不复用：
  PyInstaller `--noconfirm` 清理几千个旧文件会撞本机沙箱的「批量删除确认」，
  直接中断打包。旧产物也是**挪走**（同盘 rename）不是删除，留底在
  `packaging/build/parked-<n>/`，清磁盘时手动删。
- 自检入口 `--selfcheck` 在 `designer/selfcheck.py`：offscreen 起完整主窗口、
  开临时文档、等 docReady（scheme + canvas.js + QWebChannel 全链路），
  结论只走「落盘 JSON + 退出码」—— 窗口版 exe 没有 stdout。

## 验收：跑测试

```bat
python tests\regression.py     :: 全量回归，T00~T69 + 收尾，501 项，必须全绿
python tests\t_canvas.py       :: 画布层自检，17 项
python tests\smoke_shell.py    :: 外壳冒烟，48 项
python tests\spike_engine.py   :: 引擎能力探针（最先跑的那个，9 项）
```

四套全部通过、退出码 0（2026-10-01 实测）。**留红就是没做完。**

回归的收尾还有一条 **FINAL0**：全程装着 `sys.excepthook` 攒 Qt 槽 / 虚函数里
跑出来的 Python 异常，最后一口气管它们为 0 —— 以前那串
`Error calling Python override of QPlainTextEdit::keyPressEvent` 就是这么漏进控制台的，
单个 check 全绿根本发现不了。

出一张界面截图：

```bat
python tools\shot.py                            :: → docs\screenshot.png（细节编辑）
python tools\shot.py samples\demo.html docs\shot-code.png code   :: 代码面板（下半屏手册 + 候选）
python tools\shot.py samples\demo.html docs\shot-shortcuts.png shortcuts  :: 快捷键设置对话框
python tools\shot.py samples\demo.html docs\shot-keys.png keys            :: 按键写法说明（全量按键表）
```

---

## 能干什么（对齐 HTML 版 + Python 加成）

| 模块 | 内容 |
| --- | --- |
| 页头五菜单 | 文件 / 编辑 / 常规代码 / 帮助 / **SBF**，加速键统一来自 `content/helptext.py`，菜单文字里的提示与帮助表**同源** |
| **快捷键记号** | 一处定义、处处认（`content/keys.py`）：一个符号 = 一个修饰键 —— `^`=Ctrl `+`=Shift `!`=Alt `#`=Win，`|` 是多备用键的分隔符（**逗号是普通键**，不切分）；普通键（小写字母 / 数字 / 单个符号）直接写；**具名键**用「大写开头 + 小写」写并**最长匹配** —— `Enter` `Esc` `Tab` `Space` `Bksp` `Ins` `Del` `Home` `End` `PgUp` `PgDn` `Up` `Down` `Left` `Right`、`F1`…`F24`、小键盘 `N0`…`N9` / `Nplus` `Nminus` `Ntimes` `Ndivide` `Nenter`、左右修饰键 `Lctrl` `Rctrl` `Lshift` `Rshift` `Lalt` `Ralt` `Lwin` `Rwin`、多媒体 `Mute` `VolUp` `Play` …。`^ ! # + |` 这五个「上符号」要表示本体得连 Shift 写：`+6 +1 +3 += +\`。具名键后还能接一个键表组合（`Enterr` = Enter+r，Qt 装不上、设置里会标红）。老写法（`Ctrl+Shift+Alt+H` / `Ctrl+Num+1` / `Meta+F11` / Qt 的 `PgDown` `Backspace`）也照收 |
| **命令总线** | `designer/commands.py`：命令 = 名字 + 记号 + 回调，`translate()` 把按键翻成命令名、`run()` 执行 —— 界面只管「这是什么键」，不管「谁来干」。撞键检测（同一层两个命令抢一个键 = 两个都不触发）、运行时 `bind()` 改键、`install()` 是唯一安装点。装键用 `QKeyCombination` 直拼（`CapsLock` / 小键盘 / 媒体键这些 Qt 文本认不出的也能装） |
| **快捷键设置** | 常规代码 › **快捷键设置…**（`Ctrl+Alt+K`）：一张表改掉所有窗口命令 + 4 个导航方向 + SBF 内专用键；顶部「按键写法说明…」弹出全量按键总表。写法认不出 / 装不上 / 撞键 → 那格标红、确定按不下去；「恢复初始设置」整表（含导航键）退回默认；确定后**立刻生效**（总线 / 菜单加速键 / 配置三处同源），不用重启。配置只存「与默认的差值」。**没有单独的导航方案了**（2026-10-01 删掉）—— 导航键就是表里最后那四行「元素导航」，想换 Alt+U/D/L/R 或单字母 U/D/L/R 直接改那四行；「常规代码 › 恢复默认快捷键」一键复位 |
| **SBF 内专用键** | 某个 SBF 可以有只在它里面管用的键：表里加一行 `sbfkey.<组>.<动作>`、控件建的时候用 `LocalKeys` 装在自己身上（`WidgetWithChildren` 作用域）。现在 `RICH` 组 = `^b/^i/^u/^d`（加粗/斜体/下划线/删除线），装给格内编辑、格子文本 SBF、编辑文本面板三处共用；用户能改、帮助表查得到 |
| **SBF 下格区** | 右栏面板下半部拉出的功能格（侧块功能）。可同时开着**任意多个**、同时**显示最多 2 个**（一个占满 / 两个上下各半）。**目标 ≠ 发起者，两件事彻底分家**（2026-10-01 二次修订）：`key` 是**目标** —— 动作（显示 / 记录 / 关闭）只落在它身上；`origin` 是**发起者** —— 只决定摆位，由调用方**显式**声明，总管**不再**从当前焦点反推（那会让外部命令被误记成某个 SBF 发的）。显示方式：外部（主编辑器 / 工具篮 / 快捷键 / 菜单勾选）= **覆盖**，SBF 内互跳 = **双开**（来源在上、目标在下），被顶掉的那些只是**不可见**（还开着、内容不丢、不落盘关）；来源只记在 `opened_from` 上（菜单行尾的「来自 X」）。**每个 SBF 都带两个按钮**（下格区顶栏的管理条上、以及显示位里的块头）：`−` = 最小化（收进管理器，还开着）、`✕` = 彻底关闭（先落盘）。**快捷键 / 菜单要开某种 SBF 时由总管按 `sbf_fit` 挑能造它的面板**（必要时把面板换上来 / 建出来），不再只问前台面板 —— 前台造不出来就静悄悄什么都不开，就是「按了快捷键没反应」的根因 |
| **「SBF」菜单** | 页头最后一栏＝当前所有开着的 SBF 一览：`o  DE <h2> 论生活真美好…（细节编辑 · 来自 AE）  ✕` —— **勾选 = 覆盖显示位**（勾它 = 切到它；跨面板勾选自动切到那个面板）、取消勾 = 最小化、✕ = 彻底关闭（先落盘）。菜单顶行是 `(?)` 说明 + 类型码图例（DE 细节编辑 / AE 属性编辑 / TE 文本编辑）。要两个同屏用顶栏「双开」或 SBF 内互跳 |
| **格子文本编辑** | 细节网格里**右键格子**或 **Ctrl+E** → 下格区打开该格编辑器，**富文本 / 纯文本**两档（纯文本档写入时 `& < >` 自动转义）；「格子属性」速览与它互跳。注意：`Ctrl+E` 是从「编辑属性」手里让出来的 —— Qt 对同键的窗口级 + 局部级判**歧义**，两个都不触发，所以「编辑属性」改用 `Ctrl+Alt+E`（另有 `Ctrl+1`） |
| 多标签 | 拖动排序、右键刷新、悬浮显示元素数 / 历史条数 / 内存占用 |
| 画布 | 真 Chromium 渲染；悬浮放大 + 属性浮层；单击选中、再点进文本编辑；**页面脚本不执行**（iframe 沙箱，无 `allow-scripts`） |
| **属性来源（三色）** | 属性视图（悬浮气泡 / 元素树 AE / 格子 AE / 编辑属性）按**浏览器规则**合并：**一个名字只占一行**，留的是浏览器真正会用的那个值，颜色标来源（标签 / 内联 / `#id` / `.class` / 标签选择器）。标签上写的 `display="none"` 这类 HTML 属性浏览器**不当样式用** → 那一行显示 CSS 里的生效值，标签上那条降级成行尾小字「浏览器忽略」。（以前 `display` 会同时出现两次，就是因为把两个命名空间混成了一张表。）画布侧 `collectProps` 还负责剔除编辑器自己的高亮类与注入样式表（`.hd-sel` 的 `outline-*` 绝不许漏成「用户的样式」）。 |
| **值转义写法** | 属性 / 文本的值在**单行输入框**里写 `\n`（换行）、`\t`、`\"`、`\\`，写回时还原成真字符 —— 单行框本来编不出换行。存盘时 DOM 序列化会把属性值里的换行写成 `&#10;`（哨兵法，只碰真属性，`<style>` / `<script>` 里的换行不动），源码里不会出现「折行的属性」。`&` / `<` / `>` / `"` 由浏览器序列化负责，round-trip 一字不差（T69 逐条断言）。 |
| **设置代码** | 元素上已绑定的 `on*` 列出来（带 `✕` 解除）；下拉**自动选中第一个已绑事件**并把代码填进代码框 —— 元素上本来就有 `onclick="f("bt1");"` 时不用手点下拉才看得见。 |
| 右栏面板 | 属性 / 文本 / 元素树 / 编辑代码 / 样式表 / JS / 头标 / 预览 / 细节编辑 / 关键词库 / 帮助；每种面板各记一份宽度（20%~80%），✕ 一点就收（宽度和位置都会还回来） |
| 关键词库 | HTML 280 + CSS 341 + JS 385 = **1006 条**，49 个分类；代码面板**下半屏就是手册**（筛选框 + 词条表，默认摊开、可拖、可收），输入候选按 1~9 选词、右键看释义 |
| 代码候选 | HTML **只在 `<...>` 里弹**：标签名位置出元素、属性名位置出属性；正文 / 属性值 / 注释里一概不打扰（T51 逐条断言）。CSS / JS 还是老样子按当前词搜 |
| **候选三档** | 候选摆哪儿由工具条「提示：」选，**记住选择**（`suggestMode`）：<b>光标处</b>（原来那样，跟着光标弹、会盖代码）/ <b>底部</b>（显示在下半屏手册区，**不挡代码**；手册被收起会自动摊开但不抢焦点，点一下或按 1~9 都能插）/ <b>从不</b>（一条不弹，下半屏只留手册）。数字键的判据是「有没有候选」而不是「浮层可不可见」，所以底部档照样 1~9 插词。 |
| 历史栈 | 每份文档独立，撤销 / 重做 / 清空（清空只影响当前文件） |
| 细节编辑 | 表格摊成 Excel 式网格：框选、锚点、行列增删复制、合并 / 拆分（真 rowspan/colspan）、TSV 与 Excel 互通、填充、清空 |
| **格内富文本** | 双击进格，选中一段字再点加粗 → 只有那段变粗（T39/T40/T45）；**开关是看整个选区的**：全加粗再点 = 去粗、部分加粗再点 = 补齐，斜体 / 下划线 / 删除线同理（T56）；粘贴只收纯文本（T46） |
| **真保存** | Ctrl+S 写回磁盘，UTF-8 落盘并同步 charset 声明；GBK 文件读进来、UTF-8 写回去（T47） |
| 预览 | 独立 profile 的 WebEngine，**执行**页面脚本；和编辑区物理隔离 |

## 结构

```
designer/
  boot.py        启动前置（scheme 注册 / 渲染开关必须在 QApplication 之前；
                 _locate_webengine 给打包态指 QtWebEngine 内核三件套）
  flags.py       软渲染 / 离屏开关
  resources.py   资源定位唯一入口（源码 / PyInstaller 打包两态都对）
  selfcheck.py   --selfcheck 打包自检（offscreen 开文档等 docReady，JSON 报告）
  scheme.py      hdx:// 自定义 scheme + 处理器
  canvas.py      画布宿主：QWebChannel、同步取值、悬浮浮层、DOM 读写封装
  attrview.py    属性「三来源」的唯一渲染处（合并同名 / 配色 / 值的转义写法）
  model.py       Doc：文本与历史（html 是含 doctype 的完整文本，存盘直接用）
  shell.py       主窗口：菜单 / 标签 / 状态栏 / 命令分发 / 文件读写
  commands.py    命令总线：登记表 + translate(按键→命令) + run + bind(改键) +
                 conflicts(撞键) + install(唯一安装点) + LocalKeys(控件级局部键)
  tabs.py        标签栏
  panels/        右栏面板（basic / tree / code / head / preview / detail / help /
                 kwui / richtext —— richtext 是「格内编辑」与「编辑文本」共用的
                 富文本件：最小 HTML 序列化 + 局部格式化 + 编辑器 + 工具条）
                 sbf.py 是下格区（SBFHost：顶栏管理条每块 `标题 − ✕` / 双开 +
                 两个带块头的固定槽位；同文件里的 SBFManager 是全窗口唯一的
                 真相源 / 工厂 / 分发口 —— 目标 key 与发起者 origin 在它这儿
                 分家，覆盖还是双开由它按发起者判）
  content/       纯数据层：关键词、元素库、帮助文案、快捷键表 —— 不 import 任何 UI
                 （测试强制）；keys.py 是**快捷键记号的唯一翻译处**
  assets/        canvas.js / canvas.html / app.qss
tests/           四套自检
tools/           port_kw.py（关键词数据移植）、shot.py（截图）
packaging/       designer.spec + build.py（一键打包 → code=final，见「打包成 exe」节）
samples/         demo.html（拿它试手）
```

两条不变的纪律（从 HTML 版继承）：

- **谁改了文档只有一条路**：面板改 DOM → `commit_dom()` → 序列化 → 进历史
- **内容层不反向依赖逻辑层**：`designer/content/` 里不许出现 Qt，回归 T24/T48 静态检查

再加两条（2026-10-01 快捷键改造时立的）：

- **快捷键只有一个真相源**：默认表在 `content/helptext.py:DEFAULT_SHORTCUTS`，
  记号解析在 `content/keys.py`，运行时登记在 `commands.py:CommandBus`。
  别在别处写死 `"Ctrl+B"` 这种字面量 —— 加一条命令 = 默认表加一行。
- **要按键就得有命令**：菜单项 / 快捷键 / SBF 菜单里的动作都走 `cmd("xxx")`，
  界面只负责「哪个键 = 哪条命令」。这样改键、撞键检测、帮助表、设置对话框
  才全都自动跟上。

---

## 移植时踩到的坑（都已在代码里注释）

这些不是抄来的，是跑出来的：

1. **JS 发起的槽里不能同步取 JS 值**。渲染进程正卡在「回调到 Python」这一步，
   `runJavaScript` 的返回值回不来 → `describe()` 拿到空串，状态栏永远「未选中元素」。
   解法：`_defer()` 把收尾推到下一轮事件循环（`shell.py`）。
2. **QWebChannel 的 Signal 在 JS 侧只有 connect/disconnect**，JS 不能 emit。
   JS → Python 一律走 `@Slot`，槽里再转发内部的 `*Event` Signal。
3. **`QTextCharFormat.fontFamily()` 会段错误**（对没有显式字体的片段）。
   序列化格内富文本必须用 `hasProperty(P.FontFamilies)` 先判，字号同理要分
   `FontPixelSize` / `FontPointSize` 两条路（`panels/detail.py::_frag_to_html`）。
4. **关标签时 Doc 已经从标签栏摘掉了**，`doc_by_id` 是 None → iframe 漏卸载。
   用 `_mounted` 自己记 id，`unmount_id()` 按 id 卸（T14d 抓到的）。
5. **序列化结尾不能带换行**：`</html>` 之后的换行会被解析器塞进 `<body>`，
   每刷新一次多一个空行。现在 `serialize` 不带尾换行，`write_text` 落盘时补。
6. **面板重建后旧控件被 Qt 回收**，Python 还攥着引用 → 摸一下就
   `Internal C++ object already deleted`。统一用 `_alive()` 先问（shiboken6.isValid）。
7. **「转成表格」后 `tableWrite` 会把节点换掉**，拿旧节点算 path 是 null。
   要用 `tableWrite` 返回的新 path。
8. WebEngine 的 DLL 在解释器正常收尾时踩 loader lock 崩溃 → 一律 `os._exit()`
   保住退出码（`boot.exit_hard`）。
9. **`ev.text()` 对方向键是空串**，而 Python 里 `"" in "123456789"` 是 **True**
   （空串是任何串的子串）→ `int('')` 直接抛 ValueError。判数字必须先卡
   `len(text) == 1`（`panels/code.py::keyPressEvent`，T51j 抓的）。
10. **HTML 的候选语境要自己算**：光标在不在标签里、在标签名还是属性名位置。
    `code.py::html_context()` 一个函数说清楚，属性值（引号内）、`=` 之后、
    注释里都算「不该弹」。
11. **`QCompleter.setPopup(view)` 前别把 view 挂在旧 popup 下**——旧 popup 会被
    `deleteLater`，子控件跟着一起死，completer 手里就成了野指针，弹补全直接段错误。
    无父级建 view，再把引用挂到 completer 上（`panels/basic.py::attach_attr_completer`）。
12. **表格在自己发的 `itemChanged` 里重建面板**，`QScrollArea.setWidget` 会**同步
    delete** 旧表（Qt 6 不是 deleteLater），信号发完 Qt 回头摸它就
    `already deleted`。重建一律 `QTimer.singleShot(0, ...)` 推一轮
    （`panels/basic.py::refresh_later`）；值没变的提交干脆别重建。
13. **编辑态里 `insertRow` + `editItem` 会被 Qt 拒**（控制台一串
    `edit: editing failed`）—— 先把焦点收回表格让编辑器提交收工，再开新的；
    行内补全交给 delegate 的 `createEditor`，哪条路进编辑都装得上。
14. **同一按键的「窗口级 QAction 加速键」和「局部 QShortcut」= 歧义，两个都不触发**
    （`QAction::event: Ambiguous shortcut overload`）。网格里的 `Ctrl+E` 快速打开
    就是这么哑掉的：装了局部 QShortcut 看着挺对，真按键却什么都不发生。
    无头测试用 `QApplication.sendEvent` 直发 KeyPress 会**绕过快捷键表**（事件直达
    `keyPressEvent`），于是假绿 —— 快捷键相关的断言一律用 `QTest.keyClick`。
    现在 `Ctrl+E` 归网格，「编辑属性」让到 `Ctrl+Alt+E`；另加 T61u4 扫描
    「局部键 ∩ 全局键 = 空」防回归。
15. **`QPlainTextEdit.setPlainText` / `setHtml` 会把 modified 重置为 False** ——
    程序化设值后要手动 `setModified(True)`，否则「未修改不写回」的闸门把真改动吞了
    （真人敲字不受影响，只有测试和脚本会踩）。
16. **`shell.commit_dom` 别对某个面板硬编码 `panel.refresh()`** —— 绕过 busy /
    live_refresh 两道闸门，写一笔就把面板里开着的 SBF 连控件一起销毁。一律走
    `refresh_panel()`。
17. **面板切来切去会重建，`_host` 就换血了**；菜单 / 动作里要按 `owner_panel`
    现取活的 host（老的 `deleteLater` 还没走到，shiboken 仍说「活着」）。
    重建前面板自己把 SBF 落盘 + 记录，重建后 `sbf_rebuild` 按锚点用新控件
    open 回来（没交上来的由 `rebuild_end` 丢掉）。
18. **页面复用（不重建）这条路也得自己补标题**。`PanelHost` 命中缓存时只
    `setCurrentWidget`，而标题是在 `_rebuild()` 里写的 —— 于是「切回一个还热着的
    面板」会顶着上一个面板的标题（smoke 里「帮助节：about」顶着「预览」）。
    同理：复用判定的凭据必须是 `panel.root_widget()`（面板 build 的盒子），
    不是进栈的内层包装 —— 比错了就等于永远不复用，每次切都白重建（T66）。
19. **控件级快捷键靠「活动窗口 + 焦点链」匹配**。`WidgetWithChildrenShortcut` 的
    QShortcut 只有在自己是焦点控件（或其子孙）时才参与匹配；`focusWidget()`
    一旦是 None，按键就绕过快捷键表直接落进 `keyPressEvent`（表现为「按了
    Ctrl+Alt+B，选中的字被吃掉、插进来一个 b」）。无头测试里临时开过小窗口
    一定要把主窗口 `activateWindow()` 叫回来（T65n 踩过）。
20. **目标 ≠ 发起者，两件事必须彻底分家**（2026-10-01 二次修订）。以前总管会在
    `origin` 没给时从**当前焦点控件**反推发起者（`origin_from_focus()`）——
    一条外部命令（快捷键 / 主编辑器 / 工具栏）只要焦点恰好落在某个 SBF 里，
    就被当成「那个 SBF 发起的」；调用方报的 `origin` 也容易被读成「操作谁」。
    现在：`key` 是**目标**（动作只落在它身上，`_focus` 里有 assert 守着）、
    `origin` 是**发起者**（只影响摆位，谁发的由调用方显式声明，**没有自动
    猜测**）；`origin_from_focus()` 降级为只读查询。发起者记在 `opened_from`
    上（菜单行尾「来自 X」），`SBFManager.trace` 记 (命令, 目标, 发起者)。
    「快捷键开了没反应」还有一个根因：快捷打开以前直接问**前台面板**，
    前台造不出那种 SBF 就静悄悄什么也不开 —— 现在总管按 `sbf_fit` 挑能造的
    面板（必要时换面板 / 建页面，见 `SBFManager.quick_open`，T68a/d）。
21. **面板重建会顺手改显示位**。重建时面板会重新 `open` 自己的 SBF（那是
    「覆盖」语义），所以 `PanelHost._mount` 记的必须是**全窗口**显示位
    （`self.sbf.displayed()`，不是 `displayed(panel.name)`），重建完照实摆回来
    —— 否则「切个面板，前台 SBF 就换人了」。
22. **页面会过期**：细节编辑在「还没选中表格」时打开，建的是非表格页
    （`model=None`）；之后再选中表格，`_after_select` 里 `sync_from_doc` 会
    因 model 为空而早退，页面就一直停在「先选中一个表格」，顺带让 Ctrl+E /
    Ctrl+Alt+Q 全部失效。`_after_select` 对这种情况走 `refresh_panel()`
    重建（T68k/l）。
23. **属性视图里冒出来的「样式」多半不是用户的**。画布给选中 / 悬停元素挂
    `hd-sel` / `hd-hover`，而 `.hd-sel { outline-* / transition-* }` 来自编辑器
    **自己注入**的样式表（`<style data-hd="injected">`）—— 照收的话，选中一个
    元素，属性里就凭空多出一串 `outline-width` 之类，`class` 里还挂着 `hd-sel`。
    `collectProps` 因此两件事都要做：跳过注入样式表、`class` 过一遍
    `cleanClass`（T69c2 守）。
24. **「同一个属性出现两次」的真相是：那是两个命名空间**。标签上的
    `display="none"` 是 HTML 属性，浏览器**不当样式用**；真正生效的 display
    来自 `.btn` 规则。所以属性视图按浏览器规则合并成一个名字一行（留生效值，
    被顶掉的降级成行尾小字），而不是把两份数据拼成一张表（T69d/e）。
25. **DOM 序列化会把属性值里的换行原样写出来**（源码里就成了「折行的属性」）。
    想换成 `&#10;` 只能绕：先把控制字符换成 Unicode 私有区哨兵 → 序列化 →
    再换回字符引用。**不能**用正则扫 `="..."`——它分不清属性值和 `<style>` /
    `<script>` 里的同形文字，而那两个地方字符引用**不会被解码**，误改一下就把
    样式写坏（`canvas.js::swapValueControls` / `escapeValueControls`，T69m）。
26. **底部候选档：`focusOutEvent` 不能清候选**。鼠标去点下半屏的候选列表会让
    代码框失焦，要是照老规矩在这里 `_hide()`，还没松开列表就空了，点了个寂寞。
    同理 `suggest_at()` 的判据必须是「有没有候选」而不是「浮层可不可见」——
    底部档压根不弹浮层（`panels/code.py`，T69v/w）。

## 已知限制

- 离屏（`--offscreen`）模式下 Qt 原生控件的中文可能显示为方块 —— 是无字体配置的
  环境问题，真开窗不受影响（截图里画布内中文正常、原生控件是方块，就是这个原因）。
- 细节编辑的「转成表格」按子元素逐个转成一行，嵌套结构会被拍平 —— 与 HTML 版一致。
