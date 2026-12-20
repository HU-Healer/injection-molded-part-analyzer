from copy import deepcopy
from PySide6.QtWidgets import QComboBox, QCheckBox, QFormLayout, QWidget, QVBoxLayout
from PySide6.QtCore import Signal
from ima.domain.models import Feature
from ima.ui.widgets import Panel, KIND, number, select_combo
from ima.ui.panels.feature_dimensions import DimensionEditor, display_mm
from ima.ui.panels.visual import VisualCard


class FeaturePanel(Panel):
    feature_selected = Signal(object)

    def __init__(self):
        super().__init__()
        self.card = VisualCard(self)
        self.list = QComboBox()
        self.list.setPlaceholderText('请先点击上方「找筋位和柱」')
        self.list.currentIndexChanged.connect(self._selected)
        self.form.addRow('当前特征', self.list)
        self.kind = self.combo("特征类型", [(v, k) for k, v in KIND.items() if k in {"boss", "rib", "snap", "lip", "groove", "other"}])
        self.state = self.combo("确认状态", [("待人工确认", "candidate"), ("人工确认", "confirmed"), ("排除误识别", "rejected")])
        self.dimensions = DimensionEditor()
        self.outer.addWidget(self.dimensions)
        self.kind.currentIndexChanged.connect(self._retype)
        self.state.currentIndexChanged.connect(self.refresh_card)
        self.save = self.button('保存修改', self.apply_feature)
        self.save.setObjectName('primary')
        self.more = self.button('更多设置', self.toggle_more)
        self.more.setCheckable(True)
        self.extra = QWidget()
        self.outer.addWidget(self.extra)
        self.extra.hide()
        outer, form = self.outer, self.form
        self.outer = QVBoxLayout(self.extra)
        self.form = QFormLayout()
        self.outer.addLayout(self.form)
        self.nominal = self.field('主壁厚 / mm', '输入测量值')
        self.nominal_confirmed = QCheckBox('用此壁厚检查筋位')
        self.outer.addWidget(self.nominal_confirmed)
        self.height_branch = self.combo('筋高参考', [('Covestro：h ≤ 3t_r', '3tr'), ('Eastman：h ≤ 3T', '3T')])
        self.button('保存壁厚设置', self.apply_nominal)
        self.evidence = self.note('')
        self.outer, self.form = outer, form
        self.outer.addStretch()

    def toggle_more(self):
        self._show_coaxial()
        self.extra.setVisible(self.more.isChecked())
        self.more.setText('收起设置' if self.more.isChecked() else '更多设置')

    def _show_coaxial(self):
        if self.dimensions.coaxial is not None:
            self.dimensions.coaxial.setVisible(self.more.isChecked())

    def set_body(self, body, geometry=None):
        super().set_body(body, geometry)
        self.list.blockSignals(True)
        self.list.clear()
        if body:
            for i, feature in enumerate(body.features, 1):
                self.list.addItem(f"{i}  {KIND.get(feature.kind, feature.kind)}")
        self.list.setCurrentIndex(0)
        self.list.blockSignals(False)
        self.nominal.setText(display_mm(body.settings.nominal_thickness_mm if body else None))
        self.nominal_confirmed.setChecked(bool(body and body.settings.nominal_confirmed))
        select_combo(self.height_branch, body.settings.rib_height_branch if body else "3tr")
        self.dimensions.clear()
        self.evidence.clear()
        for widget in (self.kind, self.state, self.save, self.list):
            widget.setEnabled(bool(self.list.count()))
        if self.list.count():
            self._selected(0, highlight=False)
        else:
            self.card.display('other', '暂无特征', '点击上方「找筋位和柱」')

    def refresh_card(self):
        kind = self.kind.currentData()
        self.card.display(kind, self.list.currentText().split('  ')[0] + '  ' + self.kind.currentText(),
                          f'{self.state.currentText()}    ·    共 {self.list.count()} 处')
        self.card.picture.setToolTip('结构类型示意，实际尺寸见下方')

    def select_feature(self, feature_id):
        if self.body:
            for i, feature in enumerate(self.body.features):
                if feature.id == feature_id:
                    if self.list.currentIndex() == i:
                        self._selected(i)
                    else:
                        self.list.setCurrentIndex(i)
                    break

    def _selected(self, index, highlight=True):
        if not self.body or index < 0 or index >= len(self.body.features):
            return
        feature = self.body.features[index]
        self.kind.blockSignals(True)
        self.kind.model().item(self.kind.findData('snap')).setEnabled(feature.kind == 'snap')
        select_combo(self.kind, feature.kind)
        self.kind.blockSignals(False)
        select_combo(self.state, feature.state)
        self.dimensions.set_values(feature.kind, feature.dimensions)
        self.refresh_card()
        self._show_coaxial()
        self.evidence.setText(feature.evidence)
        if highlight:
            self.feature_selected.emit(feature)

    def _retype(self):
        self.refresh_card()
        values = self.body.features[self.list.currentIndex()].dimensions if self.body and 0 <= self.list.currentIndex() < len(self.body.features) else {}
        if values and self.body.features[self.list.currentIndex()].kind != self.kind.currentData():
            values = {}
        self.dimensions.set_values(self.kind.currentData(), values)
        self._show_coaxial()

    def apply_nominal(self):
        if self.body:
            value = self.body.settings.nominal_thickness_mm
            if self.nominal.text() != display_mm(value):
                value = number(self.nominal.text(), "名义壁厚")
            if value is None and self.nominal_confirmed.isChecked():
                raise ValueError("名义壁厚为空，不能标记为已确认；请先检查并输入测量候选")
            if value is not None and value <= 0:
                raise ValueError("名义壁厚必须为正数")
            self.body.settings.nominal_thickness_mm = value
            self.body.settings.nominal_confirmed = self.nominal_confirmed.isChecked()
            self.body.settings.rib_height_branch = self.height_branch.currentData()
            self.changed.emit()

    def apply_feature(self):
        index = self.list.currentIndex()
        if self.body and 0 <= index < len(self.body.features):
            values = self.dimensions.read_values()
            feature = self.body.features[index]
            if self.kind.currentData() == 'snap' and feature.kind != 'snap':
                raise ValueError('请先手动选面标注卡扣，或使用装配体卡扣检查')
            if not feature.original_dimensions:
                feature.original_dimensions = deepcopy(feature.dimensions)
            feature.dimensions = values
            if feature.kind != self.kind.currentData():
                feature.evidence = "人工改类，原识别依据仅供追溯。" + feature.evidence
                feature.kind = self.kind.currentData()
            feature.state = self.state.currentData()
            self.changed.emit()
            self.select_feature(feature.id)

    def add_manual(self, face_ids):
        if not self.body or not face_ids:
            return
        existing = {f.id for f in self.body.features}
        index = 1
        while f"{self.body.id}/manual:{index}" in existing:
            index += 1
        feature = Feature(id=f"{self.body.id}/manual:{index}", body_id=self.body.id, kind=self.kind.currentData(), face_ids=list(face_ids), origin="manual", evidence="人工选面补充；尺寸尚需输入并确认", state="candidate")
        self.body.features.append(feature)
        self.changed.emit()
        self.select_feature(feature.id)

    def delete_manual(self):
        index = self.list.currentIndex()
        if self.body and 0 <= index < len(self.body.features):
            feature = self.body.features[index]
            if feature.origin != "manual":
                raise ValueError("自动候选请使用“排除误识别”，以保留识别追溯记录")
            self.body.features.pop(index)
            self.changed.emit()
