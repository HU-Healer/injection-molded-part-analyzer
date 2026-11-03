"""AABB assertions use exact synthetic B-reps and a real Windows OCCT view.

The native host lives here so display tests never import the application's
viewport while its integration is being changed in parallel.
"""
from copy import deepcopy
import ctypes
import importlib.util
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget
from OCP.AIS import AIS_InteractiveContext
from OCP.Aspect import Aspect_DisplayConnection
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.OpenGl import OpenGl_GraphicDriver
from OCP.TopAbs import TopAbs_EDGE
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.V3d import V3d_Viewer
from OCP.WNT import WNT_Window
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

from ima.cad.step_reader import CadDocument
from ima.cad.topology import BodyGeometry, bounds, explore, face_fingerprints, faces, volume
from ima.domain.models import Body, Project
from ima.ui.render_style import configure_view, make_actor


EVIDENCE = Path(__file__).resolve().parents[1] / "artifacts" / "034-native-display-agent"


def document(*origins, plane=False):
    project = Project(source_name="synthetic native display fixture")
    geometries = {}
    for index, origin in enumerate(origins):
        shape = (BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*origin), gp_Dir(0, 0, 1)),
                                        0, 20, 0, 10).Shape() if plane else
                 BRepPrimAPI_MakeBox(gp_Pnt(*origin), 20, 10, 6).Shape())
        geometry = BodyGeometry(shape, faces(shape))
        body = Body(id=f"body-{index}", name=f"Synthetic {index}",
                    kind="surface" if plane else "solid", color=[0.16, 0.42, 0.78],
                    bbox=bounds(shape), face_count=len(geometry.faces),
                    volume_mm3=0 if plane else volume(shape),
                    face_fingerprints=face_fingerprints(geometry))
        body.settings.material = {"family": "PP", "source": "synthetic fixture"}
        project.bodies.append(body)
        geometries[body.id] = geometry
    return CadDocument(project, geometries)


class NativeDisplayViewport(QWidget):
    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAttribute(Qt.WA_PaintOnScreen)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.resize(760, 600)
        self.context = self.view = self.document = self.scene = None
        self.actors = {}
        self.controllers = []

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
        configure_view(self.context, self.view)
        self.view.SetProj(1, -1, 1)
        self.view.MustBeResized()

    def bind(self, doc):
        self.context.RemoveAll(False)
        self.document = doc
        self.actors.clear()
        for body in doc.project.bodies:
            actor = make_actor(doc.geometries[body.id].shape, body.color, body.kind)
            self.context.Display(actor, 1, 0, False)
            if not body.visible:
                self.context.Erase(actor, False)
            self.actors[body.id] = actor
        self.view.FitAll()
        self.view.Redraw()

    def paintEvent(self, event):
        if self.view is not None:
            self.view.Redraw()

    def resizeEvent(self, event):
        if self.view is not None:
            self.view.MustBeResized()


@pytest.fixture
def native_view(qt_app):
    viewport = NativeDisplayViewport()
    viewport.show()
    QTest.qWait(50)
    viewport.initialize()
    try:
        yield viewport
    finally:
        for controller in viewport.controllers:
            if hasattr(controller, "clear"):
                controller.clear()
        if viewport.scene is not None:
            viewport.scene.disable_section()
            viewport.scene._clipped.clear()
        viewport.context.RemoveAll(False)
        viewport.view.Remove()
        viewport.actors.clear()
        viewport.controllers.clear()
        viewport.scene = None
        viewport.document = None
        viewport.view = None
        viewport.context = None
        viewport.viewer = None
        viewport.native_window = None
        viewport.driver = None
        viewport.close()
        viewport.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        qt_app.processEvents()


def capture(viewport, name):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    viewport.context.ClearDetected(False)
    viewport.view.Redraw()
    path = EVIDENCE / name
    assert viewport.view.Dump(str(path))
    image = QImage(str(path)).convertToFormat(QImage.Format_RGB32)
    assert not image.isNull() and image.width() > 500
    return image


def overlay(viewport):
    assert importlib.util.find_spec("ima.ui.bounding_box") is not None, "BoundingBoxOverlay module is missing"
    from ima.ui.bounding_box import BoundingBoxOverlay
    controller = BoundingBoxOverlay(viewport)
    viewport.controllers.append(controller)
    controller.bind_document()
    return controller


