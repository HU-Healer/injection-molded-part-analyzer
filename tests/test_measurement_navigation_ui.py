"""Real Qt grouped navigation, native CAD picks and independent records."""
from copy import deepcopy

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from ima.application.service import ApplicationService
from ima.ui.main_window import MainWindow
from tests.cad_fixtures import compound, plate, write_step


def create_window(tmp_path, multiple=False, hole=False):
    shape = compound([plate(), plate(x=40)]) if multiple else plate()
    if hole:
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        cutter = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(10, 5, -1), gp_Dir(0, 0, 1)), 2, 4).Shape()
        shape = BRepAlgoAPI_Cut(shape, cutter).Shape()
    document = ApplicationService().import_step(write_step(shape, tmp_path / 'grouped.step'))
    window = MainWindow(automated=True)
    window.set_document(document)
    return window, document


def native_click(window, point, direction=(0, 0, 1)):
    viewport = window.viewport
    viewport.standard_view(direction)
    x, y = viewport.view.Convert(*point)
    ratio = viewport.devicePixelRatioF()
    target = round(viewport.width() * .74 * ratio), round(viewport.height() * .47 * ratio)
    viewport.view.Pan(target[0] - x, y - target[1])
    viewport.view.Redraw()
    x, y = viewport.view.Convert(*point)
    pos = QPoint(round(x / ratio), round(y / ratio))
    assert viewport.childAt(pos) is None
    QTest.mouseClick(viewport, Qt.LeftButton, pos=pos)


def test_category_preview_confirm_continue_delete_and_clear_are_real_controls(qt_app, tmp_path, monkeypatch):
    window, document = create_window(tmp_path)
    try:
        panel, tools = window.view_tools.overlay, window.view_tools
        nav = panel.measure_nav
        window.show()
        QTest.qWait(150)
        before = deepcopy(document.project.to_dict())
        QTest.mouseClick(panel.buttons['measure'], Qt.LeftButton)
        QTest.mouseClick(nav.group_buttons['distance'], Qt.LeftButton)
        QTest.mouseClick(nav.tool_buttons['point_distance'], Qt.LeftButton)
        assert tools.workflow.requires_confirmation
        native_click(window, (5., 5., 2.))
        assert '1/2' in panel.instruction.text()
        native_click(window, (15., 5., 2.))
        assert not tools.measurements and tools.workflow.preview
        assert panel.confirm_measure_button.isVisible()
        QTest.mouseClick(panel.confirm_measure_button, Qt.LeftButton)
        assert tools.measurements[0].value == pytest.approx(10, abs=.2)
        label = next(iter(tools.annotations.labels.values()))
        result = tools.measurements[0]
        assert result.label in label.text() and result.unit in label.text()
        for ratio in (2.0, 1.0):
            monkeypatch.setattr(window.viewport, 'devicePixelRatioF', lambda: ratio)
            window.viewport._refresh_cube_scale()
            assert label.isVisible() and label.leader is not None
        first_id = tools.record_ids[0]
        native_click(window, (2., 2., 2.))
        native_click(window, (2., 8., 2.))
        QTest.mouseClick(panel.confirm_measure_button, Qt.LeftButton)
        assert len(tools.record_ids) == 2 and panel.measurement_text.count() == 2
        QTest.mouseClick(panel.measurement_text.delete_buttons[first_id], Qt.LeftButton)
        assert len(tools.measurements) == 1 and tools.measurements[0].value == pytest.approx(6, abs=.2)
        assert first_id not in tools.annotation_controls.buttons
        QTest.mouseClick(nav.clear_button, Qt.LeftButton)
        assert not tools.measurements and not tools.annotations.actors
        assert not panel.measurement_text.toPlainText()
        assert document.project.to_dict() == before
    finally:
        window.dirty = False
        window.close()


def test_mixed_point_line_selection_and_back_keep_engineering_exclusive(qt_app, tmp_path):
    window, document = create_window(tmp_path)
    try:
        panel, tools = window.view_tools.overlay, window.view_tools
        nav = panel.measure_nav
        window.show()
        QTest.qWait(150)
        tools.open_tool('measure')
        QTest.mouseClick(nav.group_buttons['distance'], Qt.LeftButton)
        QTest.mouseClick(nav.tool_buttons['point_line'], Qt.LeftButton)
        native_click(window, (5., 5., 2.))
        assert window.viewport.selection_mode == 'edge'
        native_click(window, (10., 0., 2.), (0, -1, 1))
        assert tools.workflow.preview[0].value == pytest.approx(5, abs=.2)
        assert '有限' in tools.workflow.preview[0].definition
        QTest.mouseClick(panel.confirm_measure_button, Qt.LeftButton)
        assert tools.measurements
        QTest.mouseClick(nav.back_button, Qt.LeftButton)
        assert nav.current_group is None and tools.measurement_tool is None
        window.begin_pick('load')
        assert window.pick_mode == 'load' and not window.viewport.tool_selection
        assert not tools.measurements
    finally:
        window.dirty = False
        window.close()


