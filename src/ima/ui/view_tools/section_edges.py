"""Build selectable valid edges and non-selectable display caps separately."""
from OCP.AIS import AIS_Shape
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.TopAbs import TopAbs_EDGE
from ima.cad.section_measure import SectionPick, contours
from ima.cad.section_cap import closed_cap
from OCP.gp import gp_Trsf, gp_Vec
from OCP.TopLoc import TopLoc_Location
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal, Slot, Qt
from threading import Event


class _Result(QObject):
    ready = Signal(object, object)


class _Build(QRunnable):
    def __init__(self, parts, plane, token, result, caps=()):
        super().__init__()
        self.parts, self.plane, self.token = parts, plane, token
        self.result = result
        self.caps = frozenset(caps)

    def run(self):
        shapes = {}
        for key, shape in self.parts.items():
            if self.token.is_set():
                break
            try:
                section = contours(shape, self.plane)
                shapes[key] = (closed_cap(section, self.plane, self.token.is_set)
                               if key in self.caps else section)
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
        self.caps = {}
        self.preview_warning_caps = True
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
        self.caps.clear()
        for result in self.results.values():
            result.deleteLater()
        self.results.clear()

    def set_warning_caps(self, enabled):
        self.preview_warning_caps = enabled
        self.sync()

    def sync(self):
        if self.closed:
            return
        v = self.viewport
        clip = v.scene.clip_plane
        key = None
        if (clip is not None and v.context and v.document and not v.scene.dragging_section
                and not getattr(v, 'snap_detail', False)):
            bodies = [b for b in v.document.project.bodies if b.visible and b.kind == 'solid']
            measure = (getattr(v, 'smart_distance', False) and v.selection_mode == 'auto'
                       and not v.scene.explosion_percent)
            edges = tuple(b.id for b in bodies if measure and b.valid)
            # Clip invalid solids normally. Only closed, verified planar regions
            # get a separate temporary face, never a selectable section edge.
            caps = tuple((b.id, tuple(v.scene.offset(b.id))) for b in bodies
                         if self.preview_warning_caps and not b.valid)
            if edges or caps:
                key = (id(v.document), clip.ToPlane().Coefficients(), edges, caps)
        if key == self.key:
            return
        self.cancel()
        self.key = key
        if v.context:
            v._edge_preview(None)
            for actor in (*self.actors, *self.caps.values()):
                v.context.Remove(actor, False)
        self.actors.clear()
        self.caps.clear()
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
            offsets = dict(self.key[3])
            parts = {}
            for key in (*self.key[2], *offsets):
                shape = v.document.geometries[key].detached().shape
                if key in offsets and any(offsets[key]):
                    transform = gp_Trsf()
                    transform.SetTranslation(gp_Vec(*offsets[key]))
                    shape = shape.Moved(TopLoc_Location(transform))
                parts[key] = shape
            result = self.results[self.token] = _Result(self)
            result.ready.connect(self._display, Qt.QueuedConnection)
            task = _Build(parts, v.scene.clip_plane.ToPlane(), self.token, result, offsets)
            self.pool.start(task)
        except Exception:
            result = self.results.pop(self.token, None)
            if result:
                result.deleteLater()
            v.measurement_hint.emit('未能准备截面，请调整剖切位置')

    @Slot(object, object)
    def _display(self, token, shapes):
        v = self.viewport
        result = self.results.pop(token, None)
        if result:
            result.deleteLater()
        if self.closed or not self.key or token is not self.token or token.is_set() or not v.context or id(v.document) != self.key[0]:
            return
        offsets = dict(self.key[3])
        for key, shape in shapes.items():
            if key in offsets:
                if shape is not None:
                    from ima.ui.render_style import make_actor
                    actor = make_actor(shape, (.95, .52, .14), 'surface', 'source')
                    v.context.Display(actor, 1, -1, False)
                    v.context.Deactivate(actor)
                    self.caps[key] = actor
                continue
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
