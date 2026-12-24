"""Native OCCT AIS view; B-rep face selection maps to instance-local IDs."""
import ctypes
import math
import time
from PySide6.QtCore import Qt, Signal, QTimer, QEvent
from PySide6.QtWidgets import QWidget
from OCP.Aspect import Aspect_DisplayConnection, Aspect_TOTP_RIGHT_LOWER
from OCP.OpenGl import OpenGl_GraphicDriver
from OCP.V3d import V3d_Viewer, V3d_ZBUFFER
from OCP.WNT import WNT_Window
from OCP.AIS import AIS_InteractiveContext, AIS_Shape, AIS_SelectionModesConcurrency_Multiple
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB, Quantity_NOC_GRAY50
from OCP.TopAbs import TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX, TopAbs_WIRE
from OCP.StdSelect import StdSelect_BRepOwner
from OCP.TColStd import TColStd_ListOfInteger
from OCP.Bnd import Bnd_Box
from OCP.gp import gp_Pnt
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.Graphic3d import Graphic3d_Camera, Graphic3d_ZLayerId_Topmost
from OCP.TopLoc import TopLoc_Location
from OCP.gp import gp_Trsf, gp_Vec
from OCP.Prs3d import Prs3d_TypeOfHighlight_Selected, Prs3d_TypeOfHighlight_LocalSelected
from ima.cad.topology import center
from ima.ui.render_style import edge_hover, configure_view, make_actor, apply_actor_style
from ima.ui.display_preparation import DisplayPreparation
from ima.ui.view_cube import ViewCubeController
from ima.ui.scene_tools import SceneTools
from ima.ui.cad_picking import original_pick
from ima.ui.bounding_box import BoundingBoxOverlay
from ima.ui.model_appearance import ModelAppearance


