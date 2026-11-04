"""View-cube regressions using a real Windows Qt / OCCT window.

Run explicitly with IMA_NATIVE_GUI_TESTS=1; headless CI cannot create WGL views.
Only synthetic geometry and this test's own widget receive input.
"""
import ctypes
import importlib.util
import itertools
import math
import os
import sys

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget
from OCP.AIS import AIS_InteractiveContext, AIS_Shape, AIS_ViewCubeOwner
from OCP.Aspect import Aspect_DisplayConnection
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.OpenGl import OpenGl_GraphicDriver
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.V3d import V3d_Viewer
from OCP.WNT import WNT_Window
from OCP.gp import gp_Dir


pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("IMA_NATIVE_GUI_TESTS") != "1",
    reason="requires an interactive Windows WGL desktop (IMA_NATIVE_GUI_TESTS=1)",
)


class CubeViewport(QWidget):
    """Small native host, independent of application integration under development."""

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAttribute(Qt.WA_PaintOnScreen)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.resize(800, 600)
        self.setWindowTitle("Synthetic view cube regression")
        self.context = self.view = self.viewer = self.cube = None
        self.model_clicks = []
        self.rotations_started = 0

    def paintEngine(self):
        return None

    def initialize(self):
        ctypes.pythonapi.PyCapsule_New.restype = ctypes.py_object
        ctypes.pythonapi.PyCapsule_New.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p,
        ]
        handle = ctypes.pythonapi.PyCapsule_New(
            ctypes.c_void_p(int(self.winId())), None, None,
        )
        self.driver = OpenGl_GraphicDriver(Aspect_DisplayConnection())
        self.viewer = V3d_Viewer(self.driver)
        self.viewer.SetDefaultLights()
        self.viewer.SetLightOn()
        self.context = AIS_InteractiveContext(self.viewer)
        self.view = self.viewer.CreateView()
        self.native_window = WNT_Window(handle)
        self.view.SetWindow(self.native_window)
        self.view.SetBackgroundColor(Quantity_Color(0.94, 0.96, 0.98, Quantity_TOC_RGB))
        self.actor = AIS_Shape(BRepPrimAPI_MakeBox(100, 60, 20).Shape())
        self.context.Display(self.actor, 1, 0, False)
        self.view.SetProj(1, -1, 1)
        self.view.MustBeResized()
        self.view.FitAll(0.08, False)
        self.view.ZFitAll()
        self.view.Redraw()

    def paintEvent(self, event):
        if self.view:
            self.view.Redraw()

    def resizeEvent(self, event):
        if self.view:
            self.view.MustBeResized()
            self.view.Redraw()

    def _xy(self, event):
        ratio = self.devicePixelRatioF()
        return int(event.position().x() * ratio), int(event.position().y() * ratio)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self.cube.handle_press(*self._xy(event)):
                return
            self.rotations_started += 1

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self.cube.handle_release(*self._xy(event)):
                return
            self.model_clicks.append(self._xy(event))
            self.context.MoveTo(*self._xy(event), self.view, True)
            self.context.SelectDetected()


@pytest.fixture
def native_cube(qt_app):
    host = CubeViewport()
    host.show()
    QTest.qWait(80)
    host.initialize()
    yield host
    host.context.RemoveAll(False)
    host.view.Remove()
    # Release the complete OCCT chain before Qt destroys its HWND; the
    # controller <-> viewport cycle must not defer WGL teardown until later GC.
    host.view = None
    host.context = None
    host.viewer = None
    host.native_window = None
    host.driver = None
    host.close()
    host.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qt_app.processEvents()