def test_aabb_reads_original_cad_and_survives_camera_rotation(native_view):
    doc = document((-10, 3, 7), (40, 5, -2))
    native_view.bind(doc)
    box = overlay(native_view)
    before = deepcopy(doc.project.to_dict())
    fingerprints = {key: face_fingerprints(geometry) for key, geometry in doc.geometries.items()}
    # Editable project summaries are not an authority for this CAD display.
    doc.project.bodies[0].bbox = [900] * 6
    doc.project.bodies[1].bbox = [-900] * 6
    report = box.configure(True, scope="all")
    assert report["bbox_mm"] == pytest.approx([-10, 3, -2, 60, 15, 13])
    assert report["dimensions_mm"] == pytest.approx([70, 12, 15])
    assert "原装配" in report["definition"] and "AABB" in report["definition"]
    assert report["logical_edge_count"] == 12 and report["drawn_edge_count"] == 12
    assert len(explore(box.edge_actor.Shape(), TopAbs_EDGE)) == 12
    assert [label.Text().ToExtString() for label in box.label_actors] == [
        "X 70 mm", "Y 12 mm", "Z 15 mm"]
    assert box.title_actor.Text().ToExtString() == "原装配AABB"
    camera_box = report["bbox_mm"]
    capture(native_view, "aabb-original.png")
    native_view.view.SetProj(-1, 1, 2)
    box.synchronize()
    assert box.report()["bbox_mm"] == camera_box
    assert all(actor.IsInfinite() for actor in box.actors)
    assert all(actor not in native_view.actors.values() for actor in box.actors)
    assert {key: face_fingerprints(geometry) for key, geometry in doc.geometries.items()} == fingerprints
    # Restore the deliberate test tamper before comparing unrelated fields.
    for index, body in enumerate(doc.project.bodies):
        body.bbox = before["bodies"][index]["bbox"]
    assert doc.project.to_dict() == before


def test_aabb_labels_follow_current_device_scale_without_changing_geometry(native_view, monkeypatch):
    native_view.bind(document((0, 0, 0)))
    box = overlay(native_view)
    monkeypatch.setattr(native_view, 'devicePixelRatioF', lambda: 1.0)
    box.configure(True, scope='all')
    dimensions = box.report()['dimensions_mm']
    for ratio in (2.0, 1.5, 1.0):
        monkeypatch.setattr(native_view, 'devicePixelRatioF', lambda: ratio)
        box.synchronize()
        assert [actor.Attributes().TextAspect().Height() for actor in box.label_actors] == pytest.approx([14 * ratio] * 3)
        assert box.title_actor.Attributes().TextAspect().Height() == pytest.approx(12 * ratio)
        assert box.report()['dimensions_mm'] == dimensions


def test_aabb_current_and_all_include_hidden_and_unanalysed_without_drawing_them(native_view):
    doc = document((0, 0, 0), (50, 10, 3))
    hidden = doc.project.bodies[1]
    hidden.visible = False
    hidden.included = False
    native_view.bind(doc)
    box = overlay(native_view)
    box.configure(True, scope="current", body_id=hidden.id)
    assert box.report()["dimensions_mm"] == pytest.approx([20, 10, 6])
    assert not box.report()["visible"] and not box.actors
    box.configure(True, scope="all")
    assert box.report()["bbox_mm"] == pytest.approx([0, 0, 0, 70, 20, 9])
    assert box.report()["includes_hidden"]
    assert "隐藏" in box.report()["scope_label"]
    assert box.report()["visible"]
    first = doc.project.bodies[0]
    first.visible = False
    native_view.context.Erase(native_view.actors[first.id], False)
    box.synchronize()
    assert not box.report()["visible"] and not box.actors
    assert box.report()["bbox_mm"] == pytest.approx([0, 0, 0, 70, 20, 9])
    hidden.visible = True
    native_view.context.Display(native_view.actors[hidden.id], False)
    box.synchronize()
    assert box.report()["visible"]


def test_aabb_native_selector_never_picks_edges_or_labels_and_fit_is_unchanged(native_view):
    native_view.bind(document((0, 0, 0)))
    native_view.view.SetProj(0, 0, 1)
    native_view.view.FitAll()
    centre_before = native_view.view.Camera().Center().Coord()
    scale_before = native_view.view.Camera().Scale()
    box = overlay(native_view)
    box.configure(True, scope="all")
    native_view.view.FitAll()
    assert native_view.view.Camera().Center().Coord() == pytest.approx(centre_before)
    assert native_view.view.Camera().Scale() == pytest.approx(scale_before)
    for label in box.label_actors:
        native_view.context.MainSelector().Pick(*native_view.view.Convert(*label.Position().Coord()), native_view.view)
        selector = native_view.context.MainSelector()
        assert all(selector.Picked(index).Selectable() not in box.actors
                   for index in range(1, selector.NbPicked() + 1))
    native_view.context.Erase(native_view.actors["body-0"], False)
    selector = native_view.context.MainSelector()
    selector.Pick(*native_view.view.Convert(10, 0, 0), native_view.view)
    assert selector.NbPicked() == 0


