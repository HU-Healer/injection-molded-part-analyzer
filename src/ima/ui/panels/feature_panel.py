from copy import deepcopy
from PySide6.QtWidgets import QListWidget, QCheckBox
from PySide6.QtCore import Signal
from ima.domain.models import Feature
from ima.ui.widgets import Panel, KIND, STATUS, number, set_text, select_combo
from ima.ui.panels.feature_dimensions import DimensionEditor


class FeaturePanel(Panel):
    feature_selected = Signal(object)

    def __init__(self):
        super().__init__()
        self.nominal = self.field("局部名义主壁 T / mm", "由采样提出，可人工修改")
        self.nominal_confirmed = QCheckBox("确认此 T 适用于本次参考检查")
        self.outer.addWidget(self.nominal_confirmed)
        self.height_branch = self.combo("筋高参考分支", [("Covestro：h ≤ 3t_r", "3tr"), ("Eastman：h ≤ 3T", "3T")])
        self.button("保存主壁与参考分支", self.apply_nominal)
        self.list = QListWidget()
        self.list.setMinimumHeight(140)
        self.list.currentRowChanged.connect(self._selected)
        self.outer.addWidget(self.list)
        self.kind = self.combo("特征类型", [(v, k) for k, v in KIND.items() if k in {"boss", "rib", "snap", "lip", "groove", "other"}])
        self.state = self.combo("确认状态", [("待人工确认", "candidate"), ("人工确认", "confirmed"), ("排除误识别", "rejected")])
        self.dimensions = DimensionEditor()
        self.outer.addWidget(self.dimensions)
        self.kind.currentIndexChanged.connect(self._retype)
        self.evidence = self.note("自动输出仅为几何候选；未检出不表示确认不存在。选面补充需要人工尺寸与功能判断。")
        self.button("保存选中特征修正（保留原始值）", self.apply_feature)
        self.button("从模型选面补充特征", lambda: self.request_faces.emit("feature"))
        self.button("删除人工补充特征", self.delete_manual)
        self.outer.addStretch()

    def set_body(self, body, geometry=None):
        super().set_body(body, geometry)
        self.list.blockSignals(True)
        self.list.clear()
        if body:
            for feature in body.features:
                self.list.addItem(f"{KIND.get(feature.kind, feature.kind)} · {feature.id.rsplit('/', 1)[-1]} · {STATUS.get(feature.state, feature.state)}")
        self.list.blockSignals(False)
        set_text(self.nominal, body.settings.nominal_thickness_mm if body else None)
        self.nominal_confirmed.setChecked(bool(body and body.settings.nominal_confirmed))
        select_combo(self.height_branch, body.settings.rib_height_branch if body else "3tr")
        self.dimensions.clear()

    def select_feature(self, feature_id):
        if self.body:
            for i, feature in enumerate(self.body.features):
                if feature.id == feature_id:
                    self.list.setCurrentRow(i)
                    break

    def _selected(self, index):
        if not self.body or index < 0 or index >= len(self.body.features):
            return
        feature = self.body.features[index]
        self.kind.blockSignals(True)
        select_combo(self.kind, feature.kind)
        self.kind.blockSignals(False)
        select_combo(self.state, feature.state)
        self.dimensions.set_values(feature.kind, feature.dimensions)
        self.evidence.setText(feature.evidence)
        self.feature_selected.emit(feature)

    def _retype(self):
        values = self.body.features[self.list.currentRow()].dimensions if self.body and 0 <= self.list.currentRow() < len(self.body.features) else {}
        if values and self.body.features[self.list.currentRow()].kind != self.kind.currentData():
            values = {}
        self.dimensions.set_values(self.kind.currentData(), values)

    def apply_nominal(self):
        if self.body:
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
        index = self.list.currentRow()
        if self.body and 0 <= index < len(self.body.features):
            values = self.dimensions.read_values()
            feature = self.body.features[index]
            if not feature.original_dimensions:
                feature.original_dimensions = deepcopy(feature.dimensions)
            feature.dimensions = values
            if feature.kind != self.kind.currentData():
                feature.evidence = "人工改类，原识别依据仅供追溯。" + feature.evidence
                feature.kind = self.kind.currentData()
            feature.state = self.state.currentData()
            self.changed.emit()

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
        index = self.list.currentRow()
        if self.body and 0 <= index < len(self.body.features):
            feature = self.body.features[index]
            if feature.origin != "manual":
                raise ValueError("自动候选请使用“排除误识别”，以保留识别追溯记录")
            self.body.features.pop(index)
            self.changed.emit()
