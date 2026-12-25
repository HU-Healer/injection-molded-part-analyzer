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


def short_bank(*, left=True, right=True, wall=False):
    # Narrow landing beside an opening. Only the centre has material
    # beneath both flank samples. The tips have a 0.7 mm width.
    parts = [box(0, 0, 0, 20, 5.84, 2), web(7, 2.92, 1.6, 8)]
    if left:
        parts.append(web(7, .52, 1.6, 8))
    if right:
        parts.append(web(7, 5.32, 1.6, 8))
    if wall:
        parts.append(web(0, 5.32, 20, 8))
    return fuse(*parts)


@pytest.mark.parametrize('rotated', [False, True])
def test_short_bank_recovers_both_edge_ribs(rotated):
    shape = short_bank()
    if rotated:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.gp import gp_Ax1, gp_Dir, gp_Trsf
        transform = gp_Trsf()
        transform.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(1, 2, 3)), .7)
        shape = BRepBuilderAPI_Transform(shape, transform, True).Shape()
    found, geo = ribs(shape)
    assert len(found) == 3
    assert len({i for f in found for i in f.face_ids}) == 6
    for item in found:
        assert item.dimensions['height_mm'] == pytest.approx(8.)
        assert item.dimensions['thickness_mm'] == pytest.approx(.7)
        assert list(crest_patches(geo, set(item.face_ids)))


@pytest.mark.parametrize('wall', [False, True])
def test_unmatched_edge_and_parallel_shell_do_not_complete_a_bank(wall):
    found, _ = ribs(short_bank(right=False, wall=wall))
    assert len(found) == 1
    assert found[0].dimensions['center'][1] == pytest.approx(2.92)


def test_rounded_end_highlight_stays_between_the_side_faces():
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    from ima.cad.topology import bounds, explore

    fin = web(7, 3, 1.6, 8)
    blend = BRepFilletAPI_MakeFillet(fin)
    for raw in explore(fin, TopAbs_EDGE):
        x, _, z, xmax, _, _ = bounds(raw)
        if abs(x-7) < 1.e-5 and abs(xmax-x) < 1.e-5 and abs(z-10) < 1.e-5:
            blend.Add(.2, TopoDS.Edge_s(raw))
            break
    rounded = blend.Shape()
    found, geo = ribs(fuse(box(0, 0, 0, 20, 8, 2), rounded))
    item, = found
    patches = list(crest_patches(geo, set(item.face_ids)))
    assert len(patches) == 3  # tip, fillet and bounded end
    for patch in patches:
        x, y, z, xmax, ymax, zmax = bounds(patch)
        assert x >= 7-1.e-5 and xmax <= 8.6+1.e-5
        assert y >= 2.5-1.e-5 and ymax <= 3.5+1.e-5
        assert z >= 2-1.e-5 and zmax <= 10+1.e-5
