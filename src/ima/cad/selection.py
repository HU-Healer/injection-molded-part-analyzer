"""Stable, exact B-rep selections in the original assembly coordinates.

Faces retain BodyGeometry's F1-based order. Wires, edges and vertices use OCCT's
unique topology maps, also starting at 1; a body uses index 0. Display meshes
and view/explosion transforms must never be passed into this module.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from OCP.BRep import BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeVertex
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.TopAbs import TopAbs_EDGE, TopAbs_WIRE, TopAbs_VERTEX, TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID, TopAbs_IN, TopAbs_ON, TopAbs_OUT
from OCP.TopExp import TopExp
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt, gp_Vec

from ima.cad.topology import bounds
from ima.cad.selection_cache import for_geometry, snapshot


@dataclass(frozen=True)
class GeometryPick:
    body_id: str
    kind: str
    index: int = 0
    point: tuple[float, float, float] | None = None


def _xyz(value, label="点坐标") -> tuple[float, float, float]:
    try:
        coordinates = tuple(float(item) for item in value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{label}必须是三个有限数值") from None
    if len(coordinates) != 3 or not all(math.isfinite(item) for item in coordinates):
        raise ValueError(f"{label}必须是三个有限数值")
    return coordinates


def _body_geometry(document, body_id):
    body = next((body for body in document.project.bodies if body.id == body_id), None)
    geometry = document.geometries.get(body_id)
    if body is None or geometry is None or geometry.shape.IsNull():
        raise ValueError("对象引用已失效，请重新选择")
    return body, geometry


def _bounds(geometry):
    # The source reader / strictly validated worker may already have integrated
    # this exact box. Share its native-root entry, never editable Body.bbox.
    values = geometry._values_for(geometry.shape)
    if 'bounds' not in values:
        values['bounds'] = tuple(bounds(geometry.shape))
    return values['bounds']


def _pick_limits(geometry):
    values = geometry._values_for(geometry.shape)
    if 'bounds' not in values and 'pick_envelope' in values:
        # An upper bound is safe for ray reach only. Use the strict floor
        # for trim validation, without inflating the acceptance tolerance.
        return values['pick_envelope'], 1e-7
    return _bounds(geometry), _tolerance(geometry)


def _tolerance(geometry):
    box = _bounds(geometry)
    diagonal = math.dist(box[:3], box[3:])
    return max(1e-7, diagonal * 1e-9)


def _unique_shapes(shape, kind):
    mapping = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, kind, mapping)
    return [mapping.FindKey(index) for index in range(1, mapping.Extent() + 1)]


def _cached_unique_shapes(geometry, shape, kind):
    return for_geometry(geometry).unique_shapes(shape, kind, _unique_shapes)


_KINDS = {'edge': (TopAbs_EDGE, TopoDS.Edge_s),
          'wire': (TopAbs_WIRE, TopoDS.Wire_s),
          'vertex': (TopAbs_VERTEX, TopoDS.Vertex_s)}


def subshapes(geometry, kind):
    """Return native shapes; list position + 1 is the public subshape index."""
    if kind == "body":
        return [geometry.shape]
    if kind in {"face", "point"}:
        return list(geometry.faces)
    if kind in _KINDS:
        native_kind, cast = _KINDS[kind]
        # Do not expose the cached wrappers: caller Move/Reverse operations
        # must not mutate subsequent resolutions of the same public index.
        return [cast(snapshot(shape)) for shape in _cached_unique_shapes(geometry, geometry.shape, native_kind)]
    raise ValueError("不支持的几何选择类型")


def _pick_shape(document, pick):
    if not isinstance(pick, GeometryPick):
        raise ValueError("需要有效的 CAD 几何选择")
    _, geometry = _body_geometry(document, pick.body_id)
    if type(pick.index) is not int:
        raise ValueError("几何编号必须为整数")
    if pick.kind == "body":
        if pick.index != 0:
            raise ValueError("对象编号必须为 0")
        return geometry, geometry.shape
    if pick.kind in {"face", "point"}:
        shapes = geometry.faces
        cast = None
    elif pick.kind in _KINDS:
        native_kind, cast = _KINDS[pick.kind]
        shapes = _cached_unique_shapes(geometry, geometry.shape, native_kind)
    else:
        raise ValueError("不支持的几何选择类型")
    if not 1 <= pick.index <= len(shapes):
        raise ValueError("几何编号或引用已失效，请重新选择")
    shape = shapes[pick.index - 1]
    return geometry, shape if cast is None else cast(snapshot(shape))


def _on_shape_point(shape, xyz, tolerance, *, face=False):
    point = gp_Pnt(*_xyz(xyz))
    vertex = BRepBuilderAPI_MakeVertex(point).Vertex()
    # The shape-taking constructor already performs the native computation.
    distance = BRepExtrema_DistShapeShape(vertex, shape)
    if not distance.IsDone() or not distance.NbSolution() or not math.isfinite(distance.Value()) or distance.Value() > tolerance:
        raise ValueError("点必须位于所选原生几何上；面点必须在修剪面内和 CAD 表面上")
    exact = distance.PointOnShape2(1)
    _xyz(exact.Coord(), '原生CAD投影点坐标')
    if face and BRepClass_FaceClassifier(TopoDS.Face_s(shape), exact, tolerance).State() not in (TopAbs_IN, TopAbs_ON):
        raise ValueError("点不在所选修剪面内")
    return exact


def point_for_pick(document, pick):
    """Return a verified native point, never a face/edge centroid guess."""
    geometry, shape = _pick_shape(document, pick)
    return _point_for_shape(geometry, shape, pick)


def _point_for_shape(geometry, shape, pick):
    _, tolerance = _pick_limits(geometry)
    if pick.kind == "vertex":
        exact = BRep_Tool.Pnt_s(TopoDS.Vertex_s(shape))
        _xyz(exact.Coord(), '原生CAD顶点坐标')
        if pick.point is not None and exact.Distance(gp_Pnt(*_xyz(pick.point))) > tolerance:
            raise ValueError("点坐标与原生顶点不一致")
        return tuple(exact.Coord())
    if pick.point is None:
        raise ValueError("需要选择确切的 CAD 面点或原生顶点")
    xyz = _xyz(pick.point)
    key = (pick.kind, pick.index, xyz)
    cache = for_geometry(geometry)
    point = cache.point(key, shape, geometry.faces)
    if point is not None:
        return point
    if pick.kind == "body":
        # A point inside a solid has zero distance to the solid set; explicitly
        # require its boundary rather than accepting an arbitrary interior point.
        for index, face in enumerate(geometry.faces):
            try:
                point = tuple(_on_shape_point(face, xyz, tolerance, face=True).Coord())
            except ValueError:
                continue
            cache.remember_point(key, shape, point, (index, face))
            return point
        raise ValueError("点不在对象的 CAD 表面上")
    point = tuple(_on_shape_point(shape, xyz, tolerance,
                                 face=pick.kind in {"face", "point"}).Coord())
    cache.remember_point(key, shape, point)
    return point


def resolve_pick(document, pick):
    """Resolve a stable pick into a native shape, validating attached points."""
    geometry, shape = _pick_shape(document, pick)
    if pick.kind == "point":
        return BRepBuilderAPI_MakeVertex(gp_Pnt(*_point_for_shape(geometry, shape, pick))).Vertex()
    if pick.point is not None:
        _point_for_shape(geometry, shape, pick)
    return shape


class FaceMiss(ValueError):
    """Display tolerance selected a face without an exact point."""


def pick_from_ray(document, body_id, kind, index, origin, direction, *, accept_point=None):
    """Resolve a half ray to exact CAD geometry in original assembly space.

    Face/point/body picks use trimmed B-rep ray intersections. Edge/wire picks
    are closest exact points on their trimmed curves to the finite half ray;
    vertex picks return the native vertex. The caller supplies the topology index.
    An optional original-coordinate predicate can discard clipped-away points;
    face/body intersections and equal-minimum edge/wire solutions are tested in
    increasing ray depth, without display coupling. Other curve points at a
    greater distance to the ray are never invented to bypass clipping.
    """
    pick = GeometryPick(body_id, kind, index)
    geometry, shape = _pick_shape(document, pick)
    start = gp_Pnt(*_xyz(origin, "射线起点"))
    direction = _xyz(direction, "射线方向")
    direction_scale = max(abs(item) for item in direction)
    if direction_scale == 0:
        raise ValueError("射线方向退化，无法拾取")
    # gp_Dir squares its input during normalization: finite large components
    # can overflow into a zero direction. Rescale before calling native code.
    ray = gp_Lin(start, gp_Dir(*(item / direction_scale for item in direction)))
    box, tolerance = _pick_limits(geometry)
    reach = max(start.Distance(gp_Pnt(*box[:3])), start.Distance(gp_Pnt(*box[3:]))) + math.dist(box[:3], box[3:]) + 1.0
    if kind == "vertex":
        exact = BRep_Tool.Pnt_s(TopoDS.Vertex_s(shape))
    elif kind == "edge":
        ray_edge = BRepBuilderAPI_MakeEdge(ray, 0.0, reach).Edge()
        distance = BRepExtrema_DistShapeShape(shape, ray_edge)
        if not distance.IsDone() or not distance.NbSolution():
            raise ValueError("射线无法定位所选 CAD 边上的点")
        # Native extrema solution order is not camera-depth order. A circle
        # can meet the same ray twice with equal minimum distance; choose the
        # nearest accepted native solution rather than the first stored one.
        ray_vector = gp_Vec(ray.Direction())
        candidates = [(gp_Vec(start, distance.PointOnShape2(i)).Dot(ray_vector), i)
                      for i in range(1, distance.NbSolution() + 1)]
        candidates.sort(key=lambda item: item[0])
        solution = next((i for depth, i in candidates
                         if depth >= -tolerance and (accept_point is None
                            or accept_point(tuple(distance.PointOnShape1(i).Coord())))), None)
        if solution is None:
            raise ValueError("所选 CAD 边的最近解在当前剖切下均不可见；请重新选择")
        exact = distance.PointOnShape1(solution)
    elif kind == "wire":
        ray_edge = BRepBuilderAPI_MakeEdge(ray, 0.0, reach).Edge()
        ray_vector = gp_Vec(ray.Direction())
        candidates = []
        # Whole-wire extrema may omit equally close solutions or repeat a
        # shared/seam edge. Compare every unique native edge, then retain only
        # global minimum solutions before applying depth and clipping rules.
        for edge in _cached_unique_shapes(geometry, shape, TopAbs_EDGE):
            distance = BRepExtrema_DistShapeShape(edge, ray_edge)
            if not distance.IsDone() or not distance.NbSolution() or not math.isfinite(distance.Value()):
                raise ValueError("射线无法可靠定位所选 CAD wire 的最近点")
            for i in range(1, distance.NbSolution() + 1):
                depth = gp_Vec(start, distance.PointOnShape2(i)).Dot(ray_vector)
                candidates.append((distance.Value(), depth, distance.PointOnShape1(i)))
        if not candidates:
            raise ValueError("所选 CAD wire 没有可拾取的原生边")
        minimum = min(item[0] for item in candidates)
        equal_tolerance = max(1e-8, minimum * 1e-12)
        candidates.sort(key=lambda item: item[1])
        exact = next((point for value, depth, point in candidates
                      if value <= minimum + equal_tolerance and -tolerance <= depth <= reach + tolerance
                      and (accept_point is None or accept_point(tuple(point.Coord())))), None)
        if exact is None:
            raise ValueError("所选 CAD wire 的最近解在当前剖切下均不可见；请重新选择")
    else:
        intersection = IntCurvesFace_ShapeIntersector()
        intersection.Load(shape, tolerance)
        intersection.Perform(ray, 0.0, reach)
        hits = [i for i in range(1, intersection.NbPnt() + 1)
                if intersection.WParameter(i) >= 0] if intersection.IsDone() else []
        hits.sort(key=intersection.WParameter)
        if accept_point is not None:
            hits = [i for i in hits if accept_point(tuple(intersection.Pnt(i).Coord()))]
        if not hits:
            raise FaceMiss("射线没有命中所选修剪 CAD 面；请重新选择")
        exact = intersection.Pnt(hits[0])
    if kind == "vertex" and accept_point is not None and not accept_point(tuple(exact.Coord())):
        raise ValueError("射线定位的 CAD 点在当前剖切下不可见；请重新选择")
    result = GeometryPick(body_id, kind, index, tuple(exact.Coord()))
    resolve_pick(document, result)
    return result


def closed_solid_status(body, geometry):
    """Conservative prerequisite shared by volume, mass and local thickness."""
    if body.kind != "solid":
        return False, "开放壳或曲面不是有效封闭实体"
    if not body.valid or not BRepCheck_Analyzer(geometry.shape).IsValid():
        return False, "对象 B-rep 无效，不能计算封闭实体体积或物理厚度"
    if len(_unique_shapes(geometry.shape, TopAbs_SOLID)) != 1:
        return False, "仅支持单个有效封闭实体"
    shells = _unique_shapes(geometry.shape, TopAbs_SHELL)
    if not shells or any(not BRep_Tool.IsClosed_s(shell) for shell in shells):
        return False, "对象存在开放边界，不是有效封闭实体"
    classifier = BRepClass3d_SolidClassifier(geometry.shape)
    classifier.PerformInfinitePoint(_tolerance(geometry))
    if classifier.State() != TopAbs_OUT:
        return False, "实体方向未定义有效有限材料域：无穷远点必须位于材料外部；请在源 CAD 中修正实体方向"
    return True, ""
