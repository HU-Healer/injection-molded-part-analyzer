from tests.cad_fixtures import plate, write_step


def test_analysis_works_without_gui_and_has_no_unconditional_pass(tmp_path):
    from ima.application.service import ApplicationService
    service = ApplicationService()
    doc = service.import_step(write_step(plate(), tmp_path / "plate.step"))
    result = service.analyze(doc, [doc.project.bodies[0].id])
    body = result.project.bodies[0]
    assert body.thickness["nominal_mm"] == 2
    assert not body.settings.nominal_confirmed
    assert body.calculation_result["status"] == "incomplete"
    assert body.findings


def test_invalidating_settings_makes_old_results_stale():
    from ima.application.service import ApplicationService
    from ima.domain.models import Body
    body = Body(id="x", name="x", kind="solid", calculation_result={"status": "within_model"})
    ApplicationService.invalidate(body)
    assert body.stale
    assert body.calculation_result == {}


def test_saved_project_restores_only_matching_face_fingerprints(tmp_path):
    import pytest
    from ima.application.service import ApplicationService
    from ima.storage.project import save_project
    service = ApplicationService()
    doc = service.import_step(write_step(plate(), tmp_path / "original.step"))
    body = doc.project.bodies[0]
    body.settings.load = {"body_id": body.id, "face_ids": [1]}
    saved = save_project(doc.project, tmp_path / "correct.ima-project")
    restored = service.open_project(saved, tmp_path / "cache")
    assert restored.project.bodies[0].settings.load["face_ids"] == [1]
    body.face_fingerprints = list(reversed(body.face_fingerprints))
    tampered = save_project(doc.project, tmp_path / "different-faces.ima-project")
    with pytest.raises(ValueError, match="引用|面序"):
        service.open_project(tampered, tmp_path / "cache")


def test_synthetic_step_keeps_real_chinese_product_names(tmp_path):
    from ima.application.service import ApplicationService
    from ima.examples import create_demo
    doc = ApplicationService().import_step(create_demo(tmp_path / "named.step"))
    assert "壳体" in doc.project.bodies[0].name
    assert "盖板" in doc.project.bodies[1].name


def test_restored_geometry_measurements_come_from_verified_step(tmp_path):
    from ima.application.service import ApplicationService
    from ima.storage.project import save_project
    service = ApplicationService()
    doc = service.import_step(write_step(plate(), tmp_path / "actual.step"))
    doc.project.bodies[0].bbox = [0, 0, 0, 999, 999, 999]
    saved = save_project(doc.project, tmp_path / "edited-metadata.ima-project")
    restored = service.open_project(saved, tmp_path / "cache")
    assert restored.project.bodies[0].dimensions == [20, 10, 2]


def test_autofilled_nominal_proposal_never_inherits_old_confirmation(tmp_path):
    from ima.application.service import ApplicationService
    service = ApplicationService()
    doc = service.import_step(write_step(plate(), tmp_path / "nominal.step"))
    body = doc.project.bodies[0]
    body.settings.nominal_thickness_mm = None
    body.settings.nominal_confirmed = True
    result = service.analyze(doc, [body.id])
    assert result.project.bodies[0].settings.nominal_thickness_mm == 2
    assert not result.project.bodies[0].settings.nominal_confirmed
