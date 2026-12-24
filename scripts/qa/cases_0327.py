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



def damaged(path):
    # Use only generated STEP text. Removing the roof before writing causes
    # STEPControl to export a surface instead of a nominal solid.
    import re
    raw=path.read_text('ascii')
    pat=re.compile(r"CLOSED_SHELL\s*\(\s*'[^']*'\s*,\s*\(([^()]*)\)\s*\)",re.S)
    found=pat.search(raw)
    if found is None:
        print('No closed shell')
        return
    ids=re.findall(r'#\d+',found[1])
    out=path.with_name('faulted.step')
    print('Closed shell face count',len(ids))
    from ima.cad.section_measure import contours
    from ima.cad.section_cap import closed_cap
    from ima.cad.topology import area
    from OCP.gp import gp_Pln
    plane=gp_Pln(gp_Pnt(0,0,15),gp_Dir(0,0,-1))
    best=0
    keep=None
    for i,_ in enumerate(ids):
        candidate=raw[:found.start(1)]+','.join(ids[:i]+ids[i+1:])+raw[found.end(1):]
        out.write_text(candidate,'ascii')
        try:
            doc=read_step(out,preview=True)
            solid=next((b for b in doc.project.bodies if b.kind=='solid' and not b.valid),None)
            if not solid:
                if i<4: print('Not a failed solid:', [(b.kind,b.valid) for b in doc.project.bodies])
                continue
            section=contours(doc.geometries[solid.id].shape,plane)
            cap=closed_cap(section,plane)
            size=area(cap) if cap else 0
            print('Damaged tray',i,solid.kind,solid.valid,len(faces(cap)) if cap else 0,size)
            if size>best:
                best=size
                keep=candidate
            if size>800: break
        except Exception as e:
            print('Case',i,str(e)[:90])
    if keep:
        out.write_text(keep,'ascii')
        print('Ready faulted',best)
    else:
        print('No usable invalid shape')
        out.unlink(missing_ok=True)


def generate():
    directory=Path('artifacts/fixtures')
    directory.mkdir(parents=True,exist_ok=True)
    for name,shape in [('shell',housing()),('ring',clips())]:
        path=write_step(shape,directory/(name+'.step'))
        doc=read_step(path,preview=True)
        print('Fixture',name,[(b.kind,b.valid,b.face_count) for b in doc.project.bodies][:3],len(doc.project.bodies))
        if name=='shell': damaged(path)
        if name=='ring':
            groups=inspect_snaps(doc.geometries)
            print('Ring count',len(groups))
            assert len(groups)==10


if __name__=='__main__':
    generate()
