"""Synthetic-only regressions for section previews and local snap isolation."""
import math
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from OCP.BRep import BRep_Builder
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopoDS import TopoDS_Shell, TopoDS_Solid
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

from ima.cad.section_cap import closed_cap
from ima.cad.section_measure import contours
from ima.cad.snap_section import _solid_components
from ima.cad.topology import BodyGeometry, area, bounds, explore, faces, volume
from tests.cad_fixtures import compound, tube


def broken_box():
    """An open solid with a missing roof and a closed horizontal section."""
    builder = BRep_Builder()
    shell, solid = TopoDS_Shell(), TopoDS_Solid()
    builder.MakeShell(shell)
    builder.MakeSolid(solid)
    for face in faces(BRepPrimAPI_MakeBox(10., 10., 10.).Shape()):
        if bounds(face)[2] < 9.:
            builder.Add(shell, face)
    builder.Add(solid, shell)
    return solid


def test_bad_solid_only_closed_slice_is_filled():
    shape = broken_box()
    assert not BRepCheck_Analyzer(shape).IsValid()
    for sign in (-1, 1):
        plane = gp_Pln(gp_Pnt(5, 5, 5), gp_Dir(0, 0, sign))
        cap = closed_cap(contours(shape, plane), plane)
        assert cap is not None and area(cap) == pytest.approx(100.)
    plane = gp_Pln(gp_Pnt(5, 5, 5), gp_Dir(1, 0, 0))
    assert closed_cap(contours(shape, plane), plane) is None
    assert not BRepCheck_Analyzer(shape).IsValid()


def test_bore_is_not_filled_and_cancellation_returns_no_face():
    plane = gp_Pln(gp_Pnt(0, 0, 6), gp_Dir(0, 0, 1))
    section = contours(tube(), plane)
    assert closed_cap(section, plane, lambda: True) is None
    cap = closed_cap(section, plane)
    assert cap is not None
    assert area(cap) == pytest.approx(math.pi * (6**2 - 4**2))


def test_two_disjoint_rings_and_nested_island():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    plane = gp_Pln(gp_Pnt(0, 0, 5), gp_Dir(0, 0, 1))
    island = BRepPrimAPI_MakeCylinder(2, 10).Shape()
    separate = BRepPrimAPI_MakeBox(gp_Pnt(10, 0, 0), 2, 3, 10).Shape()
    section = contours(compound([tube(), island, separate]), plane)
    cap = closed_cap(section, plane)
    assert cap is not None
    assert len(faces(cap)) == 3
    assert area(cap) == pytest.approx(math.pi * 24 + 6)


def test_local_result_keeps_both_islands_without_loose_outline():
    island = BRepPrimAPI_MakeBox(1., 2., 3.).Shape()
    second = BRepPrimAPI_MakeBox(gp_Pnt(4, 0, 0), 1., 2., 3.).Shape()
    stray = BRepBuilderAPI_MakeEdge(gp_Pnt(40, 0, 0), gp_Pnt(60, 0, 0)).Edge()
    raw = compound([island, second, stray])
    kept = _solid_components(raw)
    assert len(explore(kept, TopAbs_SOLID)) == 2
    assert volume(kept) == pytest.approx(12)
    assert bounds(kept)[3] == pytest.approx(5)
    assert bounds(raw)[3] == pytest.approx(60)
    with pytest.raises(ValueError):
        _solid_components(stray)


def test_display_cap_lifetime_and_measurement_separation(qt_app):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QObject
    from ima.ui.view_tools.section_edges import SectionEdges

    class View(QObject):
        pass

    v = View()
    bad = broken_box()
    body = SimpleNamespace(id='bad', kind='solid', visible=True, valid=False)
    v.document = SimpleNamespace(project=SimpleNamespace(bodies=[body]),
                                 geometries={'bad': BodyGeometry(bad, faces(bad))})
    plane = gp_Pln(gp_Pnt(0, 0, 5), gp_Dir(0, 0, 1))
    v.scene = SimpleNamespace(clip_plane=SimpleNamespace(ToPlane=lambda: plane),
                              offset=lambda _: (0, 0, 0), dragging_section=False,
                              explosion_percent=0)
    v._edge_preview, v.context, v.view, v.measurement_hint = Mock(), Mock(), Mock(), Mock()
    v.smart_distance, v.selection_mode = False, 'body'
    edges = SectionEdges(v)
    try:
        edges.sync()
        token = edges.token
        for _ in range(200):
            QTest.qWait(20)
            if edges.caps:
                break
        actor = edges.caps['bad']
        v.context.Display.assert_called_once_with(actor, 1, -1, False)
        v.context.Deactivate.assert_called_once_with(actor)
        assert not edges.actors and not body.valid
        edges.set_warning_caps(False)
        assert edges.key is None
        assert token.is_set() and not edges.caps
        v.context.Remove.assert_called_once_with(actor, False)
        edges._display(token, {'bad': bad})
        assert not edges.caps
        edges.set_warning_caps(True)
        assert edges.key is not None
        v.scene.clip_plane = None
        edges.sync()
        assert edges.key is None
        v.scene.clip_plane = SimpleNamespace(ToPlane=lambda: plane)
        body.kind = 'shell'
        edges.sync()
        assert edges.key is None
    finally:
        edges.shutdown()


