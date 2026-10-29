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
