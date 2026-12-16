"""Explicitly synthetic teaching geometry; never loaded as a real user's part."""
from pathlib import Path


def create_demo(path, *, shell_only=False):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Pnt, gp_Ax2, gp_Dir, gp_Pln
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.TopLoc import TopLoc_Location
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.IFSelect import IFSelect_RetDone
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    outer = BRepPrimAPI_MakeBox(80, 50, 20).Shape()
    cavity = BRepPrimAPI_MakeBox(gp_Pnt(2, 2, 2), 76, 46, 20).Shape()
    shell = BRepAlgoAPI_Cut(outer, cavity).Shape()
    for x, y in ((10, 10), (70, 10), (10, 40), (70, 40)):
        axis = gp_Ax2(gp_Pnt(x, y, 1.5), gp_Dir(0, 0, 1))
        post = BRepAlgoAPI_Cut(BRepPrimAPI_MakeCylinder(axis, 4.5, 12.5).Shape(), BRepPrimAPI_MakeCylinder(axis, 2.5, 12.5).Shape()).Shape()
        shell = BRepAlgoAPI_Fuse(shell, post).Shape()
    for x in (30, 50):
        rib = BRepPrimAPI_MakeBox(gp_Pnt(x, 1.5, 1.5), 1.2, 47, 10.5).Shape()
        shell = BRepAlgoAPI_Fuse(shell, rib).Shape()
    cover = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 28), 80, 50, 2).Shape()
    plane = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, -3), gp_Dir(0, 0, 1)), -5, 85, -5, 55).Shape()
    doc = TDocStd_Document(TCollection_ExtendedString("BinXCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    root = tool.NewShape()
    TDataStd_Name.Set_s(root, TCollection_ExtendedString("合成教学装配 / Synthetic example", True))
    parts = [("壳体（合成教学样件）", shell)]
    if not shell_only:
        parts.extend([("盖板（合成教学样件）", cover), ("参考平面（无物理厚度）", plane)])
    for name, shape in parts:
        part = tool.AddShape(shape, False)
        TDataStd_Name.Set_s(part, TCollection_ExtendedString(name, True))
        component = tool.AddComponent(root, part, TopLoc_Location())
        TDataStd_Name.Set_s(component, TCollection_ExtendedString(name, True))
    tool.UpdateAssemblies()
    writer = STEPCAFControl_Writer()
    writer.Transfer(doc, STEPControl_AsIs)
    if writer.Write(str(path)) != IFSelect_RetDone:
        raise ValueError("合成教学样件生成失败")
    return path
