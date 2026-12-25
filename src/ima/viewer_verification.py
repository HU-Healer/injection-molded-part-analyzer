"""Synthetic native viewer QA, available in both source and frozen programs.

The runner uses MainWindow.load_path and the application's ordinary event loop.
It never imports fixtures from tests, reads private inputs or drives other apps.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import math
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import sys
import time

from PySide6.QtCore import QEvent, QEventLoop, QObject, QTimer, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest

from ima import __version__
from ima.examples_viewer import create_synthetic_inputs


def _require(condition, message):
    if not condition:
        raise RuntimeError(message)


def application_resources(window):
    """Check the actual Qt icon and the process identity, including frozen data."""
    from ima.ui.app_identity import resource_directory, WINDOWS_APP_ID

    icon = window.windowIcon()
    sizes = sorted({size.width() for size in icon.availableSizes() if size.width() == size.height()})
    root = resource_directory()
    manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    digests = {}
    for name, expected in manifest['sha256'].items():
        actual = hashlib.sha256((root / name).read_bytes()).hexdigest()
        _require(actual == expected, f'Icon resource hash mismatch: {name}')
        digests[name] = actual
    _require(not icon.isNull() and sizes == manifest['sizes'], 'Qt window icon sizes are incomplete')
    result = {'platform': sys.platform, 'qt_icon_null': icon.isNull(), 'qt_icon_sizes': sizes,
              'resource_sha256': digests, 'windows_app_user_model_id': None}
    if sys.platform == 'win32':
        pointer = ctypes.c_void_p()
        get_id = ctypes.windll.shell32.GetCurrentProcessExplicitAppUserModelID
        get_id.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
        get_id.restype = ctypes.c_long
        free = ctypes.windll.ole32.CoTaskMemFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = None
        try:
            status = get_id(ctypes.byref(pointer))
            _require(status >= 0 and pointer.value, f'Cannot read Windows AppUserModelID: HRESULT {status:#x}')
            result['windows_app_user_model_id'] = ctypes.wstring_at(pointer.value)
            _require(result['windows_app_user_model_id'] == WINDOWS_APP_ID, 'Windows AppUserModelID differs from Qt app identity')
        finally:
            if pointer.value:
                free(pointer)
    return result


def _close(actual, expected, label, *, tolerance=1e-7):
    if isinstance(expected, (tuple, list)):
        _require(len(actual) == len(expected), f'{label}: coordinate length differs')
        for value, target in zip(actual, expected):
            _close(value, target, label, tolerance=tolerance)
    else:
        _require(math.isclose(actual, expected, rel_tol=1e-9, abs_tol=tolerance),
                 f'{label}: expected {expected}, got {actual}')


def _expose(widget):
    """Scroll the actual card/nav before sending user input to its control."""
    from PySide6.QtWidgets import QApplication, QScrollArea
    ancestor = widget.parentWidget()
    while ancestor is not None:
        if isinstance(ancestor, QScrollArea):
            ancestor.ensureWidgetVisible(widget, 4, 4)
        ancestor = ancestor.parentWidget()
    QApplication.processEvents()


def _wait_measurement(controller, timeout_ms=30000):
    """Keep the real Qt loop running until an owned exact request completes."""
    if not controller.computing:
        return
    loop = QEventLoop()
    poll = QTimer()
    poll.setInterval(10)
    poll.timeout.connect(lambda: loop.quit() if not controller.computing else None)
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    poll.start()
    deadline.start(timeout_ms)
    loop.exec()
    poll.stop()
    deadline.stop()
    _require(not controller.computing, 'Exact measurement request timed out')


def _click(widget):
    from PySide6.QtWidgets import QCheckBox
    _expose(widget)
    _require(widget.isVisible() and widget.isEnabled(), 'QA tried to click an unavailable Qt control')
    # A stretched QCheckBox can have empty space at its widget center; Qt only
    # accepts clicks on its indicator/label, just as a user's mouse does.
    position = QPoint(8, widget.height() // 2) if isinstance(widget, QCheckBox) else widget.rect().center()
    QTest.mouseClick(widget, Qt.LeftButton, pos=position)


def _combo(widget, value):
    """Exercise the real Qt combobox through its keyboard navigation."""
    index = widget.findData(value)
    _require(index >= 0, f'Combobox does not contain {value}')
    _expose(widget)
    _require(widget.isVisible() and widget.isEnabled(), f'QA combobox is unavailable: {value}, {widget.currentText()}')
    widget.setFocus()
    QTest.keyClick(widget, Qt.Key_Home)
    for _ in range(index):
        QTest.keyClick(widget, Qt.Key_Down)
    _require(widget.currentData() == value, f'Qt combobox did not select {value}')


def _slider(widget, value, *, expected=None):
    _expose(widget)
    _require(widget.isVisible() and widget.isEnabled(), 'QA slider is unavailable')
    widget.setFocus()
    QTest.keyClick(widget, Qt.Key_Home)
    for _ in range(value // widget.pageStep()):
        QTest.keyClick(widget, Qt.Key_PageUp)
    for _ in range(value % widget.pageStep()):
        QTest.keyClick(widget, Qt.Key_Right)
    target = value if expected is None else expected
    _require(widget.value() == target, f'Qt slider expected {target}, got {widget.value()}')


def _logical(viewport, point):
    ratio = viewport.devicePixelRatioF()
    return QPoint(round(point[0] / ratio), round(point[1] / ratio))


def _drag(viewport, start, end):
    """Send a complete Qt mouse gesture through the viewport's native handlers."""
    from PySide6.QtWidgets import QApplication
    QTest.mouseMove(viewport, start)
    QTest.mousePress(viewport, Qt.LeftButton, pos=start)
    # Explicit button state also works when the window system coalesces moves.
    event = QMouseEvent(QEvent.MouseMove, QPointF(end), QPointF(viewport.mapToGlobal(end)),
                        Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(viewport, event)
    QTest.mouseRelease(viewport, Qt.LeftButton, pos=end)


def _expected_up(direction):
    x, y, z = direction
    forward = tuple(-value / math.hypot(*direction) for value in direction)
    up = (0, 1 if z > 0 else -1, 0) if x == y == 0 else (0, 0, 1)
    projection = sum(a * b for a, b in zip(up, forward))
    result = tuple(up[i] - projection * forward[i] for i in range(3))
    return tuple(value / math.hypot(*result) for value in result)


def _face_hashes(document):
    from ima.cad.topology import face_fingerprints
    return {key: face_fingerprints(geometry) for key, geometry in document.geometries.items()}


class _ViewerChecks:
    """Reusable checks for a loaded model; no fixture assumptions or output I/O."""

    def __init__(self, window):
        from OCP.Graphic3d import Graphic3d_Camera
        self.window = window
        self.viewport, self.tools = window.viewport, window.view_tools
        self.panel, self.scene = self.tools.overlay, self.viewport.scene
        self.document = window.document
        _require(self.document is not None, 'Viewer verification needs an imported document')
        _require(not window.importer.busy and not window.runner.busy, 'Viewer verification cannot run during a worker task')
        self.before = deepcopy(self.document.project.to_dict())
        self.face_hashes = _face_hashes(self.document)
        self.original_body = window.current_body_id
        self.original_scene = self.scene.snapshot()
        self.original_camera = Graphic3d_Camera(self.viewport.view.Camera())
        self.original_tools = self.tools.snapshot()
        self.original_appearance = self.viewport.appearance.snapshot()
        self.original_box = self.viewport.bounding_box.snapshot()
        self.original_style = window.style_combo.currentData()
        self.original_visibility = {key: self.viewport.context.IsDisplayed(actor)
                                    for key, actor in self.viewport.actors.items()}
        self.picks = []
        self.viewport.geometry_selected.connect(self.picks.append)

    def click_tool(self, name):
        button = self.panel.buttons[name]
        if button.isVisible():
            _click(button)
            return
        overflow = self.panel.toolbar_overflow_button
        _require(overflow.isVisible() and overflow.isEnabled(), 'More tools unavailable')
        menu = overflow.menu()
        menu.aboutToShow.emit()
        action = next(a for a in menu.actions() if a.data() == name)
        _require(action.isEnabled(), f'{name} menu action unavailable')
        action.trigger()

    def open_tool(self, name):
        if self.tools.active_tool != name or not self.panel.card.isVisible():
            self.click_tool(name)
        _require(self.tools.active_tool == name and self.panel.card.isVisible(), f'{name} panel did not open')

    def start_measurement(self, tool, kind):
        from ima.ui.view_tools.measurement_catalog import TOOLS
        self.open_tool('measure')
        navigation = self.panel.measure_nav
        group = TOOLS[tool].group
        def choose(button, label):
            if button.isVisible():
                _click(button)
            else:
                menu = navigation.more_menu
                action = next(a for a in menu.actions() if a.text() == label)
                menu.popup(navigation.more_button.mapToGlobal(QPoint()))
                QTest.qWait(40)
                QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())
        if navigation.current_group != group:
            if navigation.current_group is not None:
                _click(navigation.back_button)
            button = navigation.group_buttons[group]
            choose(button, button.text())
        choose(navigation.tool_buttons[tool], TOOLS[tool].label)
        if tool != 'smart_distance':
            _combo(self.panel.selection_kind_combo, kind)
            _click(self.panel.measure_button)
        _require(self.tools.measurement_tool == tool and self.viewport.tool_selection,
                 f'{tool} did not enter viewer selection')

    def _cube_owners(self):
        from OCP.AIS import AIS_ViewCubeOwner
        viewport = self.viewport
        ratio = viewport.devicePixelRatioF()
        width = round(viewport.width() * ratio)
        points = {}
        for ly in range(15, 190, 4):
            for lx in range(max(0, viewport.width() - 190), viewport.width() - 15, 4):
                x, y = int(lx * ratio), int(ly * ratio)
                viewport.context.MoveTo(x, y, viewport.view, False)
                owner = viewport.context.DetectedOwner()
                if isinstance(owner, AIS_ViewCubeOwner) and owner.Selectable() == viewport.cube.cube:
                    points.setdefault(owner.MainOrientation(), []).append((x, y))
        result = {}
        for orientation, values in points.items():
            cx, cy = (sum(p[i] for p in values) / len(values) for i in (0, 1))
            result[orientation] = min(values, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
        _require(width > 0 and result, 'No native view cube owners were detected')
        return result

    def navigation(self):
        viewport, camera = self.viewport, self.viewport.view.Camera()
        self.tools.close_panel()
        _click(self.panel.buttons['iso'])
        viewport.context.ClearSelected(False)
        owners = self._cube_owners()
        representatives = {}
        for orientation, point in owners.items():
            direction = tuple(1 if axis + 'pos' in orientation.name else -1 if axis + 'neg' in orientation.name else 0 for axis in 'XYZ')
            representatives.setdefault(sum(value != 0 for value in direction), (orientation, point, direction))
        _require(set(representatives) == {1, 2, 3}, 'Cube face/edge/corner representatives are incomplete')
        checks = []
        for kind, (orientation, point, direction) in sorted(representatives.items()):
            _click(self.panel.buttons['iso'])
            before = camera.Center().Coord(), camera.Scale(), camera.Distance()
            count = len(self.picks)
            QTest.mouseClick(viewport, Qt.LeftButton, pos=_logical(viewport, point))
            length = math.hypot(*direction)
            _close(camera.Direction().Coord(), tuple(-value / length for value in direction), 'Cube camera direction')
            _close(camera.Up().Coord(), _expected_up(direction), 'Cube camera up direction')
            for actual, expected in zip((camera.Center().Coord(), camera.Scale(), camera.Distance()), before):
                _close(actual, expected, 'Cube must preserve framing')
            _require(len(self.picks) == count and viewport.context.NbSelected() == 0, 'Cube click leaked into CAD selection')
            checks.append({'owner': orientation.name, 'part': {1: 'face', 2: 'edge', 3: 'corner'}[kind],
                           'direction': camera.Direction().Coord(), 'up': camera.Up().Coord(), 'native_mouse_click': True})
        vertical = []
        for sign in (1, -1):
            viewport.cube.standard_view((1, -1, sign))
            owners = self._cube_owners()
            orientation = next((item for item in owners if item.name == ('V3d_Zpos' if sign > 0 else 'V3d_Zneg')), None)
            _require(orientation is not None, 'Vertical cube face was not detected')
            QTest.mouseClick(viewport, Qt.LeftButton, pos=_logical(viewport, owners[orientation]))
            _close(camera.Direction().Coord(), (0, 0, -sign), 'Top/bottom cube direction')
            _close(camera.Up().Coord(), (0, sign, 0), 'Top/bottom cube up direction')
            vertical.append({'owner': orientation.name, 'up': camera.Up().Coord()})
        before = camera.Center().Coord(), camera.Scale(), camera.Direction().Coord(), camera.Up().Coord()
        for orthographic in (False, True):
            if camera.IsOrthographic() != orthographic:
                self.click_tool('projection')
            _require(camera.IsOrthographic() == orthographic, 'Projection button did not change camera type')
            after = camera.Center().Coord(), camera.Scale(), camera.Direction().Coord(), camera.Up().Coord()
            for actual, expected in zip(after, before):
                _close(actual, expected, 'Projection must preserve camera')
        _click(self.panel.buttons['iso'])
        old_owners = set(self._cube_owners())
        old_direction = camera.Direction().Coord()
        start = QPoint(round(viewport.width() * .55), round(viewport.height() * .42))
        end = start + QPoint(120, 65)
        _drag(viewport, start, end)
        _require(math.dist(camera.Direction().Coord(), old_direction) > .01, 'Native model rotation did not move the camera')
        _require(set(self._cube_owners()) != old_owners, 'Cube owners did not follow native model rotation')
        _click(self.panel.buttons['iso'])
        expected_frame = camera.Center().Coord(), camera.Scale()
        direction, up = camera.Direction().Coord(), camera.Up().Coord()
        camera.SetScale(camera.Scale() * 2)
        viewport.view.Pan(130, 60)
        _click(self.panel.buttons['fit'])
        _close(camera.Center().Coord(), expected_frame[0], 'Fit framing center')
        _close(camera.Scale(), expected_frame[1], 'Fit framing scale')
        _close(camera.Direction().Coord(), direction, 'Fit camera direction')
        _close(camera.Up().Coord(), up, 'Fit camera up')
        return {'representatives': checks, 'top_and_bottom': vertical, 'camera_up': True,
                'orthographic_and_perspective': True, 'native_model_rotation_followed': True, 'fit_button': True}

    def explosion(self):
        self.open_tool('explode')
        values, offsets, face_checks = [], {}, []
        multiple = len(self.document.project.bodies) > 1
        for value in ((0, 50, 100, 0) if multiple else (50, 100, 0)):
            expected = value if multiple else 0
            _slider(self.panel.explode_slider, value, expected=expected)
            _close(self.scene.explosion_percent, expected, 'Explosion percentage')
            current = {}
            for body_id, actor in self.viewport.actors.items():
                offset = tuple(actor.LocalTransformation().TranslationPart().Coord())
                _close(offset, self.scene.offset(body_id), 'AIS location and scene offset')
                if expected == 0:
                    _require(actor.LocalTransformation().Form().name == 'gp_Identity', 'Zero explosion is not identity')
                current[body_id] = offset
            if expected:
                _require(any(math.hypot(*offset) > 0 for offset in current.values()), 'Nonzero explosion did not move AIS actors')
            if value == 100 and multiple:
                for body_id, offset in current.items():
                    _close(offset, tuple(2 * item for item in offsets[body_id]), 'Explosion 100 versus 50')
            if value == 50:
                offsets = current
                if multiple:
                    _combo(self.window.selection_combo, 'face')
                    body = next((body for body in self.document.project.bodies if body.visible and body.face_count), None)
                    if body is not None:
                        pick = self.mouse_face(body.id)
                        face_checks.append(asdict(pick))
                        self.restore_visibility()
            values.append({'requested_percent': value, 'actual_percent': self.scene.explosion_percent, 'ais_offsets_mm': current})
        return {'native_qt_slider': True, 'steps': values, 'no_face_explosion': not multiple,
                'exploded_native_face_references': face_checks}

    def _handle_point(self, mode, axis):
        viewport, scene = self.viewport, self.scene
        cx, cy = viewport.view.Convert(*scene.manipulator.Position().Location().Coord())
        ratio = viewport.devicePixelRatioF()
        for radius in range(10, 125, 3):
            for step in range(72):
                angle = 2 * math.pi * step / 72
                physical = tuple(round(round(value / ratio) * ratio) for value in
                                 (cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
                logical = _logical(viewport, physical)
                if not viewport.rect().contains(logical) or viewport.childAt(logical) is not None:
                    continue
                viewport.context.MoveTo(*physical, viewport.view, False)
                manipulator = scene.manipulator
                if (viewport.context.HasDetected() and viewport.context.DetectedInteractive() == manipulator
                        and manipulator.HasActiveMode() and manipulator.ActiveMode() == mode
                        and manipulator.ActiveAxisIndex() == axis):
                    return physical
        raise RuntimeError(f'Native section manipulator handle not detected: {mode}, axis {axis}')

    def manipulator(self):
        from OCP.AIS import AIS_MM_Rotation, AIS_MM_Translation
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from ima.cad.topology import faces
        viewport, scene = self.viewport, self.scene
        self.tools.close_panel()
        _click(self.panel.buttons['iso'])
        origin = scene.snapshot()['plane_origin']
        center = viewport.view.Convert(*origin)
        tip = viewport.view.Convert(origin[0], origin[1], origin[2] + 1)
        screen = tip[0] - center[0], tip[1] - center[1]
        length = math.hypot(*screen)
        _require(length > 0, 'Section translation axis is parallel to the camera')
        start = self._handle_point(AIS_MM_Translation, 2)
        end = tuple(round(start[i] + screen[i] / length * 25) for i in range(2))
        count = len(self.picks)
        _drag(viewport, _logical(viewport, start), _logical(viewport, end))
        translated = scene.snapshot()
        _require(math.dist(origin, translated['plane_origin']) > 1e-8, 'Native section arrow did not translate the plane')
        _close(scene.section.normal, (0, 0, 1), 'Section translation normal')
        self.open_tool('section')
        _click(self.panel.section_reset)
        self.tools.close_panel()
        start = self._handle_point(AIS_MM_Rotation, 0)
        end = start[0] + 30, start[1] + 20
        _drag(viewport, _logical(viewport, start), _logical(viewport, end))
        rotated = scene.snapshot()
        _require(math.dist(scene.section.normal, (0, 0, 1)) > .001, 'Native section ring did not rotate the plane')
        actual = BRepAdaptor_Surface(faces(scene.plane_actor.Shape())[0]).Plane().Axis().Direction().Coord()
        _close(actual, scene.section.normal, 'Displayed carrier plane normal')
        _require(len(self.picks) == count, 'Section manipulator gesture leaked into CAD selection')
        return {'qt_native_translation_drag': translated, 'qt_native_rotation_drag': rotated,
                'model_pick_not_emitted': True, 'carrier_normal_matches_clip': True}

    def section(self):
        self.open_tool('section')
        snapshots = []
        for axis, normal in (('x', (1, 0, 0)), ('y', (0, 1, 0)), ('z', (0, 0, 1))):
            _combo(self.panel.section_axis, axis)
            _slider(self.panel.section_slider, 35)
            _close(self.scene.section.normal, normal, 'Clip axis')
            _close(self.scene.section.fraction, .35, 'Clip fraction')
            _require(all(actor.ClipPlanes().Size() == 1 for actor in self.viewport.actors.values()), 'Clip plane missing from a model actor')
            _require(not self.scene.clip_plane.IsCapping(), 'Viewer QA must not turn clipping into capped CAD geometry')
            snapshots.append(self.scene.snapshot())
        _combo(self.panel.section_axis, 'custom')
        for spin, value in zip(self.panel.normal_spins, (1, 2, 3)):
            spin.setFocus()
            QTest.keyClick(spin, Qt.Key_A, Qt.ControlModifier)
            QTest.keyClicks(spin, str(value))
            QTest.keyClick(spin, Qt.Key_Return)
        _click(self.panel.apply_normal)
        expected = tuple(value / math.sqrt(14) for value in (1, 2, 3))
        _close(self.scene.section.normal, expected, 'Arbitrary clip normal')
        plane_origin = self.scene.snapshot()['plane_origin']
        plus = tuple(plane_origin[i] + expected[i] for i in range(3))
        minus = tuple(plane_origin[i] - expected[i] for i in range(3))
        _require(self.scene.visible_point(plus) and not self.scene.visible_point(minus), 'Clip visible half is incorrect')
        _click(self.panel.reverse)
        _require(self.scene.visible_point(minus) and not self.scene.visible_point(plus), 'Reverse clipping did not change half-space')
        _click(self.panel.show_plane)
        _require(not self.viewport.context.IsDisplayed(self.scene.plane_actor), 'Plane visibility checkbox failed')
        _click(self.panel.show_plane)
        _click(self.panel.show_gizmo)
        _require(not self.viewport.context.IsDisplayed(self.scene.manipulator), 'Gizmo visibility checkbox failed')
        _click(self.panel.show_gizmo)
        _click(self.panel.section_reset)
        _require(asdict(self.scene.section) == {'enabled': True, 'normal': (0., 0., 1.), 'fraction': .5,
                                               'reversed': False, 'show_plane': True, 'show_gizmo': True}, 'Section reset did not restore defaults')
        manipulator = self.manipulator()
        self.open_tool('section')
        _click(self.panel.section_reset)
        _click(self.panel.section_exit)
        _require(not self.scene.section.enabled and self.scene.clip_plane is None, 'Exit section did not release the clip')
        return {'native_qt_controls': True, 'axes': snapshots, 'arbitrary_normal': list(expected),
                'reverse': True, 'plane_and_gizmo_visibility': True, 'reset_and_exit': True,
                'manipulator': manipulator}

    def _isolate_actor(self, body_id):
        from OCP.AIS import AIS_Shape
        from OCP.TopAbs import TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX, TopAbs_WIRE
        context = self.viewport.context
        for key, actor in self.viewport.actors.items():
            context.Deactivate(actor)
            if key == body_id:
                context.Display(actor, False)
            else:
                context.Erase(actor, False)
        modes = (TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE) if self.viewport.selection_mode == 'auto' else (
            {'face': TopAbs_FACE, 'point': TopAbs_FACE, 'edge': TopAbs_EDGE,
             'vertex': TopAbs_VERTEX, 'wire': TopAbs_WIRE}.get(self.viewport.selection_mode),)
        for mode in modes:
            context.Activate(self.viewport.actors[body_id], AIS_Shape.SelectionMode_s(mode) if mode is not None else 0, False)

    def mouse_pick(self, body_id, kind, point, direction, index=None, *, confirm_measurement=True, frame_bbox=None, visible_face=None):
        """Native AIS/Qt event, followed by original CAD reference validation."""
        from OCP.Bnd import Bnd_Box
        from ima.cad.selection import resolve_pick, point_for_pick

        viewport = self.viewport
        _require(viewport.selection_mode in (kind, 'auto'), f'Native pick mode is not {kind}')
        self._isolate_actor(body_id)
        viewport.view.SetProj(*direction)
        offset = self.scene.offset(body_id)
        displayed = tuple(point[i] + offset[i] for i in range(3))
        box = Bnd_Box()
        body = next(body for body in self.document.project.bodies if body.id == body_id)
        box.Update(*(value + offset[i % 3] for i, value in enumerate(frame_bbox if frame_bbox is not None else body.bbox)))
        viewport.view.FitAll(box, .35, False)
        viewport.view.ZFitAll()
        # Aim into the exposed right side. The real native card remains shown
        # and no synthetic click is delivered through an obscuring Qt surface.
        ratio = viewport.devicePixelRatioF()
        x, y = viewport.view.Convert(*displayed)
        target_x = viewport.width() * .70
        if self.panel.card.isVisible():
            right = self.panel.card.geometry().right()
            target_x = max(target_x, (right + viewport.width()) / 2)
        # Previous measurements can own floating labels at the preferred
        # target. Keep the same CAD point and move the camera to expose it.
        targets = [(target_x, viewport.height() * .47)]
        targets.extend((viewport.width()*u, viewport.height()*v)
                       for v in (.62, .36, .73, .24) for u in (.64, .78, .48, .35))
        for tx, ty in targets:
            viewport.view.Pan(round(tx*ratio) - x, y - round(ty*ratio))
            viewport.view.Redraw()
            x, y = viewport.view.Convert(*displayed)
            position = _logical(viewport, (x, y))
            if viewport.rect().contains(position) and viewport.childAt(position) is None:
                break
        _require(viewport.rect().contains(position), 'Native CAD point projects outside the viewport')
        _require(viewport.childAt(position) is None, 'Native CAD point is obscured by a Qt tool surface')
        before = len(self.picks)
        viewport.context.ClearSelected(False)
        viewport.context.MoveTo(int(position.x() * ratio), int(position.y() * ratio), viewport.view, False)
        if visible_face is not None:
            # An interior face can project behind a wall of the same solid.
            # Choose a visible probe before clicking. Still verify the emitted ID.
            owner = viewport.context.DetectedOwner()
            if not hasattr(owner, "Shape") or not owner.Shape().IsSame(visible_face):
                return None
        _require(viewport.context.HasDetected() and viewport.context.DetectedInteractive() == viewport.actors[body_id],
                 'AIS did not detect the intended original CAD actor')
        QTest.mouseClick(viewport, Qt.LeftButton, pos=position)
        _require(len(self.picks) == before + 1, f'Qt mouse click did not emit exactly one {kind} pick')
        pick = self.picks[-1]
        _require(pick.body_id == body_id and pick.kind == kind,
                 f'Mouse pick belongs to a different CAD object or kind (expected {kind}, actual {pick.kind})')
        if index is not None:
            _require(pick.index == index, f'Native face/edge reference differs: expected {index}, got {pick.index}')
        resolve_pick(self.document, pick)
        point_for_pick(self.document, pick)
        _wait_measurement(self.tools.measurement)
        workflow = self.tools.workflow
        if confirm_measurement and workflow.preview and workflow.requires_confirmation:
            _click(self.panel.confirm_measure_button)
        return pick

    def mouse_face(self, body_id, kind='face'):
        from ima.import_verification import _interior_points
        from ima.cad.topology import area
        geometry = self.document.geometries[body_id]
        # Prefer broad faces so that rounding to a screen pixel and switching
        # from a property panel to a measurement panel preserve the same hit.
        for face_id, face in sorted(enumerate(geometry.faces, 1), key=lambda pair: -area(pair[1])):
            for point, normal in _interior_points(face):
                pick = self.mouse_pick(body_id, kind, point.Coord(), normal.Coord(), face_id, visible_face=face)
                if pick is not None:
                    return pick
        raise RuntimeError('No regular interior CAD face point is available for native viewer QA')

    def properties_and_area(self):
        from ima.cad.measurements import measure
        from ima.cad.model_properties import properties
        from ima.cad.selection import GeometryPick
        from ima.ui.view_tools.property_text import property_text
        self.open_tool('properties')
        _combo(self.panel.property_scope, 'all')
        whole = properties(self.document)
        _require(self.panel.property_text.toPlainText() == property_text(whole), 'Overall properties UI differs from the CAD service')
        _click(self.panel.copy_properties)
        from PySide6.QtWidgets import QApplication
        _require(QApplication.clipboard().text() == property_text(whole), 'Copy properties did not copy the actual card text')
        body = next((body for body in self.document.project.bodies if body.visible and body.face_count), None)
        _require(body is not None, 'No visible CAD body with faces is available for native viewer QA')
        self.window.select_body(body.id)
        _combo(self.panel.property_scope, 'body')
        _require(self.panel.property_text.toPlainText() == property_text(properties(self.document, body_id=body.id)), 'Current body properties are incorrect')
        _combo(self.panel.property_scope, 'pick')
        _combo(self.panel.property_kind, 'face')
        pick = self.mouse_face(body.id)
        _require(self.panel.property_text.toPlainText() == property_text(properties(self.document, pick=pick)), 'Picked face properties are incorrect')
        expected = measure(self.document, 'area', [pick])[0]
        self.start_measurement('area', 'face')
        native = self.mouse_pick(body.id, 'face', pick.point, tuple(-value for value in self.viewport.view.Camera().Direction().Coord()), pick.index)
        _require(self.tools.measurements, 'Native area selection did not create a measurement')
        _close(self.tools.measurements[-1].value, expected.value, 'Native selected face area')
        _require(self.tools.measurements[-1].picks == (native,), 'Area result lost the original CAD reference')
        self.window.begin_pick('load')
        _require(self.window.pick_mode == 'load' and self.tools.measurement_tool is None and not self.viewport.tool_selection,
                 'Engineering load selection and viewer selection are not exclusive')
        load_pick = self.mouse_pick(body.id, 'face', pick.point, tuple(-value for value in self.viewport.view.Camera().Direction().Coord()), pick.index)
        _require(self.window.picked_faces == [load_pick.index], 'Native load face did not reach engineering selection')
        self.start_measurement('area', 'face')
        _require(self.window.pick_mode is None, 'Viewer measurement did not stop engineering selection')
        self.tools.cancel_selection()
        surface_checks = []
        for item in self.document.project.bodies:
            if item.kind == 'solid':
                continue
            report = properties(self.document, body_id=item.id)
            _require(report['volume_mm3'] is None and report['mass_g'] is None, 'Open surface properties invented volume or mass')
            try:
                measure(self.document, 'volume', [GeometryPick(item.id, 'body')])
            except ValueError as error:
                surface_checks.append({'body_id': item.id, 'volume_rejected': True, 'reason': str(error)})
            else:
                raise RuntimeError('Volume measurement accepted an open reference surface')
        return {'all_body_and_pick': True, 'copy': True, 'native_face_pick': True, 'native_face_area': True,
                'engineering_selection_exclusive': True, 'open_surface_rejections': surface_checks,
                'overall_objects': whole['objects'], 'overall_volume_known': whole['volume_mm3'] is not None,
                'overall_mass_known': whole['mass_g'] is not None}

    def unchanged(self):
        _require(self.document.project.to_dict() == self.before, 'Viewer operations edited project or face references')
        _require(_face_hashes(self.document) == self.face_hashes, 'Viewer operations edited original CAD faces')

    def restore_visibility(self):
        for body_id, visible in self.original_visibility.items():
            method = self.viewport.context.Display if visible else self.viewport.context.Erase
            method(self.viewport.actors[body_id], False)

    def cleanup(self):
        self.tools.close_panel()
        self.tools.clear_measurements()
        self.window.end_pick()
        self.scene.restore(self.original_scene)
        self.restore_visibility()
        self.window.select_body(self.original_body)
        self.viewport.view.Camera().Copy(self.original_camera)
        perspective = not self.original_camera.IsOrthographic()
        self.panel.buttons['projection'].setChecked(perspective)
        self.panel.buttons['projection'].setText('透视' if perspective else '正交')
        self.tools.restore(self.original_tools)
        _combo(self.window.style_combo, self.original_style)
        self.viewport.appearance.restore(self.original_appearance)
        self.viewport.bounding_box.restore(self.original_box)
        self.viewport.view.Redraw()
        self.viewport.geometry_selected.disconnect(self.picks.append)


def verify_existing_viewer(window):
    """Verify the loaded CAD model generically without writing files or images.

    The caller owns input privacy and error reporting. Native face area is
    compared with the CAD service; no assumed dimensions or material density
    enter these checks. Call after import_finished, with workers released.
    """
    checks = _ViewerChecks(window)
    result = {'status': 'running'}
    stage = 'navigation'
    try:
        for stage, function in (('navigation', checks.navigation), ('explosion', checks.explosion),
                                ('section', checks.section)):
            result[stage] = function()
        stage = 'properties_and_area'
        result.update(checks.properties_and_area())
        stage = 'auxiliary_display'
        from ima.viewer_verification_034 import verify_auxiliary_display
        result[stage] = verify_auxiliary_display(checks)
        stage = 'source_invariants'
        checks.unchanged()
        result.update(status='passed', project_unchanged=True, source_faces_unchanged=True)
        return result
    except Exception as error:
        result.update(status='failed', failed_check=stage, error=str(error))
        error.viewer_checks = result
        raise
    finally:
        checks.cleanup()


def _target_reference(document, body_id, kind, point):
    """Locate an analytic target in the imported topology, never assume F/E IDs."""
    from ima.cad.selection import GeometryPick, resolve_pick, subshapes
    geometry = document.geometries[body_id]
    for index in ([0] if kind == 'body' else range(1, len(subshapes(geometry, kind)) + 1)):
        try:
            resolve_pick(document, GeometryPick(body_id, kind, index, point))
        except ValueError:
            continue
        return index
    raise RuntimeError(f'Analytic synthetic target is absent from imported CAD: {kind}, {point}')


def _verify_synthetic_measurements(checks):
    from ima.cad.measurements import measure
    document, tools = checks.document, checks.tools
    box = next(body for body in document.project.bodies if 'BOX' in body.name)
    cylinder = next(body for body in document.project.bodies if 'CYLINDER' in body.name)
    surface = next(body for body in document.project.bodies if 'OPEN' in body.name)
    top = (box.id, (20., 15., 4.), (0, 0, 1))
    other = (box.id, (10., 15., 4.), (0, 0, 1))
    bottom = (box.id, (20., 15., 0.), (0, 0, -1))
    x_edge = (box.id, (20., 0., 4.), (0, -1, 1))
    y_edge = (box.id, (0., 15., 4.), (-1, 0, 1))
    side = (cylinder.id, (71., 15., 9.), (1, 0, 0))
    circle = (cylinder.id, (65., 21., 18.), (0, 0, 1))
    first_vertex = (box.id, (0., 0., 4.), (-1, -1, 1))
    second_vertex = (box.id, (40., 0., 4.), (1, -1, 1))
    cases = (
        ('point_distance', 'point', (top, other), (10.,)),
        ('point_distance', 'vertex', (first_vertex, second_vertex), (40.,)),
        ('distance', 'face', (top, bottom), (4.,)),
        ('length', 'edge', (x_edge,), (40.,)),
        ('angle', 'edge', (x_edge, y_edge), (90.,)),
        ('radius', 'face', (side,), (6.,)),
        ('diameter', 'edge', (circle,), (12.,)),
        ('quick', 'edge', (circle,), (12 * math.pi, 6., 12.)),
        ('thickness', 'point', (top,), (4.,)),
        ('area', 'face', (top,), (1200.,)),
        ('volume', 'body', (top,), (4800.,)),
    )
    results, kinds = [], set()
    for tool, kind, targets, analytic in cases:
        checks.start_measurement(tool, kind)
        before = len(tools.measurements)
        picks = []
        for body_id, point, direction in targets:
            index = _target_reference(document, body_id, kind, point)
            picks.append(checks.mouse_pick(body_id, kind, point, direction, index))
        expected = measure(document, tool, picks)
        actual = tools.measurements[before:]
        _require(len(actual) == len(expected) == len(analytic), f'{tool} did not generate its expected result batch')
        for result, reference, target in zip(actual, expected, analytic):
            _require(result.picks == tuple(picks) and result.unit == reference.unit
                     and result.definition == reference.definition, f'{tool} lost native references or definition')
            _close(result.value, reference.value, f'{tool} UI versus exact native CAD')
            _close(result.value, target, f'{tool} versus synthetic analytic geometry',
                   tolerance=.3 if kind == 'point' and tool == 'point_distance' else 1e-6)
        _require(checks.panel.measurement_text.toPlainText(), f'{tool} result card is empty')
        kinds.add(kind)
        results.append({'tool': tool, 'selection_kind': kind, 'native_mouse_picks': [asdict(pick) for pick in picks],
                        'results': [asdict(result) for result in actual], 'analytic_expected': analytic})
    _require(tools.annotations.actors, 'Native measurements have no display annotations')
    checks.start_measurement('volume', 'body')
    before = len(tools.measurements)
    point = (15., 62., 0.)
    checks.mouse_pick(surface.id, 'body', point, (0, 0, 1), 0)
    _require(len(tools.measurements) == before, 'Open surface native volume pick invented a result')
    rejection = checks.panel.instruction.text()
    _require('开放' in rejection or '封闭' in rejection, 'Open surface volume failure is not explained')
    _click(checks.panel.cancel_measure_button)
    _require(tools.measurement_tool is None and not checks.viewport.tool_selection, 'Stop selection button did not stop measurement')
    _click(checks.panel.clear_measure_button)
    _require(not tools.measurements and not tools.annotations.actors and not tools.pending
             and not checks.panel.measurement_text.toPlainText(), 'Clear measurement left results or annotations')
    checks.unchanged()
    return {'native_mouse_tools': sorted({item['tool'] for item in results}), 'native_pick_kinds': sorted(kinds),
            'operations': results, 'open_surface_volume': {'status': 'not_applicable', 'value_mm3': None,
                                                          'native_pick_rejected': True, 'reason': rejection},
            'stop_and_clear_buttons': True, 'project_unchanged': True, 'source_faces_unchanged': True}


def _verify_synthetic_clipped_selection(checks):
    """Click one screen location before/after hiding its synthetic CAD face.

    OCCT may return no shape or a deeper, visible face. Both are valid; returning
    the clipped top face or a source-space point outside the kept half is not.
    """
    from ima.cad.selection import point_for_pick, resolve_pick
    body = next(body for body in checks.document.project.bodies if 'BOX' in body.name)
    target = (20., 15., 4.)
    index = _target_reference(checks.document, body.id, 'face', target)
    checks.open_tool('section')
    _combo(checks.panel.section_axis, 'z')
    # The slider spans the complete assembly (Z=0..18), including isolated
    # actors. Ten percent puts Z=1.8 inside the 4 mm synthetic plate.
    _slider(checks.panel.section_slider, 10)
    _require(body.bbox[2] < checks.scene.snapshot()['plane_origin'][2] < body.bbox[5],
             'Synthetic clipped-selection plane must pass through the plate interior')
    if checks.scene.section.reversed:
        _click(checks.panel.reverse)
    if checks.scene.section.show_plane:
        _click(checks.panel.show_plane)
    if checks.scene.section.show_gizmo:
        _click(checks.panel.show_gizmo)
    _combo(checks.window.selection_combo, 'face')
    _require(checks.scene.visible_point(target), 'Synthetic top face is not in the initial kept half')
    visible = checks.mouse_pick(body.id, 'face', target, (0, 0, 1), index)
    screen = checks.viewport.view.Convert(*target)
    position = _logical(checks.viewport, screen)
    _require(checks.viewport.childAt(position) is None, 'Clipped selection point is obscured by a Qt control')
    _click(checks.panel.reverse)
    _require(not checks.scene.visible_point(target), 'Reverse section did not hide the synthetic top target')
    _require(checks.scene.section.enabled and all(actor.ClipPlanes().Size() == 1
                                                for actor in checks.viewport.actors.values()),
             'Clipped mouse verification lost its native actor clip plane')
    before = len(checks.picks)
    checks.viewport.context.ClearSelected(False)
    QTest.mouseClick(checks.viewport, Qt.LeftButton, pos=position)
    returned = checks.picks[before:]
    _require(len(returned) <= 1, 'One clipped mouse click emitted multiple CAD selections')
    for pick in returned:
        _require(pick.body_id == body.id and pick.kind == 'face', 'Clipped click returned an unexpected object or kind')
        resolve_pick(checks.document, pick)
        point = point_for_pick(checks.document, pick)
        offset = checks.scene.offset(pick.body_id)
        _require(checks.scene.visible_point(tuple(point[i] + offset[i] for i in range(3))),
                 'Clipped mouse click returned a point in the hidden half-space')
        _require(pick.index != index, 'Clipped mouse click returned the hidden original top face')
    result = {'native_qt_mouse_click': True, 'same_screen_position': [position.x(), position.y()],
              'visible_top_pick': asdict(visible), 'hidden_top_point_mm': target,
              'hidden_top_reference': index, 'hidden_top_not_visible': True,
              'reversed_section': checks.scene.snapshot(), 'returned_picks': [asdict(pick) for pick in returned],
              'outcome': 'no_pick' if not returned else 'visible_deeper_face_only',
              'hidden_face_not_returned': True, 'returned_points_visible': True}
    _click(checks.panel.section_exit)
    checks.unchanged()
    return result


class ViewerVerification(QObject):
    """Bounded, timer-driven QA lifecycle with cancellation before shutdown."""

    def __init__(self, window, app, directory):
        super().__init__(window)
        self.window, self.app = window, app
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.started = time.perf_counter()
        self.state = {'status': 'running', 'version': __version__, 'synthetic': True,
                      'stage': 'scheduled', 'coverage': {}}
        self._finishing = False
        self._written = False
        self._exit_code = 1
        self._next_import = None
        self._images = []
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(lambda: self.fail('Synthetic viewer verification timed out'))

    def start(self):
        self.window.import_finished.connect(self._imported)
        self.window.importer.failed.connect(self.fail)
        self.timeout.start(150000)
        QTimer.singleShot(200, lambda: self._run('preparing_synthetic_inputs', self._begin))

    def _run(self, stage, function):
        if self._finishing:
            return
        self.state['stage'] = stage
        try:
            function()
        except Exception as error:
            self.state['error_type'] = type(error).__name__
            if hasattr(error, 'viewer_checks'):
                self.state['coverage']['existing_viewer'] = error.viewer_checks
            self.fail(error)

    def _begin(self):
        _require(self.window.viewport.view is not None, 'Native viewport did not initialize')
        _require(not self.window.importer.busy and not self.window.runner.busy, 'A task was active before viewer QA')
        self.state['coverage']['application_resources'] = application_resources(self.window)
        self.inputs = create_synthetic_inputs(self.directory)
        self.state['inputs'] = {key: path.name for key, path in self.inputs.items()}
        self._load('assembly', self.inputs['assembly'], self._assembly_ready)

    def _load(self, kind, path, callback):
        _require(not self.window.importer.busy and not self.window.runner.busy, 'Previous import worker has not released')
        self.state['stage'] = 'importing_' + kind
        self._next_import = kind, callback
        self.window.load_path(path)

    def _imported(self, document):
        if self._finishing:
            return
        if self._next_import is None:
            self.fail('Unexpected document import during viewer QA')
            return
        kind, callback = self._next_import
        self._next_import = None
        def ready():
            _require(document is self.window.document, 'Import signal differs from the committed viewer document')
            _require(not self.window.importer.busy and not self.window.runner.busy, 'Import signalled ready before worker release')
            _require(self.window.import_progress.bar.value() == 100 and self.window.import_button.isEnabled(),
                     'Worker import did not reach its usable 100% boundary')
            self.state['coverage'].setdefault('worker_imports', []).append({
                'kind': kind, 'main_window_load_path': True, 'workers_released': True,
                'objects': len(document.project.bodies), 'faces': sum(body.face_count for body in document.project.bodies),
                'source_sha256': document.project.source_sha256, 'timings_s': dict(self.window.import_metrics)})
            callback()
        # Worker completion returns to Qt before native QA or another import;
        # no QTest.qWait/processEvents polling holds up the Python loader.
        QTimer.singleShot(0, lambda: self._run('checking_' + kind, ready))

    def _capture(self, name):
        image = self.directory / (name + '.png')
        _require(self.window.viewport.dump(image) and image.stat().st_size > 1000,
                 f'Native CAD screenshot failed: {image.name}')
        self._images.append(image.name)
        self.state['screenshots'] = list(self._images)

    def _assembly_ready(self):
        coverage, document = self.state['coverage'], self.window.document
        # The assembly exercise includes face-bound loads and project persistence.
        if getattr(document, 'preview_only', False):
            self.window._prepare_engineering(
                lambda: QTimer.singleShot(0, lambda: self._run('checking_assembly', self._assembly_ready)))
            return
        _require(hashlib.sha256(self.inputs['assembly'].read_bytes()).hexdigest() == document.project.source_sha256,
                 'Imported synthetic STEP source hash differs')
        _require(len(document.project.bodies) == 3 and sum(body.kind == 'solid' for body in document.project.bodies) == 2,
                 'Synthetic assembly must contain two solids and one open plane')
        coverage['existing_viewer'] = verify_existing_viewer(self.window)
        checks = _ViewerChecks(self.window)
        try:
            coverage['measurements'] = _verify_synthetic_measurements(checks)
            coverage['clipped_selection'] = _verify_synthetic_clipped_selection(checks)
            checks.restore_visibility()
            checks.open_tool('properties')
            _combo(checks.panel.property_scope, 'all')
            self.window.viewport.standard_view()
            self._capture('synthetic-viewer-assembly')
            card = self.directory / 'synthetic-viewer-properties.png'
            _require(checks.panel.card.grab().save(str(card)), 'Synthetic properties card screenshot failed')
            self._images.append(card.name)
            self.state['screenshots'] = list(self._images)
            checks.unchanged()
        finally:
            checks.cleanup()
        from ima.storage.project import save_project
        self.saved_project = deepcopy(document.project.to_dict())
        self.saved_faces = _face_hashes(document)
        self.saved_path = save_project(document.project, self.directory / 'synthetic-viewer-restored.ima-project')
        self.state['saved_project'] = self.saved_path.name
        self._load('restore', self.saved_path, self._restored_ready)

    def _restored_ready(self):
        document = self.window.document
        _require(document.project.to_dict() | {'source_path': ''} == self.saved_project | {'source_path': ''},
                 'Project settings or CAD references changed after worker restore')
        _require(_face_hashes(document) == self.saved_faces, 'Source CAD face fingerprints changed after restore')
        checks = _ViewerChecks(self.window)
        try:
            checks.open_tool('properties')
            _combo(checks.panel.property_scope, 'pick')
            _combo(checks.panel.property_kind, 'face')
            pick = checks.mouse_face(document.project.bodies[0].id)
            checks.unchanged()
        finally:
            checks.cleanup()
        self.window.viewport.standard_view()
        self._capture('synthetic-viewer-restored')
        self.state['coverage']['restore'] = {'project_equal': True, 'source_faces_equal': True,
                                             'main_window_load_path': True, 'native_face_reference': asdict(pick)}
        self._load('single_object', self.inputs['single'], self._single_ready)

    def _single_ready(self):
        _require(len(self.window.document.project.bodies) == 1, 'Single-object synthetic import has multiple bodies')
        checks = _ViewerChecks(self.window)
        try:
            self.state['coverage']['single_object'] = checks.explosion()
            checks.unchanged()
        finally:
            checks.cleanup()
        self.window.viewport.standard_view()
        self._capture('synthetic-viewer-single-object')
        from ima.examples_viewer_034 import create_extended_input
        self._load('extended_measurement', create_extended_input(self.directory), self._extended_ready)

    def _extended_ready(self):
        from ima.viewer_verification_034 import verify_extended_viewer
        self.state['coverage']['extended_measurement'] = verify_extended_viewer(self.window, self.directory)
        self.window.viewport.standard_view()
        self._capture('synthetic-viewer-extended')
        self.state.update(status='passed', stage='complete')
        self.finish(0)

    def fail(self, message):
        if self._finishing:
            return
        self.state.update(status='failed', error=str(message))
        self.finish(1)

    def finish(self, code):
        if self._finishing:
            return
        self._finishing, self._exit_code = True, code
        self.timeout.stop()
        if self.window.importer.busy or self.window.runner.busy:
            self.window.task_busy_changed.connect(self._released)
            self.window.cancel_active_task()
            self._released(False)
        else:
            self._write_result()

    def _released(self, _busy):
        if not self._written and not self.window.importer.busy and not self.window.runner.busy:
            self.window.task_busy_changed.disconnect(self._released)
            self._write_result()

    def _write_result(self):
        if self._written:
            return
        self._written = True
        self.state['elapsed_s'] = round(time.perf_counter() - self.started, 3)
        self.state['workers_released_before_exit'] = not (self.window.importer.busy or self.window.runner.busy)
        (self.directory / 'viewer-verification.json').write_text(
            json.dumps(self.state, ensure_ascii=True, allow_nan=False, indent=2), encoding='utf-8')
        self.window.dirty = False
        close_window = getattr(self.window, 'close', None)
        if callable(close_window):
            close_window()
        self.app.exit(self._exit_code)


def prepare_verification_window(window):
    """Show only the QA-owned window for real desktop widget routing.

    Windows STARTUPINFO(SW_HIDE), used by background launchers, suppresses
    Qt's first native ShowWindow even though QWidget.isVisible() is true.
    A second explicit show and temporary topmost position make widgetAt proof
    independent of the caller's window; neither changes/recreates the HWND.
    The ordinary application and private-input verifier do not use this path.
    """
    from PySide6.QtWidgets import QWidget
    if not isinstance(window, QWidget):
        return
    if sys.platform == 'win32':
        from ctypes import wintypes
        native = ctypes.windll.user32
        native.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        native.ShowWindow.restype = wintypes.BOOL
        native.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        native.SetWindowPos.restype = wintypes.BOOL
        native.IsWindowVisible.argtypes = [wintypes.HWND]
        native.IsWindowVisible.restype = wintypes.BOOL
        handle = wintypes.HWND(int(window.winId()))
        native.ShowWindow(handle, 1)
        _require(native.SetWindowPos(handle, wintypes.HWND(-1), 0, 0, 0, 0, 0x13),
                 'Cannot position the native viewer QA window')
        _require(native.IsWindowVisible(handle), 'Native viewer QA window is hidden')
    else:
        window.raise_()
        window.activateWindow()


def start_viewer_verification(window, app, directory):
    """Schedule redistributable native QA on synthetic inputs and return its owner.

    All imports, including saved-project restore, use MainWindow.load_path and
    its ordinary worker signals. Only the explicit output directory receives
    generated fixtures, project evidence, screenshots and viewer-verification.json;
    the ordinary import worker also manages its normal application caches.
    """
    prepare_verification_window(window)
    verifier = ViewerVerification(window, app, directory)
    window._viewer_verification = verifier
    verifier.start()
    return verifier
