"""Scene display tests use synthetic B-reps and their own native Qt/OCCT view."""
from copy import deepcopy
from dataclasses import asdict
import ctypes
import importlib.util
import math

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget
from OCP.AIS import AIS_InteractiveContext, AIS_Shape
from OCP.AIS import AIS_MM_Rotation, AIS_MM_Translation
from OCP.Aspect import Aspect_DisplayConnection
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.OpenGl import OpenGl_GraphicDriver
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.V3d import V3d_Viewer
from OCP.WNT import WNT_Window
from OCP.gp import gp_Pnt

from ima.cad.step_reader import CadDocument
from ima.cad.topology import BodyGeometry, bounds, face_fingerprints, faces, volume
from ima.domain.models import Body, Project


def document(*origins):
    project = Project(source_name="synthetic scene fixture")
    geometries = {}
    for index, origin in enumerate(origins):
        shape = BRepPrimAPI_MakeBox(gp_Pnt(*origin), 10, 10, 10).Shape()
        geometry = BodyGeometry(shape, faces(shape))
        body = Body(id=f"body-{index}", name=f"Box {index}", kind="solid",
                    bbox=bounds(shape), face_count=6, volume_mm3=volume(shape),
                    face_fingerprints=face_fingerprints(geometry))
        body.settings.material = {"family": "PP", "source": "test fixture"}
        body.calculation_result = {"stress_mpa": 3.25}
        project.bodies.append(body)
        geometries[body.id] = geometry
    return CadDocument(project, geometries)


class NativeViewport(QWidget):
    """Minimal real viewport implementing only the scene's public dependency."""
    selected = Signal(str, int)

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAttribute(Qt.WA_PaintOnScreen)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setMouseTracking(True)
        self.resize(760, 600)
        self.context = self.view = self.document = self.scene = None
        self.actors = {}

    def paintEngine(self):
        return None

    def initialize(self):
        ctypes.pythonapi.PyCapsule_New.restype = ctypes.py_object
        ctypes.pythonapi.PyCapsule_New.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
        handle = ctypes.pythonapi.PyCapsule_New(ctypes.c_void_p(int(self.winId())), None, None)
        self.driver = OpenGl_GraphicDriver(Aspect_DisplayConnection())
        self.viewer = V3d_Viewer(self.driver)
        self.viewer.SetDefaultLights()
        self.viewer.SetLightOn()
        self.context = AIS_InteractiveContext(self.viewer)
        self.view = self.viewer.CreateView()
        self.native_window = WNT_Window(handle)
        self.view.SetWindow(self.native_window)
        self.view.SetBackgroundColor(Quantity_Color(0.96, 0.97, 0.98, Quantity_TOC_RGB))
        self.view.SetProj(0, 0, 1)
        self.view.MustBeResized()

    def bind(self, doc):
        self.document = doc
        self.context.RemoveAll(False)
        self.actors = {}
        for body in doc.project.bodies:
            actor = AIS_Shape(doc.geometries[body.id].shape)
            actor.SetColor(Quantity_Color(0.25, 0.55, 0.7, Quantity_TOC_RGB))
            self.context.Display(actor, 1, 0, False)
            self.actors[body.id] = actor
            if not body.visible:
                self.context.Erase(actor, False)
        self.view.FitAll()
        self.view.Redraw()

    def paintEvent(self, event):
        if self.view:
            self.view.Redraw()

    def resizeEvent(self, event):
        if self.view:
            self.view.MustBeResized()

    def _xy(self, event):
        ratio = self.devicePixelRatioF()
        return round(event.position().x() * ratio), round(event.position().y() * ratio)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._consumed = self.scene.handle_press(*self._xy(event))

    def mouseMoveEvent(self, event):
        self.scene.handle_move(*self._xy(event))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and not self.scene.handle_release(*self._xy(event)):
            self.context.MoveTo(*self._xy(event), self.view, False)
            if self.context.HasDetected():
                actor = self.context.DetectedInteractive()
                for body_id, candidate in self.actors.items():
                    if actor == candidate:
                        self.selected.emit(body_id, 0)


@pytest.fixture
def native_view(qt_app):
    viewport = NativeViewport()
    viewport.show()
    QTest.qWait(50)
    viewport.initialize()
    try:
        yield viewport
    finally:
        viewport.context.RemoveAll(False)
        viewport.view.Remove()
        # Dispose OCCT references while the native HWND is still alive. Leaving
        # the SceneTools <-> viewport cycle to a later GC pass can release an
        # old WGL context while the next test's driver is drawing.
        viewport.view = None
        viewport.context = None
        viewport.viewer = None
        viewport.native_window = None
        viewport.driver = None
        viewport.close()
        viewport.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        qt_app.processEvents()


