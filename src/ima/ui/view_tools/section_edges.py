"""Build selectable valid edges and non-selectable display caps separately."""
from pathlib import Path
import tempfile
from threading import Event

from OCP.AIS import AIS_Shape
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.TopAbs import TopAbs_EDGE
from ima.cad.section_measure import SectionPick, contours
from ima.cad.section_cap import has_closed_shells
from ima.cad.section_process import compute, SectionProcess
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
from PySide6.QtCore import QStandardPaths, QObject, QRunnable, QThreadPool, QTimer, Signal, Slot, Qt


class _Result(QObject):
    ready = Signal(object, object)
    measured = Signal(object, object)


class _Build(QRunnable):
    def __init__(self, parts, plane, token, result, caps=(), cache=None, source=None, session=None):
        super().__init__()
        self.parts, self.plane, self.token = parts, plane, token
        self.result = result
        self.caps = dict(caps)
        self.cache = cache
        self.source = source
        self.session = session

    def run(self):
        try:
            # Do not hold up selectable edges behind a warning body's checks.
            measured = {k: v for k, v in self.parts.items() if k not in self.caps}
            if measured and not self.token.is_set():
                if self.cache is not None:
                    edges = compute(measured, self.plane, (), self.token, self.cache, self.source, session=self.session)
                else:
                    edges = {}
                    for key, shape in measured.items():
                        if self.token.is_set():
                            break
                        edges[key] = contours(shape, self.plane)
                self.result.measured.emit(self.token, edges)
            shapes = {}
            if self.caps and not self.token.is_set():
                shapes = compute({k: self.parts[k] for k in self.caps},
                                 self.plane, self.caps, self.token, self.cache, self.source,
                                 offsets=self.caps, session=self.session)
        except Exception:
            shapes = None
        self.result.ready.emit(self.token, shapes)


