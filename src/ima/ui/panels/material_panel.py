import json
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                               QListWidget, QLineEdit, QTabWidget, QScrollArea)
from ima.ui.widgets import Panel, number, set_text, select_combo
from ima.ui.panels.visual import VisualCard


class MaterialEditor(Panel):
    def __init__(self):
        super().__init__()
        self.heading.hide()
        self.family = self.combo("材料族", [("未指定", ""), *[(v, v) for v in ("ABS", "POM", "PA", "PC", "PP", "PET", "PBT", "PE", "其他")]])
        self.fields = {}
        for key, label, hint in [
            ("grade", "供应商 / 牌号", "输入具体牌号"),
            ("density_g_cm3", "密度 / g·cm⁻³", "选填；提供后用于模型质量"),
            ("density_source", "密度来源", "供应商资料、状态及页码；不采用默认密度"),
            ("fiber_fraction_pct", "玻纤 / %", "无填料明确填 0"),
            ("elastic_modulus_mpa", "弹性模量 E / MPa", "匹配工况、方向和应变范围"),
            ("allowable_stress_mpa", "许用应力 / MPa", "不是直接套用断裂强度"),
            ("allowable_strain", "许用应变 / 无量纲", "例如 0.01 表示 1%"),
            ("reference_temperature_c", "数据温度 / °C", "材料试验/许用数据温度"),
            ("moisture_state", "数据湿度状态", "如 dry / conditioned"),
            ("direction_basis", "方向性数据依据", "GF 需与计算方向匹配"),
            ("allowable_basis", "许用值依据", "准则、状态与安全系数出处"),
            ("source", "数据来源", "资料、页码或网址"),
            ("version", "数据版本", "原始数据版本/日期"),
        ]:
            self.fields[key] = self.field(label, hint)
        self.outer.addStretch()

    def load(self, material):
        select_combo(self.family, material.get('family', ''))
        for key, field in self.fields.items():
            set_text(field, material.get(key))

    def read(self):
        numeric = {'fiber_fraction_pct', 'elastic_modulus_mpa', 'allowable_stress_mpa', 'allowable_strain', 'reference_temperature_c', 'density_g_cm3'}
        material = {'family': self.family.currentData()}
        for key, field in self.fields.items():
            material[key] = number(field.text(), key) if key in numeric else field.text().strip()
        if material['density_g_cm3'] is not None:
            if material['density_g_cm3'] <= 0:
                raise ValueError('密度必须大于零（g/cm³）')
            if not material['density_source']:
                raise ValueError('请填写密度来源后再保存')
        fraction = material['fiber_fraction_pct']
        if fraction is not None and not 0 <= fraction <= 100:
            raise ValueError('玻纤含量应为 0 至 100%')
        return material


def label(material):
    return '  ·  '.join(filter(None, (material.get('family'), material.get('grade')))) or '未指定'


