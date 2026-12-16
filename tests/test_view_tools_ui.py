"""CAD viewer tools share one explicit selection workflow with engineering."""
from copy import deepcopy
import math

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtGui import QImage

from tests.cad_fixtures import plate, write_step


def window_with_plate(qt_app, tmp_path):
    from ima.application.service import ApplicationService
    from ima.ui.main_window import MainWindow
    doc = ApplicationService().import_step(write_step(plate(), tmp_path / 'viewer.step'))
    window = MainWindow(automated=True)
    window.set_document(doc)
    return window, doc


def close_window(window):
    window.dirty = False
    window.close()


def test_viewer_and_engineering_selection_are_mutually_exclusive(qt_app, tmp_path):
    window, doc = window_with_plate(qt_app, tmp_path)
    try:
        tools = window.view_tools
        assert {'fit', 'iso', 'measure', 'properties', 'explode', 'section'} <= tools.overlay.buttons.keys()
        before = deepcopy(doc.project.to_dict())
        tools.start_measurement('point_distance')
        assert window.viewport.selection_mode == 'point' and window.viewport.tool_selection
        window.begin_pick('load')
        assert tools.measurement_tool is None and not window.viewport.tool_selection
        assert window.pick_mode == 'load'
        tools.start_measurement('distance', 'face')
        assert window.pick_mode is None and tools.measurement_tool == 'distance'
        tools.escape()
        assert tools.measurement_tool is None and not window.viewport.tool_selection
        assert doc.project.to_dict() == before
    finally:
        close_window(window)


def test_real_mouse_point_measurement_keeps_original_cad_references(qt_app, tmp_path):
    window, doc = window_with_plate(qt_app, tmp_path)
    window.show()
    QTest.qWait(250)
    try:
        tools = window.view_tools
        window.viewport.standard_view((0, 0, 1))
        before = deepcopy(doc.project.to_dict())
        tools.start_measurement('point_distance')
        for point in ((5., 5., 2.), (15., 5., 2.)):
            x, y = window.viewport.view.Convert(*point)
            ratio = window.viewport.devicePixelRatioF()
            QTest.mouseClick(window.viewport, Qt.LeftButton, pos=QPoint(round(x / ratio), round(y / ratio)))
        assert len(tools.measurements) == 1
        result = tools.measurements[0]
        assert result.unit == 'mm' and result.value == pytest.approx(10, abs=.2)
        assert result.value == pytest.approx(math.dist(result.picks[0].point, result.picks[1].point), rel=1e-12)
        assert all(p.body_id == doc.project.bodies[0].id and p.kind == 'point' and p.index > 0 and p.point[2] == pytest.approx(2) for p in result.picks)
        assert doc.project.to_dict() == before
        assert tools.annotations.actors
        tools.clear_measurements()
        assert not tools.measurements and not tools.annotations.actors
    finally:
        close_window(window)


@pytest.mark.parametrize('assembly', [False, True], ids=['independent-bodies', 'located-instances'])
@pytest.mark.parametrize('kind', ['face', 'point'])
def test_exploded_native_face_pick_retains_original_topology_identity(qt_app, tmp_path, assembly, kind):
    from ima.application.service import ApplicationService
    from ima.cad.topology import bounds
    from ima.ui.main_window import MainWindow
    from tests.cad_fixtures import compound, write_assembly
    source = tmp_path / 'exploded.step'
    if assembly:
        write_assembly(source)
    else:
        write_step(compound([plate(), plate(x=40, z=5)]), source)
    document = ApplicationService().import_step(source)
    window = MainWindow(automated=True)
    window.set_document(document)
    window.show()
    QTest.qWait(150)
    viewport = window.viewport
    picks, errors = [], []
    viewport.geometry_selected.connect(picks.append)
    viewport.error.connect(errors.append)
    before = deepcopy(document.project.to_dict())
    try:
        viewport.tool_selection = True
        viewport.set_selection_mode(kind)
        viewport.scene.set_explosion(70)
        # A front view separates the two vertically stacked instances too.
        viewport.standard_view((0, -1, 0))
        for body in document.project.bodies:
            box = body.bbox
            original = ((box[0] + box[3]) / 2, box[1], (box[2] + box[5]) / 2)
            expected = next(index for index, face in enumerate(document.geometries[body.id].faces, 1)
                            if bounds(face)[1] == pytest.approx(box[1])
                            and bounds(face)[4] == pytest.approx(box[1]))
            offset = viewport.scene.offset(body.id)
            x, y = viewport.view.Convert(*(original[i] + offset[i] for i in range(3)))
            ratio = viewport.devicePixelRatioF()
            previous = len(picks)
            QTest.mouseClick(viewport, Qt.LeftButton, pos=QPoint(round(x / ratio), round(y / ratio)))
            assert len(picks) == previous + 1, errors
            pick = picks[-1]
            assert (pick.body_id, pick.kind, pick.index) == (body.id, kind, expected)
            assert pick.point == pytest.approx(original, abs=.2)
        viewport.scene.set_explosion(0)
        assert document.project.to_dict() == before
    finally:
        close_window(window)


