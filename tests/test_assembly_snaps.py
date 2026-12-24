import math
import pytest
from OCP.gp import gp_Pnt, gp_Vec
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from ima.cad.topology import BodyGeometry, faces
from ima.features.assembly_snaps import inspect_snaps


def prism(points, offset, width):
    poly = BRepBuilderAPI_MakePolygon()
    for x,z in points:
        poly.Add(gp_Pnt(x,offset,z))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire()).Face()
    solid = BRepPrimAPI_MakePrism(face, gp_Vec(0,width,0)).Shape()
    return BodyGeometry(solid, faces(solid))


def pair(slope=0, gap=.1, y=1, land=0):
    tip = [(2,5+2*slope)]
    if land:
        tip.append((2,5+2*slope+land))
    hook = prism([(-1,0),(0,0),(0,5),*tip,(0,9),(-1,9)],0,6)
    seat = prism([(1,2),(4,2),(4,5+4*slope-gap),(1,5+slope-gap)],y,4)
    return {'a':hook, 'b':seat}


@pytest.mark.parametrize('slope,label', [(0,'疑似死扣'),(.5,'疑似活扣'),(.05,'待确认')])
@pytest.mark.parametrize('land',[0,.3])
def test_hook(slope,label,land):
    result, = inspect_snaps(pair(slope,land=land))
    assert result.depth == pytest.approx(1)
    assert result.width == pytest.approx(4)
    assert result.kind == label


def test_unpaired():
    assert not inspect_snaps({'a':pair()['a']})
    assert not inspect_snaps(pair(gap=2))
    assert not inspect_snaps(pair(y=7))
    assert not inspect_snaps(pair(gap=-.1))


def test_rotated_window_with_taper_and_reverse_order():
    from OCP.gp import gp_Ax1, gp_Dir, gp_Trsf
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    transform = gp_Trsf()
    transform.SetRotation(gp_Ax1(gp_Pnt(),gp_Dir(1,0,0)),.58)
    parts = {}
    for key, geo in [('window',prism([(1,2),(4,2),(3.9,4.9),(1,4.9)],1,4)),
                     ('hook',pair(land=.3)['a'])]:
        shape = BRepBuilderAPI_Transform(geo.shape,transform,True).Shape()
        parts[key] = BodyGeometry(shape,faces(shape))
    p, = inspect_snaps(parts)
    assert p.hook == 'hook' and p.kind == '疑似死扣'
    assert (p.depth,p.width,p.gap) == pytest.approx((1,4,.1))
    assert p.anchor == pytest.approx(gp_Pnt(1.5,3,4.95).Transformed(transform).Coord())
    from ima.cad.snap_section import profiles,local_solids
    from ima.cad.topology import volume
    solids,x,y,z,r = local_solids(parts,p)
    assert len(solids)==2 and all(volume(s)>0 for s in solids)
    assert abs(z[2]) == pytest.approx(abs(math.sin(.58)))
    hook, seat = profiles(parts,p)
    assert hook[0][:,0].max() == pytest.approx(.5)
    assert seat[0][:,0].min() == pytest.approx(-.5)
    assert seat[0][:,1].min() == pytest.approx(.05)


def test_step_pair_in_window(qt_app, tmp_path):
    from tests.cad_fixtures import compound, write_step
    from ima.cad.step_reader import read_step
    from ima.ui.main_window import MainWindow
    from ima.domain.models import Feature
    from PySide6.QtTest import QTest
    step = write_step(compound([p.shape for p in pair().values()]), tmp_path/'clips.step')
    document = read_step(step, preview=True)
    w = MainWindow(automated=True)
    try:
        w.set_document(document)
        w.viewport.scene.configure_section(enabled=True)
        w.viewport.bounding_box.configure(True, 'all')
        w.snap_button.click()
        for _ in range(200):
            QTest.qWait(20)
            if not w.runner.busy:
                break
        assert w.review.mode == 'snaps'
        assert not w.viewport.scene.section.enabled
        assert not w.viewport.bounding_box.enabled
        assert '1.0000' in w.review.snaps.values[0].text()
        assert '4.0000' in w.review.snaps.values[1].text()
        w.review.reset()
        w.set_step(4)
        assert w.step_buttons[5].isChecked()
        assert w.panels.currentIndex() == 4
        b = w.current_body
        b.features.append(Feature('boss:1', b.id, 'boss', [1]))
        w.review.open_mode('review')
        w.review.types['snap'].click()
        assert b.features[0].kind == 'boss' and b.features[0].state == 'candidate'
    finally:
        w.close()


