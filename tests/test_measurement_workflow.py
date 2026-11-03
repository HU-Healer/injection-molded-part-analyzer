"""Grouped measurement previews preserve exact source picks until confirmation."""
from copy import deepcopy
import importlib

import pytest

from ima.application.service import ApplicationService
from ima.cad.selection import GeometryPick
from tests.cad_fixtures import plate, write_step


def workflow(document):
    return importlib.import_module('ima.ui.view_tools.measurement_workflow').MeasurementWorkflow(document)


@pytest.fixture
def document(tmp_path):
    return ApplicationService().import_step(write_step(plate(), tmp_path / 'preview.step'))


def point(document, xyz):
    return GeometryPick(document.project.bodies[0].id, 'point', 6, xyz)


def test_catalog_exposes_required_groups_and_mixed_selection_steps():
    catalog = importlib.import_module('ima.ui.view_tools.measurement_catalog')
    assert {'smart_distance', 'point_distance', 'point_line', 'point_face', 'line_line',
            'line_face', 'face_face', 'center_distance', 'axis_point', 'axis_line', 'axis_face',
            'radius', 'diameter', 'distance'} <= set(catalog.GROUPS['distance'])
    assert {'smart_length', 'length', 'perimeter'} <= set(catalog.GROUPS['length'])
    assert {'smart_angle', 'line_angle', 'face_angle', 'line_plane_angle', 'point_angle'} <= set(catalog.GROUPS['angle'])
    assert catalog.TOOLS['point_line'].steps == (('point', 'vertex'), ('edge',))
    assert catalog.TOOLS['line_plane_angle'].steps == (('edge',), ('face',))


def test_confirmed_preview_is_one_record_and_next_pick_begins_new_operation(document):
    session = workflow(document)
    before = deepcopy(document.project.to_dict())
    session.start('point_distance', 'point', require_confirmation=True)
    first, second = point(document, (5., 5., 2.)), point(document, (15., 5., 2.))
    assert not session.add(first)
    assert session.pending == [first] and '1/2' in session.instruction
    assert session.add(second)
    assert session.preview[0].value == pytest.approx(10)
    assert session.preview[0].picks == (first, second)
    assert session.requires_confirmation and session.pending == [first, second]
    result = session.confirm()
    assert result[0].value == pytest.approx(10)
    assert session.tool == 'point_distance' and not session.pending and not session.preview
    assert not session.add(first) and len(session.pending) == 1
    assert document.project.to_dict() == before


def test_mixed_point_to_line_changes_next_kind_without_losing_first_pick(document):
    session = workflow(document)
    session.start('point_line', require_confirmation=True)
    first = point(document, (5., 5., 2.))
    assert session.allowed_kinds == ('point', 'vertex')
    session.add(first)
    assert session.allowed_kinds == ('edge',)
    with pytest.raises(ValueError, match='边|类型|选择'):
        session.add(GeometryPick(first.body_id, 'face', 6, first.point))
    assert session.pending == [first]


def test_three_point_angle_prompt_preview_and_confirm(document):
    session = workflow(document)
    session.start('point_angle', 'point', require_confirmation=True)
    assert not session.add(point(document, (0., 0., 2.)))
    assert '1/3' in session.instruction
    assert not session.add(point(document, (10., 0., 2.)))
    assert '2/3' in session.instruction
    assert session.add(point(document, (10., 10., 2.)))
    assert session.preview[0].value == pytest.approx(90)
    assert '0..180' in session.preview[0].definition
    assert session.confirm()[0].value == pytest.approx(90)


def test_smart_distance_explains_ambiguous_face_vs_clicked_point_candidates(document):
    session = workflow(document)
    session.start('smart_distance', require_confirmation=False)
    body = document.project.bodies[0]
    first = GeometryPick(body.id, 'face', 6, (5., 5., 2.))
    second = GeometryPick(body.id, 'face', 5, (15., 5., 0.))
    session.add(first)
    assert session.add(second)
    assert session.requires_confirmation
    values = {choice.tool: choice.results[0].value for choice in session.choices}
    assert values['point_distance'] == pytest.approx(104 ** .5)
    assert any(value == pytest.approx(2) for key, value in values.items() if key != 'point_distance')
    choice = next(choice for choice in session.choices if choice.tool == 'point_distance')
    session.select_choice(choice.key)
    assert session.preview[0].value == pytest.approx(104 ** .5)
    state = session.snapshot()
    restored = workflow(document)
    restored.restore(state)
    assert restored.preview == session.preview and restored.pending == session.pending
    assert restored.confirm()[0].value == pytest.approx(104 ** .5)


def test_clear_or_cancel_discards_unconfirmed_preview_only(document):
    session = workflow(document)
    session.start('point_distance', require_confirmation=True)
    session.add(point(document, (5., 5., 2.)))
    session.add(point(document, (15., 5., 2.)))
    session.reset()
    assert session.tool == 'point_distance' and not session.pending and not session.preview
    session.cancel()
    assert session.tool is None
    with pytest.raises(ValueError, match='预览|确认'):
        session.confirm()


def test_smart_angle_auto_locks_three_picks_after_first_native_vertex(document):
    from OCP.BRep import BRep_Tool
    from ima.cad.selection import subshapes
    body = document.project.bodies[0]
    vertices = subshapes(document.geometries[body.id], 'vertex')
    targets = ((0., 0., 2.), (20., 0., 2.), (20., 10., 2.))
    picks = [GeometryPick(body.id, 'vertex', next(index for index, shape in enumerate(vertices, 1)
              if tuple(BRep_Tool.Pnt_s(shape).Coord()) == xyz)) for xyz in targets]
    session = workflow(document)
    session.start('smart_angle', 'auto')
    assert not session.add(picks[0])
    assert session.required_count == 3 and session.allowed_kinds == ('point', 'vertex')
    assert not session.add(picks[1])
    assert session.add(picks[2])
    assert session.preview[0].value == pytest.approx(90)
