"""Native child surfaces keep Qt controls above the WGL viewport."""
from PySide6.QtCore import QObject, QEvent, Qt, Signal, QSize, QTimer
from PySide6.QtWidgets import (QFrame, QVBoxLayout, QHBoxLayout, QFormLayout,
    QToolButton, QPushButton, QLabel, QComboBox, QTextBrowser, QStackedWidget,
    QScrollArea, QWidget, QSlider, QCheckBox, QDoubleSpinBox)

from ima.ui.view_tools.icons import tool_icon

TOOLS = (
    ('point_distance', '两点距离'), ('distance', '两形状最短距离'),
    ('length', '长度 / 弧长'), ('angle', '角度'), ('radius', '半径'),
    ('diameter', '直径'), ('quick', '快捷测量'), ('thickness', '局部壁厚'),
    ('area', '面积'), ('volume', '体积'),
)
KINDS = {'point': '面上的点', 'vertex': 'CAD顶点', 'edge': '边', 'face': '面', 'body': '实体 / 对象'}

STYLE = """
QFrame#viewerToolbarSurface, QFrame#viewerCardSurface { background:#eeeeee; border:0; }
QFrame#viewerToolbar, QFrame#viewerCard { background:#ffffff; border:1px solid #bacbd8; border-radius:9px; }
QToolButton { background:transparent; border:1px solid transparent; border-radius:5px; padding:4px 5px; font-size:12px; }
QToolButton:hover { background:#edf5fb; border-color:#a5c5de; }
QToolButton:checked { background:#e2f0fc; border-color:#8db7d8; color:#0067c0; }
QFrame#viewerCard QLabel { background:transparent; }
QFrame#viewerCard QPushButton { padding:4px 7px; min-height:18px; }
QFrame#viewerCard QComboBox { padding:3px; }
QFrame#viewerCard QDoubleSpinBox { border:1px solid #bccbd7; padding:3px; background:white; }
QFrame#viewerCard QTextBrowser { background:#f4f8fb; border:1px solid #d9e4ec; border-radius:4px; font-size:12px; }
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


class ViewerToolsOverlay(QObject):
    tool_requested = Signal(str)
    closed = Signal()

    def __init__(self, viewport):
        super().__init__(viewport)
        self.viewport = viewport
        self.toolbar = QFrame(viewport)
        self.toolbar.setObjectName('viewerToolbarSurface')
        self.toolbar.setAttribute(Qt.WA_NativeWindow)
        self.toolbar.setStyleSheet(STYLE)
        surface_layout = QVBoxLayout(self.toolbar)
        surface_layout.setContentsMargins(0, 0, 0, 0)
        toolbar_inner = QFrame()
        toolbar_inner.setObjectName('viewerToolbar')
        surface_layout.addWidget(toolbar_inner)
        layout = QHBoxLayout(toolbar_inner)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.setSpacing(1)
        self.buttons = {}
        for name, title in (('fit', '适合'), ('iso', '等轴'), ('projection', '正交'),
                            ('measure', '测量'), ('properties', '属性'), ('explode', '爆炸'), ('section', '剖切')):
            button = QToolButton()
            button.setText(title)
            button.setIcon(tool_icon(name))
            button.setIconSize(QSize(20, 20))
            button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            button.setCheckable(name in {'measure', 'properties', 'explode', 'section', 'projection'})
            button.clicked.connect(lambda checked=False, key=name: self.tool_requested.emit(key))
            layout.addWidget(button)
            self.buttons[name] = button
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
        card_layout.setContentsMargins(12, 9, 12, 11)
        header = QHBoxLayout()
        self.title = QLabel('查看工具')
        self.title.setStyleSheet('font-weight:600; font-size:14px;')
        close = QToolButton()
        close.setText('×')
        close.setToolTip('关闭工具面板')
        close.clicked.connect(self.closed)
        header.addWidget(self.title, 1)
        header.addWidget(close)
        card_layout.addLayout(header)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        self.stack = QStackedWidget()
        scroll.setWidget(self.stack)
        card_layout.addWidget(scroll, 1)
        self.pages = {}
        self._measurement_page()
        self._property_page()
        self._explode_page()
        self._section_page()
        self.card.hide()
        self.viewport.installEventFilter(self)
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
        self.measure_tool_combo = combo(TOOLS)
        self.selection_kind_combo = combo(KINDS.items())
        form = QFormLayout()
        form.addRow('测量', self.measure_tool_combo)
        form.addRow('选择', self.selection_kind_combo)
        layout.addLayout(form)
        self.instruction = note('选择工具后开始；使用原装配坐标。Esc停止选择。')
        layout.addWidget(self.instruction)
        row = QHBoxLayout()
        self.measure_button = QPushButton('开始测量')
        self.cancel_measure_button = QPushButton('停止选择')
        self.clear_measure_button = QPushButton('清空')
        for button in (self.measure_button, self.cancel_measure_button, self.clear_measure_button):
            row.addWidget(button)
        layout.addLayout(row)
        self.measurement_text = QTextBrowser()
        self.measurement_text.setMinimumHeight(125)
        layout.addWidget(self.measurement_text)
        layout.addWidget(note('局部壁厚为同一封闭实体内的法向采样，不是全局最小壁厚。'))

    def _property_page(self):
        layout = self._page('properties')
        self.property_scope = combo((('all', '整体（全部对象）'), ('body', '当前对象'), ('pick', '当前拾取几何')))
        self.property_kind = combo(KINDS.items())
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
        for name, value in zip('XYZ', (0, 0, 1)):
            spin = QDoubleSpinBox()
            spin.setRange(-1e6, 1e6)
            spin.setDecimals(5)
            spin.setSingleStep(.1)
            spin.setValue(value)
            spin.setMinimumWidth(45)
            normal_row.addWidget(QLabel(name))
            normal_row.addWidget(spin)
            self.normal_spins.append(spin)
        layout.addLayout(normal_row)
        self.apply_normal = QPushButton('应用方向')
        layout.addWidget(self.apply_normal)
        self.section_position = QLabel('位置 50%')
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
        row = QHBoxLayout()
        self.section_reset = QPushButton('重置')
        self.section_exit = QPushButton('退出剖切')
        row.addWidget(self.section_reset)
        row.addWidget(self.section_exit)
        layout.addLayout(row)
        layout.addWidget(note('拖动箭头平移、圆环旋转；数值输入始终可用。仅裁剪显示，不改变实体或生成截面几何。'))

    def show_tool(self, name):
        self.stack.setCurrentWidget(self.pages[name])
        self.title.setText({'measure': '测量', 'properties': '模型属性', 'explode': '爆炸视图', 'section': '剖切'}[name])
        for key in ('measure', 'properties', 'explode', 'section'):
            self.buttons[key].setChecked(key == name)
        self.card.show()
        self.reposition()

    def hide_card(self):
        self.card.hide()
        for key in ('measure', 'properties', 'explode', 'section'):
            self.buttons[key].setChecked(False)

    def reposition(self):
        width, height = self.viewport.width(), self.viewport.height()
        self.toolbar.adjustSize()
        self.toolbar.move(max(3, (width - self.toolbar.width()) // 2), max(0, height - self.toolbar.height() - 12))
        self.toolbar.raise_()
        # Keep the right-top native cube visible, including at minimum width.
        self.card.setFixedWidth(min(300, max(235, width - 210)))
        available = max(140, height - self.toolbar.height() - 36)
        self.card.setFixedHeight(min(385, available))
        self.card.move(12, max(12, height - self.toolbar.height() - self.card.height() - 24))
        self.card.raise_()

    def eventFilter(self, watched, event):
        if watched is self.viewport and event.type() in (QEvent.Resize, QEvent.Show):
            self.reposition()
        return False
