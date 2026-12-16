"""Single-body, explicit classification and straight-pull review tools."""
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QPushButton,
                               QComboBox, QLabel, QDoubleSpinBox)
from ima.ui.feature_overlay import NAMES
from ima.features.draft_check import check_draft
from ima.domain.models import Feature


LEGEND = {'blocked': ('疑似遮挡', '#e33b39'), 'zero': ('近零度', '#ff9b13'),
          'low': ('斜度不足', '#ecc800'), 'mixed': ('跨方向', '#9247ce'),
          'plus': ('正向', '#27b593'), 'minus': ('反向', '#408ae2'), 'unknown': ('未判定', '#8290a0')}


def row(layout):
    line = QHBoxLayout()
    line.setSpacing(5)
    layout.addLayout(line)
    return line


def button(line, text, action):
    item = QPushButton(text)
    item.clicked.connect(action)
    line.addWidget(item)
    return item


class ReviewTools(QWidget):
    def __init__(self, window):
        super().__init__()
        self.w = window
        self.mode = None
        self.report = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        self.choice = QWidget()
        layout.addWidget(self.choice)
        box = QVBoxLayout(self.choice)
        box.setContentsMargins(0, 0, 0, 0)
        line = row(box)
        self.items = QComboBox()
        self.items.setMinimumWidth(200)
        self.items.currentIndexChanged.connect(self.focus_item)
        line.addWidget(self.items)
        self.next = button(line, '跳过 · 下一处', self.advance)
        self.manual = button(line, '手动选面', lambda: self.items.setCurrentIndex(0))
        self.hint = QLabel()
        line.addWidget(self.hint, 1)
        button(line, '完成识别', lambda: self.reset())
        line = row(box)
        line.addWidget(QLabel('将高亮区域标为'))
        self.types = {k: button(line, title, lambda checked=False, key=k: self.assign(key))
                      for k, title in NAMES.items()}
        self.reject = button(line, '排除', lambda: self.assign(None))
        line.addStretch()
        self.draft = QWidget()
        layout.addWidget(self.draft)
        box = QVBoxLayout(self.draft)
        box.setContentsMargins(0, 0, 0, 0)
        line = row(box)
        line.addWidget(QLabel('出模方向'))
        self.axis = QComboBox()
        self.axis.addItem('请选择')
        for i, name in enumerate('XYZ'):
            for sign in (1, -1):
                self.axis.addItem(('+' if sign == 1 else '-')+name, [int(j == i)*sign for j in range(3)])
        line.addWidget(self.axis)
        line.addWidget(QLabel('目标斜度'))
        self.limit = QDoubleSpinBox()
        self.limit.setRange(.02, 89.99)
        self.limit.setValue(1.)
        self.limit.setSuffix('°')
        self.limit.setSingleStep(.1)
        line.addWidget(self.limit)
        self.run = button(line, '开始检查', self.check)
        self.run.setObjectName('primary')
        self.info = QLabel()
        line.addWidget(self.info, 1)
        button(line, '关闭', lambda: self.reset())
        line = row(box)
        self.legend = {}
        for key, (title, color) in LEGEND.items():
            item = button(line, title, lambda checked=False, k=key: self.paint(k))
            item.setStyleSheet(f'QPushButton{{border-bottom:4px solid {color}}}')
            self.legend[key] = item
        self.all_faces = button(line, '全部', self.paint)
        line.addStretch()
        self.details = QLabel()
        self.details.setWordWrap(True)
        box.addWidget(self.details)
        self.axis.currentIndexChanged.connect(self.clear_result)
        self.limit.valueChanged.connect(self.clear_result)
        self.hide()

    def reset(self, restore=True):
        if self.mode:
            self.mode = self.report = None
            self.hide()
            self.w.viewport.clear_overlays()
            self.w.selection_combo.setEnabled(not self.w.runner.busy and not self.w.importer.busy)
            self.w.selection_combo.setCurrentIndex(self.previous_selection)
            self.w.end_pick()
            if restore and self.w.document:
                self.w.feature_overlay.bind(self.w.document)

    def start(self, mode):
        w = self.w
        b = w.current_body
        if not b or not b.visible or not b.valid or b.kind != 'solid':
            w.show_error('请先选择一个可见的有效封闭实体')
            return
        self.reset(False)
        w.end_pick()
        w.view_tools.before_engineering_pick()
        if mode == 'review' and not b.features:
            doc = w.document
            w.runner.start(lambda cancel, progress: ('review', b.id, w.service.recognize_only(doc, b.id, cancel, progress)))
            return
        self.open_mode(mode)

    def open_mode(self, mode, index=1):
        w = self.w
        self.previous_selection = w.selection_combo.currentIndex()
        w.selection_combo.setCurrentIndex(w.selection_combo.findData('face'))
        w.selection_combo.setEnabled(False)
        self.mode = mode
        w.feature_overlay.hide()
        w.viewport.clear_overlays()
        w.viewport.set_selection_mode('face')
        self.choice.setVisible(mode == 'review')
        self.draft.setVisible(mode == 'draft')
        self.show()
        if mode == 'review':
            features = w.current_body.features
            self.items.blockSignals(True)
            self.items.clear()
            self.items.addItem('手动补充 · 直接点模型')
            for i, f in enumerate(features, 1):
                state = {'candidate':'待确认', 'confirmed':'已确认', 'rejected':'已排除'}[f.state]
                self.items.addItem(f'{i} / {len(features)}    {state} · {NAMES.get(f.kind, f.kind)}')
            self.items.setCurrentIndex(min(index, len(features)))
            self.items.blockSignals(False)
            self.focus_item(self.items.currentIndex())
        else:
            if self.axis.count() > 7:
                self.axis.removeItem(7)
            s = w.current_body.settings
            if s.draft_confirmed and s.draft_axis:
                self.axis.addItem('已确认方向', s.draft_axis)
                self.axis.setCurrentIndex(7)
            else:
                self.axis.setCurrentIndex(0)
            self.clear_result()

    def advance(self):
        self.items.setCurrentIndex(self.items.currentIndex() % (self.items.count()-1) + 1)

    def focus_item(self, index):
        self.faces = []
        self.next.setEnabled(self.items.count() > 1)
        self.reject.setEnabled(index > 0)
        for item in self.types.values():
            item.setEnabled(index > 0)
        if index > 0:
            f = self.w.current_body.features[index-1]
            self.w.feature_overlay.display('all', f)
            self.hint.setText('只确认类型，尺寸需复核。可点模型切换区域。')
        else:
            self.w.viewport.clear_overlays()
            self.hint.setText('点击添加或移除面，再选类型。可补充正、反止口。')

    def pick(self, face):
        if self.mode == 'draft':
            if self.report:
                key = next(k for k, ids in self.report.groups.items() if face in ids)
                span = self.report.angles.get(face)
                label = f'{span[0]:+.2f}° 至 {span[1]:+.2f}°' if span else '无有效角度'
                self.info.setText(f'面 {face} · {LEGEND[key][0]} · {label}')
            return
        if self.items.currentIndex():
            for i, f in enumerate(self.w.current_body.features, 1):
                if face in f.face_ids:
                    self.items.setCurrentIndex(i)
                    return
            self.items.setCurrentIndex(0)
        if face in self.faces:
            self.faces.remove(face)
        else:
            self.faces.append(face)
        self.w.viewport.clear_overlays()
        if self.faces:
            self.w.feature_overlay.paint({(self.w.current_body.id, 'pick'): self.faces}, {'pick': (1., .34, .02)})
        self.hint.setText(f'已选 {len(self.faces)} 张面 · 点同一面可取消，选类型完成标注')
        for item in self.types.values():
            item.setEnabled(bool(self.faces))

    def assign(self, kind):
        w = self.w
        b = w.current_body
        i = self.items.currentIndex()
        if not i:
            if not self.faces or not kind:
                return
            existing = {f.id for f in b.features}
            key = next(f'{b.id}/manual:{j}' for j in range(1, len(existing)+2) if f'{b.id}/manual:{j}' not in existing)
            b.features.append(Feature(key, b.id, kind, self.faces[:], origin='manual', evidence='人工选面，未核实尺寸与配合'))
            i = len(b.features)
        f = b.features[i-1]
        if kind and f.kind != kind:
            f.original_dimensions = f.original_dimensions or f.dimensions.copy()
            f.dimensions = {}
            f.evidence = '人工改类，原识别依据仅供追溯。' + f.evidence
            f.kind = kind
        f.state = 'confirmed' if kind else 'rejected'
        w._settings_changed()
        self.open_mode('review', i)
        w.statusBar().showMessage('已更新当前区域。点击“保存项目”保留标注。', 5000)

    def clear_result(self):
        self.report = None
        self.w.viewport.clear_overlays()
        self.run.setEnabled(bool(self.axis.currentData()))
        self.info.setText('1° 为示例，请按实际要求设置')
        self.details.setText('仅检查当前实体沿所选轴的两个开模方向。分型面、滑块和其他零件需另行复核。')
        for item in [*self.legend.values(), self.all_faces]:
            item.hide()

    def check(self):
        b = self.w.current_body
        g = self.w.document.geometries[b.id]
        direction, limit = self.axis.currentData(), self.limit.value()
        self.w.runner.start(lambda cancel, progress: check_draft(b, g, direction, limit, cancel, progress))

    def show_result(self, report):
        if self.mode != 'draft' or report.body_id != self.w.current_body_id:
            return
        self.report = report
        self.w.statusBar().clearMessage()
        for k, item in self.legend.items():
            item.setText(f'{LEGEND[k][0]}  {len(report.groups.get(k, []))}')
            item.show()
        self.all_faces.show()
        self.info.setText('点模型查看面角度，点颜色单独高亮')
        warning = '存在疑似遮挡，请复核倒扣' if report.groups.get('blocked') else '采样未检出直线遮挡'
        self.details.setText(warning + '。每面按优先级归一类，近零度为 ±0.01° 以内。正反向对应两侧开模，采样无法保证出模。')
        self.paint()

    def paint(self, key=None):
        palette = {k: tuple(int(c[i:i+2], 16)/255 for i in (1,3,5)) for k, (_,c) in LEGEND.items()}
        self.w.viewport.clear_overlays()
        self.w.feature_overlay.paint({(self.report.body_id, k): ids for k, ids in self.report.groups.items()
                                      if not key or k == key}, palette)