def test_bbox_and_appearance_scope_controls_preserve_cad_and_shading(qt_app, tmp_path):
    window, document = create_window(tmp_path, multiple=True)
    try:
        panel = window.view_tools.overlay
        assert {'bbox', 'appearance'} <= panel.buttons.keys()
        window.show()
        QTest.qWait(150)
        before = deepcopy(document.project.to_dict())
        QTest.mouseClick(panel.buttons['bbox'], Qt.LeftButton)
        assert window.viewport.bounding_box.enabled
        panel.bbox_scope.setCurrentIndex(panel.bbox_scope.findData('all'))
        original = window.viewport.bounding_box.report()['dimensions_mm']
        assert original == pytest.approx((60, 10, 2))
        window.viewport.standard_view((1, 1, 1))
        assert window.viewport.bounding_box.report()['dimensions_mm'] == original
        QTest.mouseClick(panel.buttons['appearance'], Qt.LeftButton)
        panel.appearance_scope.setCurrentIndex(panel.appearance_scope.findData('current'))
        QTest.mouseClick(panel.transparent_toggle, Qt.LeftButton, pos=QPoint(8, panel.transparent_toggle.height() // 2))
        panel.transparency_slider.setValue(60)
        QTest.mouseClick(panel.edges_toggle, Qt.LeftButton, pos=QPoint(8, panel.edges_toggle.height() // 2))
        actor = window.viewport.actors[window.current_body_id]
        assert actor.Transparency() == pytest.approx(.6)
        assert actor.DisplayMode() == 1
        assert not actor.Attributes().FaceBoundaryDraw()
        assert document.project.to_dict() == before
        QTest.mouseClick(panel.appearance_reset, Qt.LeftButton)
        assert actor.Transparency() == 0 and actor.Attributes().FaceBoundaryDraw()
        window.view_tools.explode_changed(50)
        assert not window.viewport.bounding_box.enabled
    finally:
        window.dirty = False
        window.close()


@pytest.mark.parametrize('entry', ['navigation', 'start_button'])
def test_restarting_mixed_tool_returns_to_first_pick_kind(qt_app, tmp_path, entry):
    window, document = create_window(tmp_path)
    window.show()
    QTest.qWait(150)
    try:
        tools = window.view_tools
        tools.start_measurement('point_line', require_confirmation=True)
        native_click(window, (5., 5., 2.))
        assert window.viewport.selection_mode == 'edge' and len(tools.pending) == 1
        button = (tools.overlay.measure_nav.tool_buttons['point_line'] if entry == 'navigation'
                  else tools.overlay.measure_button)
        QTest.mouseClick(button, Qt.LeftButton)
        assert tools.measurement_tool == 'point_line' and not tools.pending
        assert window.viewport.selection_mode == 'point'
    finally:
        window.dirty = False
        window.close()


@pytest.mark.parametrize('tool,reference,kind', [('point_line', 'support', 'point'), ('perimeter', 'outer', 'face')])
def test_busy_cancel_restores_reference_control_and_next_result(qt_app, tmp_path, tool, reference, kind):
    window, document = create_window(tmp_path, multiple=tool == 'point_line', hole=tool == 'perimeter')
    window.show()
    QTest.qWait(150)
    try:
        tools = window.view_tools
        tools.start_measurement(tool, kind, reference=reference, require_confirmation=True)
        tools.set_busy(True)
        tools.set_busy(False)
        assert tools.workflow.reference == reference
        assert tools.overlay.reference_combo.currentData() == reference
        if tool == 'point_line':
            native_click(window, (15., 5., 2.))
            native_click(window, (50., 0., 2.), (0, -1, 1))
            assert tools.workflow.preview[0].value == pytest.approx(5, abs=.2)
        else:
            native_click(window, (5., 5., 2.))
            assert tools.workflow.preview[0].value == pytest.approx(60)
        QTest.mouseClick(tools.overlay.confirm_measure_button, Qt.LeftButton)
        assert tools.measurements
    finally:
        window.dirty = False
        window.close()


def test_viewport_annotation_close_is_disabled_during_task_and_deletes_one_record(qt_app, tmp_path):
    window, document = create_window(tmp_path)
    window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    window.move(0, 0)
    window.show()
    QTest.qWait(150)
    try:
        tools = window.view_tools
        before = deepcopy(document.project.to_dict())
        tools.start_measurement('point_distance')
        native_click(window, (5., 5., 2.))
        native_click(window, (15., 5., 2.))
        record = tools.record_ids[0]
        tools.set_busy(True)
        assert not tools.annotation_controls.buttons[record].isEnabled()
        tools.delete_measurement(record)
        assert tools.record_ids == [record]
        tools.set_busy(False)
        tools.annotation_controls.update_positions()
        button = tools.annotation_controls.buttons[record]
        assert button.isVisible()
        assert qt_app.widgetAt(button.mapToGlobal(button.rect().center())) is button
        QTest.mouseClick(button, Qt.LeftButton)
        assert not tools.measurements and not tools.annotations.actors
        assert not window.picked_faces and window.pick_mode is None
        assert document.project.to_dict() == before
    finally:
        window.dirty = False
        window.close()


def test_failed_import_restores_appearance_bbox_and_pending_support_reference(qt_app, tmp_path, monkeypatch):
    from tests.test_import_ui_progress import wait_import
    window, original = create_window(tmp_path)
    window.show()
    QTest.qWait(150)
    try:
        body_id = window.current_body_id
        window.viewport.appearance.configure('current', body_id, transparent=True, transparency=.65, edges=False)
        window.viewport.bounding_box.configure(True, 'all', body_id)
        expected_appearance = window.viewport.appearance.snapshot()
        expected_box = window.viewport.bounding_box.snapshot()
        tools = window.view_tools
        tools.start_measurement('point_line', 'point', reference='support', require_confirmation=True)
        native_click(window, (5., 5., 2.))
        pending = list(tools.pending)
        update = window._update_analyze_label
        def fail_new_metadata():
            if window.document is not original:
                raise ValueError('合成0.3.4元数据失败')
            update()
        monkeypatch.setattr(window, '_update_analyze_label', fail_new_metadata)
        source = write_step(plate(x=1000), tmp_path / 'failed-new.step')
        wait_import(window, lambda: window.load_path(source))
        assert window.import_progress.property('state') == 'failed'
        assert window.document is original
        assert window.viewport.appearance.snapshot() == expected_appearance
        assert window.viewport.bounding_box.snapshot() == expected_box
        assert tools.pending == pending and tools.workflow.reference == 'support'
        assert tools.overlay.reference_combo.currentData() == 'support'
        assert window.viewport.selection_mode == 'edge'
    finally:
        window.dirty = False
        window.close()


def test_direct_smart_clear_and_missed_face(qt_app, tmp_path, monkeypatch):
    from ima.cad.selection import FaceMiss
    from ima.ui import cad_picking
    window, _ = create_window(tmp_path)
    try:
        window.show()
        QTest.qWait(200)
        window.activateWindow()
        tools = window.view_tools
        panel = tools.overlay
        panel.buttons['measure'].click()
        assert tools.workflow.tool == 'smart_distance'
        def miss(*args, **kwargs):
            raise FaceMiss('miss')
        with monkeypatch.context() as patch:
            patch.setattr(cad_picking, 'pick_from_ray', miss)
            native_click(window, (5., 5., 2.))
        assert tools.pending[0].point is None
        native_click(window, (15., 5., 0.), (0,0,-1))
        assert tools.workflow.preview[0].value == pytest.approx(2)
        assert all(choice.tool != 'point_distance' for choice in tools.workflow.choices)
        label = next(iter(tools.annotations.labels.values()))
        QTest.mouseClick(label.close_preview, Qt.LeftButton)
        assert not tools.pending and not tools.annotations.labels
        native_click(window, (5., 5., 2.))
        native_click(window, (15., 5., 0.), (0,0,-1))
        assert tools.workflow.preview
        QTest.keyClick(window.viewport, Qt.Key_Delete)
        assert not tools.pending and not tools.annotations.labels
        assert tools.workflow.tool == 'smart_distance'
    finally:
        window.dirty = False
        window.close()
