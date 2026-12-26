"""Independent interactive 3D diagnostic view; no document writeback."""
from copy import deepcopy
from PySide6.QtCore import Qt, QTimer, QObject, QEvent
from PySide6.QtWidgets import (QDialog, QLabel, QPushButton, QComboBox, QHBoxLayout,
                               QVBoxLayout, QSlider, QWidget)
from OCP.AIS import AIS_Shape
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.Graphic3d import Graphic3d_ZLayerId_Topmost
from OCP.gp import gp_Pnt, gp_Dir

from ima.cad.solid_diagnosis import diagnose, edge_map, preview
from ima.cad.topology import bounds
from ima.tasks.runner import TaskRunner


class WarningLink(QObject):
    def __init__(self, label, window, scope=None):
        super().__init__(label)
        self.window = window
        self.scope = scope
        label.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() not in (QEvent.Enter, QEvent.MouseButtonRelease):
            return False
        active = '实体校验告警' in obj.text() or '实体校验异常' in obj.text()
        if event.type() == QEvent.Enter:
            obj.setCursor(Qt.PointingHandCursor if active else Qt.ArrowCursor)
            obj.setToolTip('点击定位异常面和边' if active else '')
        elif active and event.button() == Qt.LeftButton:
            open_diagnosis(self.window, self.scope() if self.scope else None)
            return True
        return False


def open_diagnosis(window, scope=None):
    if not window.document or window.runner.busy or window.importer.busy:
        window.statusBar().showMessage('请在当前任务结束后再诊断', 4000)
        return
    bodies = [b for b in window.document.project.bodies if not b.valid and b.kind == 'solid'
              and (scope is None or b.id in scope)]
    if not bodies:
        window.statusBar().showMessage('没有需要诊断的告警实体', 4000)
        return
    bodies.sort(key=lambda b: b.id != window.current_body_id)
    dialog = Diagnosis(window, bodies)
    try:
        dialog.exec()
    finally:
        dialog.shutdown()
        dialog.deleteLater()