def test_properties_card_and_busy_do_not_edit_model(qt_app, tmp_path):
    window, doc = window_with_plate(qt_app, tmp_path)
    try:
        tools = window.view_tools
        before = deepcopy(doc.project.to_dict())
        tools.open_tool('properties')
        text = tools.overlay.property_text.toPlainText()
        assert 'mm' in text and '质量' in text and ('密度' in text or '未给定' in text)
        tools.set_busy(True)
        assert not tools.overlay.toolbar.isEnabled()
        tools.set_busy(False)
        assert tools.overlay.toolbar.isEnabled()
        assert doc.project.to_dict() == before
    finally:
        close_window(window)


def test_close_releases_native_resources_before_qt_window_is_destroyed(qt_app, tmp_path):
    window, doc = window_with_plate(qt_app, tmp_path)
    window.show()
    QTest.qWait(150)
    assert window.viewport.view is not None
    close_window(window)
    assert window.viewport.view is None
    assert window.viewport.context is None
    assert not window.viewport.actors and not window.viewport._retired
    # Queued initialization/retirement must not recreate a renderer after close.
    qt_app.processEvents()
    assert window.viewport.view is None


def test_standalone_viewport_close_also_releases_native_context(qt_app):
    from ima.ui.viewport import CadViewport
    viewport = CadViewport()
    viewport.resize(500, 350)
    viewport.show()
    QTest.qWait(120)
    assert viewport.view is not None
    viewport.close()
    assert viewport.view is None and viewport.context is None


def measured_top(window):
    window.viewport.standard_view((0, 0, 1))
    window.view_tools.start_measurement('point_distance')
    for point in ((5., 5., 2.), (15., 5., 2.)):
        x, y = window.viewport.view.Convert(*point)
        ratio = window.viewport.devicePixelRatioF()
        QTest.mouseClick(window.viewport, Qt.LeftButton, pos=QPoint(round(x / ratio), round(y / ratio)))
    assert len(window.view_tools.measurements) == 1
    return window.view_tools.measurements[0]


def orange_pixels(path):
    image = QImage(str(path)).convertToFormat(QImage.Format_RGBA8888)
    assert not image.isNull()
    raw = bytes(image.constBits())
    return sum(r > 100 and 20 < g < 130 and b < 70 for r, g, b in zip(raw[0::4], raw[1::4], raw[2::4]))


def test_measurement_marks_follow_object_visibility_and_clip(qt_app, tmp_path):
    window, doc = window_with_plate(qt_app, tmp_path)
    window.show()
    QTest.qWait(150)
    try:
        result = measured_top(window)
        before = tmp_path / 'annotation-visible.png'
        window.viewport.dump(before)
        assert orange_pixels(before) > 20
        window._visible(doc.project.bodies[0].id, False)
        hidden = tmp_path / 'annotation-hidden.png'
        window.viewport.dump(hidden)
        assert orange_pixels(hidden) == 0
        assert window.view_tools.measurements == [result]
        window._visible(doc.project.bodies[0].id, True)
        visible = tmp_path / 'annotation-restored.png'
        window.viewport.dump(visible)
        assert orange_pixels(visible) > 20
        window.viewport.scene.configure_section(enabled=True, normal=(1, 0, 0), fraction=.8, show_plane=False, show_gizmo=False)
        clipped = tmp_path / 'annotation-clipped.png'
        window.viewport.dump(clipped)
        assert orange_pixels(clipped) == 0
    finally:
        close_window(window)


