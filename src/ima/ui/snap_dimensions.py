"""Projected dimensions for a mated latch. Insets use local CAD sections."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import numpy as np
from ima.cad.snap_frame import latch_axes
from PySide6.QtCore import QTimer, QLineF, Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QPainterPath, QPolygonF, QTransform
from .snap_callout import Callout


def endpoints(pair, geometries=None):
    # Project opposing limits onto the two locking planes as in SnapSection.
    c = np.array(pair.anchor, dtype=float)
    x, _, _, n, tangent = latch_axes(pair)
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
    half = n*pair.gap/2
    offset = tangent*(pair.depth/2 + half@x)
    return (c-half+offset, c+half-offset), (c-half, c+half)


class Dimension(Callout):
    def __init__(self, viewport, points, title, value, color, captions):
        self.ends = tuple(map(tuple, points))
        self.captions = captions
        self.paths = None
        self.axis = None
        super().__init__(viewport, tuple(np.mean(points, axis=0)), [], 0)
        self.accent = color
        self.setStyleSheet(f'background:white;color:{color};border:1px solid {color};'
                           'border-radius:7px;padding:7px;font:bold 14px "Microsoft YaHei UI";')
        self.setText(f'{title}   {value:.4f} mm')
        self.setFixedHeight(166)
        self.setMinimumWidth(208)
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.adjustSize()
        self.setToolTip('虚线指向内部截面。放大图随观察方向转动，保持截面比例。拖动卡片可调整位置。')

    def sync(self, redraw=True):
        if not self.isVisible():
            return
        self.move(max(0, min(self.x(), self.v.width()-self.width()-8)),
                  max(0, min(self.y(), self.v.height()-self.height())))
        self.update()
        self.layer.update()
        if redraw and self.v.view:
            self.v.view.Redraw()

    def project(self, xyz):
        return QPointF(*self.v.view.Convert(*xyz)) / self.v.devicePixelRatioF()

    def draw_dimension(self, painter, start):
        if self.axis is None:
            return
        c = np.array(self.anchor)
        delta = self.project(c+10*self.axis)-self.project(c-10*self.axis)
        length = norm(delta)
        if abs(self.span)*length/20 < 1.2:
            return
        u = delta/length
        v = QPointF(-u.y(), u.x())
        mid = self.project(c)
        sign = 1 if QPointF.dotProduct(start-mid, v) >= 0 else -1
        center = mid + v*(sign*self.offset)
        a, b = [self.project(pt) for pt in self.ends]
        half = u*(self.span*length/40)
        ink = QColor(self.accent)
        painter.save()
        line = QPainterPath(start)
        line.cubicTo(start+QPointF((center.x()-start.x())*.5, 0),
                     center+(start-center)*.25, center)
        painter.strokePath(line, QPen(Qt.white, 3))
        painter.strokePath(line, QPen(ink, 1.25))
        arrows(painter, a, b, center-half, center+half, ink, True)
        painter.restore()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing)
            font = p.font()
            font.setPixelSize(11)
            font.setBold(False)
            p.setFont(font)
            box = QRectF(8, 32, self.width()-16, self.height()-56)
            p.fillRect(box, QColor('#f2f7fa'))
            if self.paths and self.v.view:
                self.inset(p, box)
            else:
                p.drawText(box, Qt.AlignCenter, '正在生成截面…' if self.paths is None else '截面待复核')
            for i, caption in enumerate(self.captions):
                p.setPen(QColor(('#1465a3', '#047452')[i]))
                mid = self.width()/2
                p.drawText(QRectF(i*mid, self.height()-22, mid, 18), Qt.AlignCenter, caption)
        finally:
            p.end()

    def inset(self, p, box):
        # Keep true section proportions even for grazing views.
        c = np.array(self.anchor)
        dx, dy = [self.project(c+10*d)-self.project(c-10*d) for d in self.frame.T]
        scale = max(norm(dx), norm(dy), 1)
        if norm(dx) > scale*.08:
            u = dx/norm(dx)
            v = QPointF(-u.y(), u.x())
            if QPointF.dotProduct(v, dy) < 0:
                v = -v
        else:
            v = dy/scale
            u = QPointF(v.y(), -v.x())

        def vector(xyz):
            x, y = xyz@self.frame
            return u*float(x)+v*float(y)

        extent = max(np.linalg.norm(np.subtract(*self.ends)), .08)
        zoom = float((41 + min(18, scale/90))/extent)
        origin = box.center()-vector(c-self.origin)*zoom
        transform = QTransform(u.x()*zoom, u.y()*zoom, v.x()*zoom, v.y()*zoom,
                               origin.x(), origin.y())
        p.save()
        p.setClipRect(box)
        for path, fill, edge in zip(self.paths, ('#91d3ff','#80e5c1'), ('#1977ca','#078264')):
            p.setBrush(QColor(fill))
            p.setPen(QPen(QColor(edge), 1.2))
            p.drawPath(transform.map(path))
        a, b = [origin+vector(pt-self.origin)*zoom for pt in self.ends]
        direction = vector(self.axis)
        normal = QPointF(-direction.y(), direction.x())
        center = box.center()+normal*23
        half = direction*(self.span*zoom/2)
        arrows(p, a, b, center-half, center+half, QColor(self.accent), False)
        p.restore()


def norm(point):
    return QLineF(QPointF(), point).length()


def arrows(p, a, b, first, last, color, projected):
    delta = last-first
    size = norm(delta)
    if size < .1:
        return
    along = delta/size
    across = QPointF(-along.y(), along.x())
    outside = size < 21
    extra = 12 if outside else 0
    for ink, width in ((QColor(255,255,255,210), 3.3), (color, 1.35)):
        p.setPen(QPen(ink, width, Qt.DashLine if projected else Qt.SolidLine))
        for datum, tip in ((a, first), (b, last)):
            d = tip-datum
            p.drawLine(datum, tip+d*(4/max(1, norm(d))))
        p.setPen(QPen(ink, width))
        p.drawLine(first-along*extra, last+along*extra)
        p.setBrush(ink)
        for tip, sign in ((first, 1), (last, -1)):
            base = tip+along*(sign*(-7 if outside else 7))
            p.drawPolygon(QPolygonF([tip, base+across*2.3, base-across*2.3]))


def detached_pair(geometries, pair):
    return {key: geometries[key].detached() for key in (pair.hook, pair.seat)}


def outlines(sections):
    paths = []
    for loops in sections:
        path = QPainterPath()
        for loop in loops:
            path.addPolygon(QPolygonF([QPointF(*pt) for pt in loop]))
            path.closeSubpath()
        paths.append(path)
    return paths


class SnapDimensions:
    def __init__(self, viewport, pair, geometries=None, sides=()):
        from ima.cad.snap_section import profiles
        depth, gap = endpoints(pair, geometries)
        if geometries:
            try:
                parts = detached_pair(geometries, pair)
            except Exception as exc:
                raise ValueError('无法创建独立的卡扣截面副本') from exc
            if viewport.snap_workers is None:
                viewport.snap_workers = ThreadPoolExecutor(max_workers=1, thread_name_prefix='snap-inset')
        self.labels = [Dimension(viewport, depth, '扣合量', pair.depth, '#0759b3', ('公扣边界', '母扣边界')),
                       Dimension(viewport, gap, '挡面间隙', pair.gap, '#bc4909', ('公扣挡面', '母扣挡面'))]
        self.pending = []
        self.timer = QTimer(self.labels[0])
        self.timer.timeout.connect(self.collect)
        x, _, z, n, _ = latch_axes(pair)
        for group, axis in ((self.labels, x), (tuple(sides), z)):
            if not group:
                continue
            cut = replace(pair, depth_axis=tuple(axis))
            frame = np.column_stack(latch_axes(cut)[:2])
            for i, label in enumerate(group):
                label.origin = np.array(pair.anchor)
                label.frame = frame
                label.axis = n if label is self.labels[1] else axis
                label.span = float(np.subtract(label.ends[1], label.ends[0])@label.axis)
                label.offset = (65, 108)[i] if group is self.labels else 48
            if geometries:
                self.pending.append((viewport.snap_workers.submit(profiles, parts, cut), group))
        if self.pending:
            self.timer.start(50)

    def collect(self):
        for job, group in self.pending.copy():
            if job.done():
                paths = outlines(job.result()) if not job.exception() else []
                for label in group:
                    label.paths = paths
                    label.update()
                self.pending.remove((job, group))
        if not self.pending:
            self.timer.stop()

    def arrange(self, visible):
        for i, label in enumerate(self.labels):
            if visible:
                label.place(bool(i), -148, .21)
            else:
                label.hide()

    def dispose(self):
        self.timer.stop()
        for job, _ in self.pending:
            job.cancel()
        self.pending.clear()
        for label in self.labels:
            label.dispose()
