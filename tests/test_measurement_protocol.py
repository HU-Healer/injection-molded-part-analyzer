"""Exact generated CAD, strict transport validation and a real headless server."""
from copy import deepcopy
from dataclasses import asdict
import importlib
import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeVertex
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

from ima.cad.import_cache import prepare_display_cache
from ima.cad.measurement_choices import explicit_choice, smart_choices
from ima.cad.selection import GeometryPick
from ima.cad.step_reader import CadDocument
from ima.cad.topology import BodyGeometry, faces
from ima.domain.models import Body, Project
from ima.ui.view_tools.measurement_catalog import TOOLS
from tests.cad_fixtures import compound, plate
from tests.view_cad_fixtures import parsed_document, plane_face


JOB = 'a' * 32
REQUEST = 'b' * 32


def api(name='ima.cad.measurement_protocol'):
    assert importlib.util.find_spec(name) is not None, '独立测量协议 / 工作进程尚未实现'
    return importlib.import_module(name)


def document(shape):
    geometry = BodyGeometry(shape, faces(shape))
    return CadDocument(Project(bodies=[Body('synthetic', '合成测量协议样件', 'surface')]),
                       {'synthetic': geometry})


def planar_case():
    doc = document(BRepPrimAPI_MakeBox(10, 8, 2).Shape())
    geometry = doc.geometries['synthetic']
    picks = [GeometryPick('synthetic', 'face', plane_face(geometry, 2, z), (2., 3., float(z)))
             for z in (0, 2)]
    return doc, picks


def request(tool, picks, reference='finite', request_id=REQUEST):
    return {'job_id': JOB, 'request_id': request_id, 'tool': tool,
            'reference': reference, 'picks': [asdict(pick) for pick in picks]}


def encoded_case():
    doc, picks = planar_case()
    protocol = api()
    choices = [explicit_choice(doc, 'face_face', picks)]
    return protocol, picks, protocol.encode_choices(choices)


def test_exact_choices_roundtrip_through_json_restores_all_tuple_fields():
    doc, picks = planar_case()
    protocol = api()
    original = smart_choices(doc, 'distance', picks)
    payload = protocol.encode_choices(original)
    restored = protocol.decode_choices(json.loads(json.dumps(payload, allow_nan=False)), expected_picks=picks)
    assert restored == original
    assert [item.results[0].value for item in restored] == pytest.approx([2, 2, 168**.5, 2])
    assert isinstance(restored[0].results, tuple)
    assert isinstance(restored[0].source_order, tuple)
    result = restored[0].results[0]
    assert isinstance(result.picks, tuple) and isinstance(result.picks[0].point, tuple)
    assert isinstance(result.paths, tuple) and isinstance(result.paths[0], tuple)
    assert isinstance(result.paths[0][0], tuple)
    assert isinstance(payload[0]['results'][0]['picks'][0]['point'], list)


def test_reversed_smart_roles_keep_original_pick_order_and_native_values():
    face = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(), gp_Dir(0, 0, 1)), 0, 4, 0, 4).Face()
    edge = BRepBuilderAPI_MakeEdge(gp_Pnt(0, 0, 2), gp_Pnt(math.sqrt(3), 0, 3)).Edge()
    doc = document(compound([face, edge]))
    picks = [GeometryPick('synthetic', 'face', 1, (1., 1., 0.)),
             GeometryPick('synthetic', 'edge', 5, (0., 0., 2.))]
    # Find the actual native index; no export/topology numbering is assumed.
    from ima.cad.selection import subshapes
    index = next(i for i, item in enumerate(subshapes(doc.geometries['synthetic'], 'edge'), 1)
                 if item.IsSame(edge))
    picks[1] = GeometryPick('synthetic', 'edge', index, (0., 0., 2.))
    protocol = api()
    original = smart_choices(doc, 'distance', picks)
    restored = protocol.decode_choices(protocol.encode_choices(original), expected_picks=picks)
    assert restored == original
    roles = [item for item in restored if item.tool == 'line_face']
    assert all(item.source_order == (1, 0) for item in roles)
    assert {item.reference: item.results[0].value for item in roles} == pytest.approx({'finite': 2, 'support': 0})


@pytest.mark.parametrize('field,value', [('value', math.nan), ('value', math.inf),
                                        ('value', -1), ('value', True), ('value', '2'),
                                        ('unit', 'g'), ('definition', ''), ('label', None)])
def test_decoder_rejects_invalid_measurement_scalars(field, value):
    protocol, picks, payload = encoded_case()
    payload[0]['results'][0][field] = value
    with pytest.raises(ValueError):
        protocol.decode_choices(payload, expected_picks=picks)


@pytest.mark.parametrize('coordinate', [math.nan, math.inf, -math.inf, True, '2'])
def test_decoder_rejects_nonfinite_or_mistyped_path_coordinates(coordinate):
    protocol, picks, payload = encoded_case()
    payload[0]['results'][0]['paths'][0][0][1] = coordinate
    with pytest.raises(ValueError):
        protocol.decode_choices(payload, expected_picks=picks)