def test_failed_metadata_commit_restores_viewer_measurements_and_scene(qt_app, tmp_path, monkeypatch):
    from tests.test_import_ui_progress import wait_import
    from tests.cad_fixtures import compound
    window, original = window_with_plate(qt_app, tmp_path)
    window.show()
    QTest.qWait(150)
    try:
        result = measured_top(window)
        window.view_tools.cancel_selection()
        window.viewport.scene.configure_section(enabled=True, normal=(0, 1, 0), fraction=.3, show_plane=False, show_gizmo=False)
        before = window.viewport.scene.snapshot()
        window.viewport.view.SetScale(window.viewport.view.Scale() * 2.4)
        window.viewport.view.Pan(47, -23)
        def camera_state():
            camera = window.viewport.view.Camera()
            return (camera.Center().Coord(), camera.Eye().Coord(), camera.Up().Coord(),
                    camera.Scale(), camera.ProjectionType())
        before_camera = camera_state()
        window.project_path = str(tmp_path / 'kept.ima-project')
        window.dirty = False
        new_source = write_step(compound([plate(x=30), plate(z=5)]), tmp_path / 'new.step')
        update = window._update_analyze_label
        def fail_new_metadata():
            if window.document is not original:
                raise ValueError('合成元数据提交失败')
            update()
        monkeypatch.setattr(window, '_update_analyze_label', fail_new_metadata)
        wait_import(window, lambda: window.load_path(new_source))
        assert window.import_progress.property('state') == 'failed'
        assert window.document is original and window.viewport.document is original
        assert window.viewport.scene.snapshot() == before
        assert camera_state() == before_camera
        assert window.view_tools.measurements == [result]
        assert window.project_path == str(tmp_path / 'kept.ima-project') and not window.dirty
    finally:
        close_window(window)


def test_engineering_overlays_follow_section_enable_and_exit(qt_app, tmp_path):
    window, document = window_with_plate(qt_app, tmp_path)
    window.show()
    QTest.qWait(150)
    try:
        viewport = window.viewport
        body = document.project.bodies[0]
        viewport.highlight_faces(body.id, [6])
        viewport.show_path((5, 5, 2), (15, 5, 2))
        def clips():
            return [actor.ClipPlanes().Size() if actor.ClipPlanes() is not None else 0
                    for actor in viewport.overlays]
        assert clips() == [0, 0]
        viewport.scene.configure_section(enabled=True, normal=(1, 0, 0), fraction=.5,
                                         show_plane=False, show_gizmo=False)
        assert clips() == [1, 1]
        viewport.scene.disable_section()
        assert clips() == [0, 0]
        viewport.scene.configure_section(enabled=True)
        viewport.highlight_faces(body.id, [6])
        viewport.scene.disable_section()
        assert clips() == [0]
    finally:
        close_window(window)


def test_load_arrows_and_owned_paths_follow_continuous_explosion(qt_app, tmp_path):
    from ima.application.service import ApplicationService
    from ima.ui.main_window import MainWindow
    from tests.cad_fixtures import compound
    document = ApplicationService().import_step(write_step(compound([plate(), plate(x=40, z=5)]), tmp_path / 'loads.step'))
    window = MainWindow(automated=True)
    window.set_document(document)
    window.show()
    QTest.qWait(150)
    try:
        body = document.project.bodies[0]
        body.settings.load = {'face_ids': [6], 'direction': [0, 0, 1]}
        before = deepcopy(document.project.to_dict())
        viewport = window.viewport
        viewport.show_loads(body)
        assert len(viewport.overlays) == 4
        for percent in (23, 70, 0):
            viewport.scene.set_explosion(percent)
            offset = viewport.scene.offset(body.id)
            assert all(actor.LocalTransformation().TranslationPart().Coord() == pytest.approx(offset)
                       for actor in viewport.overlays)
            viewport.show_loads(body)
            viewport.show_path((5, 5, 0), (5, 5, 2), body_id=body.id)
            assert len(viewport.overlays) == 5
            assert all(actor.LocalTransformation().TranslationPart().Coord() == pytest.approx(offset)
                       for actor in viewport.overlays)
        assert document.project.to_dict() == before
    finally:
        close_window(window)