def scene(viewport):
    assert importlib.util.find_spec("ima.ui.scene_tools") is not None, "SceneTools display module is missing"
    from ima.ui.scene_tools import SceneTools
    result = SceneTools(viewport)
    viewport.scene = result
    result.bind_document()
    return result


def test_explosion_changes_only_ais_locations_and_zero_is_exact_identity(native_view):
    doc = document((0, 0, 0), (20, 0, 0))
    native_view.bind(doc)
    tools = scene(native_view)
    before = deepcopy(doc.project.to_dict())
    source_boxes = {key: bounds(value.shape) for key, value in doc.geometries.items()}
    source_faces = {key: face_fingerprints(value) for key, value in doc.geometries.items()}
    tools.set_explosion(60)
    first, second = (body.id for body in doc.project.bodies)
    assert tools.offset(first)[0] < 0 < tools.offset(second)[0]
    assert tools.offset(first) == pytest.approx(native_view.actors[first].LocalTransformation().TranslationPart().Coord())
    assert doc.project.to_dict() == before
    for key, geometry in doc.geometries.items():
        assert bounds(geometry.shape) == source_boxes[key]
        assert face_fingerprints(geometry) == source_faces[key]
    tools.set_explosion(0)
    for key, actor in native_view.actors.items():
        assert tools.offset(key) == (0.0, 0.0, 0.0)
        assert actor.LocalTransformation().Form().name == "gp_Identity"


def test_coincident_centres_split_stably_and_hidden_offsets_reappear(native_view):
    doc = document((0, 0, 0), (0, 0, 0), (0, 0, 0))
    native_view.bind(doc)
    tools = scene(native_view)
    tools.set_explosion(100)
    offsets = [tools.offset(body.id) for body in doc.project.bodies]
    assert len(set(offsets)) == 3
    assert all(math.hypot(*offset) > 0 for offset in offsets)
    first = doc.project.bodies[0]
    first.visible = False
    native_view.context.Erase(native_view.actors[first.id], False)
    tools.bind_document(reset=False)
    assert tools.offset(first.id) == offsets[0]
    expected = [min(body.bbox[i] + tools.offset(body.id)[i] for body in doc.project.bodies if body.visible) for i in range(3)]
    expected += [max(body.bbox[i + 3] + tools.offset(body.id)[i] for body in doc.project.bodies if body.visible) for i in range(3)]
    assert tools.display_bbox() == pytest.approx(expected)
    first.visible = True
    native_view.context.Display(native_view.actors[first.id], False)
    tools.bind_document(reset=False)
    assert native_view.actors[first.id].LocalTransformation().TranslationPart().Coord() == pytest.approx(offsets[0])


def test_single_object_rejects_nonzero_explosion_and_accepts_zero(native_view):
    native_view.bind(document((0, 0, 0)))
    tools = scene(native_view)
    with pytest.raises(ValueError, match="分离|两个|单"):
        tools.set_explosion(10)
    tools.set_explosion(0)
    assert tools.display_bbox() == pytest.approx([0, 0, 0, 10, 10, 10])


@pytest.mark.parametrize("normal", [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 2, 3), (1e300, 1e300, 0)])
def test_section_numeric_plane_reversal_and_fraction_are_world_space(native_view, normal):
    doc = document((0, 0, 0), (20, 0, 0))
    native_view.bind(doc)
    tools = scene(native_view)
    before = deepcopy(doc.project.to_dict())
    tools.set_explosion(25)
    tools.configure_section(enabled=True, normal=normal, fraction=0.25, show_plane=False, show_gizmo=False)
    unit = tools.section.normal
    assert math.hypot(*unit) == pytest.approx(1)
    box = tools.display_bbox()
    lo = sum(unit[i] * box[i if unit[i] >= 0 else i + 3] for i in range(3))
    hi = sum(unit[i] * box[i + 3 if unit[i] >= 0 else i] for i in range(3))
    distance = lo + (hi - lo) * 0.25
    on_plane = tuple(unit[i] * distance for i in range(3))
    plus = tuple(on_plane[i] + unit[i] for i in range(3))
    minus = tuple(on_plane[i] - unit[i] for i in range(3))
    assert tools.visible_point(on_plane)
    assert tools.visible_point(plus)
    assert not tools.visible_point(minus)
    assert native_view.view.ClipPlanes() is None or native_view.view.ClipPlanes().Size() == 0
    assert all(actor.ClipPlanes().Size() == 1 for actor in native_view.actors.values())
    tools.configure_section(reversed=True)
    assert tools.visible_point(minus) and not tools.visible_point(plus)
    tools.disable_section()
    assert tools.visible_point(plus) and tools.visible_point(minus)
    assert all(actor.ClipPlanes().Size() == 0 for actor in native_view.actors.values())
    assert doc.project.to_dict() == before


