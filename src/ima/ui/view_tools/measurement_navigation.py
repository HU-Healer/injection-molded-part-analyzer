"""Grouped measurement navigation, independent of CAD and selection state."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractScrollArea, QFrame, QHBoxLayout, QScrollArea, QSizePolicy,
    QToolButton, QVBoxLayout, QWidget, QMenu,
)

from ima.ui.view_tools.measurement_catalog import GROUPS, GROUP_LABELS, TOOLS


STYLE = """
QFrame#measurementNavigationSurface { background:#eeeeee; border:0; }
QFrame#measurementNavigation { background:#dfedfc; border:1px solid #bacbd8; border-radius:9px; }
QFrame#measurementNavigation QToolButton {
    background:transparent; border:1px solid transparent; border-radius:5px;
    padding:4px 5px; font-size:12px;
}
QFrame#measurementNavigation QToolButton:hover { background:#edf5fb; border-color:#a5c5de; }
QFrame#measurementNavigation QToolButton:checked {
    background:#075fa9; border-color:#075fa9; color:white;
}
QFrame#measurementNavigation QToolButton:disabled { color:#8b98a3; }
QScrollArea#measurementNavigationScroll { background:#dfedfc; border:0; }
QWidget#measurementNavigationContents { background:#dfedfc; }
QScrollArea#measurementNavigationScroll QScrollBar:horizontal { height:14px; }
"""


class MeasurementNavigation(QFrame):
    group_requested = Signal(str)
    tool_requested = Signal(str)
    back_requested = Signal()
    clear_requested = Signal()

    def __init__(self, viewport: QWidget):
        super().__init__(viewport)
        self.setObjectName('measurementNavigationSurface')
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setStyleSheet(STYLE)
        self.setFixedHeight(62)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.current_group = None
        self._highlighted = None
        self._compact = False
        self.group_buttons = {}
        self.tool_buttons = {}

        surface = QVBoxLayout(self)
        surface.setContentsMargins(0, 0, 0, 0)
        inner = QFrame()
        inner.setObjectName('measurementNavigation')
        surface.addWidget(inner)
        row = QHBoxLayout(inner)
        self._row = row
        row.setContentsMargins(6, 3, 6, 3)
        row.setSpacing(4)
        self.back_button = self._button('‹ 返回')
        self.back_button.setFixedWidth(60)
        self.back_button.setToolTip('返回测量类别')
        self.back_button.clicked.connect(self._back)
        row.addWidget(self.back_button)

        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName('measurementNavigationScroll')
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setSizeAdjustPolicy(QAbstractScrollArea.AdjustIgnored)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setMinimumWidth(0)
        self.scroll_area.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self._contents = QWidget()
        self._contents.setObjectName('measurementNavigationContents')
        self._tools_layout = QHBoxLayout(self._contents)
        self._tools_layout.setContentsMargins(0, 0, 0, 0)
        self._tools_layout.setSpacing(3)
        self._tools_layout.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.scroll_area.setWidget(self._contents)
        row.addWidget(self.scroll_area, 1)

        self.more_button = self._button('⋯')
        self.more_button.setMinimumWidth(28)
        self.more_button.setFixedWidth(28)
        self.more_button.setToolTip('选择测量类别或子工具')
        self.more_menu = QMenu(self.more_button)
        self.more_button.setMenu(self.more_menu)
        self.more_button.setPopupMode(QToolButton.InstantPopup)
        row.addWidget(self.more_button)
        self.more_button.hide()

        self.clear_button = self._button('清空')
        self.clear_button.setFixedWidth(60)
        self.clear_button.setToolTip('清空全部测量记录和预览')
        self.clear_button.clicked.connect(self.clear_requested.emit)
        row.addWidget(self.clear_button)

        for group in GROUPS:
            button = self._button(GROUP_LABELS[group])
            button.clicked.connect(lambda checked=False, key=group: self._group(key))
            self._tools_layout.addWidget(button)
            self.group_buttons[group] = button
        for key, spec in TOOLS.items():
            button = self._button(spec.label)
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, tool=key: self._request_tool(tool))
            self._tools_layout.addWidget(button)
            self.tool_buttons[key] = button
        self.show_group(None)

    @staticmethod
    def _button(text):
        button = QToolButton()
        button.setText(text)
        button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        button.setFixedHeight(32)
        button.setMinimumWidth(max(65, button.fontMetrics().horizontalAdvance(text) + 18))
        return button

    def show_group(self, group: str | None):
        if group is not None and group not in GROUPS:
            raise ValueError(f'未知测量类别：{group}')
        self.current_group = group
        for button in self.group_buttons.values():
            button.setVisible(group is None)
        for key, button in self.tool_buttons.items():
            visible = key in GROUPS.get(group, ())
            if self._compact and group == 'distance':
                visible = key in ('smart_distance','radius','diameter')
            button.setVisible(visible)
        self._tools_layout.invalidate()
        self._contents.setMinimumWidth(self._tools_layout.sizeHint().width())
        self._contents.adjustSize()
        self.scroll_area.horizontalScrollBar().setValue(0)
        self._populate_menu()

    def set_compact(self, compact: bool):
        """Keep navigation actions fixed; narrow tool choices use a menu."""
        self._compact = compact
        self.setFixedHeight(30 if compact else 62)
        for button in (*self.group_buttons.values(), *self.tool_buttons.values(), self.back_button, self.clear_button, self.more_button):
            button.setFixedHeight(28 if compact else 32)
        self.setMinimumWidth(156 if compact else 0)
        self._row.setContentsMargins(2 if compact else 6, 0 if compact else 3,
                                    2 if compact else 6, 0 if compact else 3)
        self._row.setSpacing(2 if compact else 4)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff if compact else Qt.ScrollBarAlwaysOn)
        self.more_button.setVisible(compact)
        self.clear_button.setFixedWidth(44 if compact else 60)

    def set_inline(self, inline):
        self.scroll_area.setVisible(not inline)
        self.clear_button.setVisible(not self._compact and not inline)
        self.more_button.setText('⋯' if inline else '更多测量')
        self.more_button.setFixedWidth(30 if inline else 86)
        self.back_button.setFixedWidth(44 if inline else 60)
        self.setMinimumWidth(78 if inline else 156)
        self.setMaximumWidth(78 if inline else 16777215)

    def _populate_menu(self):
        self.more_menu.clear()
        entries = ((key, GROUP_LABELS[key]) for key in GROUPS) if self.current_group is None else (
            (key, TOOLS[key].label) for key in GROUPS[self.current_group])
        for key, label in entries:
            action = self.more_menu.addAction(label)
            if self.current_group is None:
                action.triggered.connect(lambda checked=False, group=key: self._group(group))
            else:
                action.triggered.connect(lambda checked=False, tool=key: self._request_tool(tool))
        if self._compact:
            self.more_menu.addSeparator()
            self.more_menu.addAction('清空测量记录', self.clear_requested.emit)

    def highlight(self, tool: str | None):
        if tool is not None and tool not in TOOLS:
            raise ValueError(f'未知测量工具：{tool}')
        self._highlighted = tool
        for key, button in self.tool_buttons.items():
            button.setChecked(key == tool)

    def _group(self, group):
        self.show_group(group)
        self.group_requested.emit(group)

    def _back(self):
        self.show_group(None)
        self.back_requested.emit()

    def _request_tool(self, tool):
        # Controller acceptance, rather than QAbstractButton's toggle, owns state.
        self.highlight(self._highlighted)
        self.tool_requested.emit(tool)