class MaterialLibrary(QDialog):
    def __init__(self, parent, current, settings=None):
        super().__init__(parent)
        self.setWindowTitle('选择材料')
        self.resize(680, 590)
        from ima.ui.app_identity import app_settings
        self.settings = settings if settings is not None else app_settings()
        corrupt = False
        try:
            self.saved = json.loads(self.settings.value('grades', '[]'))
            if not isinstance(self.saved, list) or not all(
                isinstance(row, dict) and all(row.get(k) is None or isinstance(row[k], str)
                                              for k in ('family', 'grade'))
                for row in self.saved
            ):
                raise ValueError('无效材料记录')
        except (ValueError, TypeError, RecursionError):
            self.saved = []
            corrupt = True
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜索材料族、供应商或牌号')
        if corrupt:
            warning = QLabel('本机材料库数据损坏，已暂时跳过。请先备份原记录再保存新材料。')
            warning.setWordWrap(True)
            layout.addWidget(warning)
        layout.addWidget(self.search)
        self.tabs = QTabWidget()
        self.list = QListWidget()
        self.tabs.addTab(self.list, '材料库')
        self.editor = MaterialEditor()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.editor)
        self.tabs.addTab(scroll, '添加材料')
        layout.addWidget(self.tabs)
        self.error = QLabel()
        self.error.setTextFormat(Qt.PlainText)
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        line = QHBoxLayout()
        layout.addLayout(line)
        self.add = QPushButton('添加材料')
        line.addWidget(self.add)
        line.addStretch()
        cancel = QPushButton('取消')
        cancel.clicked.connect(self.reject)
        line.addWidget(cancel)
        self.use = QPushButton('使用所选材料')
        self.use.setObjectName('primary')
        line.addWidget(self.use)
        self.use.clicked.connect(self.commit)
        self.use.setDefault(True)
        self.add.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        self.tabs.currentChanged.connect(self.change_tab)
        self.list.itemDoubleClicked.connect(lambda _: self.commit())
        self.search.textChanged.connect(self.filter)
        self.list.currentRowChanged.connect(self.describe)
        self.entries = [dict(current), *self.saved, *[{'family':self.editor.family.itemData(i)} for i in range(self.editor.family.count())]]
        self.list.addItems(['当前零件    '+label(current)] + ['我的材料    '+label(m) for m in self.saved] +
                           ['通用材料    '+label(m) for m in self.entries[1+len(self.saved):]])
        self.list.setCurrentRow(0)

    def describe(self, index):
        self.use.setEnabled(index >= 0)
        if index < 0:
            self.error.setText('未找到匹配材料')
            return
        m = self.entries[index]
        self.error.setText(f"{label(m)}    密度 {m.get('density_g_cm3') or '未指定'}    来源 {m.get('source') or '未指定'}")

    def filter(self, text):
        matches = []
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(text.casefold().strip() not in item.text().casefold())
            if not item.isHidden():
                matches.append(i)
        self.list.setCurrentRow(matches[0] if matches else -1)

    def change_tab(self, index):
        self.search.setVisible(not index)
        self.add.setVisible(not index)
        self.use.setText('保存并使用' if index else '使用所选材料')
        if index:
            self.use.setEnabled(True)
            self.error.clear()
        else:
            self.describe(self.list.currentRow())

    def commit(self):
        if self.tabs.currentIndex():
            try:
                m = self.editor.read()
                if not m['family'] or not m['grade']:
                    raise ValueError('请选择材料族并填写供应商或牌号')
                if any(label(m).casefold() == label(v).casefold() for v in self.saved):
                    raise ValueError('材料库中已有相同牌号，请选择已有材料或区分牌号')
                self.settings.setValue('grades', json.dumps([m, *self.saved], ensure_ascii=False))
                self.settings.sync()
                if self.settings.status() != QSettings.NoError:
                    raise ValueError('本机材料库写入失败')
            except ValueError as exc:
                self.error.setText(str(exc))
                return
        elif self.list.currentRow() >= 0:
            m = self.entries[self.list.currentRow()]
        else:
            return
        self.material = dict(m)
        self.accept()


class MaterialPanel(Panel):
    def __init__(self):
        super().__init__()
        self.card = VisualCard(self)
        self.summary = self.card.title
        self.choose = QPushButton('选择材料')
        self.choose.setObjectName('primary')
        self.choose.clicked.connect(self.select_material)
        self.form.addRow(self.choose)
        self.conditions = QPushButton('使用工况  ▾')
        self.conditions.setCheckable(True)
        self.form.addRow(self.conditions)
        self.environment = {}
        for key, label, hint in [("temperature_c", "使用温度 / °C", "与数据温度分别保存"), ("duration_h", "载荷持续 / h", "需明确，首版仅短期 ≤ 1h"), ("moisture_state", "使用湿度状态", "如 dry / conditioned"), ("chemical", "化学接触", "无接触明确填 none"), ("fiber_direction", "纤维方向假设", "未知 / 已知方向及坐标系")]:
            self.environment[key] = self.field(label, hint)
        self.save = self.button("保存工况", self.apply)
        self.conditions.toggled.connect(self.show_conditions)
        self.show_conditions(False)
        self.outer.addStretch()

    def show_conditions(self, visible):
        for field in self.environment.values():
            self.form.setRowVisible(field, visible)
        self.save.setVisible(visible)
        self.conditions.setText('收起使用工况  ▴' if visible else '设置使用工况  ▾')

    def display_material(self, material):
        density = material.get('density_g_cm3')
        caption = f'密度  {density:g} g/cm³' if density else '尚未提供密度'
        self.card.display('material', label(material), caption)

    def set_body(self, body, geometry=None):
        super().set_body(body, geometry)
        material = body.settings.material if body else {}
        conditions = body.settings.conditions if body else {}
        self.display_material(material)
        self.conditions.setChecked(any(value is not None and value != '' for value in conditions.values()) or conditions.get('chemical') == '')
        for key, field in self.environment.items():
            value = conditions.get(key)
            set_text(field, "none" if key == "chemical" and value == "" else value)

    def select_material(self):
        dialog = MaterialLibrary(self, self.body.settings.material)
        if dialog.exec() and self.body.settings.material != dialog.material:
            pending = {key: field.text() for key, field in self.environment.items()}
            self.body.settings.material = dialog.material
            self.display_material(dialog.material)
            self.changed.emit()
            for key, field in self.environment.items():
                field.setText(pending[key])
        dialog.deleteLater()

    def apply(self):
        if not self.body:
            return
        conditions = {key: number(field.text(), key) if key in {"temperature_c", "duration_h"} else field.text().strip() for key, field in self.environment.items()}
        chemical = conditions["chemical"]
        conditions["chemical"] = "" if chemical.casefold() in {"none", "无", "无接触"} else chemical or None
        self.body.settings.conditions = conditions
        self.changed.emit()
