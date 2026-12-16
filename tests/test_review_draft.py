from math import tan, radians
import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.gp import gp_Pnt
from ima.features.draft_check import check_draft
from ima.geometry.thickness import AnalysisCancelled
from ima.domain.models import Body
from ima.cad.topology import BodyGeometry, faces


def screen(shape, direction=(0, 0, 1), limit=1., **kw):
    return check_draft(Body('a', 'part', 'solid'), BodyGeometry(shape, faces(shape)), direction, limit, **kw)


def test_box_reversal_does_not_flag_opposite_side():
    shape = BRepPrimAPI_MakeBox(5, 6, 7).Shape()
    forward = screen(shape).groups
    reverse = screen(shape, (0, 0, -2)).groups
    assert len(forward['zero']) == 4
    assert forward['plus'] == reverse['minus'] and forward['minus'] == reverse['plus']
    assert 'blocked' not in forward
    with pytest.raises(AnalysisCancelled):
        screen(shape, cancel=lambda: True)
    with pytest.raises(ValueError):
        screen(shape, (0, 0, 0))


def test_half_degree_cone():
    shape = BRepPrimAPI_MakeCone(5, 5-10*tan(radians(.5)), 10).Shape()
    report = screen(shape)
    wall, = report.groups['low']
    assert report.angles[wall] == pytest.approx((.5, .5))
    assert 'low' not in screen(shape, limit=.4).groups


def test_side_slot_blocks_two_flanks():
    stock = BRepPrimAPI_MakeBox(10,10,10).Shape()
    slot = BRepPrimAPI_MakeBox(gp_Pnt(-1,-1,4), 8,12,2).Shape()
    shape = BRepAlgoAPI_Cut(stock, slot).Shape()
    assert len(screen(shape).groups['blocked']) == 2
    assert 'blocked' not in screen(shape, (1,0,0)).groups
