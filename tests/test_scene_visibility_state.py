"""Visibility changes affect fit bounds, never the current world clip plane."""
from copy import deepcopy

import pytest
from OCP.AIS import AIS_MM_Translation

from tests.test_scene_tools import document, native_view, scene, _handle_point


def _visible(viewport, body, enabled):
    body.visible = enabled
    if enabled:
        viewport.context.Display(viewport.actors[body.id], False)
    else:
        viewport.context.Erase(viewport.actors[body.id], False)


def test_visibility_rebind_preserves_world_plane_and_native_hidden_half(native_view):
    doc = document((0, 0, 0), (20, 0, 0))
    native_view.bind(doc)
    tools = scene(native_view)
    tools.configure_section(enabled=True, normal=(1, 0, 0), fraction=0.5,
                            show_plane=False, show_gizmo=False)
    before = deepcopy(tools.snapshot())
    assert before["plane_origin"] == pytest.approx((15, 5, 5))
    assert not tools.visible_point((8, 5, 5))
    _visible(native_view, doc.project.bodies[1], False)
    tools.bind_document(reset=False)
    assert tools.snapshot() == before
    assert tools.display_bbox() == pytest.approx([0, 0, 0, 10, 10, 10])
    assert not tools.visible_point((8, 5, 5))
    selector = native_view.context.MainSelector()
    selector.Pick(*native_view.view.Convert(8.0, 5.0, 10.0), native_view.view)
    assert selector.NbPicked() == 0


def test_all_hidden_keeps_tangential_drag_origin_and_restores_gizmo(native_view):
    doc = document((0, 0, 0), (20, 0, 0))
    native_view.bind(doc)
    native_view.view.SetProj(1, -1, 1)
    native_view.view.FitAll()
    tools = scene(native_view)
    tools.configure_section(enabled=True)
    start = _handle_point(native_view, tools, AIS_MM_Translation, 0)
    assert tools.handle_press(*start)
    assert tools.handle_move(start[0] + 20, start[1] + 5)
    assert tools.handle_release(start[0] + 20, start[1] + 5)
    before = deepcopy(tools.snapshot())
    assert before["plane_origin"] != pytest.approx((15, 5, 5))
    for body in doc.project.bodies:
        _visible(native_view, body, False)
    tools.bind_document(reset=False)
    assert tools.display_bbox() is None
    assert tools.plane_actor is None and tools.manipulator is None
    assert tools.snapshot() == before
    assert tools.clip_plane is not None
    assert all(actor.ClipPlanes().Size() == 1 for actor in native_view.actors.values())
    assert not tools.visible_point((5, 5, 4))
    for body in doc.project.bodies:
        _visible(native_view, body, True)
    tools.bind_document(reset=False)
    assert tools.snapshot() == before
    assert tools.manipulator.Position().Location().Coord() == before["plane_origin"]
    _handle_point(native_view, tools, AIS_MM_Translation, 0)


def test_explicit_numeric_section_position_uses_all_models_independent_of_visibility(native_view):
    doc = document((0, 0, 0), (20, 0, 0))
    native_view.bind(doc)
    tools = scene(native_view)
    tools.configure_section(enabled=True, normal=(1, 0, 0), fraction=0.5)
    _visible(native_view, doc.project.bodies[1], False)
    tools.bind_document(reset=False)
    tools.configure_section(fraction=0.25)
    assert tools.snapshot()["plane_origin"] == pytest.approx((7.5, 5, 5))
    assert tools.display_bbox() == pytest.approx([0, 0, 0, 10, 10, 10])
    for body in doc.project.bodies:
        _visible(native_view, body, False)
    tools.bind_document(reset=False)
    tools.configure_section(normal=(0, 1, 0), fraction=0.25)
    assert tools.snapshot()["plane_origin"] == pytest.approx((15, 2.5, 5))
    assert tools.plane_actor is None and tools.manipulator is None
