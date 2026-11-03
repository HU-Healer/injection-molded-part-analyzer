"""Measurement controls remain useful without creating a CAD viewport."""
import importlib
import importlib.util
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QPoint, Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QLabel, QScrollArea, QWidget

from ima.ui.view_tools.measurement_catalog import GROUPS, GROUP_LABELS, TOOLS


def widget_class(module, name):
    path = f'ima.ui.view_tools.{module}'
    assert importlib.util.find_spec(path) is not None, f'{name} component is missing'
    return getattr(importlib.import_module(path), name)


def activate_layout(widget):
    """Lay out hidden widgets, leaving the shared native desktop untouched."""
    widget.ensurePolished()
    if widget.layout():
        widget.layout().activate()
    for child in widget.findChildren(QWidget):
        if child.layout():
            child.layout().activate()
    # Qt normally delivers these deferred resize events when a window is shown.
    for scroll in widget.findChildren(QScrollArea):
        QCoreApplication.sendEvent(scroll, QResizeEvent(scroll.size(), scroll.size()))
        contents = scroll.widget()
        QCoreApplication.sendEvent(contents, QResizeEvent(contents.size(), contents.size()))


@pytest.fixture
def navigation(qt_app):
    viewport = QWidget()
    viewport.resize(440, 180)
    widget = widget_class('measurement_navigation', 'MeasurementNavigation')(viewport)
    widget.resize(420, 62)
    activate_layout(widget)
    yield widget
    viewport.close()
    viewport.deleteLater()


def test_measurement_widgets_construct_without_importing_ocp(qt_app):
    before = set(sys.modules)
    viewport = QWidget()
    widget = widget_class('measurement_navigation', 'MeasurementNavigation')(viewport)
    records = widget_class('measurement_records', 'MeasurementRecords')(viewport)
    try:
        assert widget.parentWidget() is viewport
        assert records.parentWidget() is viewport
        assert widget.testAttribute(Qt.WA_NativeWindow)
        assert not widget.testAttribute(Qt.WA_TranslucentBackground)
        assert not any(name == 'OCP' or name.startswith('OCP.')
                       for name in set(sys.modules) - before)
    finally:
        viewport.close()
        viewport.deleteLater()


def test_navigation_main_groups_and_subtools_are_mutually_exclusive(navigation):
    assert navigation.current_group is None
    assert set(navigation.group_buttons) == set(GROUPS)
    assert set(navigation.tool_buttons) == set(TOOLS)
    assert all(button.text() == GROUP_LABELS[key]
               for key, button in navigation.group_buttons.items())
    for group in (None, *GROUPS, None):
        navigation.show_group(group)
        assert navigation.current_group == group
        assert all(button.isHidden() == (group is not None)
                   for button in navigation.group_buttons.values())
        assert all(button.isHidden() == (key not in GROUPS.get(group, ()))
                   for key, button in navigation.tool_buttons.items())


def test_navigation_group_back_clear_and_tool_emit_distinct_requests(navigation):
    events = []
    navigation.group_requested.connect(lambda key: events.append(('group', key)))
    navigation.tool_requested.connect(lambda key: events.append(('tool', key)))
    navigation.back_requested.connect(lambda: events.append(('back',)))
    navigation.clear_requested.connect(lambda: events.append(('clear',)))
    navigation.group_buttons['distance'].click()
    assert navigation.current_group == 'distance'
    navigation.tool_buttons['point_line'].click()
    assert not navigation.tool_buttons['point_line'].isChecked()
    navigation.clear_button.click()
    assert navigation.current_group == 'distance'
    navigation.back_button.click()
    assert navigation.current_group is None
    assert events == [('group', 'distance'), ('tool', 'point_line'), ('clear',), ('back',)]


@pytest.mark.parametrize('width', [420, 750])
def test_navigation_back_and_clear_keep_their_positions_across_groups(navigation, width):
    navigation.resize(width, 62)
    positions = []
    for group in (None, *GROUPS, None):
        navigation.show_group(group)
        activate_layout(navigation)
        positions.append(tuple((button.mapTo(navigation, QPoint()), button.size())
                               for button in (navigation.back_button, navigation.clear_button)))
    assert all(position == positions[0] for position in positions)
    back, clear = positions[0]
    assert back[0].x() >= 0
    assert clear[0].x() + clear[1].width() <= width
    assert back[0].x() + back[1].width() < clear[0].x()


