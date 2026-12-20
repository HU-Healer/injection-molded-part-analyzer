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
        w.snap_button.click()
        for _ in range(200):
            QTest.qWait(20)
            if not w.runner.busy:
                break
        assert w.review.mode == 'snaps'
        assert '1.0000' in w.review.snaps.values[0].text()
        assert '4.0000' in w.review.snaps.values[1].text()
        w.review.reset()
        b = w.current_body
        b.features.append(Feature('boss:1', b.id, 'boss', [1]))
        w.review.open_mode('review')
        w.review.types['snap'].click()
        assert b.features[0].kind == 'boss' and b.features[0].state == 'candidate'
    finally:
        w.close()
