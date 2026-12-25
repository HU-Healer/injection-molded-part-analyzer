"""Native child surfaces keep Qt controls above the WGL viewport."""
from PySide6.QtCore import QObject, QEvent, Qt, Signal, QSize, QTimer, QPoint, QRect
from PySide6.QtWidgets import (QFrame, QVBoxLayout, QHBoxLayout, QFormLayout,
    QToolButton, QPushButton, QLabel, QComboBox, QTextBrowser, QStackedWidget,
    QScrollArea, QWidget, QSlider, QCheckBox, QDoubleSpinBox, QSizePolicy, QMenu)

from ima.ui.view_tools.icons import tool_icon
from ima.ui.view_tools.measurement_navigation import MeasurementNavigation
from ima.ui.view_tools.measurement_records import MeasurementRecords
from ima.ui.view_tools.measurement_catalog import TOOLS as CATALOG, KINDS

TOOLS = tuple((entry.key, entry.label) for entry in CATALOG.values())

STYLE = """
QFrame#viewerToolbarSurface, QFrame#viewerCardSurface { background:#eeeeee; border:0; }
QFrame#viewerToolbar, QFrame#viewerCard { background:#ffffff; border:1px solid #bacbd8; border-radius:6px; }
QToolButton { background:transparent; border:1px solid transparent; border-radius:5px; padding:4px 5px; font-size:13px; }
QToolButton:hover { background:#edf5fb; border-color:#a5c5de; }
QToolButton:checked { background:#e2f0fc; border-color:#8db7d8; color:#0067c0; }
QFrame#viewerCard QLabel { background:transparent; }
QFrame#viewerCard QPushButton { padding:4px 7px; min-height:18px; }
QFrame#viewerCard QComboBox { padding:3px; }
QFrame#viewerCard QDoubleSpinBox { border:1px solid #bccbd7; padding:3px; background:white; }
QFrame#viewerCard QTextBrowser { background:#f4f8fb; border:1px solid #d9e4ec; border-radius:4px; font-size:12px; }
QFrame#viewerMeasureControls { background:#dfedfc; border:0; border-left:4px solid #0769b5; }
QFrame#viewerMeasureControls QPushButton { padding:2px 5px; min-height:20px; }
QFrame#viewerMeasureControls QComboBox { padding:2px; min-height:20px; }
QFrame#viewerMeasureControls QLabel { background:transparent; padding:0; }
"""


def combo(items):
    widget = QComboBox()
    for value, text in items:
        widget.addItem(text, value)
    return widget


def note(text):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setObjectName('muted')
    return label


class InstructionLabel(QLabel):
    """Keep the full instruction available without growing the context strip."""
    def setText(self, text):
        super().setText(text.replace('\n', ' · '))
        self.setToolTip(text)


