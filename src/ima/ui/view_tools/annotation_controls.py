"""Qt close controls for individual native measurement annotations."""
from PySide6.QtCore import QObject, QPoint, QTimer, Qt, Signal
from PySide6.QtWidgets import QToolButton


class AnnotationControls(QObject):
    delete_requested = Signal(int)

    def __init__(self, viewport, overlay):
        super().__init__(viewport)
        self.viewport, self.overlay = viewport, overlay
        self.annotations = None
        self.buttons = {}
        self.records = []
        self.enabled = True
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.update_positions)
        self.timer.start()

    def set_records(self, records):
        self.records = list(records)
        wanted = {key for key, _batch in records}
        for key in list(self.buttons):
            if key not in wanted:
                button = self.buttons.pop(key)
                button.hide()
                button.deleteLater()
        for key in wanted:
            if key not in self.buttons:
                button = QToolButton(self.viewport)
                button.setAttribute(Qt.WA_NativeWindow)
                button.setText('×')
                button.setObjectName(f'measurement-annotation-delete-{key}')
                button.setToolTip('删除此测量标注（同一条记录的数值一起删除）')
                button.setFixedSize(18, 18)
                button.setCursor(Qt.PointingHandCursor)
                button.setStyleSheet('QToolButton { background:#fff4f2; color:#b53222; border:1px solid #d67063; padding:0; font-size:14px; }')
                button.clicked.connect(lambda _checked=False, record=key: self.delete_requested.emit(record))
                self.buttons[key] = button
            self.buttons[key].setEnabled(self.enabled)
        self.update_positions()

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        for button in self.buttons.values():
            button.setEnabled(self.enabled)

    @staticmethod
    def anchor(batch):
        position = None
        for result in batch:
            if result.paths:
                start, end = result.paths[-1]
                position = tuple((a + b) / 2 for a, b in zip(start, end))
            elif position is None:
                position = next((pick.point for pick in result.picks if pick.point is not None), None)
        return position

    def update_positions(self):
        viewport = self.viewport
        if not viewport.view or not viewport.document:
            for button in self.buttons.values():
                button.hide()
            return
        visible = {body.id for body in viewport.document.project.bodies if body.visible}
        ratio = viewport.devicePixelRatioF()
        for key, batch in self.records:
            button = self.buttons[key]
            anchor = self.anchor(batch)
            owners = {pick.body_id for item in batch for pick in item.picks}
            if anchor is None or not owners <= visible or not viewport.scene.visible_point(anchor):
                button.hide()
                continue
            x, y = viewport.view.Convert(*anchor)
            point = QPoint(round(x / ratio) + 10, round(y / ratio) - 24)
            if self.annotations:
                for actor, label in self.annotations.labels.items():
                    if self.annotations._records.get(actor) == key:
                        point = label.geometry().topRight() + QPoint(2, 0)
                        break
            target = button.rect().translated(point)
            reserved = list(self.overlay.reserved_rects())
            cube = getattr(viewport, 'cube', None)
            if cube is not None and callable(getattr(cube, 'logical_rect', None)):
                reserved.append(cube.logical_rect())
            blocked = any(rect.intersects(target) for rect in reserved)
            if self.annotations and (blocked or not viewport.rect().contains(target)):
                for candidate in (QPoint(12, viewport.height()//2), QPoint(viewport.width()-32, viewport.height()//2)):
                    rect = button.rect().translated(candidate)
                    if viewport.rect().contains(rect) and not any(r.intersects(rect) for r in reserved):
                        point, target, blocked = candidate, rect, False
                        break
            if blocked or not viewport.rect().contains(target):
                button.hide()
                continue
            button.move(point)
            button.show()
            button.raise_()

    def clear(self):
        self.set_records([])

    def shutdown(self):
        self.timer.stop()
        self.clear()
