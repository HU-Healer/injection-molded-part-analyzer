"""Synthetic cases only. No customer geometry is needed."""
import pytest
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.gp import gp_Pln, gp_Pnt, gp_Dir

from ima.cad.solid_diagnosis import diagnose, sew, edge_map
from ima.cad.topology import BodyGeometry, faces
from ima.domain.models import Body
from ima.geometry.thickness import AnalysisCancelled


def crossed():
    wire = BRepBuilderAPI_MakePolygon()
    for x, y in ((0,0), (2,2), (0,2), (2,0)):
        wire.Add(gp_Pnt(x,y,0))
    wire.Close()
    face = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(),gp_Dir(0,0,1)), wire.Wire(), True).Face()
    return BodyGeometry(face, [face])


def test_box_clean_and_reversed_edges_share_ids():
    box = BRepPrimAPI_MakeBox(2, 3, 4).Shape()
    g = BodyGeometry(box, faces(box))
    assert len(edge_map(g)) == 12
    assert diagnose(g) == []


def test_self_crossing_picks_real_edges_and_blocks_unsafe_repair():
    g = crossed()
    issue, = diagnose(g.detached())
    assert issue.face == 1 and set(issue.edges) == {1,3}
    assert not issue.repairable
    with pytest.raises(ValueError):
        sew(Body('one','body','solid'), g, issue)
    assert diagnose(g) == [issue]


def test_cancel_scan():
    with pytest.raises(AnalysisCancelled):
        diagnose(crossed(), lambda: True)
