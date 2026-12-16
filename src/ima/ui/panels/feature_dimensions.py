"""Engineering dimension fields; preserves unedited geometric evidence."""
from copy import deepcopy
from PySide6.QtWidgets import QWidget, QFormLayout, QLineEdit, QCheckBox
from ima.ui.widgets import number

LABELS = {"outer_diameter_mm": "外径 / mm", "inner_diameter_mm": "内径 / mm", "height_mm": "高度 / mm", "wall_mm": "柱壁厚 / mm", "thickness_mm": "厚度 / mm", "length_mm": "长度 / mm", "effective_length_mm": "有效臂长 / mm", "width_mm": "宽度 / mm", "hook_height_mm": "钩高 / mm", "hook_length_mm": "钩长 / mm"}
DEFAULTS = {"boss": ["outer_diameter_mm", "inner_diameter_mm", "height_mm", "wall_mm"], "rib": ["thickness_mm", "height_mm", "length_mm"], "snap": ["effective_length_mm", "length_mm", "width_mm", "thickness_mm", "hook_height_mm", "hook_length_mm"]}


def display_mm(value):
    return '' if value is None else f'{value:.4f}'.rstrip('0').rstrip('.')


class DimensionEditor(QWidget):
    def __init__(self):
        super().__init__()
        self.form = QFormLayout(self)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.fields = {}
        self.baseline = {}
        self.coaxial = None

    def set_values(self, kind, values):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.fields = {}
        self.baseline = deepcopy(values)
        self.coaxial = None
        keys = list(DEFAULTS.get(kind, []))
        keys.extend(k for k in values if k in LABELS and k not in keys)
        for key in keys:
            field = QLineEdit()
            field.setPlaceholderText("未测量 / 未指定")
            field.setText(display_mm(values.get(key)))
            self.form.addRow(LABELS[key], field)
            self.fields[key] = field
        if kind == "boss":
            self.coaxial = QCheckBox("确认内外径同轴且来自同一高度截面")
            self.coaxial.setChecked(values.get("coaxial_same_section") is True)
            self.form.addRow(self.coaxial)

    def read_values(self):
        values = deepcopy(self.baseline)
        for key, field in self.fields.items():
            if field.text() == display_mm(self.baseline.get(key)):
                continue
            value = number(field.text(), LABELS[key])
            if value is None:
                values.pop(key, None)
            elif value <= 0:
                raise ValueError(f"{LABELS[key]}必须为正数")
            else:
                values[key] = value
        if self.coaxial is not None:
            values["coaxial_same_section"] = self.coaxial.isChecked()
        return values

    def clear(self):
        self.set_values(None, {})
