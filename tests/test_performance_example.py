def test_generated_curved_performance_sample_is_native_valid_and_has_no_analysis_volume_for_panel(tmp_path):
    from ima.examples_performance import create_performance_input
    from ima.cad.step_reader import read_step
    from ima.cad.model_properties import properties
    source = create_performance_input(tmp_path)
    document = read_step(source)
    assert len(document.project.bodies) == 3
    panel = next(body for body in document.project.bodies if 'CURVED PANEL' in body.name)
    assert panel.kind == 'surface' and panel.face_count == 96 and panel.valid
    assert properties(document, panel.id)['volume_mm3'] is None
    assert len(document.geometries[panel.id].faces) == 96
    assert all(body.valid for body in document.project.bodies)
