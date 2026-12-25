"""Certified rejection of disjoint spans must not change the native verdict."""
import math
from unittest.mock import patch

import pytest
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace,
                                BRepBuilderAPI_MakeWire)
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.Geom import Geom_BSplineCurve
from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal
from OCP.TColgp import TColgp_Array1OfPnt
from OCP.TopAbs import TopAbs_EDGE, TopAbs_WIRE
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt, gp_Dir, gp_Pln, gp_Ax2, gp_Circ

from ima.cad import section_validation as val
from ima.cad.section_cap import closed_cap
from ima.cad.topology import explore, area

PLANE = gp_Pln(gp_Pnt(), gp_Dir(0, 0, 1))


def spline(points):
    n = len(points)
    poles = TColgp_Array1OfPnt(1, n)
    knots = TColStd_Array1OfReal(1, n)
    mults = TColStd_Array1OfInteger(1, n)
    for i, (x, y) in enumerate(points, 1):
        poles.SetValue(i, gp_Pnt(x, y, 0))
        knots.SetValue(i, float(i))
        mults.SetValue(i, 2 if i in (1, n) else 1)
    return Geom_BSplineCurve(poles, knots, mults, 1)


def profile(points=None, holes=(), reverse=False):
    if points is None:
        points = [(i / 32., 0.) for i in range(321)]
    wire = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(spline(points)).Edge())
    path = [points[-1], (10., 10.), (0., 10.), points[0]]
    for a, b in zip(path, path[1:]):
        wire.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(*a, 0.), gp_Pnt(*b, 0.)).Edge())
    outer = wire.Wire()
    face = BRepBuilderAPI_MakeFace(PLANE, TopoDS.Wire_s(outer.Reversed()) if reverse else outer, True)
    for x, y, r in holes:
        circle = gp_Circ(gp_Ax2(gp_Pnt(x, y, 0.), gp_Dir(0, 0, 1)),r)
        hole = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(circle).Edge()).Wire()
        face.Add(TopoDS.Wire_s(hole.Reversed()))
    return face.Face()


@pytest.mark.parametrize("holes", [(), ((4,6,1),), ((3,3,1),(6,7,2)), ((2,2,3),),
                                   ((2,2,1),(3,2,1)), ((4,1,1),), ((4,1.00001,1),)])
def test_same_verdict_for_holes(holes):
    face = profile(holes=holes)
    verdict = BRepCheck_Analyzer(face).IsValid()
    assert val.valid_face(face) == verdict
    if not verdict:
        assert not val._check_dense_face(face)


@pytest.mark.parametrize("distance", [9.999,10.,10.01,11.])
def test_dense_span_near_or_crossing_opposite_side(distance):
    points = [(i/32., 0.) for i in range(321)]
    points[160] = (5., distance)
    face = profile(points)
    assert val.valid_face(face) == BRepCheck_Analyzer(face).IsValid()
    if distance > 10.:
        assert not val._check_dense_face(face)


def test_self_intersection_inside_one_edge_is_preserved():
    points = [(i/32., 0.) for i in range(321)]
    points[95:99] = [(2.92,0.),(3.04,.1),(2.92,.1),(3.04,0.)]
    face = profile(points)
    assert not BRepCheck_Analyzer(face).IsValid()
    assert not val._check_dense_face(face)
    assert not val.valid_face(face)


def test_closed_original_keeps_all_points_and_holes():
    face = profile(holes=[(5,5,1)], reverse=True)
    assert val._check_dense_face(face)
    with patch.object(val, '_part', wraps=val._part) as partial:
        result = closed_cap(face, PLANE)
    assert partial.called
    assert len(explore(result, TopAbs_WIRE)) == 2
    assert area(result) == pytest.approx(100 - math.pi)
    assert max(val.BRepAdaptor_Curve(TopoDS.Edge_s(e)).NbPoles()
               for e in explore(result, TopAbs_EDGE)
               if val.BRepAdaptor_Curve(TopoDS.Edge_s(e)).GetType() == val.GeomAbs_BSplineCurve) == 321


