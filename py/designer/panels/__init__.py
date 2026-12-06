# -*- coding: utf-8 -*-
"""右栏面板体系（HTML 版 panels.js 的外壳部分）。

约定（照抄原版的几条关键行为）：
  · 默认隐藏；打开才占位，宽度 20%~80% 可拖，**每种面板各记一份宽度**
  · 右上角：保存（仅对可保存面板显示）+ 关闭
  · 有未保存改动时先点叉 → 自动保存再关
  · 面板标题可能是动态的（比如细节编辑会显示「表格 3×4」）
"""

from __future__ import annotations

from typing import Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import util
from ..store import Store

MIN_W = 20
MAX_W = 80
DEF_W = 40


def alive(widget) -> bool:
    """Qt 控件还活着吗？

    面板重建时旧控件会被**立刻 delete**（QScrollArea.setWidget 会删掉上一个
    widget），但 Python 侧可能还攥着引用 —— 此后再摸它（哪怕是 setCurrentCell）
    都会抛 "Internal C++ object already deleted"。所以摸之前先问一句。
    """
    if widget is None:
        return False
    try:
        from shiboken6 import isValid
    except ImportError:                                                  # pragma: no cover
        return True
    return bool(isValid(widget))


class PanelContext:
    """面板拿到的上下文：应用（外壳）、当前文档、打开时的参数。"""

    __slots__ = ("app", "doc", "opts")

    def __init__(self, app, doc, opts=None):
        self.app = app
        self.doc = doc
        self.opts = opts or {}


class BasePanel:
    """面板基类。子类实现 build()，按需覆盖 on_save / on_close。"""

    name = ""
    title = "面板"
    saveable = False
    #: 文档内容变了要不要跟着重建（带编辑框的面板要设 False，否则会吃掉正在输入的内容）
    live_refresh = True
    #: 面板自己改文档时置 True，避免外壳被自己的改动触发重建
    busy = False
    #: 这个面板能造哪几种 SBF（kind 码；空 = 不产 SBF）。
    #: 「快捷键 / 主编辑器 / 工具栏」这类外部入口要开某个 kind 时，总管按
    #: 它挑面板 —— 以前是直接问「当前前台面板」，前台造不出来就静悄悄什么
    #: 也没开（用户报的「按了快捷键没反应」）。见 SBFManager.quick_open。
    sbf_kinds: tuple = ()

    def build(self, ctx: PanelContext) -> QWidget:
        raise NotImplementedError

    def on_save(self, ctx: PanelContext) -> None:
        pass

    def on_close(self, ctx: PanelContext) -> None:
        pass

    def title_of(self, ctx: PanelContext) -> str:
        return self.title

    def sbf_fit(self, kind: str) -> int:
        """这个面板**现在**能不能造 kind？0 = 不能，数越大越优先。

        默认识别不了上下文，所以「声明过能造」就给 1（够用，且不会因为
        上下文判断漏掉而让快捷键彻底失效）；有更细的上下文判断的面板覆盖它。
        """
        return 1 if kind in (self.sbf_kinds or ()) else 0

    def quick_open(self, kind: str) -> bool:
        """「快捷打开某种 SBF」（sbf.quick.* 命令 / Ctrl+Alt+A 等）的落点。

        默认没有；会开 SBF 的面板覆盖它 —— 按当前上下文（选中的格子 /
        元素）打开对应的那种 SBF。加一种 SBF = register_kind 一行 + 这里
        一个分支，菜单、快捷键、帮助表全自动跟上。
        """
        return False

    def sbf_rebuild(self, keys: list) -> None:
        """面板重建后，把它开的 SBF 用**新控件**重新交上来。keys = [key, ...]。

        默认无操作；会开 SBF 的面板覆盖它（重建会连 SBF 控件一起销毁，
        不重新交一遍的话用户的 SBF 会话在每次面板重建时都丢）。
        没交上来的 key 由 SBFManager.rebuild_end 收尾丢掉。
        """

    def root_widget(self) -> Optional[QWidget]:
        """最近一次 build() 出来的根控件。

        面板对象本身不是 QWidget（它是「怎么建界面」的一层），所以要摸里面的
        按钮 / 表格，得先拿到真正的控件。由 PanelHost 在重建时挂上。
        """
        return getattr(self, "_root_widget", None)


