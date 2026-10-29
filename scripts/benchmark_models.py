"""Deterministic synthetic import stress fixtures; no user geometry."""
from pathlib import Path


def make_single_body_step(path, columns=25, rows=15):
    """One solid with many cylindrical holes, for single-call granularity."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    from OCP.gp import gp_Pnt, gp_Ax2, gp_Dir
    from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
    from OCP.IFSelect import IFSelect_RetDone
    tools = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(tools)
    for x in range(columns):
        for y in range(rows):
            builder.Add(tools, BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(5 + x * 10, 5 + y * 10, -1), gp_Dir(0, 0, 1)), 2, 6).Shape())
    body = BRepAlgoAPI_Cut(BRepPrimAPI_MakeBox(columns * 10, rows * 10, 4).Shape(), tools).Shape()
    writer = STEPControl_Writer()
    writer.Transfer(body, STEPControl_AsIs)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if writer.Write(str(path)) != IFSelect_RetDone:
        raise RuntimeError("合成多孔单体 STEP 生成失败")
    return path


def make_stress_step(path, count=100):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Pnt, gp_Ax2, gp_Dir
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
    doc = TDocStd_Document(TCollection_ExtendedString("BinXCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    root = tool.NewShape()
    TDataStd_Name.Set_s(root, TCollection_ExtendedString("合成导入压力测试（非实际零件）", True))
    for index in range(count):
        x, y = (index % 10) * 58, (index // 10) * 38
        box = BRepPrimAPI_MakeBox(gp_Pnt(x, y, 0), 48, 28, 8 + index * 0.005).Shape()
        fillet = BRepFilletAPI_MakeFillet(box)
        edges = TopExp_Explorer(box, TopAbs_EDGE)
        while edges.More():
            fillet.Add(0.8, TopoDS.Edge_s(edges.Current()))
            edges.Next()
        fillet.Build()
        shape = fillet.Shape()
        for hx in (12, 34):
            hole = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x + hx, y + 14, -1), gp_Dir(0, 0, 1)), 3, 12).Shape()
            shape = BRepAlgoAPI_Cut(shape, hole).Shape()
        label = tool.AddShape(shape, False)
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(f"合成圆角带孔板 {index + 1:03}", True))
        tool.AddComponent(root, label, TopLoc_Location())
    tool.UpdateAssemblies()
    writer = STEPCAFControl_Writer()
    writer.Transfer(doc, STEPControl_AsIs)
    if writer.Write(str(path)) != IFSelect_RetDone:
        raise RuntimeError("测试 STEP 生成失败")
    return path
