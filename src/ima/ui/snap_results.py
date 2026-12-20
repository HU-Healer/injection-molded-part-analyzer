from PySide6.QtWidgets import QWidget, QLabel, QPushButton, QComboBox, QHBoxLayout, QVBoxLayout
from ima.features.assembly_snaps import inspect_snaps
from ima.ui.snap_trial import SnapTrial


def start(window):
    doc = window.document
    if not doc:
        return
    parts = {b.id: doc.geometries[b.id] for b in doc.project.bodies
             if b.kind == 'solid' and b.valid and b.included}
    window.review.reset()
    if len(parts) < 2:
        window.statusBar().showMessage('请导入已扣合的装配 STEP，至少纳入两个独立有效实体。单件无法测量扣合量。', 9000)
        SnapTrial(window).exec()
        return
    window.end_pick()
    window.view_tools.before_engineering_pick()
    window.runner.start(lambda cancel, progress: ('snaps', inspect_snaps(parts, cancel, progress)))


class SnapResults(QWidget):
    def __init__(self, review):
        super().__init__()
        self.review = review
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        line = QHBoxLayout()
        box.addLayout(line)
        self.choice = QComboBox()
        self.choice.setMinimumWidth(160)
        self.choice.currentIndexChanged.connect(self.focus_pair)
        line.addWidget(self.choice)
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
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        box.addWidget(self.hint)

    def trial(self):
        i = self.choice.currentIndex()
        SnapTrial(self, self.pairs[i].depth if i >= 0 else None).exec()

    def populate(self, pairs):
        self.pairs = pairs
        self.choice.blockSignals(True)
        self.choice.clear()
        self.names = {b.id:b for b in self.review.w.document.project.bodies}
        for i, p in enumerate(pairs, 1):
            self.choice.addItem(f'扣合候选 {i} / {len(pairs)} · {p.kind}')
            self.choice.setItemData(i-1, f'{p.hook} ↔ {p.seat}', 3)
        self.choice.blockSignals(False)
        for item in [self.choice, *self.values]:
            item.setVisible(bool(pairs))
        if pairs:
            self.focus_pair(0)
        else:
            self.hint.setText('未找到匹配的直边卡扣。请核对两件是否已扣合；圆角过渡、曲面扣或间隙较大的结构请剖切复核。')

    def focus_pair(self, index):
        if index < 0:
            return
        p = self.pairs[index]
        w = self.review.w
        w.viewport.clear_overlays()
        groups = {(p.hook,'hook'):p.hook_faces, (p.seat,'seat'):[p.seat_face]}
        w.feature_overlay.paint({k:v for k,v in groups.items() if self.names[k[0]].visible},
                                {'hook':(.03,.51,.98), 'seat':(.04,.78,.46)})
        self.values[0].setText(f'扣合量  {p.depth:.4f} mm')
        self.values[1].setText(f'扣合宽度  {p.width:.4f} mm')
        self.values[2].setText(f'退扣角  {p.angle:.2f}°')
        self.values[2].setToolTip('相对直挡面的角度。直挡或反斜提示死扣，退扣斜面达到 10° 提示活扣，其余待确认。仅作形状初筛。')
        self.hint.setText(f'蓝色公扣 · {self.names[p.hook].name}   /   绿色母扣 · {self.names[p.seat].name}'
                          f'    面间隙 {p.gap:.4f} mm    可拆性还需核对材料、摩擦和退让空间。')