def test_minimum_splitter_layout_routes_cube_clicks_with_card_open(qt_app, tmp_path):
    from OCP.AIS import AIS_ViewCubeOwner
    window, document = window_with_plate(qt_app, tmp_path)
    # widgetAt is an OS desktop query: keep this synthetic test window visible
    # above other applications, rather than depending on foreground-lock rules.
    window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    window.move(0, 0)
    window.resize(1120, 740)
    window.show()
    window.raise_()
    window.activateWindow()
    QTest.qWait(150)
    try:
        window.main_split.setSizes([500, 1, 500])
        window.view_tools.open_tool('measure')
        qt_app.processEvents()
        viewport = window.viewport
        ratio = viewport.devicePixelRatioF()
        owners = {}
        for y in range(8, 200, 4):
            for x in range(max(0, viewport.width() - 200), viewport.width(), 4):
                viewport.context.MoveTo(round(x * ratio), round(y * ratio), viewport.view, False)
                owner = viewport.context.DetectedOwner()
                if isinstance(owner, AIS_ViewCubeOwner):
                    point = QPoint(x, y)
                    assert qt_app.widgetAt(viewport.mapToGlobal(point)) is viewport
                    owners.setdefault(owner.MainOrientation().name, []).append(point)
        assert owners
        points = owners['V3d_Zpos']
        cx, cy = sum(p.x() for p in points) / len(points), sum(p.y() for p in points) / len(points)
        point = min(points, key=lambda p: (p.x() - cx)**2 + (p.y() - cy)**2)
        before = viewport.view.Camera().Direction().Coord()
        QTest.mouseClick(qt_app.widgetAt(viewport.mapToGlobal(point)), Qt.LeftButton, pos=point)
        assert viewport.view.Camera().Direction().Coord() != before
        assert viewport.view.Camera().Direction().Coord() == pytest.approx((0, 0, -1))
    finally:
        close_window(window)


def test_material_density_requires_explicit_source_and_enables_mass(qt_app, tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from ima.ui.panels.material_panel import MaterialLibrary
    from ima.cad.model_properties import properties
    window, doc = window_with_plate(qt_app, tmp_path)
    try:
        panel = window.panel_widgets[1]
        assert properties(doc, window.current_body_id)['mass_g'] is None
        settings = QSettings(str(tmp_path/'materials.ini'), QSettings.IniFormat)
        def add_grade(dialog):
            dialog.settings = settings
            dialog.saved = []
            dialog.add.click()
            dialog.editor.family.setCurrentText('ABS')
            dialog.editor.fields['grade'].setText('test-density')
            dialog.editor.fields['density_g_cm3'].setText('.9')
            dialog.editor.fields['density_source'].setText('合成验证密度，不是材料推荐值')
            dialog.commit()
            return dialog.result()
        monkeypatch.setattr(MaterialLibrary, 'exec', add_grade)
        panel.select_material()
        assert properties(doc, window.current_body_id)['mass_g'] == pytest.approx(.36)
        panel.set_body(window.current_body)
        dialog = MaterialLibrary(panel, window.current_body.settings.material, settings)
        assert dialog.entries[0]['density_g_cm3'] == dialog.saved[0]['density_g_cm3'] == .9
        dialog.add.click()
        dialog.editor.load(dialog.saved[0])
        dialog.editor.fields['grade'].setText('test-missing-source')
        before = deepcopy(window.current_body.settings.material)
        dialog.editor.fields['density_source'].clear()
        dialog.commit()
        assert '密度来源' in dialog.error.text() and not dialog.result()
        assert window.current_body.settings.material == before
    finally:
        close_window(window)
