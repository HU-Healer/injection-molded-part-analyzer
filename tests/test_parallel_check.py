import pytest
from tests.cad_fixtures import plate, tube, write_step
from ima.application import parallel_check
from ima.application.service import ApplicationService
from ima.cad.step_reader import read_step
from ima.cad.topology import BodyGeometry, faces
from ima.geometry.thickness import analyze_thickness, merge_ranges, AnalysisCancelled


@pytest.mark.parametrize('make', [plate, tube])
@pytest.mark.parametrize('budget', [3, 17, 6000])
def test_partitions_match_every_serial_sample(make, budget):
    shape = make()
    geometry = BodyGeometry(shape, faces(shape))
    n = len(geometry.faces)
    parts = [analyze_thickness(geometry, max_samples=budget, face_range=(i, i+1)) for i in range(1, n+1)]
    assert merge_ranges(parts, n) == analyze_thickness(geometry, max_samples=budget)


def test_cancel_and_fallback(tmp_path, monkeypatch):
    doc = read_step(write_step(plate(), tmp_path/'plate.step'), preview=True)
    ids = [doc.project.bodies[0].id]
    assert not parallel_check.eligible(doc, ids)
    monkeypatch.setattr(parallel_check, 'eligible', lambda *_: True)
    service = ApplicationService()
    with pytest.raises(AnalysisCancelled):
        service.analyze_preview(doc, ids, lambda: True, lambda _: None)
    def failed(*args):
        raise RuntimeError('identity mismatch')
    monkeypatch.setattr(parallel_check, 'prepare_parallel', failed)
    result = service.analyze_preview(doc, ids, lambda: False, lambda _: None)
    assert result.project.bodies[0].thickness['nominal_mm'] == 2
    assert doc.preview_only and not doc.project.bodies[0].thickness


def test_worker_assembly_matches_original_step(tmp_path):
    source = write_step(plate(), tmp_path/'solid.step')
    preview = read_step(source, preview=True)
    body, = preview.project.bodies
    service = ApplicationService()
    original = service.prepare_original(preview, lambda: False, lambda _: None)
    expected = service.analyze(original, [body.id])
    steps = []
    result = parallel_check.prepare_parallel(preview, lambda: False, steps.append)
    actual = service.analyze(result, [body.id], features_ready=True)
    assert actual.project.to_dict() == expected.project.to_dict()
    assert actual.draft_candidates == expected.draft_candidates
    assert result.geometries[body.id]._step_digest == original.geometries[body.id]._step_digest
    assert steps[-1].startswith('[94]')
    assert preview.preview_only and not body.thickness