class CadViewport(QWidget):
    batching = False

    def redraw(self):
        if not self.batching and self.view:
            self.view.Redraw()

    section_blank = Signal()
    snap_detail = False
    snap_meter = None
    selected = Signal(str, int)
    geometry_selected = Signal(object)
    measurement_hint = Signal(str)
    measurement_blank = Signal()
    camera_moved = Signal()
    error = Signal(str)
    initialized = Signal()
    display_scale_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAttribute(Qt.WA_PaintOnScreen)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setMouseTracking(True)
        # Keep the native cube and the minimum-width tool card disjoint even
        # when a workbench splitter is dragged to its smallest legal size.
        self.setMinimumSize(280, 140)
        self.context = None
        self.view = None
        self.document = None
        self.actors = {}
        self.overlays = []
        self._overlay_owners = {}
        self._overlay_clips = {}
        self._press = None
        self._last = None
        self._dragged = False
        self.selection_mode = "body"
        self.hover_edge = None
        self.render_style = "clear"
        self.preparation = DisplayPreparation(self)
        self._retired = []
        self._rollback = None
        self.tool_selection = False
        self.selection_enabled = True
        self._selection_state = None
        self._scene_selection_state = None
        self._navigation_press = None
        self.navigation_epoch = 0
        self.cube = ViewCubeController(self)
        self.scene = SceneTools(self)
        self.appearance = ModelAppearance(self)
        self.bounding_box = BoundingBoxOverlay(self)
        self.scene.changed.connect(self.synchronize_overlays)
        self.scene.changed.connect(self.bounding_box.synchronize)
        from ima.ui.view_tools.section_edges import SectionEdges
        self.section_edges = SectionEdges(self)
        self.smart_distance = False
        self.snap_leaders = None
        self.snap_pivot = (0.0, 0.0, 0.0)
        self.snap_workers = None
        self._shutdown = False

    def paintEngine(self):
        return None

    def showEvent(self, event):
        super().showEvent(event)
        if self.context is None and not self._shutdown:
            QTimer.singleShot(0, self._initialize)

    def _initialize(self):
        if self.context is not None or self._shutdown:
            return
        try:
            ctypes.pythonapi.PyCapsule_New.restype = ctypes.py_object
            ctypes.pythonapi.PyCapsule_New.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
            hwnd_capsule = ctypes.pythonapi.PyCapsule_New(ctypes.c_void_p(int(self.winId())), None, None)
            self.driver = OpenGl_GraphicDriver(Aspect_DisplayConnection())
            self.viewer = V3d_Viewer(self.driver)
            self.viewer.SetDefaultLights()
            self.viewer.SetLightOn()
            self.context = AIS_InteractiveContext(self.viewer)
            self.context.DefaultDrawer().SetFaceBoundaryDraw(True)
            self.context.DefaultDrawer().FaceBoundaryAspect().SetColor(Quantity_Color(0.27, 0.36, 0.43, Quantity_TOC_RGB))
            for kind in (Prs3d_TypeOfHighlight_Selected, Prs3d_TypeOfHighlight_LocalSelected):
                self.context.HighlightStyle(kind).SetColor(Quantity_Color(0.42, 0.62, 0.79, Quantity_TOC_RGB))
            self.view = self.viewer.CreateView()
            self.native_window = WNT_Window(hwnd_capsule)
            self.view.SetWindow(self.native_window)
            self.view.SetBackgroundColor(Quantity_Color(0.949, 0.961, 0.973, Quantity_TOC_RGB))
            configure_view(self.context, self.view, self.render_style)
            self.view.SetProj(1, -1, 1)
            self.view.TriedronDisplay(Aspect_TOTP_RIGHT_LOWER, Quantity_Color(Quantity_NOC_GRAY50), 0.08, V3d_ZBUFFER)
            self.view.MustBeResized()
            self.cube.install()
            if self.document:
                self.set_document(self.document)
            self.redraw()
            qt_window = self.window().windowHandle()
            if qt_window is not None:
                qt_window.screenChanged.connect(self._refresh_cube_scale)
            self.initialized.emit()
        except Exception as error:
            from contextlib import suppress
            failed_view, self.view = self.view, None
            failed_context, self.context = self.context, None
            self.cube.cube = None
            self.actors.clear()
            self.overlays.clear()
            with suppress(Exception):
                if failed_context is not None:
                    failed_context.RemoveAll(False)
            with suppress(Exception):
                if failed_view is not None:
                    failed_view.Remove()
            self.viewer = self.native_window = self.driver = None
            self.error.emit(f"三维显示初始化失败：{error}")

    def shutdown(self):
        """Release WGL objects while Qt still owns a valid native HWND.

        Qt close/hide alone leaves Python QObject cycles alive until a later
        GC; native GL destructors must run before their window disappears.
        """
        if self._shutdown:
            return
        self._shutdown = True
        self.section_edges.shutdown()
        if self.snap_workers:
            self.snap_workers.shutdown(wait=True, cancel_futures=True)
            self.snap_workers = None
        self.preparation.cancel()
        native_view, self.view = self.view, None
        self.bounding_box.clear()
        self._retired.clear()
        self._rollback = None
        self.document = None
        self.actors.clear()
        self.appearance.bind_document(reset=True)
        self.overlays.clear()
        self._overlay_owners.clear()
        self._overlay_clips.clear()
        self.scene.bind_document(reset=True)
        if self.context is not None:
            self.context.RemoveAll(False)
        if native_view is not None:
            native_view.Remove()
        native_view = None
        self.cube.cube = None
        self.context = None
        self.viewer = None
        self.native_window = None
        self.driver = None

    def _refresh_cube_scale(self, *_):
        if self.view and not self._shutdown:
            self.cube.update_scale()
            self.bounding_box.synchronize()
            self.display_scale_changed.emit()

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)

    def event(self, event):
        if event.type() == QEvent.DevicePixelRatioChange and getattr(self, 'view', None):
            self._refresh_cube_scale()
        return super().event(event)

    def set_document(self, document):
        self.bounding_box.clear()
        self.document = document
        if not self.context:
            self.appearance.bind_document(reset=True)
            return
        self.context.RemoveAll(False)
        self.actors.clear()
        self.overlays.clear()
        self._overlay_owners.clear()
        self._overlay_clips.clear()
        for body in document.project.bodies:
            actor = make_actor(document.geometries[body.id].shape, body.color, body.kind, self.render_style)
            if self.batching:
                self.context.Display(actor, 1, self._selection_number(), False)
            else:
                self.context.Display(actor, False)
                self.context.SetDisplayMode(actor, 1, False)
            self.actors[body.id] = actor
            if not body.visible:
                self.context.Erase(actor, False)
        self.set_selection_mode(self.selection_mode)
        self.cube.ensure_visible()
        self.scene.bind_document(reset=True)
        self.appearance.bind_document(reset=True)
        self.bounding_box.bind_document(reset=True)
        self.fit()

    def set_render_style(self, style):
        self.render_style = style
        if self.context:
            configure_view(self.context, self.view, style)
            edge_hover(self.context, style, self.selection_mode == "edge")
            if self.document:
                for body in self.document.project.bodies:
                    actor = self.actors[body.id]
                    apply_actor_style(actor, body.color, body.kind, style)
                    self.context.Redisplay(actor, False)
            self.appearance.apply_all()
            self.redraw()

    def retire_actors(self, actors):
        was_empty = not self._retired
        self._retired.extend(actors)
        if was_empty and self._retired:
            QTimer.singleShot(0, self._retire_one)

    def _retire_one(self):
        if self.context and self._retired:
            self.context.Remove(self._retired.pop(), False)
        if self._retired:
            QTimer.singleShot(0, self._retire_one)

    def commit_prepared(self, document):
        start = time.perf_counter()
        actors = self.preparation.take()
        self._rollback = (self.document, self.actors, self.scene.snapshot(), Graphic3d_Camera(self.view.Camera()),
                          self.appearance.snapshot(), self.bounding_box.snapshot())
        try:
            self.bounding_box.clear()
            self.clear_overlays()
            for actor in self.actors.values():
                self.context.Deactivate(actor)
                self.context.Erase(actor, False)
            self.document, self.actors = document, actors
            mode = self._selection_number()
            for body in document.project.bodies:
                actor = actors[body.id]
                if body.visible:
                    self.context.Display(actor, 1, mode, False)
                else:
                    self.context.Deactivate(actor)
            self.cube.ensure_visible()
            self.scene.bind_document(reset=True)
            self.appearance.bind_document(reset=True)
            self.bounding_box.bind_document(reset=True)
            self.set_selection_mode(self.selection_mode)
            self.fit()
            document.timings["commit_display_s"] = time.perf_counter() - start
        except Exception:
            self.rollback_prepared()
            raise

    def rollback_prepared(self):
        if self._rollback is None:
            return
        old_document, old_actors, old_scene, old_camera, old_appearance, old_box = self._rollback
        self.bounding_box.clear()
        for actor in self.actors.values():
            self.context.Deactivate(actor)
            self.context.Erase(actor, False)
        self.retire_actors(self.actors.values())
        self.document, self.actors = old_document, old_actors
        if old_document:
            mode = self._selection_number()
            for body in old_document.project.bodies:
                if body.visible:
                    self.context.Display(old_actors[body.id], 1, mode, False)
        self.scene.restore(old_scene)
        self.appearance.restore(old_appearance)
        self.bounding_box.restore(old_box)
        self.view.SetCamera(old_camera)
        self.cube.activate()
        self._rollback = None
        self.redraw()

    def finalize_prepared(self):
        if self._rollback:
            self.retire_actors(self._rollback[1].values())
            self._rollback = None

    def set_selection_mode(self, mode, *, force=False):
        if getattr(self, 'snap_detail', False):
            return
        self._edge_preview(None)
        self.selection_mode = mode
        if not self.context:
            return
        edge_hover(self.context, self.render_style, mode in ('edge', 'auto', 'point', 'vertex'))
        selection = self._selection_number()
        visible = {body.id for body in self.document.project.bodies if body.visible} if self.document else set()
        modes = tuple(AIS_Shape.SelectionMode_s(kind) for kind in (TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE)) if mode == 'auto' else (selection,)
        base = (id(self.document), id(self.context), tuple((key, id(actor), key in visible) for key, actor in self.actors.items()))
        key = (base, modes)

        def matches(state, expected):
            if state is None or state[0] != expected:
                return False
            for body_id, root, actor_shape in state[1]:
                geometry = self.document.geometries.get(body_id) if self.document else None
                actor = self.actors.get(body_id)
                if (geometry is None or actor is None or not root.IsEqual(geometry.shape)
                        or not actor_shape.IsEqual(actor.Shape())):
                    return False
            return True

        native_matches = True
        if not force and matches(self._selection_state, key):
            for body_id, actor in self.actors.items():
                active = TColStd_ListOfInteger()
                self.context.ActivatedModes(actor, active)
                expected = set(modes) if body_id in visible else set()
                if set(active) != expected:
                    native_matches = False
                    break
            if native_matches:
                self.cube.activate()
                self.scene.reactivate_selection()
                return
        scene_matches = not force and matches(self._scene_selection_state, base)
        self.context.Deactivate()
        for body_id, actor in self.actors.items():
            if body_id in visible:
                for number in modes:
                    self.context.Activate(actor, number, False)
            else:
                self.context.SetSelectionModeActive(actor, -1, False, AIS_SelectionModesConcurrency_Multiple, True)
        self.cube.activate()
        if scene_matches:
            self.scene.reactivate_selection()
        else:
            self.scene.bind_document(reset=False)
        roots = tuple((body_id, self.document.geometries[body_id].shape.Located(self.document.geometries[body_id].shape.Location()),
                       actor.Shape().Located(actor.Shape().Location())) for body_id, actor in self.actors.items()
                      if self.document and body_id in self.document.geometries)
        self._selection_state = (key, roots)
        self._scene_selection_state = (base, roots)

    def _selection_number(self):
        shape_kind = {'face': TopAbs_FACE, 'point': TopAbs_FACE, 'edge': TopAbs_EDGE, 'vertex': TopAbs_VERTEX,
                      'wire': TopAbs_WIRE, 'auto': TopAbs_FACE}.get(self.selection_mode)
        return AIS_Shape.SelectionMode_s(shape_kind) if shape_kind is not None else 0

    def set_visible(self, body_id, visible):
        if self.context and body_id in self.actors:
            if not visible:
                self.clear_overlays()
            method = self.context.Display if visible else self.context.Erase
            method(self.actors[body_id], False)
            self.set_selection_mode(self.selection_mode)
            self.redraw()

    def fit(self):
        self.navigation_epoch += 1
        if self.view:
            values = self.scene.display_bbox()
            if values is not None:
                box = Bnd_Box()
                box.Update(*values)
                self.view.FitAll(box, 0.08, False)
            self.view.ZFitAll()
            self.camera_moved.emit()
            self.redraw()

    def standard_view(self, direction=(1, -1, 1)):
        if self.view:
            self.cube.standard_view(direction)
            self.fit()

    def select_body(self, body_id):
        self.clear_overlays()
        if self.context and body_id in self.actors:
            self.context.SetSelected(self.actors[body_id], not self.batching)

    def clear_overlays(self):
        if self.context:
            for actor in self.overlays:
                self.context.Remove(actor, False)
            self.overlays.clear()
            self._overlay_owners.clear()
            self._overlay_clips.clear()
            self.redraw()

    def _register_overlay(self, actor, body_id=None):
        self.overlays.append(actor)
        self._overlay_owners[id(actor)] = body_id
        self._synchronize_overlay(actor)

    def _synchronize_overlay(self, actor):
        clip = self.scene.clip_plane
        previous = self._overlay_clips.get(id(actor))
        if previous is not clip:
            if previous is not None:
                actor.RemoveClipPlane(previous)
            if clip is not None:
                actor.AddClipPlane(clip)
            self._overlay_clips[id(actor)] = clip
        body_id = self._overlay_owners.get(id(actor))
        offset = self.scene.offset(body_id) if body_id else (0, 0, 0)
        if any(offset):
            transform = gp_Trsf()
            transform.SetTranslation(gp_Vec(*offset))
            self.context.SetLocation(actor, TopLoc_Location(transform))
        else:
            self.context.ResetLocation(actor)

    def synchronize_overlays(self):
        """Keep engineering marks in their owner's displayed world space."""
        if not self.context:
            return
        for actor in self.overlays:
            self._synchronize_overlay(actor)
        if self.view:
            self.redraw()

    def highlight_faces(self, body_id, face_ids, color=(1.0, 0.62, 0.16), clear=True):
        if clear:
            self.clear_overlays()
        if not self.context or not self.document:
            return
        geometry = self.document.geometries[body_id]
        for face_id in face_ids:
            actor = AIS_Shape(geometry.face(face_id))
            actor.SetColor(Quantity_Color(*color, Quantity_TOC_RGB))
            actor.SetTransparency(0.0)
            actor.SetWidth(2.0)
            actor.SetInfiniteState(True)
            self.context.Display(actor, 0, -1, False)
            self.context.Deactivate(actor)
            self._register_overlay(actor, body_id)
        self.redraw()

    def show_loads(self, body):
        if not self.context or not body.visible:
            return
        load = body.settings.load
        support = body.settings.support
        self.highlight_faces(body.id, load.get("face_ids", []), (0.95, 0.48, 0.08))
        self.highlight_faces(body.id, support.get("face_ids", []), (0.22, 0.68, 0.49), clear=False)
        direction = load.get("direction")
        if not isinstance(direction, list) or len(direction) != 3 or not all(isinstance(v, (float, int)) and math.isfinite(v) for v in direction):
            return
        magnitude = math.hypot(*direction)
        face_ids = load.get("face_ids", [])
        if not magnitude or not math.isfinite(magnitude) or not face_ids:
            return
        geometry = self.document.geometries[body.id]
        positions = [center(geometry.face(i)).Coord() for i in face_ids]
        start = [sum(p[i] for p in positions) / len(positions) for i in range(3)]
        unit = [v / magnitude for v in direction]
        length = max(max(body.dimensions) * 0.3, 1)
        end = [start[i] + unit[i] * length for i in range(3)]
        self.show_path(start, end, body_id=body.id)
        # Two world-space legs make the direction explicit without suggesting a
        # force distribution or a finite element load solution.
        cross = [unit[1], -unit[0], 0] if abs(unit[2]) < 0.9 else [unit[2], 0, -unit[0]]
        norm = math.hypot(*cross)
        for sign in (-1, 1):
            leg = [end[i] - unit[i] * length * 0.18 + sign * cross[i] / norm * length * 0.08 for i in range(3)]
            self.show_path(end, leg, body_id=body.id)

    def show_path(self, start, end, color=(0.9, 0.35, 0.06), *, body_id=None):
        if self.context and sum((a - b) ** 2 for a, b in zip(start, end)) > 1e-16:
            actor = AIS_Shape(BRepBuilderAPI_MakeEdge(gp_Pnt(*start), gp_Pnt(*end)).Shape())
            actor.SetColor(Quantity_Color(*color, Quantity_TOC_RGB))
            actor.SetWidth(4)
            actor.SetInfiniteState(True)
            self.context.Display(actor, False)
            self.context.Deactivate(actor)
            self._register_overlay(actor, body_id)
            self.redraw()

    def dump(self, path):
        if not self.view:
            return False
        return self.view.Dump(str(path))

    def paintEvent(self, event):
        if self.view:
            self.redraw()

    def resizeEvent(self, event):
        if self.view:
            self.view.MustBeResized()
            self.camera_moved.emit()
            self._refresh_cube_scale()
            self.redraw()

    def _xy(self, event):
        ratio = self.devicePixelRatioF()
        return int(event.position().x() * ratio), int(event.position().y() * ratio)

    def mousePressEvent(self, event):
        self._edge_preview(None)
        if not self.view:
            return
        self._press = self._last = self._xy(event)
        self._dragged = False
        if event.button() == Qt.LeftButton:
            if self.cube.handle_press(*self._press):
                self.navigation_epoch += 1
                self._navigation_press = 'cube'
                return
            if not self.snap_detail and self.selection_enabled and self.scene.handle_press(*self._press):
                self._navigation_press = 'scene'
                return
        if event.button() == Qt.LeftButton and not event.modifiers() & Qt.ShiftModifier:
            if not self.snap_detail:
                self.view.StartRotation(*self._press)

    def _orbit_snap(self, x, y):
        # OCCT's default trackball uses the whole scene's gravity point.
        # Rotate eye, target and up about the actual mating point instead.
        from OCP.gp import gp_Ax1, gp_Dir
        cam = self.view.Camera()
        step = .003 / self.devicePixelRatioF()
        pivot = gp_Pnt(*self.snap_pivot)
        up = gp_Vec(cam.Up())
        right = gp_Vec(cam.Direction()).Crossed(up)
        for delta, vector in ((self._last[0]-x, up), (self._last[1]-y, right)):
            if not delta or not vector.SquareMagnitude() > 1e-20:
                continue
            axis = gp_Dir(vector)
            turn = gp_Trsf()
            turn.SetRotation(gp_Ax1(pivot, axis), delta*step)
            cam.Transform(turn)
        self.view.ZFitAll()

    def _navigate(self, operation, *args):
        previous = self.view.SetImmediateUpdate(False)
        try:
            operation(*args)
            self.camera_moved.emit()
        finally:
            self.view.SetImmediateUpdate(previous)
        self.redraw()

    def mouseMoveEvent(self, event):
        if not self.view:
            return
        x, y = self._xy(event)
        if self._navigation_press:
            if self._navigation_press == 'scene':
                self.scene.handle_move(x, y)
            return
        if self._press and event.buttons():
            if abs(x - self._press[0]) + abs(y - self._press[1]) > 4:
                self._dragged = True
            if event.buttons() & (Qt.MiddleButton | Qt.RightButton) or event.modifiers() & Qt.ShiftModifier:
                self.navigation_epoch += 1
                self._navigate(self.view.Pan, x - self._last[0], self._last[1] - y)
            elif event.buttons() & Qt.LeftButton and self._dragged:
                self.navigation_epoch += 1
                self._navigate(self._orbit_snap if self.snap_detail else self.view.Rotation, x, y)
            self._last = x, y
        else:
            if not self.selection_enabled and not self.tool_selection:
                return
            if self.snap_detail:
                if self.snap_meter:
                    self.snap_meter.hover(x,y)
                return
            # A single frame for OCCT hover and the custom vertex/edge highlight.
            self.context.MoveTo(x, y, self.view, False)
            redrawn = False
            if self.selection_mode in ('edge', 'vertex', 'auto', 'point'):
                owner = self.context.DetectedOwner() if self.context.HasDetected() else None
                shape = owner.Shape() if isinstance(owner, StdSelect_BRepOwner) else None
                if shape and shape.ShapeType() == TopAbs_FACE and self.selection_mode == 'point':
                    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
                    shape = BRepBuilderAPI_MakeVertex(gp_Pnt(*self.view.ConvertWithProj(x,y)[:3])).Vertex()
                redrawn = self._edge_preview(shape if shape and shape.ShapeType() in (TopAbs_EDGE,TopAbs_VERTEX) else None)
            if not redrawn:
                self.view.RedrawImmediate()

    def leaveEvent(self, event):
        self._edge_preview(None)
        super().leaveEvent(event)

    def _edge_preview(self, edge):
        if self.hover_edge is not None:
            if edge is not None and self.hover_edge.Shape().IsEqual(edge):
                return
            self.context.Remove(self.hover_edge, False)
            self.hover_edge = None
        elif edge is None:
            return
        if edge is not None:
            actor = AIS_Shape(edge)
            actor.SetColor(Quantity_Color(1., .012, .06, Quantity_TOC_RGB))
            actor.SetWidth(5.)
            if edge.ShapeType() == TopAbs_VERTEX:
                from OCP.Prs3d import Prs3d_PointAspect
                from OCP.Aspect import Aspect_TOM_BALL
                actor.Attributes().SetPointAspect(Prs3d_PointAspect(Aspect_TOM_BALL, Quantity_Color(1.,.01,.06,Quantity_TOC_RGB), 9.))
            actor.SetZLayer(Graphic3d_ZLayerId_Topmost)
            self.context.Display(actor, 0, -1, False)
            self.hover_edge = actor
        self.redraw()
        return True

    def mouseReleaseEvent(self, event):
        if self._navigation_press:
            if self._navigation_press == 'cube':
                self.cube.handle_release(*self._xy(event))
            else:
                self.scene.handle_release(*self._xy(event))
            self._navigation_press = None
            self._press = None
            return
        if self.snap_detail:
            if self._press and event.button() == Qt.LeftButton and not self._dragged:
                self.context.MoveTo(*self._xy(event), self.view, False)
                blank = not self.context.HasDetected()
                self.context.ClearDetected(False)
                picked = self.snap_meter and self.snap_meter.click(*self._xy(event))
                if blank and not picked:
                    self.section_blank.emit()
            self._press = None
            return
        if self.context and (self.selection_enabled or self.tool_selection) and event.button() == Qt.LeftButton and not self._dragged:
            self.context.MoveTo(*self._xy(event), self.view, True)
            section_pick = self.section_edges.detected() if self.selection_enabled else None
            if section_pick:
                self._edge_preview(None)
                self.context.ClearSelected(False)
                self._press = None
                self.geometry_selected.emit(section_pick)
                return
            if self.tool_selection and not self.context.HasDetected():
                self._edge_preview(None)
                self.context.ClearSelected(True)
                self.measurement_blank.emit()
                self._press = None
                return
            if not self.selection_enabled:
                self._press = None
                return
            self.context.SelectDetected()
            self.redraw()
            self.context.InitSelected()
            if self.context.MoreSelected():
                actor = self.context.SelectedInteractive()
                for body_id, candidate in self.actors.items():
                    if actor == candidate:
                        try:
                            # SelectedShape() bakes in the display transform and
                            # loses the original TopLoc chain under explosion.
                            owner = self.context.SelectedOwner()
                            shape = owner.Shape() if isinstance(owner, StdSelect_BRepOwner) else self.document.geometries[body_id].shape
                            pick = original_pick(self, body_id, shape, *self._xy(event))
                            self.geometry_selected.emit(pick)
                            if not self.tool_selection:
                                self.selected.emit(body_id, pick.index if pick.kind == 'face' else 0)
                        except (ValueError, RuntimeError) as error:
                            if getattr(self, 'smart_distance', False):
                                self.measurement_hint.emit('没有选准，请移到可见面内或高亮的边、顶点再点一次')
                            else:
                                self.error.emit(str(error))
                        break
        self._press = None

    def wheelEvent(self, event):
        if self.view:
            self.navigation_epoch += 1
            self._navigate(self.view.SetScale, self.view.Scale() * (1.15 if event.angleDelta().y() > 0 else 1 / 1.15))
