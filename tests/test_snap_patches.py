import numpy as np
import pytest
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace
from OCP.GeomAbs import GeomAbs_Cylinder
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.gp import gp_Ax3, gp_Cylinder, gp_Pnt, gp_Trsf
from OCP.TopAbs import TopAbs_EDGE

from ima.cad.topology import area, explore
from ima.ui.snap_patches import shell_panel, root_cover


def test_panel_excludes_upper_wall_but_keeps_upright_and_lip():
    assert shell_panel(np.array([[-.4,-11,-3],[.8,-5,3]]), 4.)
    assert not shell_panel(np.array([[-.4,-11,3],[.8,-5,4]]), 4.)
    assert not shell_panel(np.array([[-.4,-3,-3],[.8,1,3]]), 4.)


def polygon(points):
    poly = BRepBuilderAPI_MakePolygon()
    for x, y in points:
        poly.Add(gp_Pnt(x, y, 0))
    poly.Close()
    return explore(poly.Wire(), TopAbs_EDGE)


def test_concave_attachment_keeps_notch():
    points = [(0,0),(4,0),(4,4),(3,4),(3,1),(1,1),(1,4),(0,4)]
    for loop in (points, points[::-1]):
        face, = root_cover(polygon(loop), None, gp_Trsf())
        assert area(face) == pytest.approx(10.)


def test_open_and_nested_boundaries_are_not_filled():
    outer = polygon([(0,0),(4,0),(4,4),(0,4)])
    inner = polygon([(1,1),(2,1),(2,2),(1,2)])
    for edges in (outer[:-1], outer+inner, outer+inner[:1]):
        assert not root_cover(edges, None, gp_Trsf())


def test_curved_root_follows_arc_with_and_without_support():
    support = BRepBuilderAPI_MakeFace(gp_Cylinder(gp_Ax3(), 5.), 0., 1., 0., 4.).Face()
    edges = explore(support, TopAbs_EDGE)
    face, = root_cover(edges, support, gp_Trsf())
    assert BRepAdaptor_Surface(face).GetType() == GeomAbs_Cylinder
    strips = root_cover(edges, None, gp_Trsf())
    assert sum(area(s) for s in strips) == pytest.approx(20., abs=.001)
