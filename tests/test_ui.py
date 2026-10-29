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


def test_failed_load_edit_is_atomic_and_keeps_old_inputs_and_result(qt_app):
    from dataclasses import asdict
    from ima.ui.panels.load_panel import LoadPanel
    from ima.domain.models import Body
    from ima.cad.topology import BodyGeometry, faces
    shape = plate()
    body = Body(id="a", name="A", kind="solid", face_count=6)
    body.settings.calculation = {"length_mm": 20}
    body.settings.load = {"body_id": "a", "face_ids": [1], "kind": "force", "magnitude": 1, "direction": [0, 0, 1]}
    body.settings.support = {"body_id": "a", "face_ids": [2], "kind": "fixed"}
    body.calculation_result = {"status": "within_model", "values": {"stress_mpa": 3}}
    before = asdict(body)
    panel = LoadPanel()
    panel.set_body(body, BodyGeometry(shape, faces(shape)))
    changed = []
    panel.changed.connect(lambda: changed.append(True))
    panel.fields["length_mm"].setText("200")
    panel.magnitude.setText("bad")
    with pytest.raises(ValueError, match="载荷数值"):
        panel.apply()
    assert asdict(body) == before
    assert not changed


def test_large_finite_draft_vector_does_not_normalize_to_zero(qt_app):
    from ima.ui.panels.draft_panel import DraftPanel
    panel = DraftPanel()
    panel.axis.setText("1e300, 1e300, 0")
    axis = panel._values()
    assert sum(v * v for v in axis) == pytest.approx(1)


def test_draft_panel_consumes_prepared_candidates_without_gui_geometry_work(qt_app, monkeypatch):
    from ima.ui.panels.draft_panel import DraftPanel
    from ima.domain.models import Body
    from ima.cad.topology import BodyGeometry, faces
    import ima.features.draft as draft
    def forbidden(*args, **kwargs):
        raise AssertionError("GUI must not recompute native direction candidates")
    monkeypatch.setattr(draft, "recommend", forbidden)
    body = Body(id="part", name="synthetic", kind="solid")
    shape = plate()
    panel = DraftPanel()
    panel.set_body(body, BodyGeometry(shape, faces(shape)))
    prepared = [{"axis": [0, 0, 1], "projected_area_mm2": 200, "reason": "synthetic, requires confirmation"}]
    panel.set_body(body, BodyGeometry(shape, faces(shape)), prepared)
    assert panel.candidates.currentData() == prepared[0]
    assert body.settings.draft_axis is None and not body.settings.draft_confirmed


def test_cancelled_project_open_cannot_change_subsequent_save_target(qt_app, tmp_path):
    from PySide6.QtCore import QEventLoop, QTimer
    from ima.ui.main_window import MainWindow
    from ima.application.service import ApplicationService
    from ima.storage.project import save_project
    service = ApplicationService()
    original = service.import_step(write_step(plate(), tmp_path / "A.step"))
    other = service.import_step(write_step(plate(x=50), tmp_path / "B.step"))
    path_a = save_project(original.project, tmp_path / "A.ima-project")
    path_b = save_project(other.project, tmp_path / "B.ima-project")
    window = MainWindow(automated=True)
    window.set_document(original)
    window.project_path = str(path_a)
    window.dirty = False
    def wait_finished():
        loop = QEventLoop()
        def done(busy):
            if not busy:
                loop.quit()
        window.task_busy_changed.connect(done)
        QTimer.singleShot(5000, loop.quit)
        if window.runner.busy or window.importer.busy:
            loop.exec()
        window.task_busy_changed.disconnect(done)
        assert not window.runner.busy and not window.importer.busy
    try:
        window.load_path(path_b)
        window.cancel_active_task()
        wait_finished()
        assert window.document.project.source_name == "A.step"
        window.analyze()
        wait_finished()
        assert window.project_path == str(path_a)
        assert window.dirty
    finally:
        window.dirty = False
        window.close()


def test_empty_nominal_thickness_cannot_be_confirmed(qt_app):
    from ima.ui.panels.feature_panel import FeaturePanel
    from ima.domain.models import Body
    body = Body(id="a", name="A", kind="solid")
    panel = FeaturePanel()
    panel.set_body(body)
    panel.nominal_confirmed.setChecked(True)
    with pytest.raises(ValueError, match="名义|确认"):
        panel.apply_nominal()
    assert not body.settings.nominal_confirmed


def test_feature_dimensions_are_editable_as_units_and_keep_original_values(qt_app):
    from ima.ui.panels.feature_panel import FeaturePanel
    from ima.domain.models import Body, Feature
    body = Body(id="a", name="A", kind="solid", features=[Feature(id="a/rib:1", body_id="a", kind="rib", dimensions={"thickness_mm": 1.2, "height_mm": 6, "length_mm": 10}, original_dimensions={"thickness_mm": 1.2, "height_mm": 6, "length_mm": 10})])
    panel = FeaturePanel()
    panel.set_body(body)
    panel.select_feature("a/rib:1")
    panel.dimensions.fields["thickness_mm"].setText("1.0")
    panel.apply_feature()
    assert body.features[0].dimensions["thickness_mm"] == 1.0
    assert body.features[0].original_dimensions["thickness_mm"] == 1.2
