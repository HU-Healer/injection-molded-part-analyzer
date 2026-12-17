import math
from ima.ui.panels.visual import VisualCard
from PySide6.QtWidgets import QCheckBox, QPushButton, QWidget, QVBoxLayout, QFormLayout
from ima.ui.widgets import Panel, number, set_text


class DraftPanel(Panel):
    def __init__(self):
        super().__init__()
        self.card = VisualCard(self)
        self.summary = self.card.title
        self.choose = QPushButton('从模型选直边')
        self.choose.setObjectName('primary')
        self.outer.addWidget(self.choose)
        self.inspect = QPushButton('拔模检查')
        self.outer.addWidget(self.inspect)
        more = QPushButton('高级设置')
        more.setCheckable(True)
        self.outer.addWidget(more)
        advanced = QWidget()
        self.outer.addWidget(advanced)
        self.outer.addStretch()
        self.outer = QVBoxLayout(advanced)
        self.form = QFormLayout()
        self.outer.addLayout(self.form)
        advanced.hide()
        more.toggled.connect(advanced.setVisible)
        self.candidates = self.combo("出模轴候选", [("导入后推荐", None)])
        self.axis = self.field("轴向 X, Y, Z", "例如 0, 0, 1")
        self.explanation = self.note("按平面/曲面法向面积估计轴候选；不求解模具可达性、分型面和滑块。正反方向需人工选择。")
        self.candidates.currentIndexChanged.connect(self.use_candidate)
        self.confirmed = QCheckBox("我已检查并确认本实体出模方向")
        self.outer.addWidget(self.confirmed)
        self.button("反向", self.reverse)
        self.button("保存方向与确认状态", self.apply)
        self.outer.addStretch()

    def set_body(self, body, geometry=None, prepared_candidates=None):
        super().set_body(body, geometry)
        self.candidates.blockSignals(True)
        self.candidates.clear()
        if body and prepared_candidates:
            for candidate in prepared_candidates:
                self.candidates.addItem(str(candidate["axis"]), candidate)
        elif body:
            self.candidates.addItem("候选尚未准备，可手动输入", None)
        self.candidates.blockSignals(False)
        set_text(self.axis, ", ".join(str(v) for v in body.settings.draft_axis) if body and body.settings.draft_axis else None)
        self.confirmed.setChecked(bool(body and body.settings.draft_confirmed))
        axis = body.settings.draft_axis if body else None
        self.card.display('draft', '已确认方向' if self.confirmed.isChecked() else '尚未确认方向',
                          '  '.join(f'{name} {value:+.4g}' for name, value in zip('XYZ', axis))
                          if axis else '选一条直边，再按箭头确认方向')
        self.card.picture.setToolTip('开模示意图，实际方向以模型箭头为准')

    def use_candidate(self):
        candidate = self.candidates.currentData()
        if candidate:
            set_text(self.axis, ", ".join(str(v) for v in candidate["axis"]))
            self.explanation.setText(candidate["reason"])
            self.confirmed.setChecked(False)

    def reverse(self):
        values = self._values()
        set_text(self.axis, ", ".join(str(-v) for v in values))
        self.confirmed.setChecked(False)

    def _values(self):
        parts = self.axis.text().replace("，", ",").split(",")
        if len(parts) != 3:
            raise ValueError("方向需输入三个逗号分隔的数")
        values = [number(v, "方向", False) for v in parts]
        magnitude = math.hypot(*values)
        if not math.isfinite(magnitude):
            raise ValueError("方向数量级过大，请按同比例缩小后输入")
        if magnitude == 0:
            raise ValueError("方向不能为零向量")
        return [v / magnitude for v in values]

    def apply(self):
        if self.body:
            self.body.settings.draft_axis = self._values()
            self.body.settings.draft_confirmed = self.confirmed.isChecked()
            self.card.display('draft', '已确认方向' if self.confirmed.isChecked() else '尚未确认方向',
                              '  '.join(f'{name} {value:+.4g}' for name, value in zip('XYZ', self.body.settings.draft_axis)))
            self.changed.emit()
