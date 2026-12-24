from html import escape
import math
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QFormLayout, QLineEdit, QPushButton, QComboBox, QScrollArea, QTextBrowser

STATUS = {"candidate": "待确认候选", "reference": "候选参考", "exceeds_reference": "超出候选建议", "incomplete": "资料不足", "needs_confirmation": "待人工确认", "not_applicable": "不适用", "within_model": "所选模型条件内满足", "exceeds": "超出所选模型限值", "error": "分析错误", "confirmed": "人工确认", "rejected": "已排除", "sampled": "法向采样估计"}
KIND = {"solid": "实体 Solid", "surface": "曲面 Surface", "boss": "BOSS 柱", "rib": "加强筋 Rib", "snap": "卡扣 Snap-fit"}
KIND.update(lip="正止口", groove="反止口", other="其他")


def safe_hint(text):
    return '<qt>' + escape(text).replace('\n', '<br>') + '</qt>' if '<' in text or '&' in text else text


def number(text, label, optional=True):
    if not str(text).strip() and optional:
        return None
    try:
        result = float(text)
    except ValueError:
        raise ValueError(f"{label}需要数值") from None
    if not math.isfinite(result):
        raise ValueError(f"{label}必须为有限数")
    return result


def fmt(value, digits=3):
    if value is None:
        return "未设置"
    return f"{value:.{digits}f}" if isinstance(value, (int, float)) else str(value)


def rich_details(title, items):
    html = f"<h3>{escape(title)}</h3>"
    for label, value in items:
        html += f"<p><b>{escape(str(label))}</b><br>{escape(str(value)).replace(chr(10), '<br>')}</p>"
    return html


class Panel(QWidget):
    changed = Signal()
    request_faces = Signal(str)
    error = Signal(str)

    def __init__(self):
        super().__init__()
        self.body = None
        self.geometry = None
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(16, 12, 16, 12)
        self.heading = QLabel("请导入 STEP 并选择对象")
        self.heading.setTextFormat(Qt.PlainText)
        self.heading.setObjectName("panelHeading")
        self.heading.setWordWrap(True)
        self.outer.addWidget(self.heading)
        self.form = QFormLayout()
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.form.setLabelAlignment(Qt.AlignLeft)
        self.form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.outer.addLayout(self.form)

    def field(self, label, placeholder=""):
        widget = QLineEdit()
        widget.setPlaceholderText(placeholder)
        self.form.addRow(label, widget)
        return widget

    def combo(self, label, choices):
        widget = QComboBox()
        for text, key in choices:
            widget.addItem(text, key)
        self.form.addRow(label, widget)
        return widget

    def note(self, text):
        label = QLabel(text)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        label.setObjectName("muted")
        self.outer.addWidget(label)
        return label

    def button(self, text, callback):
        button = QPushButton(text)
        button.clicked.connect(lambda: self.safe(callback))
        self.outer.addWidget(button)
        return button

    def safe(self, action):
        try:
            action()
        except (ValueError, TypeError, KeyError) as error:
            self.error.emit(str(error))

    def set_body(self, body, geometry=None):
        self.body, self.geometry = body, geometry
        self.heading.setText(body.name if body else "请导入 STEP 并选择对象")
        self.setEnabled(body is not None)


def select_combo(combo, value):
    idx = combo.findData(value)
    combo.setCurrentIndex(max(0, idx))


def set_text(field, value):
    field.setText("" if value is None else str(value))