class PanelHost(QWidget):
    """右栏控件本体。"""

    opened = Signal(str)
    closed = Signal(str)

    def __init__(self, store: Store, parent=None):
        super().__init__(parent)
        self.setObjectName("rightPanel")
        self.store = store
        self.registry: Dict[str, BasePanel] = {}
        self.current_name: Optional[str] = None
        self.current_opts: dict = {}
        self.dirty = False
        self._body_widget: Optional[QWidget] = None

        head = QFrame(self)
        head.setObjectName("rpHead")
        self.title_label = QLabel("面板", head)
        self.title_label.setObjectName("rpTitle")
        self.save_btn = QPushButton("保存", head)
        self.save_btn.setObjectName("rpSave")
        self.save_btn.setVisible(False)
        self.close_btn = QPushButton("✕", head)
        self.close_btn.setObjectName("rpClose")
        self.close_btn.setToolTip("关闭右栏")
        self.close_btn.setFixedWidth(30)

        hb = QHBoxLayout(head)
        hb.setContentsMargins(10, 6, 8, 6)
        hb.addWidget(self.title_label, 1)
        hb.addWidget(self.save_btn, 0)
        hb.addWidget(self.close_btn, 0)

        self.body = QScrollArea(self)
        self.body.setObjectName("rpBody")
        self.body.setWidgetResizable(True)
        self.body.setFrameShape(QFrame.Shape.NoFrame)
        # 页面缓存：每个面板一页，切面板 = 换页而不是删了重建 —— 否则
        # 旧页控件树被 setWidget 整个销毁。同文档同选中才复用，
        # 文档 / 选中变了照样重建（_page_sig 判定）。
        self._stack = QStackedWidget(self)
        self._pages: Dict[str, dict] = {}
        self._rebuilding = False
        self.body.setWidget(self._stack)

        # ---- 下格区：**全窗口唯一**的 SBF 展示区（2026-09-30 重构）----
        # 以前每个面板各持一个 SBFHost，于是「菜单显示什么」得去翻各面板的
        # 快照（面板一重建就是僵尸对象），DE 与 TE 也不能同时看（分属两个
        # 面板，右栏一次只显示一个面板）——用户报的「不同步」根因就在这。
        # 现在展示区挂在右栏上：状态只有一份、菜单只有一个操作对象、
        # 任何面板开的 SBF 都能上下分半同显。
        from .sbf import SBFHost, SBFManager        # 延迟导入（sbf 依赖本模块的 alive）
        self.zone = SBFHost()
        self.zone.setObjectName("sbfZone")
        self.sbf = SBFManager(self)
        self.sbf.attach(self.zone)
        self.zone.zone_changed.connect(self._on_sbf_zone)

        self._vsplit = QSplitter(Qt.Orientation.Vertical, self)
        self._vsplit.setObjectName("rpSplit")
        self._vsplit.setChildrenCollapsible(False)
        self._vsplit.setHandleWidth(4)
        self._vsplit.addWidget(self.body)
        self._vsplit.addWidget(self.zone)
        self._vsplit.setSizes([1000, 1])

        vb = QVBoxLayout(self)
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(0)
        vb.addWidget(head, 0)
        vb.addWidget(self._vsplit, 1)

        self.close_btn.clicked.connect(lambda: self.close())
        self.save_btn.clicked.connect(self._on_save_clicked)

    # ------------------------------------------------------------ 注册
    def register(self, panel: BasePanel) -> None:
        self.registry[panel.name] = panel

    def is_open(self, name: str) -> bool:
        return self.current_name == name

    def get(self, name: str) -> Optional[BasePanel]:
        return self.registry.get(name)

    # ------------------------------------------------------------ 开关
    def open(self, name: str, parent=None, **opts) -> None:
        panel = self.registry.get(name)
        if panel is None:
            return
        self.current_name = name
        self.current_opts = opts
        self.dirty = False
        self._sync_chrome()
        # 页面还热着（同一份文档、同一处选中）→ 直接复用，SBF 会话不丢。
        # 注意比对的是 `root`（面板 build 出来的那个盒子）而不是进栈的
        # 内层包装 —— 两个不是同一个控件，比错了就等于永远不复用，
        # 每次切面板都白重建一遍（顺带把下格区的显示顺序冲掉）。
        page = self._pages.get(name)
        if page is not None and panel.root_widget() is page.get("root") \
                and page["sig"] == self._page_sig(opts):
            self._stack.setCurrentWidget(page["widget"])
            self._body_widget = page["widget"]
            # 标题只在 _rebuild() 里写 —— 复用这条路不重建，标题得自己补一下，
            # 否则「切回还热着的面板」会顶着上一个面板的标题（smoke 里
            # 「帮助节：about」顶着「预览」就是这么来的）。
            self.title_label.setText(panel.title_of(self._make_ctx(opts)))
            self._restore_zone_split()
            return
        self._mount(panel, opts)
        self._restore_zone_split()

    # ---- 下格区（SBF）比例 ----------------------------------------
    def _on_sbf_zone(self, visible: bool) -> None:
        """SBF 区出现 → 右栏对半开；全关 → 面板本体收回全高。"""
        if not alive(self._vsplit):
            return
        total = max(1, sum(self._vsplit.sizes()))
        if visible:
            self._vsplit.setSizes([total // 2, total // 2])
        else:
            self._vsplit.setSizes([1000, 1])

    def _restore_zone_split(self) -> None:
        """切回面板时：还显示着 SBF 就把下格区的高度要回来。"""
        if alive(self.zone) and self.zone.isVisible() and self.zone.keys():
            self._on_sbf_zone(True)

    def _make_ctx(self, opts: dict):
        factory = getattr(self, "ctx_factory", None)
        if factory:
            return factory(opts)
        return PanelContext(None, None, opts)

    def _page_sig(self, opts: dict) -> tuple:
        """页面复用判定：文档 / 选中 / 打开参数（如帮助的 section）不变 → 复用。

        打开参数必须进签名 —— 否则「帮助」面板换一节也会被当成同一页复用，
        标题和内容都停在前一节（T18 就是踩这个）。
        """
        try:
            ctx = self._make_ctx(opts)
        except Exception:                                                # noqa: BLE001
            return ("err",) + self._opts_sig(opts)
        doc = getattr(ctx, "doc", None)
        if doc is None:
            return ("nodoc",) + self._opts_sig(opts)
        return ((doc.id, doc.html, tuple(doc.selected_path or ()))
                + self._opts_sig(opts))

    @staticmethod
    def _opts_sig(opts: dict) -> tuple:
        try:
            return tuple(sorted((str(k), str(v)) for k, v in (opts or {}).items()))
        except Exception:                                                # noqa: BLE001
            return ()

    def _mount(self, panel: BasePanel, opts: dict) -> None:
        # 重建会连面板自己开的 SBF 控件一起销毁 —— 先落盘 + 记下哪些开着，
        # 重建后由面板用新控件重新交上来（sbf_rebuild），没交的收尾丢掉。
        supported = panel.sbf_rebuild.__func__ is not BasePanel.sbf_rebuild
        keys: list = []
        displayed: list = []
        if supported:
            keys = self.sbf.rebuild_begin(panel.name)
            # 记的是**全窗口**显示位（不是本面板的）：重建过程里面板重新
            # open 自己的 SBF 会顺带改显示位（那是「覆盖」语义），恢复时
            # 得照原样摆回来，否则「面板一重建，前台 SBF 就换了个人」。
            displayed = self.sbf.displayed()
        ctx = self._make_ctx(opts)
        sig = self._page_sig(opts)
        # 旧页退场（同一面板重建时）
        old = self._pages.get(panel.name)
        if old is not None:
            self._stack.removeWidget(old["widget"])
            if alive(old["widget"]):
                old["widget"].deleteLater()
        self._pages[panel.name] = {"widget": None, "sig": sig}
        self._rebuilding = True
        try:
            self._rebuild(panel, ctx, sig)
            if supported:
                if keys:
                    try:
                        panel.sbf_rebuild(keys)
                    except Exception:                                    # noqa: BLE001
                        pass
                self.sbf.rebuild_end(panel.name)
                # 照实摆（空 = 一个都不显示）—— 别替用户打开最后一个
                self.sbf.restore_display(displayed)
        finally:
            self._rebuilding = False

    def _rebuild(self, panel: BasePanel, ctx: PanelContext,
                 sig: Optional[tuple] = None) -> None:
        self.title_label.setText(panel.title_of(ctx))
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(8)
        root = None
        try:
            w = panel.build(ctx)
            if w is not None:
                root = w
                panel._root_widget = w
                # stretch=1：右栏多出来的高度全给面板本体。
                # 坑：这里原来是 addWidget(w) + 末尾 addStretch(0)——
                # stretch 弹簧是 Expanding 策略，会把所有多余高度吃掉，
                # 面板缩在自身 sizeHint 里，底下留一大块空白（右栏用不满）。
                lay.addWidget(w, 1)
        except Exception as exc:                                     # noqa: BLE001
            err = QLabel("面板渲染失败：%s" % util.esc(exc))
            err.setObjectName("rpError")
            err.setWordWrap(True)
            lay.addWidget(err)
            lay.addStretch(1)          # 报错页不需要撑满，空白留给错误信息上方
        finally:
            # 重建完成 → 面板自己的「别来烦我」闸门放下。
            # （原来错写成 self.busy，那是 PanelHost 的属性 —— 面板侧的 busy
            # 一旦被置 True 就再也没人清，refresh_panel() 会永远早退。）
            panel.busy = False
        # 标题可能在 build 里被算出来（表格尺寸之类），再取一次
        self.title_label.setText(panel.title_of(ctx))
        self._body_widget = inner
        # root = 面板自己的盒子（复用判定的凭据）；widget = 进栈的包装
        self._pages[panel.name] = {"widget": inner, "root": root, "sig": sig}
        self._stack.addWidget(inner)
        self._stack.setCurrentWidget(inner)
        self._sync_chrome()

    def refresh(self) -> None:
        if getattr(self, "_rebuilding", False):
            return                       # 重建中途落盘触发的刷新：不递归
        if not self.current_name:
            return
        panel = self.registry[self.current_name]
        self._mount(panel, self.current_opts)

    def close(self, force: bool = False) -> None:
        if not self.current_name:
            return
        name = self.current_name
        panel = self.registry[name]
        ctx = self.ctx_factory(self.current_opts) if getattr(self, "ctx_factory", None) \
            else PanelContext(None, None)
        if not force and self.dirty and panel.saveable:
            try:
                panel.on_save(ctx)
                self.mark_dirty(False)
                self.saved_automatically = True
            except Exception:                                        # noqa: BLE001
                pass
        try:
            panel.on_close(ctx)
        except Exception:                                            # noqa: BLE001
            pass
        self.current_name = None
        self.current_opts = {}
        self.dirty = False
        self._body_widget = None
        # 页面缓存保留（外壳会顺手藏起右栏；重开时 _page_sig 判定要不要重建）
        self.save_btn.setVisible(False)
        self.closed.emit(name)

    # ------------------------------------------------------------ 脏标记
    def mark_dirty(self, dirty: bool = True) -> None:
        self.dirty = bool(dirty)
        self._sync_chrome()

    def _sync_chrome(self) -> None:
        panel = self.registry.get(self.current_name) if self.current_name else None
        saveable = bool(panel and panel.saveable)
        self.save_btn.setVisible(saveable)
        self.save_btn.setText("保存 •" if self.dirty else "保存")
        self.save_btn.setProperty("dirty", self.dirty)
        self.save_btn.style().unpolish(self.save_btn)
        self.save_btn.style().polish(self.save_btn)

    def _on_save_clicked(self) -> None:
        if not self.current_name:
            return
        panel = self.registry[self.current_name]
        ctx = self.ctx_factory(self.current_opts) if getattr(self, "ctx_factory", None) \
            else PanelContext(None, None)
        panel.on_save(ctx)
        self.mark_dirty(False)

    # ------------------------------------------------------------ 宽度
    def width_key(self) -> str:
        return "panelWidth.%s" % (self.current_name or "default")

    def width_percent(self) -> float:
        return util.clamp(self.store.get_float(self.width_key(), DEF_W), MIN_W, MAX_W)

    def save_width(self, percent: float) -> None:
        if not self.current_name:
            return
        self.store.set(self.width_key(), round(util.clamp(percent, MIN_W, MAX_W), 1))
