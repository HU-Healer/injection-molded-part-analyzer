"""One input-transparent drawing surface over the native CAD viewport."""
from PySide6.QtCore import Qt, QEvent, QTimer, QPoint, QPointF, QRect
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QApplication, QWidget
from .view_tools.callout import Callout as BaseCallout


class Leaders(QWidget):
    def __init__(self, v):
        super().__init__(v.window(), Qt.Tool | Qt.FramelessWindowHint |
                         Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus |
                         Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.v = v
        self.labels = []
        self.refresh = QTimer(self)
        self.refresh.setSingleShot(True)
        self.refresh.timeout.connect(self.align)
        v.installEventFilter(self)
        v.window().installEventFilter(self)
        self.align()

    def align(self):
        v = self.v
        self.setGeometry(QRect(v.mapToGlobal(QPoint()), v.size()))
        self.setVisible(v.isVisible() and not v.window().isMinimized()
                        and v.window().isActiveWindow()
                        and QApplication.activeModalWidget() is None)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.WindowBlocked, QEvent.WindowDeactivate):
            self.hide()
        elif event.type() in (QEvent.WindowActivate, QEvent.WindowUnblocked):
            self.refresh.start(0)
        elif event.type() in (QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.Hide,
                            QEvent.WindowStateChange):
            self.align()
        return False

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        region = QRegion(self.rect())
        for label in self.labels:
            if label.isVisible():
                region -= QRegion(label.geometry())
        painter.setClipRegion(region)
        targets = {l: QPointF(*self.v.view.Convert(*l.anchor)) / self.v.devicePixelRatioF()
                   for l in self.labels if l.isVisible() and self.v.view
                   and (getattr(l, 'pinned', True) or l.underMouse())}
        # Bend in a shared column, then run horizontally to each attachment.
        limits = {}
        for label, dest in targets.items():
            side = dest.x() >= label.geometry().center().x()
            bound = min if side else max
            limits[side] = bound(limits.get(side, dest.x()), dest.x())
        for label, dest in targets.items():
            rect = label.geometry()
            sign = 1 if dest.x() >= rect.center().x() else -1
            start = QPointF(rect.right() if sign > 0 else rect.left(), rect.center().y())
            end = QPointF(limits[sign > 0], dest.y())
            if hasattr(label, 'draw_dimension'):
                label.draw_dimension(painter, start)
                continue
            if sign*(end.x()-start.x()) < 32:
                end = dest
            reach = QPointF((end.x()-start.x())*.42, 0)
            path = QPainterPath(start)
            path.cubicTo(start+reach, end-reach, end)
            path.lineTo(dest)
            ink = QColor(label.accent)
            width = 2.1 if label.underMouse() else 1.45
            painter.strokePath(path, QPen(QColor(255,255,255,180), width+2))
            painter.strokePath(path, QPen(ink, width))
            painter.setBrush(ink)
            painter.setPen(QPen(Qt.white, 1.6))
            painter.drawEllipse(dest, 4., 4.)
        painter.end()


class Callout(BaseCallout):
    def __init__(self, v, anchor, batch, index):
        super().__init__(v, anchor, batch, index)
        self.timer.stop()
        self.accent = '#0672bf'
        if not getattr(v, 'snap_leaders', None):
            v.snap_leaders = Leaders(v)
        self.layer = v.snap_leaders
        self.layer.labels.append(self)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.layer.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.layer.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        path = QPainterPath()
        path.addRoundedRect(0., 0., self.width(), self.height(), 6., 6.)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def follow_camera(self):
        if self.v.snap_detail:
            self.hide()
            self.layer.update()
        else:
            self.sync(False)

    def place(self, right, offset, fraction=.17):
        v = self.v
        point = QPointF(*v.view.Convert(*self.anchor)) / v.devicePixelRatioF()
        if not v.rect().contains(point.toPoint()):
            self.hide()
            self.layer.update()
            return
        reach = v.width()*fraction
        x = point.x() + reach if right else point.x() - reach - self.width()
        y = point.y()+offset-self.height()/2
        if right and y < 148 and v.width() >= self.width()+308:
            # Keep the view cube operable even on a narrow desktop.
            x = min(x, v.cube.logical_rect().left() - self.width() - 6)
        self.move(round(x), round(y))
        self.show()
        self.sync(False)

    def sync(self, redraw=True):
        if self.isVisible():
            self.move(max(0, min(self.x(), self.v.width()-self.width()-8)),
                      max(0, min(self.y(), self.v.height()-self.height())))
            self.layer.update()

    def remove_line(self):
        self.layer.update()

    def dispose(self):
        super().dispose()
        layer = self.layer
        layer.labels.remove(self)
        if not layer.labels:
            self.v.removeEventFilter(layer)
            self.v.window().removeEventFilter(layer)
            self.v.snap_leaders = None
            layer.refresh.stop()
            layer.hide()
            layer.deleteLater()