def test_navigation_highlight_is_explicit_and_exclusive(navigation):
    navigation.show_group('distance')
    navigation.highlight('point_line')
    assert {key for key, button in navigation.tool_buttons.items() if button.isChecked()} == {'point_line'}
    navigation.tool_buttons['point_face'].click()
    assert navigation.tool_buttons['point_line'].isChecked()
    assert not navigation.tool_buttons['point_face'].isChecked()
    navigation.highlight('perimeter')
    navigation.show_group('length')
    assert {key for key, button in navigation.tool_buttons.items() if button.isChecked()} == {'perimeter'}
    navigation.highlight(None)
    assert not any(button.isChecked() for button in navigation.tool_buttons.values())


def test_long_distance_subbar_can_scroll_at_narrow_viewport_width(navigation):
    navigation.show_group('distance')
    activate_layout(navigation)
    scroll = navigation.scroll_area
    assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOn
    assert scroll.verticalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
    assert scroll.widget().minimumWidth() > scroll.viewport().width()
    assert scroll.horizontalScrollBar().maximum() > 0
    scroll.horizontalScrollBar().setValue(scroll.horizontalScrollBar().maximum())
    assert scroll.horizontalScrollBar().value() > 0
    last = navigation.tool_buttons[GROUPS['distance'][-1]]
    assert last.mapTo(scroll.viewport(), QPoint()).x() < scroll.viewport().width()


def record_data():
    document = SimpleNamespace(project=SimpleNamespace(bodies=[
        SimpleNamespace(id='body-17', name='<b>圆柱 & 支架</b>'),
        SimpleNamespace(id='body-42', name='底板'),
    ]))
    first = SimpleNamespace(body_id='body-17', kind='edge', index=3, point=None)
    second = SimpleNamespace(body_id='body-42', kind='point', index=6, point=(1., 2., 3.))
    result = lambda label, value, definition, picks: SimpleNamespace(
        label=label, value=value, unit='mm', definition=definition, picks=tuple(picks))
    records = [(17, (result('半径', 5., '所选真实 CAD 圆半径', (first,)),
                     result('直径', 10., '同一真实 CAD 圆直径', (first,)))),
               (42, (result('点到线', 12.5, '点到无限支承直线；原装配坐标', (second, first)),))]
    return records, document


def test_records_display_every_value_definition_and_plain_selectable_source_ref(qt_app):
    widget = widget_class('measurement_records', 'MeasurementRecords')()
    records, document = record_data()
    try:
        widget.set_records(records, document)
        text = widget.toPlainText()
        assert widget.count() == 2
        for value in ('5 mm', '10 mm', '12.5 mm', '所选真实 CAD 圆半径', '同一真实 CAD 圆直径',
                      '点到无限支承直线；原装配坐标', '<b>圆柱 & 支架</b>', 'body-17', 'E3',
                      '底板', 'body-42', '面上点F6', '1, 2, 3'):
            assert value in text
        for label in widget.findChildren(QLabel):
            assert label.textFormat() == Qt.PlainText
            assert label.textInteractionFlags() & Qt.TextSelectableByMouse
    finally:
        widget.close()
        widget.deleteLater()


def test_record_delete_requests_stable_id_without_removing_other_batch(qt_app):
    widget = widget_class('measurement_records', 'MeasurementRecords')()
    records, document = record_data()
    deleted = []
    widget.delete_requested.connect(deleted.append)
    try:
        widget.set_records(records, document)
        assert set(widget.delete_buttons) == {17, 42}
        widget.delete_buttons[17].click()
        assert deleted == [17] and widget.count() == 2
        widget.set_records([records[1]], document)
        assert set(widget.delete_buttons) == {42} and widget.count() == 1
        assert '半径' not in widget.toPlainText() and '12.5 mm' in widget.toPlainText()
        widget.delete_buttons[42].click()
        assert deleted == [17, 42]
    finally:
        widget.close()
        widget.deleteLater()


def test_records_plain_text_compatibility_and_empty_clear(qt_app):
    widget = widget_class('measurement_records', 'MeasurementRecords')()
    records, document = record_data()
    try:
        widget.set_records(records, document)
        widget.setPlainText('旧接口 <b>保留原文</b>')
        assert widget.toPlainText() == '旧接口 <b>保留原文</b>'
        widget.set_records(records, document)
        widget.setPlainText('')
        assert widget.toPlainText() == '' and widget.count() == 0
        assert widget.delete_buttons == {}
    finally:
        widget.close()
        widget.deleteLater()
