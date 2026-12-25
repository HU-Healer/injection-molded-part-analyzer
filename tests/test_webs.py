"""Synthetic drafted ribs, compartments and open slots."""
import pytest
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeCone
from OCP.gp import gp_Pnt, gp_Vec
from ima.features.recognizer import recognize
from ima.features.webs import crest_patches
from tests.test_features import box, fuse, model


def web(x, y, length, height, *, cross=False, taper=.15):
    loop = BRepBuilderAPI_MakePolygon()
    for side, z in [(-.5, 0), (.5, 0), (.5-taper, height), (taper-.5, height)]:
        loop.Add(gp_Pnt(x+side if cross else x, y if cross else y+side, 2+z))
    loop.Close()
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(loop.Wire()).Face(),
                                gp_Vec(0,length,0) if cross else gp_Vec(length,0,0)).Shape()


def ribs(shape):
    body, geo = model(shape)
    return [f for f in recognize(body, geo) if f.kind == 'rib'], geo


def test_drafted_rib_and_tip():
    found, geo = ribs(fuse(box(0,0,0,30,25,2), web(4,10,20,4)))
    item, = found
    assert item.dimensions['thickness_mm'] == pytest.approx(.7)
    assert item.dimensions['height_mm'] == pytest.approx(4.)
    assert list(crest_patches(geo, set(item.face_ids)))


def test_intersection_is_two_continuous_ribs():
    found, _ = ribs(fuse(box(0,0,0,36,36,2), web(3,18,30,4), web(18,3,30,4,cross=True)))
    assert len(found) == 2
    assert all(len(item.face_ids) == 4 for item in found)


@pytest.mark.parametrize('taper', [0., .15])
def test_shell_and_full_width_partition_are_not_ribs(taper):
    shell = BRepAlgoAPI_Cut(box(0,0,0,36,30,12),box(2,2,2,32,26,11)).Shape()
    assert not ribs(shell)[0]
    divider = web(2,15,32,9,taper=taper)
    assert not ribs(fuse(shell, divider))[0]
    found, _ = ribs(fuse(shell, divider, web(6,9,21,4)))
    assert len(found) == 1
    assert found[0].dimensions['height_mm'] == pytest.approx(4.)


def test_half_tube_is_not_a_tapered_boss():
    outer = BRepPrimAPI_MakeCone(6, 5.8, 12).Shape()
    hole = BRepPrimAPI_MakeCone(3, 3.1, 12).Shape()
    tube = BRepAlgoAPI_Cut(outer, hole).Shape()
    assert any(f.kind == 'boss' for f in recognize(*model(tube), screening=True))
    opened = BRepAlgoAPI_Cut(tube, box(-8,-8,-2,16,8,16)).Shape()
    assert not any(f.kind == 'boss' for f in recognize(*model(opened), screening=True))