@pytest.mark.parametrize('extra_wire', [False, True], ids=['selected-body', 'stale-wire'])
def test_native_detail_hides_context_wire_across_rotation_and_reentry(qt_app, extra_wire):
    pytest.importorskip('OCP.WNT')
    from OCP.AIS import AIS_Shape
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel
    from ima.cad.snap_section import local_solids
    from ima.features.assembly_snaps import inspect_snaps
    from ima.ui.snap_section import SnapSection
    from ima.ui.viewport import CadViewport
    from tests.test_assembly_snaps import pair
    from tests.test_scene_tools import document

    v = CadViewport()
    v.resize(800, 620)
    v.show()
    detail = None
    try:
        for _ in range(100):
            QTest.qWait(20)
            if v.view:
                break
        assert v.view and v.context
        doc = document((0, 0, 0), (20, 0, 0))
        doc.project.bodies[1].visible = False
        v.set_document(doc)
        shown, hidden = v.actors.values()
        v.appearance.configure('all', transparent=True, transparency=.35, edges=False)
        parts = pair()
        snap, = inspect_snaps(parts)
        hint = QLabel(v)
        for _ in range(2):
            # Independent wire presentation outside v.actors, as for a stale
            # shell outline. Erasing just the body actors leaves it visible.
            wire = AIS_Shape(doc.geometries['body-0'].shape)
            if extra_wire:
                v.context.Display(wire, 0, -1, False)
            v.select_body('body-0')
            assert v.context.IsSelected(shown)
            # The context can report a shaded body as hidden while its
            # alternate wire presentation still draws in the local view.
            pm = v.context.MainPrsMgr()
            if extra_wire:
                pm.Display(shown, 0)
                assert pm.IsDisplayed(shown, 0)
            detail = SnapSection(v, snap, local_solids(parts, snap, 2), hint)
            assert not v.context.IsDisplayed(wire)
            assert not v.context.IsDisplayed(shown)
            assert not pm.IsDisplayed(shown, 0)
            assert v.context.IsDisplayed(v.cube.cube)
            assert v.context.NbSelected() == 0
            v._last = (380, 260)
            v._navigate(v._orbit_snap, 480, 295)
            assert not v.context.IsDisplayed(wire)
            assert not pm.IsDisplayed(shown, 0)
            assert all(v.context.IsDisplayed(a) for a in detail.actors)
            detail = SnapSection(v, snap, local_solids(parts, snap, 3), hint, detail)
            assert not v.context.IsDisplayed(wire)
            assert not v.context.IsSelected(shown)
            assert not pm.IsDisplayed(shown, 0)
            shown.SetTransparency(.8)
            shown.Attributes().SetFaceBoundaryDraw(True)
            detail.restore()
            detail = None
            assert v.context.IsDisplayed(shown) and v.context.IsSelected(shown)
            assert shown.Transparency() == pytest.approx(.35)
            assert not shown.Attributes().FaceBoundaryDraw()
            assert not v.context.IsDisplayed(hidden)
            if extra_wire:
                v.context.Remove(wire, False)
    finally:
        if detail:
            detail.restore()
        v.close()
        v.deleteLater()


def test_open_trace_does_not_remove_a_separate_valid_wall():
    plane = gp_Pln(gp_Pnt(0, 0, 5), gp_Dir(0, 0, 1))
    block = BRepPrimAPI_MakeBox(10, 10, 10).Shape()
    wall = contours(block, plane)
    def line(x):
        return BRepBuilderAPI_MakeEdge(gp_Pnt(x, 1, 5), gp_Pnt(x, 4, 5)).Edge()
    remaining = closed_cap(compound([wall, line(20)]), plane)
    assert remaining is not None and area(remaining) == pytest.approx(100.)
    # A broken internal hole must not be silently filled.
    assert closed_cap(compound([wall, line(5)]), plane) is None


def test_invalid_step_with_two_intact_wall_cuts(tmp_path):
    from tests.cad_fixtures import write_step
    from tests.test_assembly_snaps import prism
    from ima.cad.step_reader import read_step
    # A local self-intersection above the slice keeps this a solid on import.
    profile = [(-32, 0), (32, 0), (32, 30), (27, 24), (32.2, 23),
               (29, 27), (29, 3), (-29, 3), (-29, 30), (-32, 30)]
    path = write_step(prism(profile, -24, 48).shape, tmp_path / 'two-walls.step')
    doc = read_step(path, preview=True)
    body, = doc.project.bodies
    assert body.kind == 'solid' and not body.valid
    for sign in (-1, 1):
        plane = gp_Pln(gp_Pnt(0, 0, 15), gp_Dir(0, 0, sign))
        solid = doc.geometries[body.id].detached().shape
        fill = closed_cap(contours(solid, plane), plane)
        assert fill is not None and len(faces(fill)) == 2
        assert area(fill) == pytest.approx(2 * 3 * 48)
    assert not body.valid
