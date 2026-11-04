"""Public, generated curved-panel/holes assembly for repeatable performance QA.

All dimensions and control points originate here. No user geometry is used.
The panel has 96 trimmed patches on one fifth-degree Bezier surface, written
to STEP as native CAD. Runtime import never sews or changes user geometry.
"""
import math
from pathlib import Path

from ima.examples_viewer import _write_named_step


def create_performance_input(directory):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Sewing
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.Geom import Geom_BezierSurface
    from OCP.TColgp import TColgp_Array2OfPnt
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    poles = TColgp_Array2OfPnt(1, 6, 1, 6)
    for i in range(6):
        for j in range(6):
            height = 30 + 4 * math.sin(i * .9) * math.cos(j * .7) + .07 * (i - j) ** 2
            poles.SetValue(i + 1, j + 1, gp_Pnt(i * 24, j * 16, height))
    surface = Geom_BezierSurface(poles)
    sewing = BRepBuilderAPI_Sewing(1e-7)
    for i in range(12):
        for j in range(8):
            sewing.Add(BRepBuilderAPI_MakeFace(surface, i / 12, (i + 1) / 12,
                                              j / 8, (j + 1) / 8, 1e-7).Face())
    sewing.Perform()
    panel = sewing.SewedShape()
    if panel.IsNull():
        raise RuntimeError('Synthetic curved panel construction failed')
    board = BRepPrimAPI_MakeBox(60, 40, 4).Shape()
    for x in (12, 30, 48):
        for y in (12, 28):
            drill = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, -1), gp_Dir(0, 0, 1)), 3, 6).Shape()
            cut = BRepAlgoAPI_Cut(board, drill)
            if not cut.IsDone():
                raise RuntimeError('Synthetic hole construction failed')
            board = cut.Shape()
    cylinder = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(80, 20, 0), gp_Dir(0, 0, 1)), 6, 18).Shape()
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    return _write_named_step((('SYNTHETIC PERFORMANCE CURVED PANEL 96 PATCHES', panel),
        ('SYNTHETIC PERFORMANCE BOARD SIX R3 HOLES', board),
        ('SYNTHETIC PERFORMANCE CYLINDER R6 H18', cylinder)), directory / 'synthetic-performance.step')
