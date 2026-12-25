"""Section display only. Synthetic geometry, no external STEP."""
from threading import Event

import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.gp import gp_Pln, gp_Dir, gp_Pnt

from ima.cad.section_cap import has_closed_shells
from ima.cad.section_process import compute
from ima.cad.topology import area
from tests.test_section_display_0327 import broken_box
from tests.cad_fixtures import tube


def test_only_watertight_shells_get_live_stencil():
    assert has_closed_shells(tube())
    assert not has_closed_shells(broken_box())


def test_cancel_before_child_launch_removes_scratch(tmp_path):
    token = Event()
    token.set()
    assert compute({'p': tube()}, gp_Pln(), {'p'}, token, tmp_path) == {}
    assert not list(tmp_path.iterdir())


def test_isolated_oblique_plane_roundtrip(tmp_path):
    solid = BRepPrimAPI_MakeBox(10., 10., 10.).Shape()
    plane = gp_Pln(gp_Pnt(1, 5, 5), gp_Dir(0, 1, 2))
    cap = compute({'p': solid}, plane, {'p'}, Event(), tmp_path)['p']
    assert area(cap) == pytest.approx(100 * (1.25 ** .5))
    assert not list(tmp_path.iterdir())


def test_slider_preview_cancellation_and_cache(qt_app, tmp_path):
    pytest.importorskip('OCP.WNT')
    from PySide6.QtTest import QTest
    from ima.ui.main_window import MainWindow
    from tests.test_scene_tools import document

    w = MainWindow(automated=True, import_cache_root=tmp_path)
    v = w.viewport
    try:
        w.show()
        QTest.qWait(160)
        doc = document((0,0,0))
        body, = doc.project.bodies
        body.valid = False
        w.set_document(doc)
        w.view_tools.open_tool('section')
        ctl = w.view_tools.overlay
        state = v.section_edges
        actor = v.actors[body.id]
        assert actor.ClipPlanes().First().IsCapping()
        old = state.token
        ctl.section_slider.setSliderDown(True)
        ctl.section_slider.setValue(65)
        assert not state.timer.isActive() and old.is_set()
        assert actor.ClipPlanes().First().IsCapping()
        assert not state.caps
        state._display(old, {body.id: tube()})
        assert not state.caps
        ctl.section_slider.setSliderDown(False)
        assert state.timer.isActive()
        state.timer.stop()
        state._display(state.token, {body.id: tube()})
        assert body.id in state.caps and not state.actors
        assert not actor.ClipPlanes().First().IsCapping()
        ctl.warning_caps.setChecked(False)
        assert not state.caps and not actor.ClipPlanes().First().IsCapping()
        ctl.warning_caps.setChecked(True)
        assert body.id in state.caps and not state.timer.isActive()
        ctl.section_slider.setValue(66)
        assert not state.caps and state.timer.isActive()
        assert actor.ClipPlanes().First().IsCapping()
        assert not body.valid
        v.scene.disable_section()
        assert not v.scene._live_caps and not state.timer.isActive()
        assert actor.ClipPlanes().Size()==0
    finally:
        w.shutdown()
        w.close()