class ViewerToolsOverlay(QObject):
    tool_requested = Signal(str)
    closed = Signal()

    def __init__(self, viewport):
        super().__init__(viewport)
        self.viewport = viewport
        self._mounted = False
        self._viewport_shown = False
        self._toolbar_host = None
        self._context_host = None
        self._active_tool = None
        self._measurement_details = False
        self._measurement_ready = False
        self._measurement_computing = False
        self._measurement_inline = None
        self.toolbar = QFrame(viewport)
        self.toolbar.setObjectName('viewerToolbarSurface')
        self.toolbar.setAttribute(Qt.WA_NativeWindow)
        self.toolbar.setStyleSheet(STYLE)
        self.toolbar.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.toolbar.setFixedHeight(32)
        surface_layout = QVBoxLayout(self.toolbar)
        surface_layout.setContentsMargins(0, 0, 0, 0)
        toolbar_inner = QFrame()
        toolbar_inner.setObjectName('viewerToolbar')
        surface_layout.addWidget(toolbar_inner)
        layout = QHBoxLayout(toolbar_inner)
        layout.setContentsMargins(3, 1, 3, 1)
        layout.setSpacing(1)
        self.buttons = {}
        for name, title, hint in (
                ('fit', '完整显示', '将可见零件居中并缩放到窗口大小'),
                ('iso', '初始视角', '恢复正等轴视图'),
                ('measure', '测量', '测距离、长度、孔径和角度'),
                ('section', '剖切', '切开视图，查看内部结构'),
                ('bbox', '外形尺寸', '查看沿 X、Y、Z 方向的包围盒尺寸'),
                ('explode', '爆炸视图', '将装配中的零件分开显示'),
                ('properties', '模型属性', '查看面积、体积和模型信息'),
                ('appearance', '外观', '调整透明度和边线'),
                ('projection', '正交', '切换正交与透视投影')):
            button = QToolButton()
            button.setText(title)
            button.setIcon(tool_icon(name))
            button.setIconSize(QSize(20, 20))
            button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            button.setCheckable(name in {'measure', 'properties', 'explode', 'section', 'projection', 'bbox', 'appearance'})
            button.setToolTip(f'{title} · {hint}')
            button.clicked.connect(lambda checked=False, key=name: self.tool_requested.emit(key))
            layout.addWidget(button, 1)
            self.buttons[name] = button
        self.toolbar_overflow_button = QToolButton()
        self.toolbar_overflow_button.setText('更多')
        self.toolbar_overflow_button.setToolTip('更多查看工具')
        self.toolbar_overflow_button.setFixedWidth(60)
        self.toolbar_overflow_button.setPopupMode(QToolButton.InstantPopup)
        self.toolbar_overflow_menu = QMenu(self.toolbar_overflow_button)
        self.toolbar_overflow_button.setMenu(self.toolbar_overflow_menu)
        self.toolbar_overflow_menu.aboutToShow.connect(self._populate_toolbar_menu)
        self._hidden_toolbar_tools = []
        layout.addWidget(self.toolbar_overflow_button)
        self.toolbar_overflow_button.hide()
        self.card = QFrame(viewport)
        self.card.setObjectName('viewerCardSurface')
        self.card.setAttribute(Qt.WA_NativeWindow)
        self.card.setStyleSheet(STYLE)
        surface_layout = QVBoxLayout(self.card)
        surface_layout.setContentsMargins(0, 0, 0, 0)
        card_inner = QFrame()
        card_inner.setObjectName('viewerCard')
        surface_layout.addWidget(card_inner)
        card_layout = QVBoxLayout(card_inner)
        card_layout.setContentsMargins(8, 4, 8, 5)
        card_layout.setSpacing(4)
        header = QHBoxLayout()
        self.title = QLabel('查看工具')
        self.title.setStyleSheet('font-weight:600; font-size:14px;')
        close = QToolButton()
        close.setText('×')
        close.setStyleSheet('QToolButton {color:#405e79; background:#edf3fa; font:bold 16px; padding:1px 6px} QToolButton:hover {background:#ffe4df;color:#ab3022}')
        close.setToolTip('关闭工具面板')
        close.clicked.connect(self.closed)
        header.addWidget(self.title, 1)
        header.addWidget(close)
        card_layout.addLayout(header)
        scroll = QScrollArea()
        self.card_scroll = scroll
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        self.stack = QStackedWidget()
        scroll.setWidget(self.stack)
        card_layout.addWidget(scroll, 1)
        self.pages = {}
        self.measure_nav = MeasurementNavigation(viewport)
        self._measurement_page()
        self._property_page()
        self._explode_page()
        self._section_page()
        self._bbox_page()
        self._appearance_page()
        self.measure_nav.hide()
        self.measurement_controls.hide()
        self.card.hide()
        self.viewport.installEventFilter(self)
        self.toolbar.installEventFilter(self)
        self.toolbar.show()
        QTimer.singleShot(0, self.reposition)

    def _page(self, name):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 2, 0, 0)
        layout.setSpacing(7)
        self.pages[name] = page
        self.stack.addWidget(page)
        return layout

    def _measurement_page(self):
        layout = self._page('measure')
        self.measurement_controls = QFrame(self.viewport)
        self.measurement_controls.setObjectName('viewerMeasureControls')
        self.measurement_controls.setAttribute(Qt.WA_NativeWindow)
        self.measurement_controls.setStyleSheet(STYLE)
        self.measurement_controls.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.measurement_controls.setFixedHeight(64)
        controls_layout = QVBoxLayout(self.measurement_controls)
        controls_layout.setContentsMargins(2, 2, 2, 2)
        controls_layout.setSpacing(0)
        self._measurement_layout = controls_layout
        self.measure_nav.set_compact(True)
        self.measure_tool_combo = combo(TOOLS)
        self.selection_kind_combo = combo(KINDS.items())
        self.reference_combo = combo((('finite', '有限CAD几何'),))
        selector_row = self._selector_row = QHBoxLayout()
        selector_row.setSpacing(2)
        selector_row.addWidget(self.measure_nav, 2)
        for widget, title, minimum in ((self.measure_tool_combo, '测量工具', 120),
                                       (self.selection_kind_combo, '拾取类型', 88),
                                       (self.reference_combo, '参考定义', 120)):
            widget.setToolTip(title)
            widget.setAccessibleName(title)
            widget.setMinimumWidth(minimum)
            widget.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            widget.setMinimumContentsLength(5)
            widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            selector_row.addWidget(widget, 1)
        controls_layout.addLayout(selector_row)
        self.candidate_combo = QComboBox()
        self.candidate_combo.setToolTip('智能识别的解释；可修改，确认后才保存')
        self.candidate_combo.setMinimumWidth(90)
        self.candidate_combo.setMaximumWidth(220)
        self.candidate_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.instruction = InstructionLabel()
        self.instruction.setTextFormat(Qt.PlainText)
        self.instruction.setText('选择工具后开始；使用原装配坐标。Esc停止选择。')
        self.instruction.setObjectName('muted')
        self.instruction.setWordWrap(False)
        self.instruction.setMinimumWidth(24)
        self.instruction.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row = self._measurement_actions = QHBoxLayout()
        row.setSpacing(2)
        row.addWidget(self.instruction, 1)
        row.addWidget(self.candidate_combo, 1)
        self.measure_button = QPushButton('开始')
        self.measure_button.setToolTip('开始测量或重新开始当前工具')
        self.cancel_measure_button = QPushButton('停止')
        self.cancel_measure_button.setToolTip('停止选择；保留已经确认的记录')
        self.clear_measure_button = QPushButton('全部清除')
        self.clear_measure_button.setStyleSheet('QPushButton {color:#992b20; background:#fff2ee; border:1px solid #e9b7ac;}')
        for button in (self.measure_button, self.cancel_measure_button, self.clear_measure_button):
            row.addWidget(button)
        self.confirm_measure_button = QPushButton('确认')
        self.confirm_measure_button.setToolTip('确认此测量，保存为一条记录')
        self.retry_measure_button = QPushButton('清除当前')
        row.addWidget(self.confirm_measure_button)
        row.addWidget(self.retry_measure_button)
        self.details_button = QPushButton('记录 ▸')
        self.details_button.setCheckable(True)
        self.details_button.setToolTip('展开或收起测量数值、来源和定义详情')
        self.details_button.toggled.connect(self.set_measurement_details)
        row.addWidget(self.details_button)
        controls_layout.addLayout(row)
        self._measurement_single_row = QHBoxLayout()
        self._measurement_single_row.setSpacing(2)
        controls_layout.addLayout(self._measurement_single_row)
        self.confirm_measure_button.hide()
        self.retry_measure_button.hide()
        self.candidate_combo.hide()
        self.preview_text = QTextBrowser()
        self.preview_text.setMinimumHeight(70)
        self.preview_text.setMaximumHeight(120)
        self.preview_text.hide()
        layout.addWidget(self.preview_text)
        self.measurement_text = MeasurementRecords()
        self.measurement_text.setMinimumHeight(125)
        layout.addWidget(self.measurement_text)
        layout.addWidget(note('局部壁厚为同一封闭实体内的法向采样，不是全局最小壁厚。'))

    def mount(self, toolbar_host, context_host):
        """Mount once before showing the window; never reparent the CAD view."""
        if self._mounted or self._viewport_shown or self.viewport.isVisible():
            raise RuntimeError('查看工具只能在首次显示前挂载一次')
        self._mounted = True
        self._toolbar_host, self._context_host = toolbar_host, context_host
        for host, widget in ((toolbar_host, self.toolbar), (context_host, self.measurement_controls)):
            layout = host.layout()
            if layout is None:
                layout = QVBoxLayout(host)
                layout.setContentsMargins(0, 0, 0, 0)
                layout.setSpacing(0)
            widget.setMinimumWidth(0)
            widget.setMaximumWidth(16777215)
            layout.addWidget(widget)
        self.toolbar.show()
        self.measurement_controls.hide()
        context_host.hide()
        self.reposition()

    def reset_scroll(self):
        for scroll in (self.card_scroll, self.measurement_text.scroll_area):
            scroll.horizontalScrollBar().setValue(0)
            scroll.verticalScrollBar().setValue(0)
        self.measure_nav.scroll_area.horizontalScrollBar().setValue(0)

    def set_measurement_state(self, *, ready=False, computing=False):
        self._measurement_ready = bool(ready)
        self._measurement_computing = bool(computing)
        self._layout_measurement_controls()

    def _layout_measurement_controls(self):
        inline = self.viewport.width() < 950
        selectors = (self.measure_nav, self.measure_tool_combo, self.selection_kind_combo, self.reference_combo)
        actions = (self.instruction, self.candidate_combo, self.measure_button, self.cancel_measure_button,
                   self.clear_measure_button, self.confirm_measure_button, self.retry_measure_button, self.details_button)
        if inline != self._measurement_inline:
            for layout in (self._selector_row, self._measurement_actions, self._measurement_single_row):
                while layout.count():
                    layout.takeAt(0)
            if inline:
                for widget in (*selectors, *actions):
                    self._measurement_single_row.addWidget(widget, 1 if widget is self.instruction else 0)
            else:
                for widget in selectors:
                    self._selector_row.addWidget(widget, 2 if widget is self.measure_nav else 1)
                for widget in actions:
                    self._measurement_actions.addWidget(widget, 1 if widget in (self.instruction, self.candidate_combo) else 0)
            self._measurement_inline = inline
            self.measure_nav.set_inline(inline)
        self.measurement_controls.setFixedHeight(34 if inline else 64)
        for widget, width in ((self.measure_tool_combo, 90), (self.selection_kind_combo, 78), (self.reference_combo, 90)):
            widget.setSizePolicy(QSizePolicy.Minimum if inline else QSizePolicy.Ignored, QSizePolicy.Preferred)
            widget.setMinimumWidth(width if inline else (120 if widget is not self.selection_kind_combo else 88))
            widget.setMaximumWidth(120 if inline else 16777215)
        self.candidate_combo.setMaximumWidth(160 if inline else 220)
        self.candidate_combo.setSizePolicy(QSizePolicy.Minimum if inline else QSizePolicy.Ignored, QSizePolicy.Preferred)
        smart = self.measure_tool_combo.currentData() == 'smart_distance'
        self.measure_tool_combo.setVisible(not smart)
        self.clear_measure_button.setVisible(not inline or smart)
        self.measure_button.setVisible(not smart and (not inline or not (self._measurement_ready or self._measurement_computing)))
        for widget in (self.selection_kind_combo, self.reference_combo):
            widget.setVisible(not smart and (not inline or not (self._measurement_ready or self._measurement_computing)))
        if smart:
            self.candidate_combo.setMaximumWidth(180 if inline else 310)
            self.candidate_combo.setMinimumWidth(145 if inline else 240)
        else:
            self.candidate_combo.setMinimumWidth(90)

    def set_measurement_details(self, expanded):
        self._measurement_details = bool(expanded)
        self.details_button.setText('记录 ▾' if expanded else '记录 ▸')
        if self.details_button.isChecked() != bool(expanded):
            self.details_button.setChecked(bool(expanded))
        if self._active_tool == 'measure':
            self.card_scroll.setVisible(bool(expanded))
            self.reposition()

    def reserved_rects(self):
        """Visible Qt obstruction rectangles, clipped in viewport logical units."""
        rects = []
        for widget in (self.toolbar, self.measurement_controls, self.card):
            if not widget.isVisible():
                continue
            origin = self.viewport.mapFromGlobal(widget.mapToGlobal(QPoint()))
            rect = QRect(origin, widget.size())
            parent = widget.parentWidget()
            while parent is not None and parent is not self.viewport:
                origin = self.viewport.mapFromGlobal(parent.mapToGlobal(QPoint()))
                rect = rect.intersected(QRect(origin, parent.size()))
                parent = parent.parentWidget()
            rect = rect.intersected(self.viewport.rect())
            if not rect.isEmpty():
                rects.append(rect)
        return tuple(rects)

    def _property_page(self):
        layout = self._page('properties')
        self.property_scope = combo((('all', '整体（全部对象）'), ('body', '当前对象'), ('pick', '当前拾取几何')))
        self.property_kind = combo((key, label) for key, label in KINDS.items() if key not in {'auto', 'wire'})
        form = QFormLayout()
        form.addRow('范围', self.property_scope)
        form.addRow('拾取', self.property_kind)
        layout.addLayout(form)
        self.property_text = QTextBrowser()
        self.property_text.setMinimumHeight(180)
        layout.addWidget(self.property_text)
        self.copy_properties = QPushButton('复制属性')
        layout.addWidget(self.copy_properties)

    def _explode_page(self):
        layout = self._page('explode')
        self.explode_value = QLabel('0% · 原装配位置')
        self.explode_slider = QSlider(Qt.Horizontal)
        self.explode_slider.setRange(0, 100)
        self.explode_slider.setTickInterval(25)
        self.explode_slider.setTickPosition(QSlider.TicksBelow)
        self.explode_reset = QPushButton('复位到原装配')
        layout.addWidget(self.explode_value)
        layout.addWidget(self.explode_slider)
        layout.addWidget(self.explode_reset)
        layout.addWidget(note('仅分离独立对象的显示位置；原几何、载荷和分析保持原装配坐标。单对象不拆面。'))
        layout.addStretch()

    def _section_page(self):
        layout = self._page('section')
        self.section_axis = combo((('z', 'Z方向'), ('x', 'X方向'), ('y', 'Y方向'), ('custom', '任意方向')))
        layout.addWidget(self.section_axis)
        self.normal_spins = []
        normal_row = QHBoxLayout()
        normal_row.setSpacing(4)
        for name, value in zip('XYZ', (0, 0, 1)):
            spin = QDoubleSpinBox()
            spin.setRange(-1e6, 1e6)
            spin.setDecimals(5)
            spin.setSingleStep(.1)
            spin.setValue(value)
            spin.setMinimumWidth(45)
            spin.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            normal_row.addWidget(QLabel(name))
            normal_row.addWidget(spin, 1)
            self.normal_spins.append(spin)
        layout.addLayout(normal_row)
        self.apply_normal = QPushButton('应用方向')
        layout.addWidget(self.apply_normal)
        self.section_position = QLabel('位置 50%')
        self.section_position.setWordWrap(True)
        self.section_slider = QSlider(Qt.Horizontal)
        self.section_slider.setRange(0, 100)
        self.section_slider.setValue(50)
        layout.addWidget(self.section_position)
        layout.addWidget(self.section_slider)
        self.reverse = QCheckBox('反向剖切')
        self.show_plane = QCheckBox('显示剖切平面')
        self.show_gizmo = QCheckBox('显示移动 / 旋转操纵器')
        self.show_plane.setChecked(True)
        self.show_gizmo.setChecked(True)
        for widget in (self.reverse, self.show_plane, self.show_gizmo):
            layout.addWidget(widget)
        self.warning_caps = QCheckBox('对告警实体启用视图封口')
        self.warning_caps.setToolTip('只填充闭合截面，不改变实体校验结果，也不参与壁厚或体积计算。')
        self.warning_caps.setChecked(True)
        self.warning_caps.hide()
        layout.addWidget(self.warning_caps)
        row = QHBoxLayout()
        self.section_reset = QPushButton('重置')
        self.section_exit = QPushButton('退出剖切')
        row.addWidget(self.section_reset)
        row.addWidget(self.section_exit)
        layout.addLayout(row)
        layout.addWidget(note('拖动箭头移动，拖动圆环旋转。填充仅供观察，不改变原模型。'))

    def show_tool(self, name):
        previous = self._active_tool
        self._active_tool = name
        self.stack.setCurrentWidget(self.pages[name])
        self.title.setText({'measure': '测量记录', 'properties': '模型属性', 'explode': '爆炸视图', 'section': '剖切',
                            'bbox': '外形尺寸', 'appearance': '模型外观'}[name])
        for key in ('measure', 'properties', 'explode', 'section', 'bbox', 'appearance'):
            self.buttons[key].setChecked(key == name)
        self.card.show()
        self.measure_nav.setVisible(name == 'measure')
        self.measurement_controls.setVisible(name == 'measure')
        if self._context_host is not None:
            self._context_host.setVisible(name == 'measure')
        if name == 'measure' and previous != name:
            self.set_measurement_details(False)
        self.card_scroll.setVisible(name != 'measure' or self._measurement_details)
        self.reset_scroll()
        self.reposition()
        QTimer.singleShot(0, self.reset_scroll)

    def hide_card(self):
        self._active_tool = None
        self.card.hide()
        self.measure_nav.hide()
        self.measurement_controls.hide()
        if self._context_host is not None:
            self._context_host.hide()
        for key in ('measure', 'properties', 'explode', 'section', 'bbox', 'appearance'):
            self.buttons[key].setChecked(False)

    def reposition(self):
        width, height = self.viewport.width(), self.viewport.height()
        self._layout_measurement_controls()
        if not self._mounted:
            self.toolbar.setFixedWidth(max(1, min(720, width - 16)))
            self.toolbar.move(max(0, (width - self.toolbar.width()) // 2), max(0, height - self.toolbar.height() - 8))
            self.measurement_controls.setFixedWidth(max(1, width - 16))
            self.measurement_controls.move(8, max(0, self.toolbar.y() - self.measurement_controls.height() - 6))
        self._style_toolbar()
        self.toolbar.raise_()
        self.measurement_controls.raise_()
        bottom = height - 8
        if not self._mounted:
            bottom = (self.measurement_controls.y() if self.measurement_controls.isVisible() else self.toolbar.y()) - 6
        cube = getattr(self.viewport, 'cube', None)
        cube_rect = cube.logical_rect() if cube is not None and callable(getattr(cube, 'logical_rect', None)) else QRect()
        card_width = min(320, max(220, round(width * .25)), max(1, width - 16))
        if not cube_rect.isEmpty() and cube_rect.left() > 8:
            card_width = min(card_width, max(1, cube_rect.left() - 16))
        if self._active_tool == 'section':
            card_width = min(328, max(1, width - 16))
            if not cube_rect.isEmpty() and cube_rect.left() > 8:
                card_width = min(card_width, max(1, cube_rect.left() - 16))
        self.card.setFixedWidth(card_width)
        collapsed = self._active_tool == 'measure' and not self._measurement_details
        preferred = {'bbox': 282, 'section': 384}.get(self._active_tool, 320)
        if self._active_tool == 'section' and not self.warning_caps.isHidden():
            preferred += self.warning_caps.sizeHint().height() + 7
        self.card.setFixedHeight(0 if collapsed else min(preferred, max(1, bottom - 8)))
        self.card.move(8, max(0, bottom - self.card.height()))
        self.card.raise_()

    def _style_toolbar(self):
        style = Qt.ToolButtonIconOnly if self.toolbar.width() < 380 else Qt.ToolButtonTextBesideIcon
        for button in self.buttons.values():
            button.setToolButtonStyle(style)
        shown = {'fit', 'iso', 'measure', 'section', 'bbox'}
        available = self.toolbar.width() - 9 - self.toolbar_overflow_button.width()
        total = sum(self.buttons[name].sizeHint().width() + 1 for name in shown)
        if total > available:
            for name in ('bbox', 'iso', 'section', 'fit'):
                if total <= available:
                    break
                shown.remove(name)
                total -= self.buttons[name].sizeHint().width() + 1
        self._hidden_toolbar_tools = [name for name in self.buttons if name not in shown]
        for name, button in self.buttons.items():
            button.setVisible(name in shown)
        self.toolbar_overflow_button.setVisible(True)
        self._populate_toolbar_menu()

    def _populate_toolbar_menu(self):
        self.toolbar_overflow_menu.clear()
        for name in self._hidden_toolbar_tools:
            button = self.buttons[name]
            label = button.text() if name != 'projection' else ('切换到正交' if button.isChecked() else '切换到透视')
            action = self.toolbar_overflow_menu.addAction(button.icon(), label)
            action.setData(name)
            action.setCheckable(button.isCheckable())
            action.setChecked(button.isChecked())
            action.triggered.connect(lambda checked=False, target=button: target.click())

        shortcuts = getattr(self.viewport.window(), 'visibility_keys', None)
        if shortcuts:
            self.toolbar_overflow_menu.addSeparator()
            self.toolbar_overflow_menu.addAction('实体显隐快捷键…', shortcuts.configure)

    def _bbox_page(self):
        layout = self._page('bbox')
        self.bbox_scope = combo((('current', '当前对象'), ('all', '整体（含隐藏 / 未分析对象）')))
        from ima.ui.view_tools.dimension_card import DimensionCard
        self.bbox_toggle = QCheckBox('显示尺寸框')
        self.bbox_text = DimensionCard()
        self.bbox_reset = QPushButton('重置')
        self.bbox_reset.setToolTip('隐藏尺寸框，恢复到当前零件')
        layout.addWidget(self.bbox_scope)
        layout.addWidget(self.bbox_text)
        row = QHBoxLayout()
        row.addWidget(self.bbox_toggle, 1)
        row.addWidget(self.bbox_reset)
        layout.addLayout(row)
        layout.addStretch()
        layout.addWidget(note('相机和剖切不改变X/Y/Z尺寸；此框不随剖切裁剪。启用会复位爆炸，之后爆炸会关闭此框。'))

    def _appearance_page(self):
        layout = self._page('appearance')
        self.appearance_scope = combo((('current', '当前对象'), ('all', '全部对象（含隐藏对象）')))
        self.transparent_toggle = QCheckBox('透明表面')
        self.transparency_slider = QSlider(Qt.Horizontal)
        self.transparency_slider.setRange(0, 100)
        self.transparency_slider.setValue(50)
        self.transparency_value = QLabel('50% · 关闭透明时保持不透明')
        self.edges_toggle = QCheckBox('显示CAD边线（面边界 / 拓扑边）')
        self.edges_toggle.setChecked(True)
        self.appearance_mixed = note('')
        self.appearance_reset = QPushButton('恢复本范围透明 / 边线默认')
        for widget in (self.appearance_scope, self.transparent_toggle, self.transparency_slider,
                       self.transparency_value, self.edges_toggle, self.appearance_mixed, self.appearance_reset):
            layout.addWidget(widget)
        layout.addWidget(note('0%=完全不透明，100%=表面完全透明；CAD边线独立。关闭边线仍是着色表面。颜色由上方清晰灰色 / 源颜色选项控制。'))
        layout.addStretch()

    def eventFilter(self, watched, event):
        if watched is self.viewport and event.type() in (QEvent.Resize, QEvent.Show):
            if event.type() == QEvent.Show:
                self._viewport_shown = True
            self.reposition()
        elif watched is self.toolbar and event.type() == QEvent.Resize:
            self._style_toolbar()
        return False
