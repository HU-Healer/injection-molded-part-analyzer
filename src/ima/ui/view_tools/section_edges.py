"""Selectable section wires, active only in automatic measurement mode."""
from OCP.AIS import AIS_Shape
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.TopAbs import TopAbs_EDGE
from ima.cad.section_measure import SectionPick, contours
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal, Slot, Qt
from threading import Event


class _Result(QObject):
    ready = Signal(object, object)


class _Build(QRunnable):
    def __init__(self, parts, plane, token, result):
        super().__init__()
        self.parts, self.plane, self.token = parts, plane, token
        self.result = result

    def run(self):
        shapes = {}
        for key, shape in self.parts.items():
            if self.token.is_set():
                break
            try:
                shapes[key] = contours(shape, self.plane)
            except Exception:
                shapes[key] = None
        self.result.ready.emit(self.token, shapes)


class SectionEdges(QObject):
    def __init__(self, viewport):
        super().__init__(viewport)
        self.viewport = viewport
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.results = {}
        self.closed = False
        self.actors = {}
        self.key = None
        self.token = Event()
        self.timer = QTimer(self, singleShot=True, interval=90)
        self.timer.timeout.connect(self._start)

    def cancel(self):
        self.timer.stop()
        self.token.set()
        self.key = None

    def shutdown(self):
        self.closed = True
        self.cancel()
        self.pool.waitForDone()
        self.actors.clear()
        for result in self.results.values():
            result.deleteLater()
        self.results.clear()

    def sync(self):
        if self.closed:
            return
        v = self.viewport
        clip = v.scene.clip_plane
        key = None
        if (getattr(v, 'smart_distance', False) and v.selection_mode == 'auto' and clip is not None
                and v.context and v.document and not v.scene.explosion_percent and not v.scene.dragging_section):
            bodies = [b for b in v.document.project.bodies if b.visible and b.valid and b.kind == 'solid']
            plane = clip.ToPlane()
            key = (id(v.document), plane.Coefficients(), tuple(b.id for b in bodies))
        if key == self.key:
            return
        self.cancel()
        self.key = key
        if v.context:
            v._edge_preview(None)
            for actor in self.actors:
                v.context.Remove(actor, False)
        self.actors.clear()
        if key:
            self.token = Event()
            self.timer.start()
        if v.view:
            v.view.Redraw()

    def _start(self):
        v = self.viewport
        if not self.key or self.key[0] != id(v.document) or not v.scene.clip_plane:
            return
        try:
            parts = {key: v.document.geometries[key].detached().shape for key in self.key[2]}
            result = self.results[self.token] = _Result(self)
            result.ready.connect(self._display, Qt.QueuedConnection)
            task = _Build(parts, v.scene.clip_plane.ToPlane(), self.token, result)
            self.pool.start(task)
        except Exception:
            result = self.results.pop(self.token, None)
            if result:
                result.deleteLater()
            v.measurement_hint.emit('未能准备截面边，请调整剖切位置')

    @Slot(object, object)
    def _display(self, token, shapes):
        v = self.viewport
        result = self.results.pop(token, None)
        if result:
            result.deleteLater()
        if self.closed or not self.key or token is not self.token or token.is_set() or not v.context or id(v.document) != self.key[0]:
            return
        for key, shape in shapes.items():
            if shape is None:
                v.measurement_hint.emit('未能生成截面边，请调整剖切位置')
                continue
            actor = AIS_Shape(shape)
            actor.SetColor(Quantity_Color(.12, .055, .012, Quantity_TOC_RGB))
            actor.SetWidth(1.8)
            v.context.Display(actor, 0, AIS_Shape.SelectionMode_s(TopAbs_EDGE), False)
            self.actors[actor] = key
        v.view.Redraw()

    def detected(self):
        v = self.viewport
        if not self.actors or not v.context.HasDetected():
            return None
        try:
            owner = v.context.DetectedOwner()
            if owner is None:
                return None
            body = self.actors.get(owner.Selectable())
            if body:
                selector = v.context.MainSelector()
                if selector.NbPicked() < 1 or not owner.HasShape():
                    return None
                return SectionPick(body, owner.Shape(), selector.PickedPoint(1).Coord())
        except (RuntimeError, ValueError, IndexError, AttributeError):
            v.measurement_hint.emit('截面已变化，请重新选边')