@pytest.mark.parametrize("changes", [{"normal": (0, 0, 0)}, {"normal": (math.inf, 1, 0)}, {"normal": (0, math.nan, 1)}, {"fraction": math.nan}, {"fraction": -0.1}, {"fraction": 1.1}])
def test_bad_section_configuration_is_rejected_atomically(native_view, changes):
    native_view.bind(document((0, 0, 0)))
    tools = scene(native_view)
    tools.configure_section(enabled=True, normal=(1, 2, 3), fraction=0.4)
    before = tools.snapshot()
    with pytest.raises(ValueError):
        tools.configure_section(**changes)
    assert tools.snapshot() == before


def test_snapshot_restore_rebuilds_auxiliaries_on_current_actors(native_view):
    doc = document((0, 0, 0), (20, 0, 0))
    native_view.bind(doc)
    tools = scene(native_view)
    tools.set_explosion(45)
    tools.configure_section(enabled=True, normal=(1, 0, 0), fraction=0.3)
    state = deepcopy(tools.snapshot())
    old_actors = dict(native_view.actors)
    native_view.bind(doc)
    tools.bind_document()
    assert tools.offset("body-0") == (0, 0, 0)
    assert not tools.section.enabled
    tools.restore(state)
    assert tools.snapshot() == state
    assert all(native_view.actors[key] != old_actors[key] for key in old_actors)
    assert all(actor.ClipPlanes().Size() == 1 for actor in native_view.actors.values())
    assert tools.plane_actor.IsInfinite()
    assert tools.manipulator.IsInfinite()
    assert tools.manipulator.Object() == tools.plane_actor
    assert tools.manipulator.Object() not in native_view.actors.values()
    assert tools.plane_actor.ClipPlanes() is None or tools.plane_actor.ClipPlanes().Size() == 0
    tools.reset_section()
    assert tools.section.enabled
    assert asdict(tools.section) == {"enabled": True, "normal": (0.0, 0.0, 1.0), "fraction": 0.5, "reversed": False, "show_plane": True, "show_gizmo": True}


def test_caps_only_on_valid_solids(native_view):
    doc = document((0, 0, 0), (20, 0, 0), (40, 0, 0))
    solid, surface, invalid = doc.project.bodies
    solid.valid = True
    surface.kind = "shell"
    invalid.valid = False
    native_view.bind(doc)
    tools = scene(native_view)
    for reverse in (False, True):
        tools.configure_section(enabled=True, normal=(0, 0, 1), reversed=reverse)
        cap = native_view.actors[solid.id].ClipPlanes().First()
        assert cap.IsCapping() and cap.CappingMaterial().Transparency() == 0
        assert cap.ToPlane().Axis().Direction().Z() == (-1 if reverse else 1)
        for body in (surface, invalid):
            assert not native_view.actors[body.id].ClipPlanes().First().IsCapping()
    tools.disable_section()
    assert all(actor.ClipPlanes().Size() == 0 for actor in native_view.actors.values())


def test_native_clip_excludes_hidden_half_from_selector_and_keeps_visible_half(native_view, tmp_path):
    native_view.bind(document((0, 0, 0)))
    tools = scene(native_view)
    tools.configure_section(enabled=True, normal=(1, 0, 0), fraction=0.5, show_plane=False, show_gizmo=False)
    native_view.view.SetProj(0, 0, 1)
    native_view.view.FitAll()
    native_view.view.Redraw()
    hidden = native_view.view.Convert(2.0, 5.0, 10.0)
    kept = native_view.view.Convert(8.0, 5.0, 10.0)
    selector = native_view.context.MainSelector()
    selector.Pick(*hidden, native_view.view)
    assert selector.NbPicked() == 0
    selector.Pick(*kept, native_view.view)
    assert selector.NbPicked() > 0
    assert selector.Picked(1).Selectable() == native_view.actors["body-0"]
    assert native_view.view.Dump(str(tmp_path / "native-section-half.png"))
    assert (tmp_path / "native-section-half.png").stat().st_size > 1000


