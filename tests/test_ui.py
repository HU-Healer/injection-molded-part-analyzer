import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from tests.cad_fixtures import plate, write_step, compound


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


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
