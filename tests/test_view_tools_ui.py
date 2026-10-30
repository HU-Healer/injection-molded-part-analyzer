"""CAD viewer tools share one explicit selection workflow with engineering."""
from copy import deepcopy
import math

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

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