def test_aabb_degenerate_plane_has_four_unique_edges_and_a_zero_dimension(native_view):
    native_view.bind(document((0, 0, 0), plane=True))
    box = overlay(native_view)
    box.configure(True, scope="all")
    assert box.report()["dimensions_mm"] == pytest.approx([20, 10, 0])
    assert box.report()["drawn_edge_count"] == 4
    assert len(explore(box.edge_actor.Shape(), TopAbs_EDGE)) == 4
    assert box.label_actors[2].Text().ToExtString() == "Z 0 mm"
    capture(native_view, "aabb-degenerate-plane.png")


def test_aabb_enable_resets_explosion_but_synchronize_only_temporarily_hides(native_view):
    from ima.ui.scene_tools import SceneTools
    native_view.bind(document((0, 0, 0), (50, 0, 0)))
    native_view.scene = SceneTools(native_view)
    native_view.scene.bind_document()
    native_view.scene.set_explosion(55)
    box = overlay(native_view)
    report = box.configure(True, scope="all")
    assert report["explosion_reset"] and native_view.scene.explosion_percent == 0
    native_view.scene.set_explosion(20)
    box.synchronize()
    assert native_view.scene.explosion_percent == 20
    assert box.enabled and not box.report()["visible"] and not box.actors
    native_view.scene.set_explosion(0)
    box.synchronize()
    assert box.report()["visible"]


def test_aabb_is_unclipped_and_snapshot_restore_rebuilds_after_actor_replacement(native_view):
    from ima.ui.scene_tools import SceneTools
    doc = document((0, 0, 0))
    native_view.bind(doc)
    native_view.scene = SceneTools(native_view)
    native_view.scene.bind_document()
    native_view.scene.configure_section(enabled=True, show_plane=False, show_gizmo=False)
    box = overlay(native_view)
    box.configure(True, scope="current", body_id="body-0")
    assert all(actor.ClipPlanes() is None or actor.ClipPlanes().Size() == 0 for actor in box.actors)
    state = deepcopy(box.snapshot())
    native_view.bind(doc)
    box.bind_document()
    assert not box.enabled
    box.restore(state)
    assert box.snapshot() == state and box.report()["visible"]
    # Shutdown may clear the view before disposing the interactive context.
    view, native_view.view = native_view.view, None
    box.clear()
    assert not box.enabled and not box.actors
    native_view.view = view


def test_aabb_can_be_configured_without_a_native_context_and_validates_atomically(qt_app):
    from types import SimpleNamespace
    assert importlib.util.find_spec("ima.ui.bounding_box") is not None, "BoundingBoxOverlay module is missing"
    from ima.ui.bounding_box import BoundingBoxOverlay
    pending = SimpleNamespace(context=None, view=None, document=None, actors={}, scene=None)
    box = BoundingBoxOverlay(pending)
    box.configure(True, scope="all")
    assert not box.report()["visible"] and box.report()["bbox_mm"] is None
    before = box.snapshot()
    with pytest.raises(ValueError):
        box.configure(True, scope="invalid")
    assert box.snapshot() == before
    box.bind_document()
    assert not box.enabled


def test_aabb_bind_preserves_selected_scope_and_detects_a_replaced_cad_root(native_view):
    from OCP.TopLoc import TopLoc_Location
    from OCP.gp import gp_Trsf, gp_Vec
    native_view.bind(document((0, 0, 0), (40, 0, 0)))
    box = overlay(native_view)
    signals = []
    box.changed.connect(lambda: signals.append(box.snapshot()))
    box.configure(True, scope="current", body_id="body-1")
    before = box.snapshot()
    box.bind_document(reset=False)
    assert box.snapshot() == before
    assert box.report()["bbox_mm"] == pytest.approx([40, 0, 0, 60, 10, 6])
    transform = gp_Trsf()
    transform.SetTranslation(gp_Vec(5, 7, 9))
    geometry = native_view.document.geometries["body-1"]
    geometry.shape.Move(TopLoc_Location(transform))
    box.synchronize()
    assert box.report()["bbox_mm"] == pytest.approx([45, 7, 9, 65, 17, 15])
    assert len(signals) == 3
