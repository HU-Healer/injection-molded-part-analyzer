"""Additional analytic input for grouped measurement/display acceptance."""
from pathlib import Path

from ima.examples_viewer import _write_named_step


def create_extended_input(directory):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    board = BRepPrimAPI_MakeBox(40, 30, 4).Shape()
    for x in (10, 30):
        drill = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, 10, -1), gp_Dir(0, 0, 1)), 3, 6).Shape()
        cut = BRepAlgoAPI_Cut(board, drill)
        if not cut.IsDone():
            raise RuntimeError('Synthetic board hole construction failed')
        board = cut.Shape()
    cylinder = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(65, 15, 0), gp_Dir(0, 0, 1)), 6, 18).Shape()
    return _write_named_step((('SYNTHETIC QA BOARD 40x30x4 TWO R3 HOLES', board),
                              ('SYNTHETIC QA CYLINDER R6 H18', cylinder)),
                             directory / 'synthetic-viewer-extended.step')
