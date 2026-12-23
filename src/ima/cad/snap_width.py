"""Width section through the middle of the engagement, in assembly mm."""
import numpy as np
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.GeomAbs import GeomAbs_Line, GeomAbs_BSplineCurve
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
            first, last = curve.FirstParameter(), curve.LastParameter()
            points = sorted((np.array(curve.Value(t).Coord()) for t in (first, last)),
                            key=lambda pt: pt@z)
            if curve.GetType() == GeomAbs_BSplineCurve:
                # Imported planes may intersect in a straight spline. Accept only
                # collinear, monotonically ordered control points within the trim.
                spline = curve.BSpline().Copy()
                spline.Segment(first, last)
                poles = np.array([spline.Pole(i+1).Coord() for i in range(spline.NbPoles())])
                offsets = poles - points[0]
                if np.max(np.linalg.norm(np.cross(offsets, z), axis=1)) > 1e-5:
                    return
                steps = np.diff(offsets @ z)
                if steps.min() < -1e-6 and steps.max() > 1e-6:
                    return
            elif curve.GetType() != GeomAbs_Line:
                return
            a, b = ((pt-origin)@z for pt in points)
            if a < 0 < b:
                segments.append(((a, b), points))
        if len(segments) != 1:
            return
        limits.append(segments[0])
    ((a, b), hook), ((left, right), seat) = limits
    return b-a, right-left, ((a-left, (hook[0], seat[0])),
                             (right-b, (hook[1], seat[1])))
