"""Synthetic STEP fixtures for the view services; no private input is read."""
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Plane

from ima.cad.step_reader import read_step
from ima.cad.topology import bounds
from tests.cad_fixtures import compound, write_step


def parsed_document(tmp_path, *shapes):
    shape = shapes[0] if len(shapes) == 1 else compound(shapes)
    return read_step(write_step(shape, tmp_path / "synthetic-view.step"))


def plane_face(geometry, axis, coordinate):
    for index, face in enumerate(geometry.faces, 1):
        box = bounds(face)
        if (BRepAdaptor_Surface(face).GetType() == GeomAbs_Plane
                and abs(box[axis] - coordinate) < 1e-6
                and abs(box[axis + 3] - coordinate) < 1e-6):
            return index
    raise AssertionError("Synthetic fixture does not contain the expected plane")


def bezier_face():
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.Geom import Geom_BezierSurface
    from OCP.TColgp import TColgp_Array2OfPnt
    from OCP.gp import gp_Pnt
    poles = TColgp_Array2OfPnt(1, 3, 1, 3)
    for i in range(1, 4):
        for j in range(1, 4):
            poles.SetValue(i, j, gp_Pnt((i - 1) * 5, (j - 1) * 5,
                                      3 if (i, j) == (2, 2) else 0))
    return BRepBuilderAPI_MakeFace(Geom_BezierSurface(poles), 1e-7).Face()