@pytest.mark.parametrize('field,value', [('body_id', 'another'), ('kind', 'edge'),
                                        ('index', 99), ('point', [2., 3., .1])])
def test_decoder_rejects_results_for_different_original_picks(field, value):
    protocol, picks, payload = encoded_case()
    payload[0]['results'][0]['picks'][0][field] = value
    with pytest.raises(ValueError):
        protocol.decode_choices(payload, expected_picks=picks)


@pytest.mark.parametrize('field,value', [('key', 'invented'), ('tool', 'invented'),
                                        ('reference', 'outer'), ('source_order', [1, 1]),
                                        ('source_order', [0., 1]), ('source_order', [0]),
                                        ('results', []), ('label', '')])
def test_decoder_rejects_forged_choice_definition(field, value):
    protocol, picks, payload = encoded_case()
    payload[0][field] = value
    with pytest.raises(ValueError):
        protocol.decode_choices(payload, expected_picks=picks)


def test_decoder_rejects_finite_value_inconsistent_with_its_native_distance_path():
    protocol, picks, payload = encoded_case()
    payload[0]['results'][0]['value'] = 999.
    with pytest.raises(ValueError):
        protocol.decode_choices(payload, expected_picks=picks)


def test_decoder_rejects_missing_and_duplicate_results_and_spliced_pick_sets():
    protocol, picks, payload = encoded_case()
    for invalid in ([], payload + deepcopy(payload)):
        with pytest.raises(ValueError):
            protocol.decode_choices(invalid, expected_picks=picks)
    spliced = deepcopy(payload)
    result = deepcopy(spliced[0]['results'][0])
    result['picks'][0]['point'][0] += 1
    spliced[0]['results'].append(result)
    with pytest.raises(ValueError):
        protocol.decode_choices(spliced)


def test_quick_exact_point_coordinates_preserve_legal_negative_values():
    point = (-2., -3., -4.)
    doc = document(BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Vertex())
    picks = [GeometryPick('synthetic', 'vertex', 1, point)]
    original = [explicit_choice(doc, 'quick', picks)]
    protocol = api()
    payload = protocol.encode_choices(original)
    restored = protocol.decode_choices(payload, expected_picks=picks)
    assert restored == original
    assert [result.value for result in restored[0].results] == list(point)
    payload[0]['results'][0]['value'] = -9.
    with pytest.raises(ValueError):
        protocol.decode_choices(payload, expected_picks=picks)


def test_worker_compute_request_matches_exact_native_measurement():
    worker = api('ima.measurement_worker')
    doc, picks = planar_case()
    result = worker.compute_request(doc, request('face_face', picks), job_id=JOB)
    assert result == [explicit_choice(doc, 'face_face', picks, label=TOOLS['face_face'].label)]
    assert result[0].results[0].value == pytest.approx(2)


@pytest.mark.parametrize('tool,count', [('smart_angle', 3), ('angle', 3), ('point_angle', 3)])
def test_worker_validates_the_dynamic_three_point_angle_contract(tool, count):
    worker = api('ima.measurement_worker')
    doc, faces_picks = planar_case()
    top = faces_picks[1].index
    picks = [GeometryPick('synthetic', 'point', top, xyz)
             for xyz in ((0., 0., 2.), (2., 0., 2.), (2., 2., 2.))]
    result = worker.compute_request(doc, request(tool, picks[:count]), job_id=JOB)
    assert result[0].results[0].value == pytest.approx(90)
    with pytest.raises(ValueError):
        worker.compute_request(doc, request(tool, picks[:2]), job_id=JOB)


@pytest.mark.parametrize('tool,kinds,reference', [
    ('point_distance', ['point'], 'finite'),
    ('face_face', ['face', 'edge'], 'finite'),
    ('point_line', ['point', 'face'], 'finite'),
    ('angle', ['face', 'edge'], 'finite'),
    ('quick', ['face', 'face'], 'finite'),
    ('perimeter', ['face'], 'finite'),
    ('smart_distance', ['face', 'face'], 'support'),
])
def test_worker_rejects_wrong_catalog_kind_count_or_reference(tool, kinds, reference):
    worker = api('ima.measurement_worker')
    doc, original = planar_case()
    picks = [GeometryPick('synthetic', kind, original[index % 2].index, original[index % 2].point)
             for index, kind in enumerate(kinds)]
    with pytest.raises(ValueError):
        worker.compute_request(doc, request(tool, picks, reference), job_id=JOB)


@pytest.mark.parametrize('field,value', [('job_id', 'c' * 32), ('job_id', '../job'),
                                        ('request_id', 'bad'), ('tool', 'unknown'),
                                        ('reference', 'unknown'), ('picks', None)])
def test_worker_rejects_wrong_job_or_malformed_request(field, value):
    worker = api('ima.measurement_worker')
    doc, picks = planar_case()
    payload = request('face_face', picks)
    payload[field] = value
    with pytest.raises(ValueError):
        worker.compute_request(doc, payload, job_id=JOB)


