"""One-off cloud diagnostics with public synthetic geometry only."""
from cases_0327 import *
from OCP.gp import gp_Pln
from tests.test_assembly_snaps import prism
from ima.cad.section_measure import contours
from ima.cad.section_cap import closed_cap
from ima.cad.topology import area
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeEdge
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.gp import gp_Circ
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.TopoDS import TopoDS
import re

directory=Path('artifacts/fixtures')
directory.mkdir(parents=True,exist_ok=True)
def bad_tube(offset,radius=3):
    a=gp_Ax2(gp_Pnt(0,0,0),gp_Dir(0,0,1))
    def loop(x,r):
        c=gp_Circ(gp_Ax2(gp_Pnt(x,0,0),gp_Dir(0,0,1)),r)
        return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(c).Edge()).Wire()
    f=BRepBuilderAPI_MakeFace(loop(0,12))
    for d in (-offset,offset):
        f.Add(TopoDS.Wire_s(loop(d,radius).Reversed()))
    return BRepPrimAPI_MakePrism(f.Face(),gp_Vec(0,0,20)).Shape()

def inspect_case(name,shape):
    try:
        path=write_step(shape,directory/(name+'.step'))
        doc=read_step(path,preview=True)
        print('DIAG',name,'pre',BRepCheck_Analyzer(shape).IsValid(),'post',[(b.kind,b.valid,b.face_count) for b in doc.project.bodies])
        for b in doc.project.bodies:
            if b.kind=='solid' and not b.valid:
                pln=gp_Pln(gp_Pnt(0,0,10),gp_Dir(0,0,-1))
                fil=closed_cap(contours(doc.geometries[b.id].shape,pln),pln)
                print('DIAG',name,'area',area(fil) if fil else 0)
    except Exception as e:
        print('DIAG failed',name,e)
for i in (0.1,1.0,2.99,3.0,9.,10.,14.):
    inspect_case('bores'+str(i),bad_tube(i))
for i in range(3):
    cross=[(-32,0),(32,0),(32,30),(27,24),(32.2,23-i), (29,27),(29,3),(-29,3),(-29,30),(-32,30)]
    inspect_case('cross'+str(i),prism(cross,0,35).shape)
s=write_step(housing(),directory/'synthetic.step').read_text('ascii')
print('DATA',re.findall(r'#[0-9]+ = PLANE[^;]+;',s)[:3])
print('DATA',re.findall(r'#[0-9]+ = CARTESIAN_POINT[^;]+;',s)[:6])
for token in ["ADVANCED_FACE", "FACE_BOUND","EDGE_CURVE","CLOSED_SHELL","AXIS2_PLACEMENT_3D"]:
    print('DATA',re.findall(r'#[0-9]+ = '+token+r'[^;]+;',s)[:1])

# Inspect exact OCCT initialization on a runner.
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from ima.ui.main_window import MainWindow
app=QApplication([])
w=MainWindow(automated=True)
w.resize(1012,710)
w.show()
QTest.qWait(1200)
doc=read_step(write_step(clips(),directory/'ring.step'),preview=True)
w.set_document(doc)
w.snap_button.click()
QTest.qWait(1800)
v=w.viewport
sn=w.review.snaps
print('DIAG startup',w.review.mode,len(sn.pairs))
pm=v.context.MainPrsMgr()
sm=v.viewer.StructureManager()
def report(tag):
    print('VIEW',tag, 'all',sm.NumberOfDisplayedStructures(),'shown',[i for i,a in enumerate(v.actors.values()) if v.context.IsDisplayed(a)],'0',[i for i,a in enumerate(v.actors.values()) if pm.IsDisplayed(a,0)],'1',[i for i,a in enumerate(v.actors.values()) if pm.IsDisplayed(a,1)],'selected',v.context.NbSelected(),'current',v.context.HasDetected())
    from PIL import ImageGrab
    d=Path('artifacts/windows')
    d.mkdir(parents=True,exist_ok=True)
    px=w.mapToGlobal(w.rect().topLeft())
    im=ImageGrab.grab(bbox=(px.x(),px.y(),px.x()+w.width(),px.y()+w.height()))
    if tag in ('first','repeat','clearwire','remove','viewer'):
        im.save(d/(tag+'.png'))
for index in [7,9]:
    sn.activate(index)
    QTest.qWait(600)
    report('focus'+str(index))
    sn.section(index)
    QTest.qWait(1500)
    v._last=(450,450)
    v._navigate(v._orbit_snap,571,516)
    QTest.qWait(300)
    report('first' if index==7 else 'repeat')
    if index==7:
        sn.back()
        QTest.qWait(200)
        sn.back()
        QTest.qWait(200)
        v.context.MoveTo(455,361,v.view,True)
        QTest.qWait(100)
for a in v.actors.values():
    pm.Erase(a,0)
v.view.Redraw()
QTest.qWait(200)
report('clearwire')
for a in v.actors.values():
    v.context.Remove(a,False)
v.view.Redraw()
QTest.qWait(200)
report('remove')
w.close()
