"""Offscreen Qt contracts for compact viewer controls; no CAD window needed."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget

from ima.ui.view_tools.annotation_controls import AnnotationControls
from ima.ui.view_tools.overlay import ViewerToolsOverlay
from ima.ui.theme import STYLE


def settle(qt_app):
    for _ in range(3):
        qt_app.processEvents()


@pytest.fixture
def surfaces(qt_app):
    root = QWidget()
    root.setStyleSheet(STYLE)
    layout = QVBoxLayout(root)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    toolbar_host, context_host, viewport = QWidget(), QWidget(), QWidget()
    layout.addWidget(toolbar_host)
    layout.addWidget(context_host)
    layout.addWidget(viewport, 1)
    viewport.cube = SimpleNamespace(logical_rect=lambda: QRect(viewport.width() - 144, 0, 144, 144))
    panel = ViewerToolsOverlay(viewport)
    yield root, toolbar_host, context_host, viewport, panel
    root.close()
    root.deleteLater()
    settle(qt_app)


def ancestors(widget):
    parent = widget.parentWidget()
    while parent is not None:
        yield parent
        parent = parent.parentWidget()


@pytest.mark.parametrize("width,height", [(640, 340), (1366, 768), (1480, 940)])
def test_measurement_actions_are_visible_without_scrolling_at_compact_widths(qt_app, surfaces, width, height):
    root, toolbar_host, context_host, viewport, panel = surfaces
    assert callable(getattr(panel, "mount", None)), "viewer surfaces need external layout hosts"
    panel.mount(toolbar_host, context_host)
    root.resize(width, height)
    root.show()
    panel.show_tool("measure")
    panel.confirm_measure_button.show()
    panel.retry_measure_button.show()
    panel.candidate_combo.addItem("面距 2 mm；原始修剪面", "finite")
    panel.candidate_combo.show()
    panel.instruction.setText("面距 2 mm；检查参考定义后确认。")
    panel.set_measurement_state(ready=True)
    settle(qt_app)

    controls = (panel.measure_nav.back_button,
                panel.cancel_measure_button, panel.confirm_measure_button,
                panel.retry_measure_button, panel.candidate_combo)
    for control in controls:
        assert not any(isinstance(parent, QScrollArea) for parent in ancestors(control))
        assert control.isVisible()
        assert control.visibleRegion().contains(control.rect().center())
        position = control.mapTo(root, QPoint())
        assert root.rect().contains(QRect(position, control.size()))
        assert root.childAt(control.mapTo(root, control.rect().center())) is control
    assert panel.measurement_controls.height() <= 84
    assert panel.toolbar.height() <= 40
    assert panel.card.isVisible()
    assert not panel.card_scroll.isVisible(), "records should not consume a large card until requested"
    assert "面距 2 mm" in panel.instruction.text()


def test_measurement_record_details_toggle_without_moving_confirmation_into_scroll(qt_app, surfaces):
    root, toolbar_host, context_host, viewport, panel = surfaces
    assert callable(getattr(panel, "mount", None))
    panel.mount(toolbar_host, context_host)
    root.resize(900, 600)
    root.show()
    panel.show_tool("measure")
    settle(qt_app)
    assert hasattr(panel, "details_button"), "measurement records need an explicit details toggle"
    panel.details_button.click()
    settle(qt_app)
    assert panel.card_scroll.isVisible()
    panel.details_button.click()
    settle(qt_app)
    assert not panel.card_scroll.isVisible()


def test_narrow_measurement_has_one_line_and_no_empty_record_card(qt_app, surfaces):
    root, toolbar_host, context_host, viewport, panel = surfaces
    panel.mount(toolbar_host, context_host)
    root.resize(683, 384)
    root.show()
    panel.show_tool('measure')
    settle(qt_app)
    assert panel.measurement_controls.height() <= 36
    assert not panel.reserved_rects(), 'collapsed records must leave the CAD view unobstructed'
    panel.confirm_measure_button.show()
    panel.retry_measure_button.show()
    panel.candidate_combo.addItem('面距 2 mm', 'finite')
    panel.candidate_combo.show()
    panel.set_measurement_state(ready=True)
    settle(qt_app)
    for control in (panel.confirm_measure_button, panel.retry_measure_button,
                    panel.measure_nav.back_button, panel.candidate_combo, panel.instruction):
        assert control.isVisible() and control.visibleRegion().contains(control.rect().center())
    assert not panel.selection_kind_combo.isVisible() and not panel.reference_combo.isVisible()
    panel.set_measurement_state(ready=False)
    settle(qt_app)
    assert not panel.selection_kind_combo.isVisible() and not panel.reference_combo.isVisible()
    panel.measure_tool_combo.setCurrentIndex(panel.measure_tool_combo.findData('point_face'))
    panel.set_measurement_state(ready=False)
    settle(qt_app)
    assert panel.selection_kind_combo.isVisible() and panel.reference_combo.isVisible()


def test_unmounted_controls_remain_usable_native_viewport_children(qt_app, surfaces):
    root, toolbar_host, context_host, viewport, panel = surfaces
    root.resize(640, 340)
    root.show()
    panel.show_tool("measure")
    panel.confirm_measure_button.show()
    panel.retry_measure_button.show()
    settle(qt_app)
    assert panel.toolbar.parentWidget() is viewport
    assert panel.measurement_controls.parentWidget() is viewport
    assert panel.card.parentWidget() is viewport
    received = []
    panel.confirm_measure_button.clicked.connect(lambda: received.append("confirm"))
    panel.retry_measure_button.clicked.connect(lambda: received.append("retry"))
    panel.measure_nav.back_requested.connect(lambda: received.append("back"))
    for control in (panel.confirm_measure_button, panel.retry_measure_button, panel.measure_nav.back_button):
        position = control.mapTo(viewport, QPoint())
        assert viewport.rect().contains(QRect(position, control.size()))
        assert control.visibleRegion().contains(control.rect())
        QTest.mouseClick(control, Qt.LeftButton)
    assert received == ["confirm", "retry", "back"]
    assert all(viewport.rect().contains(rect) for rect in panel.reserved_rects())


def test_expanded_measurement_record_close_control_is_fully_exposed(qt_app, surfaces):
    root, toolbar_host, context_host, viewport, panel = surfaces
    panel.mount(toolbar_host, context_host)
    root.resize(640, 340)
    root.show()
    panel.show_tool("measure")
    panel.details_button.click()
    settle(qt_app)
    close = panel.title.parentWidget().findChildren(QWidget)
    close = next(widget for widget in close if widget.toolTip() == "关闭工具面板")
    assert close.visibleRegion().contains(close.rect()), "collapsed results must not clip their close action"


def test_narrow_main_toolbar_keeps_every_command_reachable_through_overflow(qt_app, surfaces):
    root, toolbar_host, context_host, viewport, panel = surfaces
    toolbar_host.setFixedWidth(200)
    panel.mount(toolbar_host, context_host)
    root.resize(640, 340)
    root.show()
    settle(qt_app)
    assert hasattr(panel, "toolbar_overflow_button"), "a narrow host needs command overflow rather than clipped icons"
    overflow = panel.toolbar_overflow_button
    assert overflow.isVisible()
    direct = {key for key, button in panel.buttons.items() if button.isVisible()}
    menu = {action.data() for action in overflow.menu().actions()}
    assert direct | menu == set(panel.buttons)
    assert not direct & menu
    for button in (overflow, *(panel.buttons[key] for key in direct)):
        assert button.visibleRegion().contains(button.rect())
    received = []
    panel.tool_requested.connect(received.append)
    action = overflow.menu().actions()[0]
    action.trigger()
    assert received == [action.data()]


def test_switching_tool_cards_resets_both_scroll_offsets(qt_app, surfaces):
    root, toolbar_host, context_host, viewport, panel = surfaces
    root.resize(640, 340)
    panel.pages["properties"].setMinimumHeight(1000)
    panel.pages["appearance"].setMinimumHeight(1000)
    root.show()
    panel.show_tool("properties")
    settle(qt_app)
    scroll = panel.card_scroll.verticalScrollBar()
    assert scroll.maximum() > 0
    scroll.setValue(scroll.maximum())
    assert scroll.value() > 0
    panel.show_tool("appearance")
    settle(qt_app)
    assert scroll.value() == 0
    assert panel.card_scroll.horizontalScrollBar().value() == 0


def test_mount_is_single_use_and_external_surfaces_are_not_viewport_obstructions(qt_app, surfaces):
    root, toolbar_host, context_host, viewport, panel = surfaces
    assert callable(getattr(panel, "mount", None))
    panel.mount(toolbar_host, context_host)
    with pytest.raises(RuntimeError):
        panel.mount(toolbar_host, context_host)
    root.resize(900, 600)
    root.show()
    panel.show_tool("measure")
    settle(qt_app)
    assert callable(getattr(panel, "reserved_rects", None))
    rects = panel.reserved_rects()
    assert not rects
    panel.details_button.click()
    settle(qt_app)
    rects = panel.reserved_rects()
    assert rects
    assert all(viewport.rect().contains(rect) for rect in rects)
    assert QRect(panel.card.mapTo(viewport, QPoint()), panel.card.size()) in rects
    assert all(rect.bottom() >= 0 and rect.top() < viewport.height() for rect in rects)
    panel.hide_card()
    settle(qt_app)
    assert panel.reserved_rects() == ()
    assert context_host.isHidden()


def test_mount_rejects_a_viewport_that_was_previously_shown_then_hidden(qt_app, surfaces):
    root, toolbar_host, context_host, viewport, panel = surfaces
    root.resize(640, 340)
    root.show()
    settle(qt_app)
    root.hide()
    assert not viewport.isVisible()
    with pytest.raises(RuntimeError, match="首次显示前"):
        panel.mount(toolbar_host, context_host)


def test_annotation_delete_uses_current_cube_and_surface_rectangles(qt_app):
    viewport = QWidget()
    viewport.resize(640, 340)
    # OCCT returns physical pixels, while all obstruction rectangles use DIP.
    viewport.view = SimpleNamespace(Convert=lambda *point: (480 * viewport.devicePixelRatioF(),
                                                          104 * viewport.devicePixelRatioF()))
    viewport.document = SimpleNamespace(project=SimpleNamespace(bodies=[SimpleNamespace(id="body", visible=True)]))
    viewport.scene = SimpleNamespace(visible_point=lambda point: True)
    viewport.cube = SimpleNamespace(logical_rect=lambda: QRect(580, 0, 60, 60))
    hidden = [QWidget(viewport) for _ in range(3)]
    for widget in hidden:
        widget.hide()
    rects = []
    overlay = SimpleNamespace(toolbar=hidden[0], card=hidden[1], measure_nav=hidden[2],
                              reserved_rects=lambda: tuple(rects))
    controls = AnnotationControls(viewport, overlay)
    pick = SimpleNamespace(body_id="body", point=(0., 0., 0.))
    result = SimpleNamespace(paths=(), picks=(pick,))
    try:
        viewport.show()
        controls.set_records([(1, (result,))])
        settle(qt_app)
        button = controls.buttons[1]
        assert button.isVisible(), "a smaller cube must release the old hard-coded corner exclusion"
        viewport.cube.logical_rect = lambda: QRect(480, 60, 80, 80)
        controls.update_positions()
        assert not button.isVisible()
        viewport.cube.logical_rect = lambda: QRect(580, 0, 60, 60)
        rects.append(QRect(480, 60, 80, 80))
        controls.update_positions()
        assert not button.isVisible()
        rects.clear()
        controls.update_positions()
        assert button.isVisible()
    finally:
        controls.shutdown()
        viewport.close()
        viewport.deleteLater()
        settle(qt_app)
