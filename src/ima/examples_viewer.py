"""Analytic synthetic geometry shipped for viewer QA in source and frozen apps.

These shapes are verification inputs, not design guidance or material examples.
They are generated only into the caller's explicit output directory.
"""
import json
from pathlib import Path


def _write_named_step(parts, path):
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.TopLoc import TopLoc_Location
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.IFSelect import IFSelect_RetDone

    document = TDocStd_Document(TCollection_ExtendedString('BinXCAF'))
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    root = shapes.NewShape()
    TDataStd_Name.Set_s(root, TCollection_ExtendedString('SYNTHETIC VIEWER QA'))
    for name, shape in parts:
        part = shapes.AddShape(shape, False)
        TDataStd_Name.Set_s(part, TCollection_ExtendedString(name))
        component = shapes.AddComponent(root, part, TopLoc_Location())
        TDataStd_Name.Set_s(component, TCollection_ExtendedString(name))
    shapes.UpdateAssemblies()
    writer = STEPCAFControl_Writer()
    writer.Transfer(document, STEPControl_AsIs)
    if writer.Write(str(path)) != IFSelect_RetDone:
        raise RuntimeError('Failed to write synthetic viewer QA STEP')
    return path


def create_synthetic_inputs(directory):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Pnt, gp_Ax2, gp_Dir, gp_Pln

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    box = BRepPrimAPI_MakeBox(40, 30, 4).Shape()
    cylinder = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(65, 15, 0), gp_Dir(0, 0, 1)), 6, 18).Shape()
    surface = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 52, 0), gp_Dir(0, 0, 1)), 0, 30, 0, 20).Shape()
    inputs = {
        'assembly': directory / 'synthetic-viewer-assembly.step',
        'single': directory / 'synthetic-viewer-single-box.step',
        'manifest': directory / 'synthetic-viewer-inputs.json',
    }
    _write_named_step((('SYNTHETIC QA BOX 40x30x4', box),
                       ('SYNTHETIC QA CYLINDER R6 H18', cylinder),
                       ('SYNTHETIC QA OPEN PLANE 30x20', surface)), inputs['assembly'])
    _write_named_step((('SYNTHETIC QA SINGLE BOX 40x30x4', box),), inputs['single'])
    manifest = {
        'synthetic': True, 'units': 'mm',
        'purpose': 'Analytic viewer QA only; no private part or material recommendation.',
        'box': {'min_mm': [0, 0, 0], 'max_mm': [40, 30, 4], 'volume_mm3': 4800, 'area_mm2': 2960},
        'cylinder': {'axis_origin_mm': [65, 15, 0], 'axis': [0, 0, 1], 'radius_mm': 6, 'height_mm': 18},
        'open_plane': {'min_mm': [0, 52, 0], 'max_mm': [30, 72, 0], 'area_mm2': 600, 'volume_mm3': None},
        'density': None,
    }
    inputs['manifest'].write_text(json.dumps(manifest, ensure_ascii=True, indent=2), encoding='utf-8')
    return inputs
