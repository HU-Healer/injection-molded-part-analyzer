"""Interaction regressions with synthetic shapes only."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.gp import gp_Ax2, gp_Pnt, gp_Dir
from ima.cad.selection import GeometryPick, closed_solid_status
from ima.cad.measurement_choices import immediate_distances, smart_choices
from ima.cad.snap_arm import estimate_arms
from ima.domain.models import Body
from ima.features.assembly_snaps import inspect_snaps
from ima.features.draft_check import check_draft
from ima.features.recognizer import recognize
from ima.ui.snap_trial import SnapTrial
from ima.ui.view_tools.controller import ViewToolsController
from tests.test_assembly_snaps import pair
from tests.test_reference_measurements import native_document


def cone(x, axis=(0, 0, 1)):
    return BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(x, 0, 0), gp_Dir(*axis)), 2., 1.9, 10.).Shape()


@pytest.mark.parametrize('tilt', [False, True])
def test_pitch_is_only_for_parallel_faces(tilt):
    doc = native_document(cone(0), cone(7, (.1, 0, 1) if tilt else (0, 0, 1)))
    picks = [GeometryPick(key, 'face', 1) for key in doc.geometries]
    first = immediate_distances(doc, picks)[0].results[0]
    assert (first.label == '孔中心距') == (not tilt)
    if not tilt:
        assert first.value == pytest.approx(7)
        options = smart_choices(doc, 'distance', picks)
        assert options[0].results[0] == first
        assert any(c.tool == 'face_face' for c in options)


def test_preview_ray_does_not_need_optimal_extents(monkeypatch):
    from ima.cad import selection
    doc = native_document(cone(0))
    key, geo = next(iter(doc.geometries.items()))
    values = geo._values_for(geo.shape)
    values['pick_envelope'] = (-3., -3., -1., 3., 3., 11.)
    monkeypatch.setattr(selection, 'bounds', lambda *_: pytest.fail('unexpected full bounds'))
    pick = selection.pick_from_ray(doc, key, 'face', 1, (0, -5, 5), (0, 1, 0))
    assert pick.point == pytest.approx((0, -1.95, 5))
    assert 'bounds' not in values


def test_warning_screen_does_not_enable_engineering():
    shape = BRepAlgoAPI_Cut(cone(0), BRepPrimAPI_MakeCylinder(1., 10.).Shape()).Shape()
    geo = next(iter(native_document(shape).geometries.values()))
    b = Body('part', 'test', 'solid', valid=False)
    assert not recognize(b, geo)
    assert any(f.kind == 'boss' for f in recognize(b, geo, screening=True))
    assert check_draft(b, geo, (0, 0, 1), 1.).groups
    assert not b.valid and not closed_solid_status(b, geo)[0] and not b.features


def test_escape_with_card_closed():
    scene = NS(section=NS(enabled=True), disable_section=Mock())
    tools = NS(viewport=NS(scene=scene), close_panel=Mock(), window=Mock())
    tools.exit_section = lambda: ViewToolsController.exit_section(tools)
    ViewToolsController.escape(tools)
    scene.disable_section.assert_called_once()
    tools.close_panel.assert_called_once()


def test_trial_geometry_and_material(qt_app):
    parts = pair()
    snap, = inspect_snaps(parts)
    estimate, = estimate_arms(parts, [snap])
    assert estimate.length == pytest.approx(5., abs=.001)
    assert estimate.thickness == pytest.approx(1.)
    dlg = SnapTrial(depth=snap.depth)
    body = Body(snap.hook, 'test', 'solid')
    body.settings.material = dict(family='ABS', allowable_strain=.0125)
    dlg.window = NS(document=NS(project=NS(bodies=[body])))
    dlg.pair = snap
    dlg.apply_estimate(estimate)
    assert dlg.inputs[3].text() == '1.25'
    assert 'ABS' in dlg.material.text()
    body.settings.material = {}
    dlg.load_material()
    assert not dlg.inputs[3].text()
    dlg.close()
