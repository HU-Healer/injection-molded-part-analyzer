"""Exact CAD measurements, independent of mesh/display transformations."""
from __future__ import annotations

from dataclasses import dataclass
import math

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line, GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Sphere
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.TopAbs import TopAbs_IN, TopAbs_OUT
from OCP.TopoDS import TopoDS
from OCP.Precision import Precision
from OCP.gp import gp_Pnt, gp_Vec, gp_Dir, gp_Lin

from ima.cad.selection import GeometryPick, resolve_pick, point_for_pick, closed_solid_status, _body_geometry, _tolerance
from ima.cad.topology import bounds


@dataclass(frozen=True)
class Measurement:
    label: str
    value: float
    unit: str
    definition: str
    picks: tuple[GeometryPick, ...]
    paths: tuple[tuple[tuple[float, float, float], tuple[float, float, float]], ...] = ()


def _result(label, value, unit, definition, picks, paths=()):
    if not math.isfinite(value):
        raise ValueError("CAD 计算未得到有限数值")
    return Measurement(label, float(value), unit, definition, tuple(picks), tuple(paths))


def _count(picks, count):
    if len(picks) != count:
        raise ValueError(f"此测量需要选择 {count} 项几何")


def _edge_length(shape, geometry):
    curve = BRepAdaptor_Curve(TopoDS.Edge_s(shape))
    if any(not math.isfinite(value) or Precision.IsInfinite_s(value)
           for value in (curve.FirstParameter(), curve.LastParameter())):
        raise ValueError('所选CAD边没有有限修剪范围，不能作为有限边长或方向参考')
    length = geometry.exact_length(TopoDS.Edge_s(shape))
    if not math.isfinite(length) or length <= 1e-10:
        raise ValueError("所选边退化，无法计算长度")
    return curve, length


def _radius_geometry(document, pick, shape):
    if pick.kind == "edge":
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(shape))
        if curve.GetType() == GeomAbs_Circle:
            circle = curve.Circle()
            return circle.Radius(), circle.Location(), curve.Value(curve.FirstParameter()), "所选圆弧所在 CAD 圆"
    elif pick.kind == "face":
        surface = BRepAdaptor_Surface(TopoDS.Face_s(shape), True)
        kind = surface.GetType()
        if kind in (GeomAbs_Cylinder, GeomAbs_Sphere):
            point = gp_Pnt(*point_for_pick(document, pick)) if pick.point is not None else surface.Value(
                (surface.FirstUParameter() + surface.LastUParameter()) / 2,
                (surface.FirstVParameter() + surface.LastVParameter()) / 2)
            if kind == GeomAbs_Cylinder:
                cylinder = surface.Cylinder()
                offset = gp_Vec(cylinder.Location(), point).Dot(gp_Vec(cylinder.Axis().Direction()))
                center = cylinder.Location().Translated(gp_Vec(cylinder.Axis().Direction()).Multiplied(offset))
                return cylinder.Radius(), center, point, "所选 CAD 圆柱面所在圆柱"
            sphere = surface.Sphere()
            return sphere.Radius(), sphere.Location(), point, "所选 CAD 球面所在球"
    raise ValueError("半径/直径仅适用于圆边、圆柱面或球面；所选几何不适用")