def test_trial(qt_app):
    from ima.ui.snap_trial import SnapTrial
    from ima.calculations.snap import sizing
    assert sizing(None, 1, .5, .5)['length_min'] == pytest.approx((.5/.00335)**.5)
    assert sizing(10, 1, .6, .5)['outside']
    assert sizing(15, 2, .5, .5)['outside']
    assert sizing(20, 1, 1, 1)['required_percent'] == pytest.approx(100/268)
    dlg = SnapTrial(depth=.5)
    assert not dlg.inputs[2].text()
    for field, value in zip(dlg.inputs,['20','1','.5','.1']):
        field.setText(value)
    assert '超过许用' in dlg.result.text()
    dlg.inputs[0].clear()
    assert '至少' in dlg.result.text() and dlg.bar.isHidden()
    dlg.inputs[3].setText('nan')
    assert '正数' in dlg.result.text()
    dlg.close()


def test_local_section_meter():
    from ima.cad.snap_section import local_solids
    from ima.cad.snap_meter import contours, measure
    parts = pair()
    snap, = inspect_snaps(parts)
    narrow = local_solids(parts,snap)
    wide = local_solids(parts,snap,3)
    assert wide[-1] == pytest.approx(3*narrow[-1])
    clipped = next(e for e in contours(narrow,snap.anchor) if e[2])
    with pytest.raises(ValueError,match='截断'):
        measure('长度',clipped)
    edges = list(contours(wide,snap.anchor))
    def vertical(x):
        return next(e for e in edges if all(abs(p[0]-x)<1e-6 for p in e[1]))
    back,front = vertical(-1),vertical(0)
    assert '9.0000 mm' in measure('长度',back)[0]
    assert '1.0000 mm' in measure('厚度',back,front)[0]
    flat = next(e for e in edges if all(abs(p[2]-5)<1e-6 for p in e[1]))
    assert '90.0000°' in measure('角度',back,flat)[0]
    with pytest.raises(ValueError,match='同一零件'):
        measure('厚度',front,vertical(1))


@pytest.mark.parametrize("offset, expected", [(1, (-1, -1)), (-.25, (.25, .75))])
def test_width_section(offset, expected):
    from ima.cad.snap_width import width_section
    parts = pair()
    seat_width = 4 if offset == 1 else 7
    parts["b"] = prism([(1,2),(4,2),(4,4.9),(1,4.9)], offset, seat_width)
    snap, = inspect_snaps(parts)
    hook, seat, sides = width_section(parts, snap)
    assert (hook, seat) == pytest.approx((6, seat_width))
    assert tuple(value for value, _ in sides) == pytest.approx(expected)


@pytest.mark.parametrize("angle", [0., .71, 1.57])
def test_latch_long_side_faces(angle):
    from types import SimpleNamespace
    from OCP.gp import gp_Ax1, gp_Dir, gp_Trsf
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from ima.ui.snap_focus import SnapFocus
    # A long narrow rail should keep both flanks even when mounted obliquely.
    move = gp_Trsf()
    move.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(1,0,0)), angle)
    def rail(width):
        raw = prism([(0,-11),(1,-11),(1,1),(0,1)],-width/2,width)
        shape = BRepBuilderAPI_Transform(raw.shape, move, True).Shape()
        return BodyGeometry(shape, faces(shape))
    pair_info = SimpleNamespace(anchor=(0,0,0), depth_axis=(1.,0.,0.), width=4.,
                                depth=.7, seat='seat',
                                normal=gp_Dir(0,0,1).Transformed(move).Coord())
    doc = SimpleNamespace(geometries={'seat': rail(8.), 'wall': rail(60.)})
    focus = SimpleNamespace(v=SimpleNamespace(document=doc), adjacency={})
    assert len(SnapFocus.local_faces(focus, 'seat', [1], pair_info)) == 6
    assert SnapFocus.local_faces(focus, 'wall', [1], pair_info) == {1}

@pytest.mark.parametrize('slope, clearance', [(0, .1), (.5, .1), (0, 0)])
def test_dimension_endpoints(slope, clearance):
    import numpy as np
    from ima.ui.snap_dimensions import endpoints
    parts = pair(slope, clearance)
    snap, = inspect_snaps(parts)
    (tip, lip), (hook, seat) = endpoints(snap, parts)
    assert (tip-lip) @ snap.depth_axis == pytest.approx(snap.depth)
    assert np.linalg.norm(seat-hook) == pytest.approx(snap.gap)
    assert (tip-hook) @ snap.normal == pytest.approx(0)
    assert (lip-seat) @ snap.normal == pytest.approx(0)
