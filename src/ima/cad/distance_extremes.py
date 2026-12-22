"""Extrema on trimmed planar faces, straight segments and circular arcs."""
from math import atan2, dist, pi, isfinite
from itertools import product

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.GeomAbs import GeomAbs_BSplineCurve, GeomAbs_Circle, GeomAbs_Line, GeomAbs_Plane
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Vec, gp_Pnt

from ima.cad.reference_measurements import _circle, _native_distance
from ima.cad.selection import resolve_pick
from ima.cad.measurements import _result


def _boundary(shape, kind):
    # For fixed opposite point the squared distance is convex on a plane
    # and on each line segment. Only the boundary and arc maxima are needed.
    if kind in ('point', 'vertex'):
        return [BRep_Tool.Pnt_s(TopoDS.Vertex_s(shape)).Coord()], []
    if kind == 'face' and BRepAdaptor_Surface(TopoDS.Face_s(shape)).GetType() != GeomAbs_Plane:
        raise ValueError('仅支持平面')
    points, arcs = set(), []
    edges = TopExp_Explorer(shape, TopAbs_EDGE)
    while edges.More():
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edges.Current()))
        if curve.GetType() == GeomAbs_Circle:
            arcs.append(curve)
        elif curve.GetType() == GeomAbs_BSplineCurve:
            arcs.append(curve)
        elif curve.GetType() != GeomAbs_Line:
            raise ValueError('非直线或圆弧')
        for u in (curve.FirstParameter(), curve.LastParameter()):
            if abs(u) > 1e50:
                raise ValueError('没有有限端点')
            points.add(curve.Value(u).Coord())
        edges.Next()
    if not points:
        raise ValueError('没有边界')
    return points, arcs


def _radial(arc, target):
    circle = arc.Circle()
    vector = gp_Vec(gp_Pnt(*target), circle.Location())
    x = vector.Dot(gp_Vec(circle.XAxis().Direction()))
    y = vector.Dot(gp_Vec(circle.YAxis().Direction()))
    start = arc.FirstParameter()
    u = start + (atan2(y, x) - start) % (2*pi)
    if u <= arc.LastParameter():
        return arc.Value(u).Coord()


def _pairs(first, second):
    a, arcs = first
    b, others = second
    yield from product(a, b)
    for p, arc in product(a, others):
        if q := _radial(arc, p):
            yield p, q
    for q, arc in product(b, arcs):
        if p := _radial(arc, q):
            yield p, q
    for left, right in product(arcs, others):
        # Interior maxima on parallel circles lie on their projected centre line.
        # Concentric overlapping angular intervals have an endpoint maximizer.
        if not left.Circle().Axis().Direction().IsParallel(right.Circle().Axis().Direction(), 1e-12):
            raise ValueError('非平行圆弧')
        p = _radial(left, right.Circle().Location().Coord())
        q = _radial(right, left.Circle().Location().Coord())
        if p and q:
            yield p, q


def _piece(curve, lo, hi):
    # Positive-weight splines lie in their pole hull. A circular arc of at
    # most 90 degrees lies in the triangle formed by its tangent intersection.
    ends = [curve.Value(u).Coord() for u in (lo, hi)]
    if curve.GetType() == GeomAbs_BSplineCurve:
        spline = curve.BSpline().Copy()
        try:
            spline.Segment(lo, hi)
        except Exception as exc:
            raise ValueError('无法截取样条曲线') from exc
        if spline.IsRational() and any(not isfinite(w) or w <= 0 for w in
                                      (spline.Weight(i) for i in range(1, spline.NbPoles()+1))):
            raise ValueError('样条权重无效')
        hull = [spline.Pole(i).Coord() for i in range(1, spline.NbPoles()+1)]
    else:
        from math import cos
        center = curve.Circle().Location().Coord()
        mid = curve.Value((lo+hi)/2).Coord()
        hull = ends + [tuple(c+(m-c)/cos((hi-lo)/2) for c,m in zip(center,mid))]
    return (curve, lo, hi, ends, hull)


def _pieces(boundary):
    from math import ceil
    points, curves = boundary
    for point in points:
        yield None, 0, 0, [point], [point]
    for curve in curves:
        lo, hi = curve.FirstParameter(), curve.LastParameter()
        n = max(1, ceil((hi-lo)*2/pi)) if curve.GetType() == GeomAbs_Circle else 1
        for i in range(n):
            yield _piece(curve, lo+(hi-lo)*i/n, lo+(hi-lo)*(i+1)/n)


def _bounded_maximum(first, second):
    from heapq import heappush, heappop
    from itertools import count
    heap, serial = [], count()
    best, path = -1, None

    def consider(a, b):
        nonlocal best, path
        for p, q in product(a[3], b[3]):
            value = dist(p, q)
            if value > best:
                best, path = value, (p, q)
        if a[0] is None and b[0] is None:
            return
        upper = max(dist(p,q) for p,q in product(a[4], b[4]))
        if upper > best + 1e-7:
            heappush(heap, (-upper, next(serial), a, b))

    for a,b in product(_pieces(first), _pieces(second)):
        consider(a,b)
    for _ in range(4096):
        if not heap or -heap[0][0] <= best + 1e-7:
            return path
        _, _, a, b = heappop(heap)
        def span(piece):
            return max(dist(piece[3][0], p) for p in piece[4])
        split_first = a[0] is not None and (b[0] is None or span(a) >= span(b))
        curve, lo, hi, _, _ = a if split_first else b
        mid = (lo+hi)/2
        if curve is None or not lo < mid < hi:
            raise ValueError('最远点未收敛')
        for child in (_piece(curve,lo,mid), _piece(curve,mid,hi)):
            consider(child,b) if split_first else consider(a,child)
    raise ValueError('最远点未收敛')


def extra_distance(document, tool, picks):
    shapes = [resolve_pick(document, pick) for pick in picks]
    if tool == 'center_face':
        center = _circle(document, picks[0], shapes[0]).Location()
        value, path = _native_distance(BRepBuilderAPI_MakeVertex(center).Vertex(), shapes[1])
        return [_result('圆心到面', value, 'mm', '圆或圆弧的圆心到所选有限面的最短距离', picks, (path,))]
    boundaries = [_boundary(shape, pick.kind) for shape, pick in zip(shapes, picks)]
    if sum(map(len, boundaries[0])) * sum(map(len, boundaries[1])) > 25000:
        raise ValueError('边界过于复杂')
    if any(c.GetType() == GeomAbs_BSplineCurve for _, curves in boundaries for c in curves):
        path = _bounded_maximum(*boundaries)
    else:
        path = max(_pairs(*boundaries), key=lambda pair: dist(*pair))
    return [_result('最长距离', dist(*path), 'mm', '所选有限几何上相距最远的两点，包含边界', picks, (path,))]