def _handle_point(viewport, tools, mode, axis):
    origin = tools.manipulator.Position().Location().Coord()
    cx, cy = viewport.view.Convert(*origin)
    ratio = viewport.devicePixelRatioF()
    for radius in range(10, 125, 3):
        for angle_step in range(72):
            angle = 2 * math.pi * angle_step / 72
            x, y = round(cx + radius * math.cos(angle)), round(cy + radius * math.sin(angle))
            # Probe the exact physical point that a QTest logical position can
            # deliver. An unrounded boundary hit may move off the handle at 2x.
            x, y = (round(round(value / ratio) * ratio) for value in (x, y))
            viewport.context.MoveTo(x, y, viewport.view, False)
            if (viewport.context.HasDetected() and viewport.context.DetectedInteractive() == tools.manipulator
                    and tools.manipulator.HasActiveMode() and tools.manipulator.ActiveMode() == mode
                    and tools.manipulator.ActiveAxisIndex() == axis):
                return x, y
    raise AssertionError(f"Native manipulator handle was not detected: {mode}, axis={axis}")


def _logical(viewport, point):
    ratio = viewport.devicePixelRatioF()
    return QPoint(round(point[0] / ratio), round(point[1] / ratio))


def test_native_qt_translation_drag_updates_clip_without_selecting_a_model(native_view):
    doc = document((0, 0, 0))
    native_view.bind(doc)
    native_view.view.SetProj(1, -1, 1)
    native_view.view.FitAll()
    tools = scene(native_view)
    tools.configure_section(enabled=True)
    before = deepcopy(doc.project.to_dict())
    signals = []
    selections = []
    tools.changed.connect(lambda: signals.append(tools.snapshot()))
    native_view.selected.connect(lambda *args: selections.append(args))
    start = _handle_point(native_view, tools, AIS_MM_Translation, 2)
    centre = native_view.view.Convert(5.0, 5.0, 5.0)
    axis_tip = native_view.view.Convert(5.0, 5.0, 6.0)
    screen_axis = (axis_tip[0] - centre[0], axis_tip[1] - centre[1])
    length = math.hypot(*screen_axis)
    end = tuple(round(start[i] + screen_axis[i] / length * 25) for i in range(2))
    QTest.mouseMove(native_view, _logical(native_view, start))
    QTest.mousePress(native_view, Qt.LeftButton, pos=_logical(native_view, start))
    QTest.mouseMove(native_view, _logical(native_view, end), delay=20)
    QTest.mouseRelease(native_view, Qt.LeftButton, pos=_logical(native_view, end))
    assert tools.section.fraction > 0.5
    assert tools.section.normal == pytest.approx((0, 0, 1))
    assert signals and not selections
    assert not tools.visible_point((5, 5, 5))
    assert doc.project.to_dict() == before
    assert native_view.actors["body-0"].LocalTransformation().Form().name == "gp_Identity"


def test_section_can_be_configured_before_native_context_and_restored_after_activation(native_view):
    from ima.ui.scene_tools import SceneTools
    doc = document((0, 0, 0), (20, 0, 0))
    pending = NativeViewport()
    pending.document = doc
    tools = SceneTools(pending)
    tools.bind_document()
    tools.set_explosion(30)
    tools.configure_section(enabled=True, normal=(1, 2, 3), fraction=0.25)
    state = tools.snapshot()
    tools.viewport = native_view
    native_view.scene = tools
    native_view.bind(doc)
    tools.bind_document(reset=False)
    assert tools.snapshot() == state
    native_view.context.Deactivate()
    tools.bind_document(reset=False)
    assert tools.manipulator.IsAttached()
    _handle_point(native_view, tools, AIS_MM_Translation, 0)
    pending.close()


