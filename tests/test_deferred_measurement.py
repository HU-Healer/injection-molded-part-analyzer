from ima.cad.measurement_choices import explicit_choice
from ima.cad.selection import GeometryPick
from ima.ui.view_tools.measurement_workflow import MeasurementWorkflow
from tests.test_measurement_workflow import document


def test_full_pick_batch_can_defer_exact_solver_until_process_reply(monkeypatch, document):
    import ima.ui.view_tools.measurement_workflow as module
    doc = document
    body_id = doc.project.bodies[0].id
    picks = [GeometryPick(body_id, 'point', 6, (2., 3., 2.)), GeometryPick(body_id, 'point', 6, (8., 3., 2.))]
    # Use native face lookup rather than depending on a fixture face order.
    from tests.view_cad_fixtures import plane_face
    for index, pick in enumerate(picks):
        picks[index] = GeometryPick(body_id, 'point', plane_face(doc.geometries[body_id], 2, 2), pick.point)
    flow = MeasurementWorkflow(doc)
    flow.start('point_distance', 'point', require_confirmation=True)
    native = module.explicit_choice
    monkeypatch.setattr(module, 'explicit_choice', lambda *a, **k: (_ for _ in ()).throw(AssertionError('GUI ran the solver')))
    assert not flow.add(picks[0], compute=False)
    assert flow.add(picks[1], compute=False)
    assert not flow.preview and flow.pending == picks
    flow.set_choices([native(doc, 'point_distance', picks)])
    assert flow.preview[0].value == 6 and flow.confirm()[0].picks == tuple(picks)