def native_owners(host, step=4):
    """Collect native sensitive owners in the top-right cube area."""
    candidates = {}
    ratio = host.devicePixelRatioF()
    width = int(host.width() * ratio)
    for y in range(0, int(220 * ratio), step):
        for x in range(width - int(220 * ratio), width, step):
            host.context.MoveTo(x, y, host.view, False)
            owner = host.context.DetectedOwner()
            if isinstance(owner, AIS_ViewCubeOwner):
                candidates.setdefault(owner.MainOrientation(), []).append((x, y))
    result = {}
    for orientation, points in candidates.items():
        cx = sum(x for x, y in points) / len(points)
        cy = sum(y for x, y in points) / len(points)
        # Use the middle of a sensitive region so QTest's logical-pixel
        # rounding on high-DPI displays cannot move a click across a boundary.
        result[orientation] = min(points, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
    return result


def install_cube(host):
    # The missing-feature assertion happens after constructing a real WGL view.
    assert importlib.util.find_spec("ima.ui.view_cube") is not None, (
        "native view cube controller is not implemented"
    )
    from ima.ui.view_cube import ViewCubeController

    host.cube = ViewCubeController(host)
    host.cube.install()
    QTest.qWait(50)


def orientation_direction(orientation):
    return tuple(
        1 if axis + "pos" in orientation.name else -1 if axis + "neg" in orientation.name else 0
        for axis in "XYZ"
    )


def normalized(values):
    length = math.hypot(*values)
    return tuple(value / length for value in values)


def test_native_cube_click_consumes_mouse_before_model_selection(native_cube):
    host = native_cube
    install_cube(host)
    points = native_owners(host)
    assert points, "OCCT selector should detect cube faces, edges and corners"
    # QTest dispatches only to this widget; it never drives the global mouse.
    x, y = next(iter(points.values()))
    ratio = host.devicePixelRatioF()
    before = host.view.Camera().Direction().Coord()
    QTest.mouseClick(host, Qt.LeftButton, Qt.NoModifier, QPoint(round(x / ratio), round(y / ratio)))
    assert host.model_clicks == []
    assert host.rotations_started == 0
    assert host.context.NbSelected() == 0
    assert host.view.Camera().Direction().Coord() != pytest.approx(before)


def test_all_26_native_face_edge_corner_owners_change_camera_without_fit(native_cube):
    host = native_cube
    install_cube(host)
    targets = {}
    for octant in itertools.product((-1, 1), repeat=3):
        host.cube.standard_view(octant)
        for orientation, point in native_owners(host).items():
            targets.setdefault(orientation, (octant, point))
    assert len(targets) == 26
    camera = host.view.Camera()
    center, scale, distance = camera.Center().Coord(), camera.Scale(), camera.Distance()
    for orientation, (octant, (x, y)) in targets.items():
        host.cube.standard_view(octant)
        ratio = host.devicePixelRatioF()
        QTest.mouseClick(host, Qt.LeftButton, Qt.NoModifier, QPoint(round(x / ratio), round(y / ratio)))
        expected = normalized(tuple(-value for value in orientation_direction(orientation)))
        assert camera.Direction().Coord() == pytest.approx(expected), orientation.name
        assert abs(sum(a * b for a, b in zip(camera.Up().Coord(), expected))) < 1e-9
        assert camera.Center().Coord() == pytest.approx(center)
        assert camera.Scale() == pytest.approx(scale)
        assert camera.Distance() == pytest.approx(distance)
    assert host.model_clicks == []
    assert host.rotations_started == 0
    assert host.context.NbSelected() == 0


def test_cube_survives_remove_all_and_global_deactivation(native_cube):
    host = native_cube
    install_cube(host)
    host.context.RemoveAll(False)
    host.context.Display(host.actor, 1, 0, False)
    host.cube.ensure_visible()
    assert host.context.IsDisplayed(host.cube.cube)
    assert native_owners(host)
    host.context.Deactivate()
    assert not native_owners(host)
    host.cube.activate()
    assert native_owners(host)


def test_projection_switch_preserves_camera_framing_and_up(native_cube):
    host = native_cube
    install_cube(host)
    camera = host.view.Camera()
    before = (
        camera.Center().Coord(), camera.Scale(),
        camera.Direction().Coord(), camera.Up().Coord(),
    )
    for perspective in (True, False, True, False):
        host.cube.set_projection(perspective)
        assert camera.IsOrthographic() is not perspective
        after = (
            camera.Center().Coord(), camera.Scale(),
            camera.Direction().Coord(), camera.Up().Coord(),
        )
        for actual, expected in zip(after, before):
            assert actual == pytest.approx(expected)
        assert native_owners(host)


def test_cube_does_not_change_fit_bounds_and_follows_model_rotation(native_cube):
    host = native_cube
    center = host.view.Camera().Center().Coord()
    scale = host.view.Camera().Scale()
    install_cube(host)
    host.view.FitAll(0.08, False)
    host.view.ZFitAll()
    assert host.view.Camera().Center().Coord() == pytest.approx(center)
    assert host.view.Camera().Scale() == pytest.approx(scale)
    first = set(native_owners(host))
    # Real OCCT rotation must update the sensitive cube presentation as well.
    host.view.StartRotation(400, 300)
    host.view.Rotation(680, 420)
    host.view.Redraw()
    assert set(native_owners(host)) != first
    assert host.cube.cube.IsInfinite()
    assert host.cube.cube.TransformPersistence().Mode().name.endswith("TriedronPers")


def test_cube_drag_off_it_does_not_select_model_or_snap_camera(native_cube):
    host = native_cube
    install_cube(host)
    x, y = next(iter(native_owners(host).values()))
    before = host.view.Camera().Direction().Coord()
    assert host.cube.handle_press(x, y)
    assert host.cube.handle_release(400, 300)
    assert host.view.Camera().Direction().Coord() == pytest.approx(before)
    assert host.context.NbSelected() == 0
    assert not host.cube.handle_press(0, int(host.height() * host.devicePixelRatioF()) - 1)
    assert not host.cube.handle_release(0, int(host.height() * host.devicePixelRatioF()) - 1)


def test_cube_keeps_logical_size_and_top_right_anchor_after_resize(native_cube):
    host = native_cube
    install_cube(host)
    host.cube.standard_view((0, -1, 0))
    for width, height in ((800, 600), (1100, 700), (500, 350)):
        host.resize(width, height)
        QTest.qWait(40)
        from OCP.V3d import V3d_Yneg

        x, y = native_owners(host)[V3d_Yneg]
        ratio = host.devicePixelRatioF()
        assert (host.width() * ratio - x) / ratio == pytest.approx(72, abs=3)
        assert y / ratio == pytest.approx(72, abs=3)
        assert host.cube.cube.Size() / ratio == pytest.approx(52)
        assert host.cube.cube.FontHeight() / ratio == pytest.approx(17)


@pytest.mark.parametrize("hovered", [False, True])
def test_rendered_six_chinese_labels_are_distinct_and_faces_have_no_triangle_diagonals(native_cube, tmp_path, hovered):
    host = native_cube
    install_cube(host)
    ratio = host.devicePixelRatioF()
    patterns = set()
    for index, direction in enumerate(((0, -1, 0), (0, 1, 0), (-1, 0, 0),
                                       (1, 0, 0), (0, 0, 1), (0, 0, -1))):
        host.cube.standard_view(direction)
        host.context.ClearDetected(False)
        if hovered:
            width = round(host.width() * host.devicePixelRatioF())
            host.context.MoveTo(width - round(72 * ratio), round(72 * ratio), host.view, False)
        host.view.Redraw()
        path = tmp_path / f"cjk-{index}.png"
        assert host.view.Dump(str(path))
        rendered = QImage(str(path))
        # The compact cube center is 72 logical pixels from the top-right corner.
        # An interior patch includes CJK strokes, away from native bevels.
        cx, cy = rendered.width() - round(72 * ratio), round(72 * ratio)
        ink = []
        outer_ink = 0
        for dy in range(-round(25 * ratio), round(25 * ratio) + 1):
            for dx in range(-round(25 * ratio), round(25 * ratio) + 1):
                color = rendered.pixelColor(cx + dx, cy + dy)
                dark = max(color.red(), color.green(), color.blue()) < 160
                if abs(dx) <= 12 * ratio and abs(dy) <= 12 * ratio:
                    ink.append(dark)
                elif max(color.red(), color.green(), color.blue()) < 180:
                    outer_ink += 1
        assert 15 * ratio ** 2 <= sum(ink) <= 240 * ratio ** 2, "font must render visible CJK strokes"
        assert outer_ink == 0, "triangle borders must not cross the cube's labels"
        patterns.add(tuple(ink))
    # Missing glyph boxes or a font's replacement character would repeat.
    assert len(patterns) == 6


@pytest.mark.parametrize("direction, expected_up", [((0, 0, 1), (0, 1, 0)),
                                                   ((0, 0, -1), (0, -1, 0))])
def test_top_and_bottom_labels_are_upright_and_keep_up_on_projection_change(native_cube, tmp_path, direction, expected_up):
    host = native_cube
    install_cube(host)
    host.cube.standard_view(direction)
    camera = host.view.Camera()
    actual_up = camera.Up().Coord()
    host.context.ClearDetected(False)
    host.view.Redraw()
    actual_path = tmp_path / "actual-label.png"
    assert host.view.Dump(str(actual_path))

    # The native cube's top text is upright along +Y and its bottom text along
    # -Y. Render that independent camera reference, including the actual CJK
    # glyph, so a 180-degree roll cannot pass merely because text is present.
    camera.SetUp(gp_Dir(*expected_up))
    camera.OrthogonalizeUp()
    host.view.Redraw()
    reference_path = tmp_path / "upright-label.png"
    assert host.view.Dump(str(reference_path))

    ratio = host.devicePixelRatioF()

    def glyph_mask(path):
        rendered = QImage(str(path))
        cx, cy = rendered.width() - round(72 * ratio), round(72 * ratio)
        radius = round(12 * ratio)
        return tuple(
            max(rendered.pixelColor(cx + dx, cy + dy).getRgb()[:3]) < 160
            for dy in range(-radius, radius + 1)
            for dx in range(-radius, radius + 1)
        )

    assert glyph_mask(actual_path) == glyph_mask(reference_path), (
        "native Chinese label must match the upright reference rather than a 180-degree roll"
    )
    assert actual_up == pytest.approx(expected_up)
    host.cube.standard_view(direction)
    for perspective in (True, False):
        host.cube.set_projection(perspective)
        assert camera.Up().Coord() == pytest.approx(expected_up)


def test_existing_cube_tracks_changed_dpr_without_replacement_or_camera_change(native_cube, monkeypatch):
    host = native_cube
    install_cube(host)
    host.cube.standard_view((0, -1, 0))
    cube = host.cube.cube
    camera = host.view.Camera()
    before = camera.Center().Coord(), camera.Scale(), camera.Direction().Coord(), camera.Up().Coord()
    initial_ratio = host.devicePixelRatioF()
    # Qt has no API for moving a real test window to a synthetic second
    # monitor. Only the reported DPI boundary is substituted; OCCT's actor,
    # presentation, selection, camera and native window remain real.
    for ratio in (initial_ratio * 2, initial_ratio):
        monkeypatch.setattr(host, "devicePixelRatioF", lambda: ratio)
        host.cube.update_scale()
        assert host.cube.cube is cube
        assert cube.Size() == pytest.approx(52 * ratio)
        assert cube.FontHeight() == pytest.approx(17 * ratio)
        assert cube.BoxEdgeMinSize() == pytest.approx(6 * ratio)
        assert cube.BoxCornerMinSize() == pytest.approx(8 * ratio)
        offset = cube.TransformPersistence().Offset2d()
        assert (offset.x(), offset.y()) == (round(72 * ratio), round(72 * ratio))
        width, height = host.native_window.Size()
        host.context.MoveTo(width - offset.x() + round(20 * ratio), offset.y(), host.view, False)
        owner = host.context.DetectedOwner()
        assert isinstance(owner, AIS_ViewCubeOwner)
        assert orientation_direction(owner.MainOrientation()) == (0, -1, 0)
        after = camera.Center().Coord(), camera.Scale(), camera.Direction().Coord(), camera.Up().Coord()
        for actual, expected in zip(after, before):
            assert actual == pytest.approx(expected)


def test_cube_click_tolerance_is_eight_logical_pixels_after_dpr_change(native_cube, monkeypatch):
    host = native_cube
    install_cube(host)
    host.cube.standard_view((0, -1, 0.1))
    initial_ratio = host.devicePixelRatioF()
    monkeypatch.setattr(host, "devicePixelRatioF", lambda: initial_ratio * 2)
    offset = host.cube.cube.TransformPersistence().Offset2d()
    width, height = host.native_window.Size()
    x, y = width - offset.x(), offset.y()
    assert host.cube.handle_press(x, y)
    assert host.cube.handle_release(x + round(6 * host.devicePixelRatioF()), y)
    assert host.view.Camera().Direction().Coord() == pytest.approx((0, 1, 0))