@pytest.mark.parametrize('xyz', [(2., 3., .01), (math.nan, 3., 0.), (2., math.inf, 0.)])
def test_worker_rejects_forged_or_nonfinite_exact_cad_points(xyz):
    worker = api('ima.measurement_worker')
    doc, picks = planar_case()
    payload = request('face_face', picks)
    payload['picks'][0]['point'] = xyz
    with pytest.raises(ValueError):
        worker.compute_request(doc, payload, job_id=JOB)


def launch_server(init):
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env['PYTHONPATH'] = str(root / 'src')
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
    return subprocess.Popen([sys.executable, '-c',
                             'import sys; sys.stdin = sys.stdout = sys.stderr = None; '
                             'from ima.measurement_worker import run_server; raise SystemExit(run_server(sys.argv[1]))',
                             str(init)], cwd=root, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)


def events_until(process, channel, predicate):
    deadline = time.monotonic() + 12
    events = []
    while time.monotonic() < deadline:
        if channel.exists():
            lines = channel.read_text(encoding='utf-8').splitlines()
            events = []
            for line in lines:
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    pass  # A reader may observe the final unflushed partial line.
            if predicate(events):
                return events
        if process.poll() is not None:
            break
        time.sleep(.01)
    pytest.fail(f'工作进程未产生预期事件，exit={process.poll()}，events={events!r}')


def write_request(directory, payload):
    target = directory / (payload['request_id'] + '.json')
    temporary = target.with_suffix('.tmp')
    temporary.write_text(json.dumps(payload, allow_nan=False), encoding='utf-8')
    temporary.replace(target)


def test_headless_server_keeps_validated_cad_for_multiple_atomic_requests(tmp_path):
    api('ima.measurement_worker')
    doc = parsed_document(tmp_path, plate())
    manifest = prepare_display_cache(doc, tmp_path / 'cache')
    directory = tmp_path / 'measurement'
    directory.mkdir()
    init = directory / 'init.json'
    init.write_text(json.dumps({'job_id': JOB, 'manifest_path': str(manifest)}), encoding='utf-8')
    body_id, geometry = next(iter(doc.geometries.items()))
    picks = [GeometryPick(body_id, 'face', plane_face(geometry, 2, z), (2., 3., float(z)))
             for z in (0, 2)]
    process = launch_server(init)
    try:
        channel = directory / 'events.ndjson'
        events_until(process, channel, lambda events: any(item['type'] == 'ready' for item in events))
        requests = directory / 'requests'
        # Reject a legal filename with an unrelated payload ID, then continue.
        mismatched = 'd' * 32
        (requests / (mismatched + '.json')).write_text(json.dumps(request('face_face', picks)), encoding='utf-8')
        events = events_until(process, channel, lambda items: any(item.get('request_id') == mismatched for item in items))
        assert next(item for item in events if item.get('request_id') == mismatched)['type'] == 'error'
        # A valid body in an illegal filename must never be consumed.
        (requests / 'not-a-request.json').write_text(json.dumps(request('face_face', picks)), encoding='utf-8')
        write_request(requests, request('face_face', picks))
        events = events_until(process, channel, lambda items: any(item.get('request_id') == REQUEST for item in items))
        event = next(item for item in events if item.get('request_id') == REQUEST)
        assert event['job_id'] == JOB and event['type'] == 'result'
        restored = api().decode_choices(event['choices'], expected_picks=picks)
        assert restored[0].results[0].value == pytest.approx(2)
        # The server retains the already validated document rather than reloading.
        manifest.write_text('{}', encoding='utf-8')
        second = 'c' * 32
        write_request(requests, request('face_face', picks, request_id=second))
        events = events_until(process, channel, lambda items: any(item.get('request_id') == second for item in items))
        assert next(item for item in events if item.get('request_id') == second)['type'] == 'result'
        assert sum(item.get('request_id') == REQUEST for item in events) == 1
    finally:
        process.kill()
        process.wait(timeout=5)


@pytest.mark.parametrize('damage', ['format', 'identity'])
def test_headless_server_does_not_skip_cache_version_or_face_identity(tmp_path, damage):
    api('ima.measurement_worker')
    doc = parsed_document(tmp_path, plate())
    manifest = prepare_display_cache(doc, tmp_path / 'cache')
    data = json.loads(manifest.read_text(encoding='utf-8'))
    if damage == 'format':
        data['format'] = 'invalid-version'
    else:
        data['items'][0]['face_identities'][0]['brep_sha256'] = '0' * 64
    manifest.write_text(json.dumps(data), encoding='utf-8')
    directory = tmp_path / 'measurement'
    directory.mkdir()
    init = directory / 'init.json'
    init.write_text(json.dumps({'job_id': JOB, 'manifest_path': str(manifest)}), encoding='utf-8')
    process = launch_server(init)
    try:
        events = events_until(process, directory / 'events.ndjson',
                              lambda items: any(item['type'] == 'error' for item in items))
        assert not any(item['type'] == 'ready' for item in events)
        assert all(item['job_id'] == JOB for item in events)
        assert process.wait(timeout=5) == 1
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