def _local_thickness(document, pick):
    body, geometry = _body_geometry(document, pick.body_id)
    valid, reason = closed_solid_status(body, geometry)
    if not valid:
        raise ValueError(reason)
    if pick.kind not in {"point", "face"} or pick.point is None:
        raise ValueError("局部壁厚需要选择封闭实体上的确切 CAD 面点")
    p = gp_Pnt(*point_for_pick(document, pick))
    face = geometry.face(pick.index)
    tolerance = _tolerance(geometry)
    if BRepClass_FaceClassifier(face, p, tolerance).State() != TopAbs_IN:
        raise ValueError("局部法向在修剪边界处不确定，请选择面内部点")
    projection = GeomAPI_ProjectPointOnSurf(p, BRep_Tool.Surface_s(face))
    if not projection.IsDone() or not projection.NbPoints():
        raise ValueError("无法确认所选面点的 CAD 法向")
    u, v = projection.LowerDistanceParameters()
    surface = BRepAdaptor_Surface(face, True)
    exact, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
    surface.D1(u, v, exact, du, dv)
    normal = du.Crossed(dv)
    if normal.Magnitude() < 1e-12:
        raise ValueError("所选面点法向退化，局部壁厚不适用")
    normal.Normalize()
    box = bounds(geometry.shape)
    diagonal = math.dist(box[:3], box[3:])
    epsilon = max(2e-6, diagonal * 1e-7)
    self_hit = max(1e-10, diagonal * 1e-12)
    classifier = BRepClass3d_SolidClassifier(geometry.shape)
    intersection = IntCurvesFace_ShapeIntersector()
    intersection.Load(geometry.shape, tolerance)

    def state(vector, parameter):
        classifier.Perform(p.Translated(vector.Multiplied(parameter)), tolerance)
        return classifier.State()

    for sign in (-1, 1):
        inward = normal.Multiplied(sign)
        intersection.Perform(gp_Lin(p, gp_Dir(inward)), -tolerance, diagonal * 1.01)
        if not intersection.IsDone():
            continue
        distances = sorted(set(intersection.WParameter(i)
                               for i in range(1, intersection.NbPnt() + 1)
                               if intersection.WParameter(i) > self_hit))
        if not distances:
            continue
        first = distances[0]
        before = min(epsilon, first / 4)
        if before <= 2 * tolerance:
            raise ValueError("首次材料边界过近，局部壁厚不确定")
        if state(inward, before) != TopAbs_IN:
            continue
        # Do not skip a first tangency/ambiguous crossing in pursuit of a later
        # exit, and never probe across a thin cavity using a fixed step.
        after = min(epsilon, (distances[1] - first) / 4) if len(distances) > 1 else epsilon
        if after <= 2 * tolerance:
            raise ValueError("首次材料出口的相邻边界无法可靠区分，局部壁厚不确定")
        if (state(inward, first - before) != TopAbs_IN
                or state(inward, first + after) != TopAbs_OUT
                or not all(state(inward, first * fraction) == TopAbs_IN
                           for fraction in (.05, .25, .5, .75, .95))):
            raise ValueError("无法确认首次边界是连续材料的出口，局部壁厚不确定")
        end = p.Translated(inward.Multiplied(first))
        return _result("局部壁厚", first, "mm",
                       "所选 CAD 面点沿同一封闭实体内法向到首次确认材料出口的连续材料段；局部单点采样，不是全局最小壁厚", [pick],
                       ((tuple(p.Coord()), tuple(end.Coord())),))
    raise ValueError("无法确认所选点的实体内法向与首次材料出口，局部壁厚不适用")


