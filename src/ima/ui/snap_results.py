from PySide6.QtWidgets import QWidget, QLabel, QPushButton, QComboBox, QHBoxLayout, QVBoxLayout
from ima.features.assembly_snaps import inspect_snaps
from ima.ui.snap_trial import SnapTrial
from ima.ui.snap_callout import Callout
from ima.ui.snap_section import SnapSection
from ima.ui.snap_dimensions import SnapDimensions, Dimension
from PySide6.QtCore import QTimer, Qt


def start(window):
    doc = window.document
    if not doc:
        return
    parts = {b.id: doc.geometries[b.id] for b in doc.project.bodies
             if b.kind == 'solid' and b.included}
    window.review.reset()
    if len(parts) < 2:
        window.statusBar().showMessage('请纳入两个独立实体。单件无法测量扣合量。', 9000)
        SnapTrial(window).exec()
        return
    window.end_pick()
    window.view_tools.prepare_snap_view()
    try:
        parts = {key: geometry.detached() for key, geometry in parts.items()}
    except Exception as exc:
        window.show_error(f'无法准备卡扣检查：{exc}')
        return
    window.runner.start(lambda cancel, progress: ('snaps', inspect_snaps(parts, cancel, progress)))


class SnapResults(QWidget):
    def __init__(self, review):
        super().__init__()
        self.review = review
        self.labels = []
        self.section_parent = False
        self.detail = None
        self.focus = None
        self.dimensions = None
        self.request_id = 0
        self.layout_timer = QTimer(self,interval=180,singleShot=True)
        self.layout_timer.timeout.connect(self.arrange)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        line = QHBoxLayout()
        box.addLayout(line)
        self.choice = QComboBox()
        self.choice.setMinimumWidth(160)
        self.choice.activated.connect(self.activate)
        line.addWidget(self.choice)
        self.cut = QPushButton('查看剖面')
        self.cut.clicked.connect(lambda: self.back() if self.detail else self.section(self.choice.currentIndex()))
        line.addWidget(self.cut)
        self.overview = QPushButton('返回总览')
        self.overview.clicked.connect(lambda: self.back())
        self.overview.hide()
        line.addWidget(self.overview)
        self.values = []
        for bg, fg in [('dbeefe','115da2'), ('d6f6eb','036551'), ('fff0d6','874900')]:
            value = QLabel()
            value.setStyleSheet(f'background:#{bg};color:#{fg};padding:7px;border-radius:6px;font-weight:bold')
            self.values.append(value)
            line.addWidget(value)
        line.addStretch()
        trial = QPushButton('卡扣试算')
        trial.setObjectName('primary')
        trial.clicked.connect(self.trial)
        line.addWidget(trial)
        close = QPushButton('关闭检查')
        close.clicked.connect(lambda: review.reset())
        line.addWidget(close)
        from ima.ui.diagnosis import WarningLink
        self.hint = QLabel()
        self.warning_link = WarningLink(self.hint, review.w, lambda: (
            self.pairs[self.choice.currentIndex()].hook, self.pairs[self.choice.currentIndex()].seat))
        self.hint.setTextFormat(Qt.PlainText)
        self.hint.setWordWrap(True)
        from PySide6.QtWidgets import QSlider
        self.ghost = QWidget()
        controls = QHBoxLayout(self.ghost)
        controls.setContentsMargins(6, 0, 6, 0)
        controls.addWidget(QLabel('周围透明度'))
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(65)
        self.opacity.setFixedWidth(155)
        self.opacity.setAccessibleName('周围透明度')
        controls.addWidget(self.opacity)
        self.percent = QLabel('65%')
        self.percent.setMinimumWidth(42)
        controls.addWidget(self.percent)
        self.width_info = QLabel()
        self.hook_only = QPushButton('只看公扣')
        self.hook_only.setCheckable(True)
        self.hook_only.setToolTip('暂时取消母扣高亮，保留透明装配体。再次点击恢复。')
        self.hook_only.clicked.connect(self.show_hook)
        controls.addWidget(self.hook_only)
        controls.addWidget(self.width_info)
        controls.addStretch()
        self.opacity.valueChanged.connect(self.change_alpha)
        self.ghost.hide()
        self.sides = []
        box.addWidget(self.ghost)
        box.addWidget(self.hint)
        from PySide6.QtWidgets import QSpinBox
        self.tools = QWidget()
        row = QHBoxLayout(self.tools)
        row.setContentsMargins(4,2,4,2)
        row.addWidget(QLabel('剖切范围'))
        self.scale = QSpinBox()
        self.scale.setRange(1,12)
        self.scale.setSuffix(' 倍')
        self.scale.setValue(2)
        self.scale.setKeyboardTracking(False)
        row.addWidget(self.scale)
        self.apply = QPushButton('应用范围')
        self.apply.clicked.connect(lambda: self.section(self.choice.currentIndex()))
        row.addWidget(self.apply)
        self.measure_buttons = []
        for mode in ('厚度','长度','角度','清除'):
            button = QPushButton(mode)
            button.setCheckable(mode!='清除')
            button.clicked.connect(lambda _,m=mode:self.measure(m))
            self.measure_buttons.append(button)
            row.addWidget(button)
        row.addStretch()
        box.addWidget(self.tools)
        self.tools.hide()

    def measure(self,mode):
        if self.detail:
            for b in self.measure_buttons:
                b.setChecked(b.text()==mode)
            self.detail.meter.start(mode)

    def trial(self):
        i = self.choice.currentIndex()
        pair = self.pairs[i] if i >= 0 else None
        dialog = SnapTrial(self, pair.depth if pair else None)
        if pair:
            dialog.load_pair(self.review.w, pair)
        dialog.exec()
        dialog.deleteLater()

    def populate(self, pairs):
        self.pairs = pairs
        self.choice.blockSignals(True)
        self.choice.clear()
        self.names = {b.id:b for b in self.review.w.document.project.bodies}
        for i, p in enumerate(pairs, 1):
            self.choice.addItem(f'扣合候选 {i} / {len(pairs)} · {p.kind}')
            self.choice.setItemData(i-1, f'{p.hook} ↔ {p.seat}', 3)
        self.choice.blockSignals(False)
        for item in [self.choice, self.cut, *self.values]:
            item.setVisible(bool(pairs))
        if pairs:
            self.focus_pair(0)
            v = self.review.w.viewport
            if v.view:
                for i,p in enumerate(pairs):
                    label = Callout(v,p.anchor,[],0)
                    label.setText(f'{i+1:02}   {p.kind}    ·    mm\n扣合量  {p.depth:.4f}     宽度  {p.width:.4f}')
                    label.setToolTip('悬停定位 · 单击放大公母扣 · Esc 返回总览')
                    label.pinned = False
                    label.on_click = lambda j=i: self.activate(j)
                    self.labels.append(label)
                v.camera_moved.connect(self.schedule)
                v.section_blank.connect(self.back)
                v.installEventFilter(self)
                self.arrange()
                self.schedule()
        else:
            self.hint.setText('未找到匹配的直边卡扣。请核对两件是否已扣合；圆角过渡、曲面扣或间隙较大的结构请剖切复核。')

    def change_alpha(self, percent):
        self.percent.setText(f'{percent}%')
        if self.focus:
            self.focus.transparency(percent)

    def clear_sides(self):
        for label in self.sides:
            label.dispose()
        self.sides.clear()

    def widths(self, pair):
        from ima.cad.snap_width import width_section
        self.clear_sides()
        w = self.review.w
        self.width_info.setText('中截面宽度待复核')
        try:
            result = width_section(w.document.geometries, pair)
        except (ValueError, RuntimeError):
            return
        if result is None:
            return
        hook, seat, sides = result
        self.width_info.setText(f'中截面   扣头 {hook:.4f} mm   /   窗口挡面 {seat:.4f} mm')
        self.width_info.setToolTip('沿扣合量中点截取两挡面。左右按初始观察方向，侧余量不是全程最小间隙。')
        for i, (gap, pos) in enumerate(sides):
            title = ('左', '右')[i] + ('侧间隙' if gap >= 0 else '侧超出')
            label = Dimension(w.viewport, pos, title, abs(gap), '#087e71', ('扣头侧边', '窗口内边'))
            label.setToolTip(self.width_info.toolTip())
            self.sides.append(label)

    def show_hook(self):
        if self.focus:
            p = self.pairs[self.choice.currentIndex()]
            self.focus.aim(p, self.focus_groups, self.hook_only.isChecked())
            self.paint_pair(p)
            self.update_hint(p)
            self.arrange()

    def activate(self, index):
        from .snap_focus import SnapFocus
        w = self.review.w
        if index < 0 or w.runner.busy or not self.labels:
            return
        if self.detail:
            self.back(False)
        w.view_tools.prepare_snap_view()
        self.choice.setCurrentIndex(index)
        if not self.focus:
            self.focus = SnapFocus(w.viewport, self.opacity.value())
        w.viewport.setFocus(Qt.OtherFocusReason)
        self.overview.show()
        self.ghost.show()
        p = self.pairs[index]
        from ima.cad.snap_frame import latch_axes
        try:
            latch_axes(p)
        except ValueError as exc:
            self.back()
            w.show_error(str(exc))
            return
        self.widths(p)
        self.focus_groups = {(p.hook, 'hook'): self.focus.local_faces(p.hook, p.hook_faces, p),
                             (p.seat, 'seat'): self.focus.local_faces(p.seat, [p.seat_face], p)}
        from .snap_patches import patches
        self.patches = {}
        for key, ids in self.focus_groups.items():
            try:
                self.patches[key] = patches(self.focus, *key, ids, p)
            except RuntimeError:
                # An invalid imported surface must not block review.
                self.patches[key] = []
        self.focus.aim(p, self.focus_groups, self.hook_only.isChecked())
        if self.dimensions:
            self.dimensions.dispose()
        self.dimensions = None
        try:
            self.dimensions = SnapDimensions(w.viewport, p, w.document.geometries, self.sides)
        except (ValueError, RuntimeError) as exc:
            self.back()
            w.show_error(str(exc))
            return
        self.focus_pair(index)
        self.update_hint(p)

    def update_hint(self, p):
        single = self.hook_only.isChecked()
        self.hook_only.setText('恢复公母扣' if single else '只看公扣')
        mode = '蓝色公扣 · 母扣已淡化' if single else '蓝色公扣  /  绿色母扣'
        warning = ' · 实体校验异常' if any(not self.names[k].valid for k in (p.hook, p.seat)) else ''
        self.hint.setText(f'{mode}    间隙 {p.gap:.4f} mm    拖动旋转 · 点空白返回总览    可拆性需复核{warning}')

    def section(self,index):
        from ima.cad.snap_section import local_solids
        w = self.review.w
        if index >= 0 and self.review.mode == 'snaps' and not w.runner.busy:
            self.choice.setCurrentIndex(index)
            pair = self.pairs[index]
            scale = self.scale.value()
            self.request_id += 1
            request = self.request_id
            try:
                parts = {key: w.document.geometries[key].detached() for key in (pair.hook, pair.seat)}
            except Exception as exc:
                w.show_error(f'无法准备剖切：{exc}')
                return
            def build(cancel,progress):
                progress('正在剖切公母扣…')
                return 'snap_section',pair,local_solids(parts,pair,scale),request,scale
            w.runner.start(build)

    def show_section(self,pair,result,request,scale):
        if self.request_id != request:
            return
        if self.review.mode != 'snaps' or self.pairs[self.choice.currentIndex()] is not pair:
            return
        self.review.w.view_tools.prepare_snap_view()
        if not self.detail:
            self.section_parent = bool(self.focus)
        if self.focus:
            self.back(False)
        for label in self.labels:
            label.hide()
            label.remove_line()
        self.scale.setValue(scale)
        self.tools.show()
        self.detail = SnapSection(self.review.w.viewport,pair,result,self.hint,self.detail)
        self.measure('清除')
        self.schedule()
        self.cut.setText('返回卡扣' if self.section_parent else '返回总览')
        self.cut.setToolTip('单击视口空白处也可返回原视角')

    def back(self,refresh=True):
        self.request_id += 1
        if self.focus:
            if self.dimensions:
                self.dimensions.dispose()
                self.dimensions = None
            self.clear_sides()
            self.hook_only.setChecked(False)
            self.ghost.hide()
            self.focus.restore()
            self.focus = None
            self.patches = {}
            self.overview.hide()
            if refresh:
                self.focus_pair(self.choice.currentIndex())
        if self.detail:
            self.tools.hide()
            self.detail.restore()
            self.detail = None
            self.cut.setText('查看剖面')
            self.cut.setToolTip('')
            if refresh:
                if self.section_parent:
                    self.activate(self.choice.currentIndex())
                else:
                    self.focus_pair(self.choice.currentIndex())

    def escape(self):
        if self.detail and self.detail.meter.mode not in (None, '清除'):
            self.measure('清除')
        elif self.detail or self.focus:
            self.back()
        else:
            return False
        return True

    def schedule(self):
        if self.review.w.viewport.snap_detail:
            self.layout_timer.start(120)
        else:
            self.layout_timer.start(180)

    def eventFilter(self,obj,event):
        from PySide6.QtCore import QEvent
        if event.type() == QEvent.Resize:
            self.schedule()
        return False

    def clear_labels(self):
        self.back(False)
        self.layout_timer.stop()
        if self.labels:
            v = self.review.w.viewport
            v.camera_moved.disconnect(self.schedule)
            v.section_blank.disconnect(self.back)
            v.removeEventFilter(self)
            for label in self.labels:
                label.dispose()
            self.labels.clear()

    def arrange(self):
        v = self.review.w.viewport
        if not self.labels or not v.view:
            return
        if self.detail:
            for i, label in enumerate(self.detail.labels):
                label.place(i == 1, (-64, 64)[i])
            if self.detail.meter.label:
                self.detail.meter.label.place(False, 98)
            return
        if self.focus:
            for label in self.labels:
                label.hide()
            pair = self.pairs[self.choice.currentIndex()]
            visible = all(self.names[k].visible for k in (pair.hook, pair.seat))
            self.dimensions.arrange(visible)
            if self.hook_only.isChecked() or not visible:
                for label in self.sides:
                    label.hide()
            elif self.sides:
                positions = [v.view.Convert(*l.anchor) for l in self.sides]
                for i, label in enumerate(self.sides):
                    label.place((positions[i][0], i) > (positions[1-i][0], 1-i), 128, .14)
            v.snap_leaders.update()
            return
        points = [v.view.Convert(*l.anchor) for l in self.labels]
        order = sorted(range(len(points)),key=lambda i:points[i][0])
        half = (len(order)+1)//2
        for right,side in enumerate((order[:half],order[half:])):
            side.sort(key=lambda i:points[i][1])
            top = 86 if right else 8
            rows = max(1,(v.height()-top-24)//60)
            active = self.choice.currentIndex()
            first = max(0,min(len(side)-rows,side.index(active)-rows//2)) if active in side else 0
            shown = side[first:first+rows]
            for i in side:
                l = self.labels[i]
                if i not in shown or (v.width()<590 and active!=i):
                    l.hide()
                    l.remove_line()
                    continue
                color = '#0766bf' if i==active else '#11746e'
                l.pinned = i == active
                l.accent = color
                l.setCursor(Qt.PointingHandCursor)
                l.setStyleSheet(f'background:white;color:{color};border:2px solid {color};border-radius:6px;padding:6px;font:bold 13px "Microsoft YaHei UI";')
                l.adjustSize()
                y = top + (v.height()-top-24)* (shown.index(i)+.5)/len(shown)
                l.move(v.width()-l.width()-22 if right else 12,int(y-l.height()/2))
                l.show()
                l.sync(False)
        v.view.Redraw()

    def focus_pair(self, index):
        if index < 0:
            return
        p = self.pairs[index]
        self.paint_pair(p)
        self.values[0].setText(f'扣合量  {p.depth:.4f} mm')
        self.values[1].setText(f'扣合宽度  {p.width:.4f} mm')
        self.values[2].setText(f'退扣角  {p.angle:.2f}°')
        self.values[2].setToolTip('相对直挡面的角度。直挡或反斜提示死扣，退扣斜面达到 10° 提示活扣，其余待确认。仅作形状初筛。')
        self.hint.setText(f'蓝色公扣 · {self.names[p.hook].name}   /   绿色母扣 · {self.names[p.seat].name}'
                          f'    面间隙 {p.gap:.4f} mm    可拆性还需核对材料、摩擦和退让空间。'
                          + ('  实体校验异常，仅复核局部挡面。' if any(not self.names[k].valid for k in (p.hook,p.seat)) else ''))
        self.arrange()

    def paint_pair(self, p):
        w = self.review.w
        w.viewport.clear_overlays()
        groups = {(p.hook,'hook'):p.hook_faces, (p.seat,'seat'):[p.seat_face]}
        if self.focus:
            groups = self.focus_groups
            if self.hook_only.isChecked():
                groups = {k: v for k,v in groups.items() if k[1] == 'hook'}
        w.feature_overlay.paint({k:v for k,v in groups.items() if self.names[k[0]].visible},
                                {'hook':(.03,.51,.98), 'seat':(.04,.78,.46)},
                                self.patches if self.focus else None)
