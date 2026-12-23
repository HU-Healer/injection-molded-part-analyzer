"""Projected dimensions for a mated latch. The card detail is schematic."""
import numpy as np
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QPainter, QPen
from .snap_callout import Callout


def endpoints(pair, geometries=None):
    # Project opposing limits onto the two locking planes as in SnapSection.
    c, x, n = map(np.array, (pair.anchor, pair.depth_axis, pair.normal))
    if geometries:
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.GeomAbs import GeomAbs_Line
        from OCP.TopAbs import TopAbs_EDGE
        from OCP.TopoDS import TopoDS
        from ima.cad.topology import explore

        def face_points(body, face_index):
            face = geometries[body].face(face_index)
            points = []
            for edge in explore(face, TopAbs_EDGE):
                curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
                if curve.GetType() == GeomAbs_Line:
                    points.extend(np.array(curve.Value(t).Coord())
                                  for t in (curve.FirstParameter(), curve.LastParameter()))
            return np.asarray(points)

        hook = face_points(pair.hook, pair.hook_faces[0])
        seat = face_points(pair.seat, pair.seat_face)
        if len(hook) and len(seat):
            h, s = hook@x, seat@x
            lower, upper = max(h.min(), s.min()), min(h.max(), s.max())
            if upper > lower and abs((upper-lower)-pair.depth) <= 1e-4:
                c += x*((lower+upper)/2-c@x)
    tangent = x - n*(n@x)
    tangent = tangent/(tangent@x)
    half = n*pair.gap/2
    offset = tangent*(pair.depth/2 + half@x)
    return (c-half+offset, c+half-offset), (c-half, c+half)


class Dimension(Callout):
    def __init__(self, viewport, points, title, value, color, captions):
        self.ends = tuple(map(tuple, points))
        self.captions = captions
        super().__init__(viewport, tuple(np.mean(points, axis=0)), [], 0)
        self.accent = color
        self.setStyleSheet(f'background:white;color:{color};border:1px solid {color};'
                           'border-radius:7px;padding:7px;font:bold 14px "Microsoft YaHei UI";')
        self.setText(f'{title}   {value:.4f} mm')
        self.setContentsMargins(4, 0, 4, 45)
        self.setMinimumWidth(194)
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.adjustSize()
        self.setToolTip('下方为放大示意，不按比例。拖动卡片可调整位置。')

    def sync(self, redraw=True):
        if not self.isVisible():
            return
        self.move(max(0, min(self.x(), self.v.width()-self.width()-8)),
                  max(0, min(self.y(), self.v.height()-self.height())))
        self.layer.update()
        if redraw and self.v.view:
            self.v.view.Redraw()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        font = p.font()
        font.setPixelSize(11)
        font.setBold(False)
        p.setFont(font)
        mid, y = self.width()/2, self.height()-35
        # Upper hook and lower seat overlap in depth, separate along the normal.
        blue, green = QColor('#1977ca'), QColor('#078264')
        depth = self.captions[0].startswith('A')
        if depth:
            p.fillRect(QRectF(15, y-7, mid+6, 6), blue)
            p.fillRect(QRectF(mid-21, y+2, mid+6, 6), green)
        else:
            p.fillRect(QRectF(15, y-7, mid-36, 15), blue)
            p.fillRect(QRectF(mid+21, y-7, mid-36, 15), green)
        p.setPen(QPen(QColor(self.accent), 1.5))
        y += 12 if depth else 0
        p.drawLine(QPointF(mid-21,y), QPointF(mid+21,y))
        for sign in (-1, 1):
            tip = QPointF(mid+21*sign,y)
            for dy in (-3, 3):
                p.drawLine(tip, tip+QPointF(-5*sign,dy))
        for i, caption in enumerate(self.captions):
            p.setPen((blue,green)[i])
            p.drawText(QRectF(i*mid, self.height()-21, mid, 18), Qt.AlignCenter, caption)
        p.end()


class SnapDimensions:
    def __init__(self, viewport, pair, geometries=None):
        depth, gap = endpoints(pair, geometries)
        self.labels = [Dimension(viewport, depth, '扣合量', pair.depth, '#0759b3', ('A 公扣侧', 'B 母扣侧')),
                       Dimension(viewport, gap, '挡面间隙', pair.gap, '#bc4909', ('C 公扣挡面', 'D 母扣挡面'))]

    def arrange(self, visible):
        for i, label in enumerate(self.labels):
            if visible:
                label.place(bool(i), -104, .15)
            else:
                label.hide()

    def dispose(self):
        for label in self.labels:
            label.dispose()
