"""Width section through the middle of the engagement, in assembly mm."""
import numpy as np
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.GeomAbs import GeomAbs_Line
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pln, gp_Pnt, gp_Dir
from .topology import explore


def width_section(parts, pair):
    x = np.array(pair.depth_axis)
    z = np.cross(x, pair.normal)
    z /= np.linalg.norm(z)
    origin = np.array(pair.anchor)
    plane = gp_Pln(gp_Pnt(*origin), gp_Dir(*x))
    limits = []
    for body, index in ((pair.hook, pair.hook_faces[0]), (pair.seat, pair.seat_face)):
        section = BRepAlgoAPI_Section(parts[body].face(index), plane, False)
        section.SetNonDestructive(True)
        section.Build()
        if not section.IsDone():
            return
        segments = []
        for raw in explore(section.Shape(), TopAbs_EDGE):
            curve = BRepAdaptor_Curve(TopoDS.Edge_s(raw))
            if curve.GetType() != GeomAbs_Line:
                continue
            a, b = sorted((np.array(curve.Value(t).Coord())-origin)@z
                          for t in (curve.FirstParameter(), curve.LastParameter()))
            if a < 0 < b:
                segments.append((a, b))
        if len(segments) != 1:
            return
        limits.append(segments[0])
    (a, b), (left, right) = limits
    return b-a, right-left, ((a-left, origin+z*(a+left)/2),
                             (right-b, origin+z*(right+b)/2))
