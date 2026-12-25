"""Public, generated STEP specimens. No external CAD inputs."""
from math import cos, sin, pi
from pathlib import Path

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from ima.cad.step_reader import read_step
from ima.features.assembly_snaps import inspect_snaps
from tests.cad_fixtures import compound, write_step
from tests.test_assembly_snaps import pair, prism


def box(x,y,z,dx,dy,dz):
    return BRepPrimAPI_MakeBox(gp_Pnt(x,y,z),dx,dy,dz).Shape()


def collar(x,y):
    axis = gp_Ax2(gp_Pnt(x,y,1),gp_Dir(0,0,1))
    return BRepAlgoAPI_Cut(BRepPrimAPI_MakeCylinder(axis,4,21).Shape(),
                           BRepPrimAPI_MakeCylinder(axis,2,21).Shape()).Shape()


def housing():
    tray = BRepAlgoAPI_Cut(box(-33,-26,0,66,52,30),box(-30,-23,3,60,46,31)).Shape()
    for x in (-23,23):
        for y in (-16,16):
            tray = BRepAlgoAPI_Fuse(tray,collar(x,y)).Shape()
    for x in (-16,15):
        tray = BRepAlgoAPI_Fuse(tray,box(x,-24,1,1.5,48,18)).Shape()
    return tray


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



def faulted_shell():
    """A solid with a self-intersection near the rim, away from z=15."""
    section = [(-32,0), (32,0), (32,30), (27,24), (32.2,23), (29,27),
               (29,3), (-29,3), (-29,30), (-32,30)]
    return prism(section, -24, 48).shape


def generate():
    from OCP.gp import gp_Pln
    from ima.cad.section_measure import contours
    from ima.cad.section_cap import closed_cap
    from ima.cad.topology import area

    out = Path('artifacts/fixtures')
    out.mkdir(parents=True, exist_ok=True)
    for name, shape in [('shell',housing()), ('faulted',faulted_shell()), ('ring',clips())]:
        path = write_step(shape, out/(name+'.step'))
        doc = read_step(path, preview=True)
        bodies = doc.project.bodies
        print('Fixture', name, [(b.kind,b.valid,b.face_count) for b in bodies][:3], len(bodies))
        if name == 'faulted':
            b, = bodies
            assert b.kind == 'solid' and not b.valid
            plane = gp_Pln(gp_Pnt(0,0,15),gp_Dir(0,0,-1))
            cap = closed_cap(contours(doc.geometries[b.id].shape,plane),plane)
            assert cap is not None and abs(area(cap)-288.) < 1e-5
        elif name == 'shell':
            assert len(bodies) == 1 and bodies[0].valid
        elif name == 'ring':
            groups = inspect_snaps(doc.geometries)
            print('Ring count',len(groups))
            assert len(groups) == 10
            for p in groups:
                assert abs(p.gap-.1) < 1.e-5 and abs(p.depth-1) < 1.e-5 and abs(p.width-4) < 1.e-5


if __name__ == '__main__':
    generate()
