import hashlib
import json

import pytest

from ima.application.service import ApplicationService
from ima.cad.import_cache import prepare_display_cache, load_display_cache
from tests.cad_fixtures import plate, write_step


def accepted(tmp_path):
    from ima.cad.session_import_cache import stamp_step_cache, cache_hint
    source = write_step(plate(), tmp_path / 'synthetic.step')
    document = ApplicationService().import_step(source)
    manifest = prepare_display_cache(document, tmp_path / 'accepted')
    stamp_step_cache(manifest)
    document = load_display_cache(manifest)
    return source, document, cache_hint(document)


def test_reuse_requires_previously_accepted_manifest_and_same_source_bytes(tmp_path):
    from ima.cad.session_import_cache import reuse_step_cache
    source, document, hint = accepted(tmp_path)
    document.project.bodies[0].bbox = [900.] * 6
    document.project.bodies[0].settings.material = {'family': 'PC'}
    target = tmp_path / 'new-job'
    assert reuse_step_cache(source, hint, target)
    restored = load_display_cache(target / 'manifest.json')
    assert restored.geometries[next(iter(restored.geometries))].exact_bounds() == pytest.approx((0, 0, 0, 20, 10, 2))
    assert restored.project.bodies[0].face_fingerprints == document.project.bodies[0].face_fingerprints
    assert restored.project.bodies[0].settings.material != {'family': 'PC'}
    assert restored.timings['cache_reuse_hit'] == 1 and restored.timings['read_file_s'] == 0
    source.write_bytes(source.read_bytes() + b'\n')
    assert not reuse_step_cache(source, hint, tmp_path / 'changed-source')


@pytest.mark.parametrize('damage', ['no_hint', 'manifest', 'binary', 'application', 'reader', 'project_context', 'path'])
def test_damaged_or_incompatible_session_cache_never_publishes_manifest(tmp_path, damage):
    from ima.cad.session_import_cache import reuse_step_cache
    source, document, hint = accepted(tmp_path)
    manifest = document._runtime_manifest_path
    data = json.loads(manifest.read_text(encoding='utf-8'))
    if damage == 'no_hint':
        hint = None
    elif damage == 'binary':
        (manifest.parent / data['items'][0]['file']).write_bytes(b'damaged binary')
    else:
        if damage == 'manifest':
            data['project']['bodies'][0]['name'] = 'damaged'
        elif damage == 'application':
            data['session_import']['application_version'] = 'different'
        elif damage == 'reader':
            data['project']['geometry_version'] = 'different'
        elif damage == 'project_context':
            data['session_import']['kind'] = 'project'
        elif damage == 'path':
            data['items'][0]['file'] = '../unrelated.bin'
        manifest.write_text(json.dumps(data), encoding='utf-8')
        if damage != 'manifest':
            hint['manifest_sha256'] = hashlib.sha256(manifest.read_bytes()).hexdigest()
    target = tmp_path / 'new-job'
    assert not reuse_step_cache(source, hint, target)
    assert not (target / 'manifest.json').exists()


def test_import_worker_reuse_skips_reader_but_parent_revalidates_every_face(tmp_path, monkeypatch):
    from ima.cad.session_import_cache import cache_hint
    from ima.import_worker import run_request
    source, document, hint = accepted(tmp_path)
    job = tmp_path / 'job'
    job.mkdir()
    request = job / 'request.json'
    request.write_text(json.dumps({'job_id': 'c' * 32, 'kind': 'step', 'source': str(source),
        'source_cache': str(tmp_path / 'sources'), 'reuse_cache': hint}), encoding='utf-8')
    monkeypatch.setattr(ApplicationService, 'import_step', lambda *a, **k: pytest.fail('accepted source parsed again'))
    assert run_request(request) == 0
    restored = load_display_cache(job / 'geometry' / 'manifest.json')
    assert restored.timings['cache_reuse_hit'] == 1 and cache_hint(restored)
    data = json.loads((job / 'geometry' / 'manifest.json').read_text(encoding='utf-8'))
    data['items'][0]['face_identities'].reverse()
    (job / 'geometry' / 'manifest.json').write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='面序|几何|面引用'):
        load_display_cache(job / 'geometry' / 'manifest.json')


def test_source_change_during_copy_invalidates_reuse_before_publication(tmp_path):
    from ima.cad.session_import_cache import reuse_step_cache
    source, document, hint = accepted(tmp_path)
    def changing_source(event):
        if event.stage == 'read' and event.message == '核对本次会话几何准备':
            source.write_bytes(source.read_bytes() + b'\n')
    target = tmp_path / 'changed-during-copy'
    assert not reuse_step_cache(source, hint, target, progress=changing_source)
    assert not (target / 'manifest.json').exists()
