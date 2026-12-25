"""Conservative broad phase for self-intersection of planar section wires.

Only use this on temporary plane sections. The face handed to the renderer,
including all its pcurves and holes, is always the original face.
"""
import math

import numpy as np
from OCP.Bnd import Bnd_Box2d
from OCP.BndLib import BndLib_Add2dCurve
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d, BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeVertex
from OCP.BRepCheck import (BRepCheck_Analyzer, BRepCheck_Edge,
                           BRepCheck_NoError, BRepCheck_Wire)
from OCP.BRepLib import BRepLib
from OCP.Geom import Geom_Plane
from OCP.GeomAbs import (GeomAbs_BSplineCurve, GeomAbs_Circle, GeomAbs_Ellipse,
                         GeomAbs_Hyperbola, GeomAbs_Line, GeomAbs_Parabola, GeomAbs_Plane)
from OCP.Precision import Precision
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FORWARD, TopAbs_VERTEX, TopAbs_WIRE
from OCP.TopExp import TopExp
from OCP.TopoDS import TopoDS, TopoDS_Edge, TopoDS_Face, TopoDS_Wire

from .topology import explore

# Performance thresholds only. Any uncertainty returns to the native analyzer.
_DENSE = 128
_BLOCK = 16
_MAX_BOXES = 16000
_ANALYTIC = (GeomAbs_Line, GeomAbs_Circle, GeomAbs_Ellipse, GeomAbs_Parabola, GeomAbs_Hyperbola)


def _linear_spans(edge, curve):
    """Read all the knots of a trimmed, non-rational degree-one pcurve."""
    space = BRepAdaptor_Curve(edge)
    if (space.GetType() != GeomAbs_BSplineCurve or not BRep_Tool.SameParameter_s(edge)
            or not BRep_Tool.SameRange_s(edge)):
        return None
    for c in (curve, space):
        if c.Degree() != 1 or c.IsPeriodic() or c.IsRational():
            return None
    a, b = curve.FirstParameter(), curve.LastParameter()
    if (a, b) != (space.FirstParameter(), space.LastParameter()):
        return None
    spline = curve.BSpline().Copy()
    if a < spline.FirstParameter() or b > spline.LastParameter() or a >= b:
        return None
    spline.Segment(a, b)
    if (spline.FirstParameter(), spline.LastParameter()) != (a, b):
        return None
    points = np.array([point.Coord() for point in spline.Poles()])
    if len(points) != spline.NbKnots() or not np.isfinite(points).all():
        return None
    return spline, points


def _part(edge, low, high):
    """Exact parameter restriction for the candidate test, preserving shared ends."""
    curve = BRepAdaptor_Curve(edge)
    spline = curve.BSpline().Copy()
    spline.Segment(low, high)
    if (spline.FirstParameter(), spline.LastParameter()) != (low, high):
        raise ValueError('截线参数范围变化')
    start = (TopExp.FirstVertex_s(edge) if low == curve.FirstParameter()
             else BRepBuilderAPI_MakeVertex(spline.Value(low)).Vertex())
    end = (TopExp.LastVertex_s(edge) if high == curve.LastParameter()
           else BRepBuilderAPI_MakeVertex(spline.Value(high)).Vertex())
    maker = BRepBuilderAPI_MakeEdge(spline, start, end, low, high)
    if not maker.IsDone():
        raise ValueError('截线分段失败')
    return maker.Edge().Oriented(edge.Orientation())


