"""Real Qt grouped navigation, native CAD picks and independent records."""
from copy import deepcopy

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from ima.application.service import ApplicationService
from ima.ui.main_window import MainWindow
from tests.cad_fixtures import compound, plate, write_step


def create_window(tmp_path, multiple=False):
    shape = compound([plate(), plate(x=40)]) if multiple else plate()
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


def test_category_preview_confirm_continue_delete_and_clear_are_real_controls(qt_app, tmp_path):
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