def test_native_qt_rotation_ring_changes_plane_normal_and_survives_snapshot_restore(native_view, tmp_path):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    doc = document((0, 0, 0), (20, 0, 0))
    native_view.bind(doc)
    native_view.view.SetProj(1, -1, 1)
    native_view.view.FitAll()
    tools = scene(native_view)
    tools.configure_section(enabled=True)
    before = deepcopy(doc.project.to_dict())
    source_faces = {key: face_fingerprints(value) for key, value in doc.geometries.items()}
    start = _handle_point(native_view, tools, AIS_MM_Rotation, 0)
    selections = []
    native_view.selected.connect(lambda *args: selections.append(args))
    end = (start[0] + 30, start[1] + 20)
    QTest.mouseMove(native_view, _logical(native_view, start))
    QTest.mousePress(native_view, Qt.LeftButton, pos=_logical(native_view, start))
    QTest.mouseMove(native_view, _logical(native_view, end), delay=20)
    QTest.mouseRelease(native_view, Qt.LeftButton, pos=_logical(native_view, end))
    assert math.hypot(*tools.section.normal) == pytest.approx(1)
    assert tools.section.normal[2] < 0.999
    assert not selections
    displayed_normal = BRepAdaptor_Surface(faces(tools.plane_actor.Shape())[0]).Plane().Axis().Direction().Coord()
    assert displayed_normal == pytest.approx(tools.section.normal)
    state = deepcopy(tools.snapshot())
    native_view.bind(doc)
    tools.restore(state)
    assert tools.snapshot() == state
    assert doc.project.to_dict() == before
    assert {key: face_fingerprints(value) for key, value in doc.geometries.items()} == source_faces
    assert tools.display_bbox() == pytest.approx([0, 0, 0, 30, 10, 10])
    assert native_view.view.Dump(str(tmp_path / "native-section-rotated.png"))


def test_exploded_section_selector_uses_display_world_plane_and_all_hidden_fit_is_empty(native_view):
    doc = document((0, 0, 0), (20, 0, 0))
    native_view.bind(doc)
    tools = scene(native_view)
    tools.set_explosion(50)
    tools.configure_section(enabled=True, normal=(1, 0, 0), fraction=0.5, show_plane=False, show_gizmo=False)
    native_view.view.FitAll()
    selector = native_view.context.MainSelector()
    for index, kept in ((0, False), (1, True)):
        body = doc.project.bodies[index]
        point = tuple(body.bbox[i] + 5 + tools.offset(body.id)[i] for i in range(3))
        selector.Pick(*native_view.view.Convert(*point), native_view.view)
        assert bool(selector.NbPicked()) is kept
        if kept:
            assert selector.Picked(1).Selectable() == native_view.actors[body.id]
    assert not tools._clip.IsCapping()
    for body in doc.project.bodies:
        body.visible = False
        native_view.context.Erase(native_view.actors[body.id], False)
    tools.bind_document(reset=False)
    assert tools.display_bbox() is None
    assert tools.manipulator is None and tools.plane_actor is None
    assert all(volume(geometry.shape) == pytest.approx(1000) for geometry in doc.geometries.values())


def test_rebinding_selection_modes_preserves_tangential_plane_drag_position(native_view):
    native_view.bind(document((0, 0, 0)))
    native_view.view.SetProj(1, -1, 1)
    native_view.view.FitAll()
    tools = scene(native_view)
    tools.configure_section(enabled=True)
    start = _handle_point(native_view, tools, AIS_MM_Translation, 0)
    assert tools.handle_press(*start)
    assert tools.handle_move(start[0] + 20, start[1] + 5)
    assert tools.handle_release(start[0] + 20, start[1] + 5)
    before = tools.snapshot()
    assert before["plane_origin"] != pytest.approx((5, 5, 5))
    native_view.context.Deactivate()
    tools.bind_document(reset=False)
    assert tools.snapshot() == before


def test_native_drag_clamps_to_bbox_projection_and_can_move_back_from_limit(native_view):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    native_view.bind(document((0, 0, 0)))
    native_view.view.SetProj(1, -1, 1)
    native_view.view.FitAll()
    tools = scene(native_view)
    tools.configure_section(enabled=True)
    start = _handle_point(native_view, tools, AIS_MM_Translation, 2)
    assert tools.handle_press(*start)
    assert tools.handle_move(start[0], start[1] - 1000)
    assert tools.section.fraction == 1
    assert tools.snapshot()["plane_origin"][2] == pytest.approx(10)
    assert tools.manipulator.Position().Location().Z() == pytest.approx(10)
    surface = BRepAdaptor_Surface(faces(tools.plane_actor.Shape())[0]).Plane()
    displayed = surface.Location().Transformed(tools.plane_actor.LocalTransformation())
    assert displayed.Z() == pytest.approx(10)
    assert tools.handle_move(start[0], start[1] - 10)
    assert 0.5 < tools.section.fraction < 0.9
    assert tools.handle_release(start[0], start[1] - 10)


def test_public_clip_plane_can_be_shared_with_auxiliary_annotations(native_view):
    native_view.bind(document((0, 0, 0)))
    tools = scene(native_view)
    assert tools.clip_plane is None
    tools.configure_section(enabled=True)
    clip = tools.clip_plane
    assert clip is not None and not clip.IsCapping()
    tools.configure_section(fraction=0.75)
    assert tools.clip_plane is clip
    tools.disable_section()
    assert tools.clip_plane is None
