"""Single-body, explicit classification and straight-pull review tools."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QPushButton,
                               QComboBox, QLabel, QDoubleSpinBox)
from ima.ui.feature_overlay import NAMES
from ima.features.draft_check import check_draft
from ima.domain.models import Feature
from ima.ui.pull_direction import straight_edge, show_arrow


LEGEND = {'blocked': ('疑似遮挡', '#e33b39'), 'zero': ('近零度', '#ff9b13'),
          'low': ('斜度不足', '#ecc800'), 'mixed': ('跨方向', '#9247ce'),
          'plus': ('正向', '#27b593'), 'minus': ('反向', '#408ae2'), 'unknown': ('未判定', '#8290a0')}


DRAFT_HELP = {
    'blocked': '沿开模方向移动时，部分位置可能被同一零件挡住。请检查是否有倒扣，或是否需要侧向抽芯。',
    'zero': '局部斜度在 ±0.01° 以内，几乎没有拔模。脱模时可能擦伤表面，建议检查侧壁。',
    'low': '局部斜度小于你设置的目标。请核对该处是否需要加大斜度。',
    'mixed': '同一张面有的地方朝正向，有的朝反向。请检查分型线是否需要经过这张面。',
    'plus': '这张面朝箭头方向，采样斜度达到目标。仍需结合分型位置判断能否脱模。',
    'minus': '这张面朝箭头的反方向，采样斜度达到目标。反向本身不代表倒扣。',
    'unknown': '这张面没有取得可靠的角度数据。请放大查看或手动测量，不能按合格处理。',
}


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
        self.screen = None
        self.mode = None
        self.report = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        from ima.ui.snap_results import SnapResults
        self.snaps = SnapResults(self)
        layout.addWidget(self.snaps)
        self.choice = QWidget()
        layout.addWidget(self.choice)
        box = QVBoxLayout(self.choice)
        box.setContentsMargins(0, 0, 0, 0)
        line = row(box)
        self.items = QComboBox()
        self.items.setMinimumWidth(200)
        self.items.currentIndexChanged.connect(self.focus_item)
        line.addWidget(self.items)
        self.show_all = button(line, '全部高亮', lambda: self.items.setCurrentIndex(0 if self.screen is not None else -1))
        self.to_project = button(line, '转入特征确认', self.confirm_screen)
        self.next = button(line, '跳过 · 下一处', self.advance)
        self.manual = button(line, '手动选面', lambda: self.items.setCurrentIndex(0))
        self.hint = QLabel()
        self.hint.setTextFormat(Qt.PlainText)
        line.addWidget(self.hint, 1)
        button(line, '完成识别', lambda: self.reset())
        line = row(box)
        self.assign_label = QLabel('将高亮区域标为')
        line.addWidget(self.assign_label)
        self.types = {k: button(line, title, lambda checked=False, key=k: self.assign(key))
                      for k, title in NAMES.items()}
        self.reject = button(line, '排除', lambda: self.assign(None))
        line.addStretch()
        self.draft = QWidget()
        layout.addWidget(self.draft)
        box = QVBoxLayout(self.draft)
        box.setContentsMargins(0, 0, 0, 0)
        line = row(box)
        self.edge_button = button(line, '选直边', self.begin_edge)
        self.edge_button.setCheckable(True)
        self.anchor = self.edge = None
        self.picking_edge = False
        self.w.viewport.geometry_selected.connect(self.edge_picked)
        self.axis = QComboBox()
        self.axis.addItem('坐标轴')
        for i, name in enumerate('XYZ'):
            for sign in (1, -1):
                self.axis.addItem(('+' if sign == 1 else '-')+name, [int(j == i)*sign for j in range(3)])
        line.addWidget(self.axis)
        self.flip = button(line, '反向', self.reverse)
        self.save_axis = button(line, '确认方向', self.confirm_axis)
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
        self.info.setTextFormat(Qt.PlainText)
        self.info.setWordWrap(True)
        line.addWidget(self.info, 1)
        button(line, '关闭', lambda: self.reset())
        line = row(box)
        self.legend = {}
        for key, (title, color) in LEGEND.items():
            item = button(line, title, lambda checked=False, k=key: self.paint(k))
            item.setStyleSheet(f'QPushButton{{border-bottom:4px solid {color}}}')
            item.setToolTip(f'<div style="width:240px"><b>{title}</b><br>{DRAFT_HELP[key]}<br>数字是面数，点击只看这一类。</div>')
            self.legend[key] = item
            item.installEventFilter(self)
        self.all_faces = button(line, '全部', self.paint)
        self.all_faces.setToolTip('恢复显示所有类别的颜色')
        line.addStretch()
        self.details = QLabel()
        self.details.setTextFormat(Qt.PlainText)
        from ima.ui.diagnosis import WarningLink
        self.warning_links = [WarningLink(label, window) for label in (self.hint, self.details)]
        self.details.setWordWrap(True)
        box.addWidget(self.details)
        self.axis.currentIndexChanged.connect(self.axis_changed)
        self.limit.valueChanged.connect(self.clear_result)
        self.hide()

    def eventFilter(self, obj, event):
        if self.report and event.type() in (QEvent.Enter, QEvent.Leave):
            for key, item in self.legend.items():
                if obj is item:
                    self.details.setText(DRAFT_HELP[key] if event.type() == QEvent.Enter else self.summary)
                    break
        return super().eventFilter(obj, event)

    def reset(self, restore=True):
        self.screen = None
        if self.mode:
            if self.mode == 'snaps':
                self.snaps.clear_labels()
            self.picking_edge = False
            self.w.selection_combo.show()
            self.edge_button.setChecked(False)
            self.anchor = self.edge = None
            self.mode = self.report = None
            self.w.workspace.apply_layout()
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
        if not w.document:
            return
        if not b or not b.visible or b.kind != 'solid':
            visible = [item for item in w.document.project.bodies
                       if item.visible and item.kind == 'solid']
            if len(visible) != 1:
                w.statusBar().showMessage('请在零件列表中选中要检查的可见实体', 7000)
                return
            w.end_pick()
            b = visible[0]
            w.select_body(b.id)
        from ima.cad.section_cap import has_closed_shells
        if not b.valid and not has_closed_shells(w.document.geometries[b.id].shape):
            w.statusBar().showMessage('当前零件有开放边界，请选闭合实体或修复模型后重试', 8000)
            return
        self.reset(False)
        w.end_pick()
        w.view_tools.before_engineering_pick()
        if mode == 'review' and not b.features:
            if not b.valid or w.document.preview_only:
                # Keep provisional face IDs off the engineering document.
                from copy import deepcopy
                from ima.features.recognizer import recognize
                try:
                    part = w.document.geometries[b.id].detached()
                except Exception as exc:
                    w.statusBar().showMessage(f'无法准备独立零件副本：{exc}', 8000)
                    return
                body = deepcopy(b)
                def inspect(cancel, progress):
                    from ima.geometry.thickness import AnalysisCancelled
                    def stage(label):
                        if cancel():
                            raise AnalysisCancelled('已取消初筛')
                        progress(label)
                    return 'screen', body.id, recognize(body, part, screening=True, report=stage)
                w.runner.start(inspect)
                return
            from ima.ui.analysis_jobs import start_analysis
            start_analysis(w, [b.id], review=True)
            return
        self.open_mode(mode, -1 if mode == 'review' else 1)

    def confirm_screen(self):
        if self.screen is None or not self.w.current_body.valid:
            return
        from ima.ui.analysis_jobs import start_analysis
        self.reset(False)
        start_analysis(self.w, [self.w.current_body_id], review=True)

    def open_mode(self, mode, index=1):
        w = self.w
        self.previous_selection = w.selection_combo.currentIndex()
        w.selection_combo.setCurrentIndex(w.selection_combo.findData('face'))
        w.selection_combo.setEnabled(False)
        self.mode = mode
        w.workspace.apply_layout()
        w.feature_overlay.hide()
        w.viewport.clear_overlays()
        w.viewport.set_selection_mode('face')
        self.choice.setVisible(mode == 'review')
        self.draft.setVisible(mode == 'draft')
        self.snaps.setVisible(mode == 'snaps')
        self.show()
        if mode == 'snaps':
            return
        if not w.current_body.valid:
            w.statusBar().showMessage('实体校验有告警，仅供几何初筛，请复核结果', 9000)
        if mode == 'review':
            features = self.review_features
            for widget in (self.assign_label, self.manual, self.reject, *self.types.values()):
                widget.setVisible(self.screen is None)
            self.to_project.setVisible(self.screen is not None and w.current_body.valid)
            self.show_all.setEnabled(bool(features))
            self.items.setPlaceholderText('全部候选')
            self.items.blockSignals(True)
            self.items.clear()
            self.items.addItem('全部候选 · 仅初筛' if self.screen is not None else '手动补充 · 直接点模型')
            for i, f in enumerate(features, 1):
                state = {'candidate':'待确认', 'confirmed':'已确认', 'rejected':'已排除'}[f.state]
                if f.kind == 'snap' and f.state == 'confirmed':
                    state = '人工标注'
                self.items.addItem(f'{i} / {len(features)}    {state} · {NAMES.get(f.kind, f.kind)}')
            self.items.setCurrentIndex(min(index, len(features)) if self.screen is None and features else 0)
            self.items.blockSignals(False)
            self.focus_item(self.items.currentIndex())
        else:
            self.axis.blockSignals(True)
            while self.axis.count() > 7:
                self.axis.removeItem(7)
            s = w.current_body.settings
            if s.draft_confirmed and s.draft_axis:
                self.axis.addItem('已确认方向', s.draft_axis)
                self.axis.setCurrentIndex(7)
            else:
                self.axis.setCurrentIndex(0)
            self.axis.blockSignals(False)
            self.axis_changed()

    def axis_changed(self):
        self.anchor = self.edge = None
        self.finish_edge()
        self.clear_result()

    def begin_edge(self):
        if self.picking_edge:
            self.finish_edge()
            self.clear_result()
            return
        self.clear_result()
        self.w.viewport.clear_overlays()
        self.picking_edge = True
        self.edge_button.setChecked(True)
        self.w.viewport.set_selection_mode('edge')
        self.w.selection_combo.setVisible(False)
        self.info.setText('移到直边上，亮起后点击')
        self.details.setText('')
        for item in (self.run, self.flip, self.save_axis, self.limit):
            item.setEnabled(False)

    def finish_edge(self):
        self.picking_edge = False
        self.edge_button.setChecked(False)
        self.limit.setEnabled(True)
        self.w.selection_combo.show()
        self.w.viewport.set_selection_mode('face')

    def edge_picked(self, pick):
        if not self.picking_edge or pick.kind != 'edge':
            return
        if pick.body_id != self.w.current_body_id:
            self.info.setText('请选当前零件的直边')
            return
        try:
            direction, self.anchor, self.edge = straight_edge(self.w.document.geometries[pick.body_id], pick.index)
        except ValueError as exc:
            self.info.setText(str(exc))
            return
        self.finish_edge()
        self.set_axis(f'边 {pick.index}', direction)

    def set_axis(self, title, direction):
        self.axis.blockSignals(True)
        while self.axis.count() > 7:
            self.axis.removeItem(7)
        self.axis.addItem(title, direction)
        self.axis.setCurrentIndex(7)
        self.axis.blockSignals(False)
        self.clear_result()

    def reverse(self):
        i = self.axis.currentIndex()
        if 1 <= i <= 6:
            self.axis.setCurrentIndex(i+1 if i%2 else i-1)
        elif self.axis.currentData():
            title = self.axis.currentText().replace('已确认方向', '自定义')
            self.set_axis(title.removesuffix(' · 反') if title.endswith(' · 反') else title+' · 反',
                          [-v for v in self.axis.currentData()])

    def confirm_axis(self):
        w = self.w
        b = w.current_body
        b.settings.draft_axis = list(self.axis.currentData())
        b.settings.draft_confirmed = True
        w.service.invalidate(b)
        w.dirty = True
        w.draft_panel.set_body(b, w.document.geometries[b.id], w.document.draft_candidates.get(b.id))
        w.results_panel.set_body(b, w.document.geometries[b.id])
        w.refresh_issues()
        self.save_axis.setEnabled(False)
        self.info.setText('已确认当前零件的出模方向')

    @property
    def review_features(self):
        return self.screen if self.screen is not None else self.w.current_body.features

    def advance(self):
        self.items.setCurrentIndex(max(0, self.items.currentIndex()) % (self.items.count()-1) + 1)

    def focus_item(self, index):
        self.faces = []
        self.next.setEnabled(self.items.count() > 1)
        self.reject.setEnabled(index > 0)
        for item in self.types.values():
            item.setEnabled(index > 0)
        if index < 0 or (self.screen is not None and not index):
            features = [f for f in self.review_features if f.state != 'rejected']
            ribs = sum(f.kind == 'rib' for f in features)
            posts = sum(f.kind == 'boss' for f in features)
            self.w.feature_overlay.display('all', features=features)
            self.hint.setText(f'蓝色筋位 {ribs} 处　橙色 BOSS 柱 {posts} 处 · 候选待复核')
        elif index > 0:
            f = self.review_features[index-1]
            self.types['snap'].setEnabled(False)
            self.types['snap'].setToolTip('人工标注请先手动选面。装配体请用上方“卡扣检查”。')
            self.w.feature_overlay.display('all', f)
            self.hint.setText('只确认类型，尺寸需复核。可点模型切换区域。')
        else:
            self.w.viewport.clear_overlays()
            self.hint.setText('点击添加或移除面，再选类型。可补充正、反止口。')

        if self.screen is not None:
            status = '只读初筛' if self.w.current_body.valid else '实体校验告警 · 只读初筛'
            self.hint.setText(status + '　' + (self.hint.text() if not index else '点模型可切换候选'))
        elif not self.w.current_body.valid:
            self.hint.setText('实体校验告警 · 仅供初筛　' + self.hint.text())

    def pick(self, face):
        if self.mode == 'draft':
            if self.report:
                key = next(k for k, ids in self.report.groups.items() if face in ids)
                span = self.report.angles.get(face)
                label = f'{span[0]:+.2f}° 至 {span[1]:+.2f}°' if span else '无有效角度'
                self.info.setText(f'面 {face} · {LEGEND[key][0]} · {label}')
            return
        if self.items.currentIndex() or self.screen is not None:
            for i, f in enumerate(self.review_features, 1):
                if face in f.face_ids:
                    self.items.setCurrentIndex(i)
                    return
            self.items.setCurrentIndex(0)
        if self.screen is not None:
            return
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
        if self.screen is not None:
            return
        w = self.w
        b = w.current_body
        i = self.items.currentIndex()
        if i and kind == 'snap':
            return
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
        w.settings_changed()
        self.open_mode('review', i)
        w.statusBar().showMessage('已更新当前区域。点击“保存项目”保留标注。', 5000)

    def clear_result(self):
        self.report = None
        self.w.viewport.clear_overlays()
        direction = self.axis.currentData()
        for item in (self.run, self.flip, self.save_axis):
            item.setEnabled(bool(direction))
        self.info.setText('未选方向' if not direction else '方向  ' + ', '.join(
            '0' if abs(v) < 1e-9 else f'{v:.3g}' for v in direction))
        self.details.clear()
        self.details.hide()
        if direction:
            show_arrow(self.w.viewport, self.w.current_body, direction, self.anchor, self.edge)
        for item in [*self.legend.values(), self.all_faces]:
            item.hide()

    def check(self):
        b = self.w.current_body
        try:
            g = self.w.document.geometries[b.id].detached()
        except Exception as exc:
            self.w.show_error(f'无法准备拔模检查：{exc}')
            return
        direction, limit = self.axis.currentData(), self.limit.value()
        self.w.runner.start(lambda cancel, progress: check_draft(b, g, direction, limit, cancel, progress))

    def show_result(self, report):
        if self.mode != 'draft' or report.body_id != self.w.current_body_id:
            return
        self.report = report
        self.details.show()
        self.w.statusBar().clearMessage()
        for k, item in self.legend.items():
            item.setText(f'{LEGEND[k][0]}  {len(report.groups.get(k, []))}')
            item.show()
        self.all_faces.show()
        self.info.setText('点模型查看面角度，点颜色单独高亮')
        warning = '存在疑似遮挡，请复核倒扣' if report.groups.get('blocked') else '采样未检出直线遮挡'
        self.summary = warning + '。悬停看说明，点击筛选。结果仅供初步检查。'
        if not self.w.current_body.valid:
            self.summary = '实体校验告警 · 仅供初筛　' + self.summary
        self.details.setText(self.summary)
        self.paint()

    def paint(self, key=None):
        palette = {k: tuple(int(c[i:i+2], 16)/255 for i in (1,3,5)) for k, (_,c) in LEGEND.items()}
        self.w.viewport.clear_overlays()
        self.w.feature_overlay.paint({(self.report.body_id, k): ids for k, ids in self.report.groups.items()
                                      if not key or k == key}, palette)