class Diagnosis(QDialog):
    def __init__(self, window, bodies):
        super().__init__(window)
        from ima.ui.viewport import CadViewport
        self.setWindowTitle('实体诊断 · 只读预览')
        self.resize(min(1200, window.width()), min(795, window.height()))
        self.doc = window.document
        self.bodies = bodies
        self.issues = []
        self.result = None
        self.closing = False
        self.worker = TaskRunner(self)
        self.worker.succeeded.connect(self.receive)
        self.worker.failed.connect(self.failed)
        self.worker.busy_changed.connect(self.busy)
        self.worker.progress.connect(self.progress)
        outer = QVBoxLayout(self)
        bar = QHBoxLayout()
        outer.addLayout(bar)
        self.parts = QComboBox()
        for b in bodies:
            self.parts.addItem(b.name)
        self.parts.currentIndexChanged.connect(self.scan)
        bar.addWidget(self.parts)
        self.listing = QComboBox()
        self.listing.currentIndexChanged.connect(self.choose)
        bar.addWidget(self.listing, 1)
        self.locate = QPushButton('定位异常')
        self.locate.clicked.connect(lambda: self.zoom(False))
        bar.addWidget(self.locate)
        self.full = QPushButton('查看整件')
        self.full.clicked.connect(lambda: self.zoom(True))
        bar.addWidget(self.full)
        row = QHBoxLayout()
        outer.addLayout(row, 1)
        self.v = CadViewport()
        self.v.snap_detail = True
        self.v.selection_enabled = False
        self.v.error.connect(self.failed)
        row.addWidget(self.v, 1)
        panel = QWidget()
        panel.setFixedWidth(285)
        box = QVBoxLayout(panel)
        row.addWidget(panel)
        def note(text, style=''):
            field = QLabel(text)
            field.setTextFormat(Qt.PlainText)
            field.setWordWrap(True)
            field.setStyleSheet('padding:7px;' + style)
            box.addWidget(field)
            return field
        self.title = note('原始模型', 'font-size:18px;font-weight:700;color:#123758')
        self.info = note('', 'background:#edf4fc;border-radius:7px;')
        self.legend = note('红色为异常位置，蓝色为相邻面')
        switch = QHBoxLayout()
        box.addLayout(switch)
        self.before = QPushButton('修复前')
        self.after = QPushButton('修复后')
        for button, state in [(self.before, False), (self.after, True)]:
            button.setCheckable(True)
            button.clicked.connect(lambda _, mode=state: self.paint_model(mode))
            switch.addWidget(button)
        self.repair = QPushButton('一键修复预览')
        self.repair.setObjectName('primary')
        self.repair.clicked.connect(self.run_preview)
        box.addWidget(self.repair)
        self.message = note('正在定位…')
        box.addStretch()
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(72)
        self.percent = note('周围透明度  72%')
        self.opacity.valueChanged.connect(self.fade)
        box.addWidget(self.opacity)
        note('仅在副本上试算。关闭后丢弃副本，原始 STEP 和项目不变。','color:#52677d;')
        close = QPushButton('关闭诊断')
        close.clicked.connect(self.reject)
        box.addWidget(close)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.busy(True)
        QTimer.singleShot(0, self.scan)

    def shutdown(self):
        self.worker.shutdown()
        self.v.shutdown()

    def reject(self):
        if self.worker.busy:
            self.closing = True
            self.worker.cancel()
            self.message.setText('正在等待当前几何操作安全结束…')
            return
        super().reject()

    def busy(self, running):
        if self.closing and not running:
            super().reject()
            return
        self.parts.setEnabled(not running)
        self.listing.setEnabled(not running and bool(self.issues))
        self.repair.setEnabled(not running and len(self.issues) == 1 and self.issues[0].repairable
                               and self.result is None)
        for widget in (self.before, self.full, self.locate):
            widget.setEnabled(bool(self.issues))
        self.after.setEnabled(self.result is not None)

    def progress(self, text):
        if not self.closing:
            self.message.setText(text)

    def failed(self, error):
        self.message.setText('未完成，原件未改变。' + str(error)[:140])
        self.busy(self.worker.busy)

    def scan(self):
        if self.closing or self.worker.busy:
            return
        self.issues = []
        self.result = None
        self.listing.clear()
        self.info.clear()
        self.title.setText('原始模型')
        self.busy(True)
        self.body = self.bodies[self.parts.currentIndex()]
        self.g = self.doc.geometries[self.body.id]
        self.message.setText('正在检查面和边界…')
        if self.v.context:
            self.v.context.RemoveAll(False)
            self.v.redraw()
        try:
            copy = self.g.detached()
            self.worker.start(lambda cancel, progress: diagnose(copy, cancel))
        except Exception as exc:
            self.failed(exc)

    def receive(self, value):
        if self.closing:
            return
        try:
            if isinstance(value, list):
                self.issues = value
                if not value:
                    self.message.setText('未定位到独立异常面，请在源 CAD 中检查壳体闭合与方向。')
                    return
                for issue in value:
                    self.listing.addItem(f'F{issue.face}  ·  {issue.reason}')
            else:
                self.result = value
                self.paint_model(True)
                self.message.setText('候选面和尺寸一致' if value[-1] else '识别结果有变化，请复核')
        except Exception as exc:
            self.failed(exc)

    def choose(self, index):
        if index < 0:
            return
        self.issue = self.issues[index]
        self.message.setText('可试算移除微小面并重新缝合。' if self.issue.repairable and len(self.issues)==1
                             else '此类异常仅支持定位，请在源 CAD 中修复。')
        try:
            self.paint_model(False)
            self.zoom(False)
        except Exception as exc:
            self.failed(exc)

    def run_preview(self):
        try:
            body, issue = deepcopy(self.body), self.issue
            parts = {b.id:self.doc.geometries[b.id].detached() for b in self.doc.project.bodies
                     if b.kind == 'solid' and (b.included or b.id == body.id)}
            self.message.setText('正在核对原件的筋柱和卡扣…')
            self.worker.start(lambda cancel, progress: preview(body, parts, issue, cancel, progress))
        except Exception as exc:
            self.failed(exc)

    def fade(self, value):
        self.percent.setText(f'周围透明度  {value}%')
        if getattr(self, 'base', None) and self.v.context:
            self.v.context.SetTransparency(self.base, value/100, False)
            self.v.redraw()

    def paint_model(self, after):
        issue = self.issue
        ctx = self.v.context
        ctx.RemoveAll(False)
        g = self.result[0] if after else self.g
        self.base = AIS_Shape(g.shape)
        self.base.SetColor(Quantity_Color(.41,.48,.56,Quantity_TOC_RGB))
        self.base.SetTransparency(self.opacity.value()/100)
        ctx.Display(self.base, 1, -1, False)
        def mark(shape, rgb, line=False):
            actor = AIS_Shape(shape)
            actor.SetColor(Quantity_Color(*rgb, Quantity_TOC_RGB))
            actor.SetZLayer(Graphic3d_ZLayerId_Topmost)
            actor.SetWidth(5 if line else 1)
            ctx.Display(actor, 0 if line else 1, -1, False)
        ids = self.result[1] if after else {i:i for i in issue.neighbors}
        for i, old in ids.items():
            if old in issue.neighbors:
                mark(g.face(i), (.19,.53,.89))
        if after:
            for edge in self.result[2]:
                mark(edge,(0,.71,.36),True)
        else:
            mark(g.face(issue.face),(.98,.25,.1))
            mapped = edge_map(g)
            for i in issue.edges:
                mark(mapped[i-1].edge, (.95,.024,.05),True)
            if not issue.edges:
                mark(g.face(issue.face),(.95,.024,.05),True)
        self.title.setText('修复副本 · 校验通过' if after else '原件 · 实体校验告警')
        self.legend.setText('绿色为缝合边，蓝色为相邻面' if after else '红色为异常位置，蓝色为相邻面')
        self.before.setChecked(not after)
        self.after.setChecked(after)
        edges = ' / '.join(f'E{k}' for k in issue.edges)
        text = f'原件 F{issue.face}   {edges}\n{issue.reason}  ·  面积 {issue.size:.8g} mm²'
        if self.result:
            _, ids, _, a, b, _ = self.result
            text += f'\n\n原件  →  副本\n面数      {len(self.g.faces)}  →  {len(ids)}'
            for name, x, y in zip(('筋位','BOSS 柱','装配卡扣'), a, b):
                if x is not None:
                    text += f'\n{name}      {x}  →  {y}'
        self.info.setText(text)
        self.v.view.ZFitAll()
        self.v.redraw()

    def zoom(self, full):
        def frame(shape):
            bb = bounds(shape)
            return [(x+y)/2 for x,y in zip(bb,bb[3:])],max(y-x for x,y in zip(bb,bb[3:]))
        center, size = frame(self.g.shape)
        spot, width = frame(self.g.face(self.issue.face))
        axes = sorted(range(3),key=lambda i: abs(spot[i]-center[i]))
        direction = [(x-y)/max(size,1) for x,y in zip(center,spot)]
        direction[axes[-1]] = 1 if direction[axes[-1]] >= 0 else -1
        target = center if full else spot
        up = [0,0,0]
        up[1 if axes[-1]!=1 else 2] = 1
        cam = self.v.view.Camera()
        cam.SetEyeAndCenter(gp_Pnt(*(x+v*max(2*size,1) for x,v in zip(target,direction))), gp_Pnt(*target))
        cam.SetUp(gp_Dir(*up))
        cam.OrthogonalizeUp()
        cam.SetScale(max(.05, (size*1.55 if full else width*8))*max(1,self.v.height()/max(1,self.v.width())))
        self.v.snap_pivot = tuple(target)
        self.v.view.ZFitAll()
        self.v.redraw()
