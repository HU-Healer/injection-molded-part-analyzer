"""Selectable, plain-text result batches with stable-ID delete requests."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget,
)

if TYPE_CHECKING:
    from ima.cad.measurements import Measurement


REFERENCES = {'face': 'F', 'edge': 'E', 'vertex': 'V', 'point': '面上点F',
              'wire': 'W', 'body': '对象'}


def _source_text(pick, bodies):
    body = bodies.get(pick.body_id)
    name = body.name if body is not None else '对象引用未找到'
    reference = REFERENCES.get(pick.kind, pick.kind)
    if pick.index:
        reference += str(pick.index)
    text = f'{name} [{pick.body_id}] / {reference}'
    if pick.point is not None:
        text += ' / 原坐标点 (' + ', '.join(f'{value:.6g}' for value in pick.point) + ') mm'
    return text


def _batch_text(record_id, results, bodies):
    lines = [f'记录 {record_id}']
    for result in results:
        lines.append(f'{result.label}：{result.value:.6g} {result.unit}'.rstrip())
        lines.append('来源：' + '；'.join(_source_text(pick, bodies) for pick in result.picks))
        lines.append('定义：' + result.definition)
    return '\n'.join(lines)


class MeasurementRecords(QWidget):
    delete_requested = Signal(int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.delete_buttons = {}
        self._record_count = 0
        self._plain_text = ''
        self.setMinimumHeight(125)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName('measurementRecordsScroll')
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setStyleSheet('''
            QScrollArea#measurementRecordsScroll {
                background:#f4f8fb; border:1px solid #d9e4ec; border-radius:4px;
            }
            QWidget#measurementRecordsContents { background:#f4f8fb; }
            QFrame#measurementRecord { background:white; border:1px solid #d9e4ec; border-radius:4px; }
            QFrame#measurementRecord QLabel { background:transparent; border:0; font-size:12px; }
            QFrame#measurementRecord QToolButton {
                background:transparent; border:0; border-radius:3px; font-size:17px;
            }
            QFrame#measurementRecord QToolButton:hover { background:#fbe7e7; color:#a32121; }
        ''')
        self._contents = QWidget()
        self._contents.setObjectName('measurementRecordsContents')
        self._records_layout = QVBoxLayout(self._contents)
        self._records_layout.setContentsMargins(4, 4, 4, 4)
        self._records_layout.setSpacing(5)
        self._records_layout.setAlignment(Qt.AlignTop)
        self.scroll_area.setWidget(self._contents)
        layout.addWidget(self.scroll_area)

    def set_records(self, records: list[tuple[int, tuple[Measurement, ...]]], document):
        self._clear()
        bodies = {body.id: body for body in document.project.bodies} if document is not None else {}
        texts = []
        for record_id, results in records:
            text = _batch_text(record_id, results, bodies)
            texts.append(text)
            frame = QFrame()
            frame.setObjectName('measurementRecord')
            row = QHBoxLayout(frame)
            row.setContentsMargins(7, 5, 4, 5)
            row.setSpacing(4)
            row.addWidget(self._label(text), 1)
            button = QToolButton()
            button.setText('×')
            button.setFixedSize(24, 24)
            button.setToolTip(f'删除测量记录 {record_id}')
            button.setAccessibleName(f'删除测量记录 {record_id}')
            button.clicked.connect(lambda checked=False, key=record_id: self.delete_requested.emit(key))
            row.addWidget(button, 0, Qt.AlignTop)
            self.delete_buttons[record_id] = button
            self._records_layout.addWidget(frame)
            self._record_count += 1
        self._plain_text = '\n\n'.join(texts)

    def toPlainText(self):
        return self._plain_text

    def setPlainText(self, text):
        self._clear()
        self._plain_text = text
        if text:
            self._records_layout.addWidget(self._label(text))

    def count(self):
        return self._record_count

    @staticmethod
    def _label(text):
        label = QLabel()
        label.setTextFormat(Qt.PlainText)
        label.setText(text)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        return label

    def _clear(self):
        while self._records_layout.count():
            widget = self._records_layout.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.delete_buttons.clear()
        self._record_count = 0
        self._plain_text = ''
