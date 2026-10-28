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


def write_assembly(path):
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.TopLoc import TopLoc_Location
    from OCP.gp import gp_Trsf, gp_Vec
    doc = TDocStd_Document(TCollection_ExtendedString("BinXCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    root = tool.NewShape()
    part = tool.AddShape(plate(), False)
    TDataStd_Name.Set_s(part, TCollection_ExtendedString("plate"))
    for z in (0, 10):
        transform = gp_Trsf()
        transform.SetTranslation(gp_Vec(0, 0, z))
        tool.AddComponent(root, part, TopLoc_Location(transform))
    tool.UpdateAssemblies()
    writer = STEPCAFControl_Writer()
    writer.Transfer(doc, STEPControl_AsIs)
    assert writer.Write(str(path)) == IFSelect_RetDone
    return path
