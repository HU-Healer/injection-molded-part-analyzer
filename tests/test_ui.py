import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from tests.cad_fixtures import plate, write_step, compound


def test_empty_workbench_has_six_steps_and_no_fabricated_results(qt_app):
    from ima.ui.main_window import MainWindow
    window = MainWindow()
    assert window.panels.count() == 6
    assert window.issue_table.rowCount() == 0
    assert window.document is None
    window.close()


def test_ui_visibility_scope_and_instance_settings_stay_independent(qt_app, tmp_path):
    from ima.ui.main_window import MainWindow
    from ima.application.service import ApplicationService
    doc = ApplicationService().import_step(write_step(compound([plate(), plate(z=5)]), tmp_path / "two.step"))
    window = MainWindow()
    window.set_document(doc)
    a, b = doc.project.bodies
    item = window.object_tree.body_items[a.id]
    item.setCheckState(1, Qt.Unchecked)
    assert not a.visible
    assert a.included
    item.setCheckState(2, Qt.Unchecked)
    assert not a.included
    assert b.visible and b.included
    window.select_body(a.id)
    a.settings.material["family"] = "PP"
    window.select_body(b.id)
    assert b.settings.material == {}
    window.close()


def test_native_view_renders_and_maps_actual_face_pick_to_load(qt_app, tmp_path):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QPoint
    from ima.ui.main_window import MainWindow
    from ima.application.service import ApplicationService
    doc = ApplicationService().import_step(write_step(plate(), tmp_path / "pick.step"))
    window = MainWindow(automated=True)
    window.set_document(doc)
    window.show()
    QTest.qWait(200)
    try:
        assert window.viewport.view is not None
        assert window.viewport.dump(tmp_path / "native.png")
        assert (tmp_path / "native.png").stat().st_size > 1000
        window.begin_pick("load")
        x, y = window.viewport.view.Convert(10.0, 5.0, 2.0)
        ratio = window.viewport.devicePixelRatioF()
        QTest.mouseClick(window.viewport, Qt.LeftButton, pos=QPoint(round(x / ratio), round(y / ratio)))
        assert len(window.picked_faces) == 1
        face_id = window.picked_faces[0]
        assert 1 <= face_id <= doc.project.bodies[0].face_count
        window.complete_pick()
        assert window.panel_widgets[4].load_faces.text() == str(face_id)
    finally:
        window.dirty = False
        window.close()


def test_material_panel_distinguishes_unknown_from_explicit_no_chemical(qt_app):
    from ima.ui.panels.material_panel import MaterialPanel
    from ima.domain.models import Body
    body = Body(id="a", name="A", kind="solid")
    panel = MaterialPanel()
    panel.set_body(body)
    panel.apply()
    assert body.settings.conditions["chemical"] is None
    panel.environment["chemical"].setText("none")
    panel.apply()
    assert body.settings.conditions["chemical"] == ""
    panel.set_body(body)
    assert panel.environment["chemical"].text() == "none"