def test_failed_restriction_uses_original_analyzer(monkeypatch):
    face = profile()

    def fail(*args):
        raise ValueError('no candidate')

    monkeypatch.setattr(val, '_part', fail)
    with patch.object(val, 'BRepCheck_Analyzer', wraps=BRepCheck_Analyzer) as check:
        assert val.valid_face(face)
    assert check.call_args.args == (face,)


def test_distant_blocks_crossing_are_kept():
    # Non-neighbouring spans have individually monotone projections.
    points = [(i / 32., 0.) for i in range(321)]
    points[64:256] = [(2. + j / 32., 4. * j / 191.) for j in range(192)]
    points[256:280] = [(8. - j / 4., 4.1) for j in range(24)]
    points[280:320] = [(2.25 + j / 5., 4.1 - j / 10.) for j in range(40)]
    face = profile(points)
    assert not BRepCheck_Analyzer(face).IsValid()
    assert not val._check_dense_face(face)


def test_spline_end_contacts_survive_filter():
    points = [(i / 32., 0.) for i in range(321)]
    points[318] = (-1., 2.)
    face = profile(points)
    assert not BRepCheck_Analyzer(face).IsValid()
    assert not val._check_dense_face(face)


def nested_slopes(gap):
    # Parallel lower edges of two loops have overlapping UV boxes.
    def loop(left, right, offset, top):
        xs = [left + (right-left) * i / 320 for i in range(321)]
        points = [(x, x * .002 + offset) for x in xs]
        maker = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(spline(points)).Edge())
        path = [points[-1], (right, top), (left, top), points[0]]
        for a, b in zip(path, path[1:]):
            maker.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(*a, 0.), gp_Pnt(*b, 0.)).Edge())
        return maker.Wire()
    builder = BRepBuilderAPI_MakeFace(PLANE, loop(0, 10, 0., 10.), True)
    builder.Add(TopoDS.Wire_s(loop(1, 9, gap, 8.).Reversed()))
    return builder.Face()


@pytest.mark.parametrize('gap', [.005, .000001, 0., -.005])
def test_uv_frame_preserves_contacts_and_holes(gap):
    face = nested_slopes(gap)
    original = val.BRepAdaptor_Surface(face).Plane()
    trial = val._validation_copy(face)
    plane = val.BRepAdaptor_Surface(trial).Plane()
    assert original.Distance(plane) < 1.e-12
    assert original.Axis().Direction().IsEqual(plane.Axis().Direction(), 1.e-12)
    if gap == .005:
        assert original.XAxis().Direction().Angle(plane.XAxis().Direction()) > 1.e-4
    assert area(trial) == pytest.approx(area(face), abs=1.e-9)
    assert len(explore(trial, TopAbs_WIRE)) == 2
    assert all(not r.IsCurveOnSurface() for e in explore(face, TopAbs_EDGE)
               for r in e.TShape().Curves())
    verdict = BRepCheck_Analyzer(face).IsValid()
    assert val.valid_face(face) == verdict
    if not verdict:
        assert not val._check_dense_face(face)


def test_explicit_projections_are_not_replaced():
    face = profile()
    edge = TopoDS.Edge_s(explore(face, TopAbs_EDGE)[0])
    val.BRepLib.BuildPCurveForEdgeOnPlane_s(edge, face)
    assert val._validation_copy(face) is face


def test_batched_bounds_include_shared_block_endpoints_and_tail():
    import numpy as np
    points = np.column_stack((np.arange(88), np.zeros(88)))
    boxes = np.array([(i, 0, min(i+16, 87), 0) for i in range(0, 87, 16)]
                     + [(32, .1, 32, .1), (68, .2, 69, .2)])
    assert list(val._retained(points, 0, boxes, .1)) == [(0, 48), (80, 87)]
