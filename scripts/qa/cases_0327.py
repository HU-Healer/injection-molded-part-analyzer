"""Public, generated STEP specimens. No external CAD inputs."""
from math import cos, sin, pi
from pathlib import Path

from OCP.BRep import BRep_Builder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.TopoDS import TopoDS_Shell, TopoDS_Solid
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from ima.cad.topology import bounds, faces
from ima.cad.step_reader import read_step
from ima.features.assembly_snaps import inspect_snaps
from tests.cad_fixtures import compound, write_step
from tests.test_assembly_snaps import pair


def box(x,y,z,dx,dy,dz):
    return BRepPrimAPI_MakeBox(gp_Pnt(x,y,z),dx,dy,dz).Shape()


def collar(x,y):
    axis = gp_Ax2(gp_Pnt(x,y,1),gp_Dir(0,0,1))
    return BRepAlgoAPI_Cut(BRepPrimAPI_MakeCylinder(axis,4,21).Shape(),
                           BRepPrimAPI_MakeCylinder(axis,2,21).Shape()).Shape()


def without_top(solid):
    b = BRep_Builder()
    shell = TopoDS_Shell()
    b.MakeShell(shell)
    for face in faces(solid):
        if bounds(face)[2] < 29.99:
            b.Add(shell,face)
    result = TopoDS_Solid()
    b.MakeSolid(result)
    b.Add(result,shell)
    return result


def housing():
    tray = BRepAlgoAPI_Cut(box(-33,-26,0,66,52,30),box(-30,-23,3,60,46,31)).Shape()
    for x in (-23,23):
        for y in (-16,16):
            tray = BRepAlgoAPI_Fuse(tray,collar(x,y)).Shape()
    for x in (-16,15):
        tray = BRepAlgoAPI_Fuse(tray,box(x,-24,1,1.5,48,18)).Shape()
    return without_top(tray)


def clips():
    shapes=[]
    for i in range(10):
        t=2*pi*(i+.5)/10
        for geo in pair().values():
            tr=gp_Trsf()
            tr.SetRotation(gp_Ax1(gp_Pnt(),gp_Dir(0,0,1)),t+pi/2)
            tr.SetTranslationPart(gp_Vec(-30*sin(t)+3*cos(t),30*cos(t)+3*sin(t),0))
            shapes.append(BRepBuilderAPI_Transform(geo.shape,tr,True).Shape())
    return compound(shapes)


def generate():
    directory=Path('artifacts/fixtures')
    directory.mkdir(parents=True,exist_ok=True)
    for name,shape in [('shell',housing()),('ring',clips())]:
        path=write_step(shape,directory/(name+'.step'))
        doc=read_step(path,preview=True)
        print('Fixture',name,[(b.kind,b.valid,b.face_count) for b in doc.project.bodies][:3],len(doc.project.bodies))
        if name=='ring':
            groups=inspect_snaps(doc.geometries)
            print('Ring count',len(groups))
            assert len(groups)==10


if __name__=='__main__':
    generate()