class SectionEdges(QObject):
    status_changed = Signal(str)

    def __init__(self, viewport):
        super().__init__(viewport)
        self.viewport = viewport
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.session = SectionProcess()
        self.idle = QTimer(self, singleShot=True, interval=60000)
        self.idle.timeout.connect(self._release_idle)
        self.results = {}
        self.closed = False
        self.actors = {}
        self.caps = {}
        self.preview_warning_caps = True
        self.cache_root = None
        self._geometry = None
        self._closed_shells = {}
        self._last_exact = None
        self.key = None
        self.token = Event()
        self.timer = QTimer(self, singleShot=True, interval=45)
        self.timer.timeout.connect(self._start)

    def _release_idle(self):
        if not self.closed and not self.results:
            self.pool.start(self.session.close)

    def warm(self):
        if not self.closed and not self.results:
            directory = self._job_directory()
            def prepare():
                try:
                    directory.mkdir(parents=True, exist_ok=True)
                    self.session.start(directory)
                except OSError:
                    self.session.close()
            self.pool.start(prepare)
            self.idle.start()

    def cancel(self):
        self.timer.stop()
        self.token.set()
        self.key = None

    def shutdown(self):
        self.closed = True
        self.cancel()
        self.idle.stop()
        self.pool.waitForDone()
        self.session.close()
        self.actors.clear()
        self.caps.clear()
        self._last_exact = None
        self._closed_shells.clear()
        self._geometry = None
        for result in self.results.values():
            result.deleteLater()
        self.results.clear()

    def set_warning_caps(self, enabled):
        self.preview_warning_caps = enabled
        self.sync()

    def _preview(self, bodies):
        v = self.viewport
        if not hasattr(v.scene, 'set_live_caps'):
            return
        shown = []
        for key in bodies:
            if key not in self._closed_shells:
                try:
                    self._closed_shells[key] = has_closed_shells(v.document.geometries[key].shape)
                except (RuntimeError, ValueError):
                    self._closed_shells[key] = False
            if self._closed_shells[key]:
                shown.append(key)
        v.scene.set_live_caps(shown)

    def sync(self):
        if self.closed:
            return
        v = self.viewport
        clip = v.scene.clip_plane
        key, caps = None, ()
        geometry = getattr(v.document, 'geometries', None)
        if self._geometry is not geometry:
            self._closed_shells.clear()
            self._last_exact = None
            self._geometry = geometry
        if clip is not None and v.context and v.document and not getattr(v, 'snap_detail', False):
            bodies = [b for b in v.document.project.bodies if b.visible and b.kind == 'solid']
            measure = (getattr(v, 'smart_distance', False) and v.selection_mode == 'auto'
                       and not v.scene.explosion_percent)
            edges = tuple(b.id for b in bodies if measure and b.valid)
            caps = tuple((b.id, tuple(v.scene.offset(b.id))) for b in bodies
                         if self.preview_warning_caps and not b.valid)
            if not v.scene.dragging_section and (edges or caps):
                key = (id(v.document), clip.ToPlane().Coefficients(), edges, caps)
        if key == self.key:
            if key is None:
                self._preview(dict(caps))
                self.status_changed.emit('拖动预览' if caps else '')
            return
        self.cancel()
        self.key = key
        if v.context:
            v._edge_preview(None)
            for actor in (*self.actors, *self.caps.values()):
                v.context.Remove(actor, False)
        self.actors.clear()
        self.caps.clear()
        self._preview(dict(caps))
        if key:
            self.token = Event()
            caps_cached = self._caps_cached()
            if caps_cached:
                self._apply_caps(self._last_exact[1])
            elif caps:
                self.status_changed.emit('封口校验中')
            if not caps:
                self.status_changed.emit('')
            if edges or (caps and not caps_cached):
                self.timer.start()
        else:
            self.status_changed.emit('拖动预览' if caps else '')
        if v.view and not getattr(v, 'batching', False):
            v.view.Redraw()

    def _cap_key(self):
        return self.key[0], self.key[1], self.key[3]

    def _caps_cached(self):
        # A verified empty cut is a result, even though it has no AIS actor.
        return bool(self.key and len(self.key) > 3 and self.key[3] and self._last_exact
                    and self._last_exact[0] == self._cap_key())

    def _job_directory(self):
        if self.cache_root is not None:
            return Path(self.cache_root)
        root = QStandardPaths.writableLocation(QStandardPaths.CacheLocation)
        if not root:
            root = Path(tempfile.gettempdir()) / 'Healer-InjectionPartAnalyzer'
        return Path(root) / 'import-jobs'

    def _start(self):
        v = self.viewport
        if not self.key or self.key[0] != id(v.document) or not v.scene.clip_plane:
            return
        try:
            offsets = dict(self.key[3]) if len(self.key) > 3 else {}
            if self._caps_cached():
                offsets = {}
            parts = {}
            source = None
            manifest = getattr(v.document, '_runtime_manifest_path', None)
            digest = getattr(v.document, '_runtime_manifest_sha256', None)
            if manifest and digest and Path(manifest).is_file():
                source = (str(manifest), digest)
            for key in (*self.key[2], *offsets):
                # Detach the topology and curves only. The worker never needs
                # the renderer's triangulation or its face-ID lookup table.
                parts[key] = (None if source else
                              BRepBuilderAPI_Copy(v.document.geometries[key].shape, True, False).Shape())
            result = self.results[self.token] = _Result(self)
            result.ready.connect(self._display, Qt.QueuedConnection)
            result.measured.connect(self._display_edges, Qt.QueuedConnection)
            cache = None
            if source or offsets or any(len(v.document.geometries[k].faces) > 32 for k in parts):
                cache = self._job_directory()
                cache.mkdir(parents=True, exist_ok=True)
            task = _Build(parts, v.scene.clip_plane.ToPlane(), self.token, result, offsets, cache, source, self.session)
            self.pool.start(task)
        except Exception:
            result = self.results.pop(self.token, None)
            if result:
                result.deleteLater()
            self._preview(())
            self.status_changed.emit('校验失败')
            v.measurement_hint.emit('未能准备截面，请调整剖切位置')
            if v.view:
                v.view.Redraw()

    @Slot(object, object)
    def _display(self, token, shapes):
        v = self.viewport
        result = self.results.pop(token, None)
        if not self.closed:
            self.idle.start()
        if result:
            result.deleteLater()
        if self.closed or not self.key or token is not self.token or token.is_set() or not v.context or id(v.document) != self.key[0]:
            return
        if shapes is None:
            self._preview(())
            self.status_changed.emit('校验失败')
            v.measurement_hint.emit('截面校验失败，请调整剖切位置')
        elif shapes:
            self._last_exact = (self._cap_key(), shapes)
            self._apply_caps(shapes)
        if v.view and not getattr(v, 'batching', False):
            v.view.Redraw()

    def _apply_caps(self, shapes):
        from ima.ui.render_style import make_actor
        v = self.viewport
        self._preview(())
        for key, shape in shapes.items():
            if shape is not None:
                actor = make_actor(shape, (.95, .52, .14), 'surface', 'source')
                v.context.Display(actor, 1, -1, False)
                v.context.Deactivate(actor)
                self.caps[key] = actor
        self.status_changed.emit('已校验' if self.caps else '无闭合截面')

    @Slot(object, object)
    def _display_edges(self, token, shapes):
        v = self.viewport
        if (self.closed or token is not self.token or token.is_set() or not v.context
                or not self.key or id(v.document) != self.key[0]):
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
        if not getattr(v, 'batching', False):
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