def measure(document, tool, picks, *, reference='finite') -> list[Measurement]:
    """Calculate one tool operation using native CAD shapes and coordinates."""
    picks = tuple(picks)
    if tool in {'point_line', 'point_face', 'line_line', 'line_face', 'face_face', 'center_distance',
                'axis_point', 'axis_line', 'axis_face', 'axis_axis', 'line_angle', 'face_angle', 'line_plane_angle'}:
        from ima.cad.reference_measurements import measure_references
        return measure_references(document, tool, picks, reference=reference)
    if tool in {'edge_length', 'wire_perimeter', 'face_outer_perimeter', 'face_perimeter'}:
        from ima.cad.length_measurements import measure_length
        return measure_length(document, tool, picks)
    if tool == 'perimeter':
        _count(picks, 1)
        if picks[0].kind == 'wire':
            if reference == 'outer':
                raise ValueError('仅外环口径需要选择CAD面；wire选择表示该轮廓的唯一边总长')
            return measure(document, 'wire_perimeter', picks)
        if picks[0].kind == 'face':
            return measure(document, 'face_outer_perimeter' if reference == 'outer' else 'face_perimeter', picks)
        raise ValueError('周长需要选择CAD轮廓wire或面，实体没有唯一周长')
    if tool == 'point_angle':
        _count(picks, 3)
        return measure(document, 'angle', picks)
    if tool == "angle":
        if len(picks) not in (2, 3):
            raise ValueError("角度需要选择两条直线、两个平面，或三个确切点")
    elif tool in {"point_distance", "distance"}:
        _count(picks, 2)
    elif tool != "quick":
        _count(picks, 1)
    shapes = [resolve_pick(document, pick) for pick in picks]
    if tool == "point_distance":
        points = [point_for_pick(document, pick) for pick in picks]
        return [_result("点到点距离", math.dist(*points), "mm", "两个确切 CAD 点在原装配坐标中的欧氏距离", picks, (tuple(points),))]
    if tool == "distance":
        distance = BRepExtrema_DistShapeShape(*shapes)
        distance.Perform()
        if not distance.IsDone() or not distance.NbSolution():
            raise ValueError("无法计算所选原生几何的最短距离")
        path = (tuple(distance.PointOnShape1(1).Coord()), tuple(distance.PointOnShape2(1).Coord()))
        return [_result("最短距离", distance.Value(), "mm", "两个 CAD 形状集合的最短距离；允许跨对象，不代表物理壁厚", picks, (path,))]
    if tool == "length":
        if picks[0].kind != "edge":
            raise ValueError("长度需要选择一条 CAD 边")
        curve, length = _edge_length(shapes[0], _body_geometry(document, picks[0].body_id)[1])
        straight = curve.GetType() == GeomAbs_Line
        path = ((tuple(curve.Value(curve.FirstParameter()).Coord()), tuple(curve.Value(curve.LastParameter()).Coord())),) if straight else ()
        return [_result("直线长度" if straight else "曲线弧长", length, "mm", "所选修剪 CAD 边的直线长度" if straight else "所选修剪 CAD 曲线的真实弧长；不是端点弦长", picks, path)]
    if tool == "angle":
        if len(picks) == 3:
            points = [gp_Pnt(*point_for_pick(document, pick)) for pick in picks]
            first, second = gp_Vec(points[1], points[0]), gp_Vec(points[1], points[2])
            definition = "三个确切 CAD 点，以第二点为顶点的夹角，范围 0..180°"
            paths = ((tuple(points[1].Coord()), tuple(points[0].Coord())),
                     (tuple(points[1].Coord()), tuple(points[2].Coord())))
        elif all(pick.kind == "edge" for pick in picks):
            curves = [BRepAdaptor_Curve(TopoDS.Edge_s(shape)) for shape in shapes]
            if not all(curve.GetType() == GeomAbs_Line for curve in curves):
                raise ValueError("两边夹角仅适用于两条非退化直线；曲线切向角不适用")
            for pick, shape in zip(picks, shapes):
                _edge_length(shape, _body_geometry(document, pick.body_id)[1])
            first, second = (gp_Vec(curve.Line().Direction()) for curve in curves)
            definition, paths = "两条 CAD 直线方向的无向锐夹角，范围 0..90°", ()
        elif all(pick.kind == "face" for pick in picks):
            surfaces = [BRepAdaptor_Surface(TopoDS.Face_s(shape), True) for shape in shapes]
            if not all(surface.GetType() == GeomAbs_Plane for surface in surfaces):
                raise ValueError("两面夹角仅适用于两个平面；曲面的法向随位置变化")
            first, second = (gp_Vec(surface.Plane().Axis().Direction()) for surface in surfaces)
            definition, paths = "两个 CAD 平面法向的无向锐夹角，范围 0..90°", ()
        else:
            raise ValueError("角度需要两条直线、两个平面，或三个确切点")
        if min(first.Magnitude(), second.Magnitude()) <= 1e-10:
            raise ValueError("点重合或方向退化，无法定义夹角")
        cosine = first.Dot(second) / (first.Magnitude() * second.Magnitude())
        if len(picks) == 2:
            cosine = abs(cosine)
        value = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
        return [_result("夹角", value, "deg", definition, picks, paths)]
    if tool in {"radius", "diameter"}:
        radius, center, surface_point, definition = _radius_geometry(document, picks[0], shapes[0])
        if not math.isfinite(radius) or radius <= 1e-10:
            raise ValueError("圆或球半径退化，无法测量")
        start = center if tool == "radius" else center.Translated(gp_Vec(surface_point, center))
        return [_result("半径" if tool == "radius" else "直径", radius * (1 if tool == "radius" else 2), "mm",
                        definition + ("的半径" if tool == "radius" else "的直径"), picks,
                        ((tuple(start.Coord()), tuple(surface_point.Coord())),))]
    if tool == "thickness":
        return [_local_thickness(document, picks[0])]
    if tool == "area":
        if picks[0].kind not in {"body", "face"}:
            raise ValueError("面积需要选择一张 CAD 面或一个对象")
        geometry = _body_geometry(document, picks[0].body_id)[1]
        return [_result("表面积" if picks[0].kind == "body" else "面面积", geometry.exact_area(shapes[0]), "mm²", "所选原生 CAD 修剪面的面积之和", picks)]
    if tool == "volume":
        if picks[0].kind != "body":
            raise ValueError("体积需要选择有效封闭实体对象")
        body, geometry = _body_geometry(document, picks[0].body_id)
        valid, reason = closed_solid_status(body, geometry)
        if not valid:
            raise ValueError(reason)
        value = geometry.exact_volume()
        if value <= 1e-15:
            raise ValueError("封闭实体体积退化，无法计算")
        return [_result("体积", value, "mm³", "有效封闭 CAD 实体的材料体积，扣除内部空腔", picks)]
    if tool == "quick":
        if len(picks) == 2:
            return measure(document, "distance", picks)
        if len(picks) == 3:
            return measure(document, "angle", picks)
        _count(picks, 1)
        pick = picks[0]
        if pick.kind == "edge":
            results = measure(document, "length", picks)
        elif pick.kind in {"face", "body"}:
            results = measure(document, "area", picks)
        else:
            point = point_for_pick(document, pick)
            return [_result(f"点 {axis}", value, "mm", "确切 CAD 点的原装配坐标分量", picks)
                    for axis, value in zip("XYZ", point)]
        if pick.kind in {"edge", "face"}:
            try:
                _radius_geometry(document, pick, shapes[0])
            except ValueError:
                pass
            else:
                results.extend(measure(document, item, picks)[0] for item in ("radius", "diameter"))
        if pick.kind == "body":
            box = bounds(shapes[0])
            results.extend(_result(f"包围盒 {axis}", box[i + 3] - box[i], "mm", "原装配坐标的轴对齐包围盒尺寸", picks)
                           for i, axis in enumerate("XYZ"))
            body, geometry = _body_geometry(document, pick.body_id)
            if closed_solid_status(body, geometry)[0]:
                results.extend(measure(document, "volume", picks))
        return results
    raise ValueError("不支持的测量工具")