def _retained(points, offset, boxes, pad):
    """Prove absence of contacts. Always retain ends and uncertain blocks."""
    delta = np.diff(points, axis=0)
    # Monotonicity over the entire curve rules out self-contact, including
    # distant spans within the same curve's tolerance band. Other edges and
    # both end blocks remain subject to the full padded test.
    eps = Precision.Confusion_s()
    monotone = ((delta > eps).all(axis=0) | (delta < -eps).all(axis=0)).any()
    count = (len(delta) + _BLOCK - 1) // _BLOCK
    keep = np.ones(count, dtype=bool)
    left, bottom, right, top = boxes.T
    if monotone:
        own = boxes[offset:offset+count]
        xmin, ymin = own[:, :2].min(axis=0) - pad
        xmax, ymax = own[:, 2:].max(axis=0) + pad
        other = (left <= xmax) & (bottom <= ymax) & (right >= xmin) & (top >= ymin)
        other[offset:offset+count] = False
        left, bottom, right, top = boxes[other].T
        # Batch disjointness checks, bounded even for long contours.
        step = max(1, 131072 // max(1, len(left)))
        for i in range(1, count - 1, step):
            end = min(i + step, count - 1)
            x, y, r, t = own[i:end].T[:, :, None]
            keep[i:end] = ((left <= r + pad) & (bottom <= t + pad)
                           & (right >= x - pad) & (top >= y - pad)).any(axis=1)
    else:
        _check_triples(delta, boxes, offset, pad, keep)
    # Adjacent surviving spans form one native curve, including interior knots.
    ends = np.flatnonzero(np.diff(np.r_[False, keep, False]))
    for a, b in ends.reshape(-1, 2):
        yield int(a) * _BLOCK, min(int(b) * _BLOCK, len(delta))


def _check_triples(delta, boxes, offset, pad, keep):
    left, bottom, right, top = boxes.T
    for i in range(1, len(keep) - 1):
        # A continuous piecewise-linear chain strictly increasing/decreasing
        # on one axis cannot cross itself or either neighbour in this triple.
        triple = delta[(i-1)*_BLOCK:(i+2)*_BLOCK]
        if not ((triple > Precision.Confusion_s()).all(axis=0)
                | (triple < -Precision.Confusion_s()).all(axis=0)).any():
            continue
        # Include non-neighbouring portions of this very edge in the search.
        k = offset + i
        x, y, r, t = boxes[k]
        possible = ((left <= r + pad) & (bottom <= t + pad)
                    & (right >= x - pad) & (top >= y - pad))
        possible[k-1:k+2] = False
        keep[i] = possible.any()


def _candidates(edges, face):
    boxes, active = [], {}
    for i, edge in enumerate(edges):
        curve = BRepAdaptor_Curve2d(edge, face)
        kind = curve.GetType()
        if kind == GeomAbs_BSplineCurve and curve.NbPoles() > _DENSE:
            if curve.NbPoles() > _BLOCK * _MAX_BOXES:
                return None
            part = _linear_spans(edge, curve)
            if part is None:
                return None
            spline, points = part
            active[i] = (spline, points, len(boxes))
            # Group spans with both endpoints included, also at block joins.
            starts = np.arange(0, len(points)-1, _BLOCK)
            lo = np.minimum.reduceat(np.minimum(points[:-1], points[1:]), starts)
            hi = np.maximum.reduceat(np.maximum(points[:-1], points[1:]), starts)
            boxes.extend(np.column_stack((lo, hi)))
        elif kind in _ANALYTIC or kind == GeomAbs_BSplineCurve:
            # OCCT uses analytic bounds or the spline's control hull.
            box = Bnd_Box2d()
            BndLib_Add2dCurve.Add_s(curve, curve.FirstParameter(), curve.LastParameter(),
                                    Precision.Confusion_s(), box)
            boxes.append(box.Get())
        else:
            return None
        if len(boxes) > _MAX_BOXES:
            return None
    if not active:
        return None
    boxes = np.asfortranarray(boxes)
    if not np.isfinite(boxes).all():
        return None
    # Sewn vertices can have much larger tolerances than their incident edges.
    vertex_tol = max(BRep_Tool.Tolerance_s(TopoDS.Vertex_s(v))
                     for edge in edges for v in explore(edge, TopAbs_VERTEX))
    pad = max(Precision.Confusion_s(), float(np.abs(boxes).max()) * 1e-13,
              max(BRep_Tool.Tolerance_s(e) for e in edges) + vertex_tol, 2 * vertex_tol)
    builder, candidates = BRep_Builder(), TopoDS_Wire()
    builder.MakeWire(candidates)
    for i, edge in enumerate(edges):
        if i not in active:
            builder.Add(candidates, edge)
            continue
        spline, points, offset = active[i]
        for first, last in _retained(points, offset, boxes, pad):
            builder.Add(candidates, _part(edge, spline.Knot(first+1), spline.Knot(last+1)))
    return candidates


def _validation_copy(face):
    """Materialize OCCT's implicit projections once, only on a private copy."""
    if (face.Orientation() != TopAbs_FORWARD or not face.Location().IsIdentity()
            or not isinstance(BRep_Tool.Surface_s(face), Geom_Plane)):
        return face
    for raw in explore(face, TopAbs_EDGE):
        edge = TopoDS.Edge_s(raw)
        # Never replace explicit pcurves, seams or inconsistent parameters.
        if (not BRep_Tool.SameParameter_s(edge) or not BRep_Tool.SameRange_s(edge)
                or BRep_Tool.Degenerated_s(edge)
                or any(r.IsCurveOnSurface() for r in edge.TShape().Curves())):
            return face
    copy = TopoDS.Face_s(BRepBuilderAPI_Copy(face, True, False).Shape())
    copy = _separate_bounds(copy)
    for raw in explore(copy, TopAbs_EDGE):
        BRepLib.BuildPCurveForEdgeOnPlane_s(TopoDS.Edge_s(raw), copy)
    return copy


def _separate_bounds(face):
    """Choose UV axes only. Never prune a pair or transform a 3D curve."""
    wires = explore(face, TopAbs_WIRE)
    if len(wires) < 2:
        return face
    dense = []
    for i, wire in enumerate(wires):
        for raw in explore(wire, TopAbs_EDGE):
            edge = TopoDS.Edge_s(raw)
            c = BRepAdaptor_Curve(edge)
            if c.GetType() == GeomAbs_BSplineCurve and c.NbPoles() > _DENSE:
                dense.append((i, edge, c.NbPoles()))
    # Bound the cost of the heuristic on very large assemblies.
    if len(dense) > 64 or len({i for i, _, _ in dense}) < 2:
        return face

    def expensive_overlap(plane_face):
        boxes = []
        for i, edge, size in dense:
            c = BRepAdaptor_Curve2d(edge, plane_face)
            box = Bnd_Box2d()
            BndLib_Add2dCurve.Add_s(c, c.FirstParameter(), c.LastParameter(),
                                    Precision.Confusion_s(), box)
            if any(i != j and size * n > 100_000 and not box.IsOut(other)
                   for j, other, n in boxes):
                return True
            boxes.append((i, box, size))
        return False

    if expensive_overlap(face):
        for angle in (-.1, .1, -.5, .5):
            plane = BRepAdaptor_Surface(face, False).Plane()
            plane.Rotate(plane.Axis(), math.radians(angle))
            builder, trial = BRep_Builder(), TopoDS_Face()
            builder.MakeFace(trial, Geom_Plane(plane), BRep_Tool.Tolerance_s(face))
            for wire in wires:
                builder.Add(trial, wire)
            if not expensive_overlap(trial):
                return trial
    return face


def _check_dense_face(face):
    # OCCT 7.8: keep topology, vertex, closure and orientation checks on the
    # full geometry. Explicitly perform geometric edge/face checks below.
    face = _validation_copy(face)
    analyzer = BRepCheck_Analyzer(face, GeomControls=False)
    if not analyzer.IsValid():
        return False
    for raw in explore(face, TopAbs_WIRE):
        wire = TopoDS.Wire_s(raw)
        edges = [TopoDS.Edge_s(e) for e in explore(wire, TopAbs_EDGE)]
        for edge in edges:
            check = BRepCheck_Edge(edge)
            check.GeometricControls(True)
            check.Minimum()
            if list(check.Status()) != [BRepCheck_NoError]:
                return False
            check.InContext(face)
            if list(check.StatusOnShape(face)) != [BRepCheck_NoError]:
                return False
        # SelfIntersect examines the edge set. Do not use the candidate set
        # for wire traversal, containment, face construction or display.
        reduced = _candidates(edges, face)
        tested = wire if reduced is None else reduced
        if BRepCheck_Wire(tested).SelfIntersect(face, TopoDS_Edge(), TopoDS_Edge()) != BRepCheck_NoError:
            return False
    # Native inter-wire, nesting and orientation checks include every hole.
    check = analyzer.Result(face)
    return (check.IntersectWires() == BRepCheck_NoError
            and check.OrientationOfWires() == BRepCheck_NoError)


def valid_face(face):
    """Fast proof for dense planar sections; native verdict on any uncertainty."""
    try:
        if BRepAdaptor_Surface(face).GetType() == GeomAbs_Plane:
            for raw in explore(face, TopAbs_EDGE):
                c = BRepAdaptor_Curve(TopoDS.Edge_s(raw))
                if c.GetType() == GeomAbs_BSplineCurve and c.Degree() == 1 and c.NbPoles() > _DENSE:
                    if _check_dense_face(face):
                        return True
                    break
    except Exception:
        # OCP maps the individual Standard_* failures to separate exception
        # classes. A failed fast-path operation never counts as acceptance.
        pass
    return BRepCheck_Analyzer(face).IsValid()
