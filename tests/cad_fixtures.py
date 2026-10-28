"""Analytical, synthetic shapes only. Never uses user's real part files."""
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRep import BRep_Builder
from OCP.TopoDS import TopoDS_Compound
from OCP.gp import gp_Pnt
from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
from OCP.IFSelect import IFSelect_RetDone


def plate(x=0, y=0, z=0, thickness=2):
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), 20, 10, thickness).Shape()


def tube():
    return BRepAlgoAPI_Cut(BRepPrimAPI_MakeCylinder(6, 12).Shape(), BRepPrimAPI_MakeCylinder(4, 12).Shape()).Shape()


def compound(shapes):
    result = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(result)
    for shape in shapes:
        builder.Add(result, shape)
    return result


def write_step(shape, path):
    writer = STEPControl_Writer()
    assert writer.Transfer(shape, STEPControl_AsIs) == IFSelect_RetDone
    assert writer.Write(str(path)) == IFSelect_RetDone
    return path
