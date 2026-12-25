"""Exact finite CAD distances and explicit infinite reference geometry.

Support lines/planes are analytic, never long finite approximations. For an
infinite axis against a trimmed B-rep, OCCT receives an actual unbounded line
edge. All returned coordinates remain in the source assembly coordinate system.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeVertex
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Line, GeomAbs_Plane
from OCP.Precision import Precision
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt

from ima.cad.selection import _body_geometry, point_for_pick, resolve_pick

if TYPE_CHECKING:
    from ima.cad.measurements import Measurement


_TOOLS = {
    "point_line", "point_face", "line_line", "line_face", "face_face",
    "center_distance", "axis_point", "axis_line", "axis_face", "axis_axis",
    "line_angle", "face_angle", "line_plane_angle",
}
_LABELS = {
    "point_line": "点到线距离", "point_face": "点到面距离",
    "line_line": "线到线距离", "line_face": "线到面距离", "face_face": "面到面距离",
    "center_distance": "圆心距", "axis_point": "孔轴到点距离",
    "axis_line": "孔轴到线距离", "axis_face": "孔轴到面距离", "axis_axis": "孔轴到孔轴距离",
    "line_angle": "线夹角", "face_angle": "面夹角", "line_plane_angle": "线面夹角",
}


def _xyz(point):
    coordinates = tuple(float(value) for value in point.Coord())
    if len(coordinates) != 3 or not all(math.isfinite(value) for value in coordinates):
        raise ValueError("CAD 参考或最近点路径未得到有效有限坐标")
    return coordinates


def _add(point, vector, scale=1.0):
    return tuple(p + scale * v for p, v in zip(point, vector))


def _sub(first, second):
    return tuple(a - b for a, b in zip(first, second))


def _dot(first, second):
    return math.fsum(a * b for a, b in zip(first, second))


def _cross(first, second):
    a, b, c = first
    x, y, z = second
    return b * z - c * y, c * x - a * z, a * y - b * x


def _unit(direction):
    vector = _xyz(direction)
    magnitude = math.hypot(*vector)
    if not math.isfinite(magnitude) or magnitude == 0:
        raise ValueError("CAD 参考方向退化或不是有限数值")
    return tuple(value / magnitude for value in vector)


def _edge(document, pick, shape):
    if pick.kind != "edge":
        raise ValueError("此参考需要选择一条 CAD 边")
    edge = TopoDS.Edge_s(shape)
    if BRep_Tool.Degenerated_s(edge):
        raise ValueError("所选 CAD 边退化，无法定义参考")
    curve = BRepAdaptor_Curve(edge)
    parameters = curve.FirstParameter(), curve.LastParameter()
    if any(not math.isfinite(value) or Precision.IsInfinite_s(value) for value in parameters):
        raise ValueError("所选 CAD 边缺少有效有限修剪范围")
    length = _body_geometry(document, pick.body_id)[1].exact_length(edge)
    if not math.isfinite(length) or length <= 1e-10:
        raise ValueError("所选 CAD 边退化或未得到有限长度")
    return curve


def _face(document, pick, shape):
    if pick.kind != "face":
        raise ValueError("此参考需要选择一张 CAD 面")
    face = TopoDS.Face_s(shape)
    surface = BRepAdaptor_Surface(face, True)
    parameters = (surface.FirstUParameter(), surface.LastUParameter(),
                  surface.FirstVParameter(), surface.LastVParameter())
    if any(not math.isfinite(value) or Precision.IsInfinite_s(value) for value in parameters):
        raise ValueError("所选 CAD 面缺少有效有限修剪范围")
    area = _body_geometry(document, pick.body_id)[1].exact_area(face)
    if not math.isfinite(area) or area <= 1e-15:
        raise ValueError("所选 CAD 面退化或未得到有限面积")
    return surface


def _line(document, pick, shape):
    curve = _edge(document, pick, shape)
    if curve.GetType() != GeomAbs_Line:
        raise ValueError("无限支承直线或线夹角仅适用于非退化直线边；不采用曲线切向")
    line = curve.Line()
    return _xyz(line.Location()), _unit(line.Direction())


def _plane(document, pick, shape):
    surface = _face(document, pick, shape)
    if surface.GetType() != GeomAbs_Plane:
        raise ValueError("无限支承平面或平面夹角仅适用于真实平面；曲面局部切面不适用")
    plane = surface.Plane()
    return _xyz(plane.Location()), _unit(plane.Axis().Direction())


def _circle(document, pick, shape):
    curve = _edge(document, pick, shape)
    if curve.GetType() != GeomAbs_Circle:
        raise ValueError("圆心或圆法向轴仅适用于真实 CAD 圆/圆弧边")
    circle = curve.Circle()
    if not math.isfinite(circle.Radius()) or circle.Radius() <= 1e-10:
        raise ValueError("所选 CAD 圆半径退化或不是有限数值")
    return circle


def _axis(document, pick, shape):
    if pick.kind == "edge":
        circle = _circle(document, pick, shape)
        axis, source = circle.Axis(), "所选圆/圆弧所在圆的法向中心数学轴"
    elif pick.kind == "face":
        surface = _face(document, pick, shape)
        if surface.GetType() == GeomAbs_Cone:
            axis, source = surface.Cone().Axis(), "所选圆锥面的真实 CAD 数学轴"
        elif surface.GetType() == GeomAbs_Cylinder:
            cylinder = surface.Cylinder()
            if not math.isfinite(cylinder.Radius()) or cylinder.Radius() <= 1e-10:
                raise ValueError("所选 CAD 圆柱半径退化或不是有限数值")
            axis, source = cylinder.Axis(), "所选圆柱面的真实 CAD 数学轴"
        else:
            raise ValueError("轴参考仅适用于真实 CAD 圆柱面、圆锥面或圆/圆弧边")
    else:
        raise ValueError("轴参考需要选择圆柱面或圆/圆弧边")
    return (_xyz(axis.Location()), _unit(axis.Direction())), source


def _point_line(point, line):
    origin, direction = line
    return point, _add(origin, direction, _dot(_sub(point, origin), direction))


def _point_plane(point, plane):
    origin, normal = plane
    return point, _add(point, normal, _dot(_sub(origin, point), normal))


def _line_line(first, second):
    p, u = first
    q, v = second
    normal = _cross(u, v)
    sine = math.hypot(*normal)
    if sine == 0:
        # Parallel and coincident lines have a family of minimum paths.
        return p, _point_line(p, second)[1]
    # Use the normalized cross product rather than 1-dot(u,v)^2, which loses
    # the nonparallel case for almost parallel directions. No angular cutoff
    # converts a remote true intersection into a nonzero parallel distance.
    normal = tuple(value / sine for value in normal)
    separation = _sub(q, p)
    first_parameter = _dot(_cross(separation, v), normal) / sine
    second_parameter = _dot(_cross(separation, u), normal) / sine
    return _add(p, u, first_parameter), _add(q, v, second_parameter)


def _line_plane(line, plane):
    point, direction = line
    origin, normal = plane
    denominator = _dot(direction, normal)
    if denominator == 0:
        return _point_plane(point, plane)
    intersection = _add(point, direction, _dot(_sub(origin, point), normal) / denominator)
    return intersection, intersection


def _plane_plane(first, second):
    point, normal = first
    origin, other_normal = second
    cross = _cross(normal, other_normal)
    magnitude = math.hypot(*cross)
    if magnitude == 0:
        return _point_plane(point, second)
    # Travel within plane 1, perpendicular to the intersection line, to plane 2.
    cross = tuple(value / magnitude for value in cross)
    travel = _cross(cross, normal)
    denominator = _dot(travel, other_normal)
    if denominator == 0:
        raise ValueError("CAD 无限平面相交解未得到有效有限方向")
    intersection = _add(point, travel, _dot(_sub(origin, point), other_normal) / denominator)
    return intersection, intersection


def _native_distance(first, second):
    extrema = BRepExtrema_DistShapeShape(first, second)
    if not extrema.IsDone() or extrema.NbSolution() < 1:
        raise ValueError("无法计算所选原生 CAD 参考的最短距离")
    value = extrema.Value()
    if not math.isfinite(value) or value < 0:
        raise ValueError("CAD 最短距离必须是有限非负数值")
    return value, (_xyz(extrema.PointOnShape1(1)), _xyz(extrema.PointOnShape2(1)))


def _measurement(tool, value, definition, picks, path=None, *, angle=False, reference="finite"):
    # Keep import lazy: the legacy measure entry may dispatch into this module.
    from ima.cad.measurements import _result
    if not math.isfinite(value) or value < 0:
        raise ValueError("CAD 参考测量未得到有效有限非负数值")
    if path is not None and not all(math.isfinite(c) for point in path for c in point):
        raise ValueError("CAD 最近点路径未得到有效有限坐标")
    label = _LABELS[tool]
    if tool.startswith("axis_"):
        other = {"axis_line": "支承直线" if reference == "support" else "有限边",
                 "axis_face": "支承平面" if reference == "support" else "有限面"}.get(tool)
        label += "（无限轴" + ("/" + other if other else "") + "）"
    elif reference == "support" and tool in {"point_line", "point_face", "line_line", "line_face", "face_face"}:
        label += "（" + {"point_line": "支承直线", "point_face": "支承平面", "line_line": "支承直线",
                         "line_face": "支承直线/平面", "face_face": "支承平面"}[tool] + "）"
    return [_result(label, value, "deg" if angle else "mm",
                    definition + "；原装配 CAD 坐标", picks, () if path is None else (path,))]


def measure_references(document, tool, picks, *, reference="finite") -> list[Measurement]:
    """Measure verified picks with finite geometry or explicit support references.

    Each operation needs two ordered picks. Axes are always infinite; for
    axis_line/axis_face, ``reference`` controls only the other edge/face.
    Angles ignore orientation and use true line/plane directions, 0..90 deg.
    """
    if tool not in _TOOLS:
        raise ValueError("不支持的 CAD 参考测量工具")
    if reference not in {"finite", "support"}:
        raise ValueError("参考模式必须为有限几何 finite 或延伸参考 support")
    picks = tuple(picks)
    if len(picks) != 2:
        raise ValueError("此参考测量需要选择 2 项几何")
    shapes = [resolve_pick(document, pick) for pick in picks]

    if tool == "center_distance":
        centers = [_xyz(_circle(document, pick, shape).Location())
                   for pick, shape in zip(picks, shapes)]
        return _measurement(tool, math.dist(*centers),
                            "两个真实 CAD 圆/圆弧所在圆的三维圆心欧氏距离；允许不同平面，不是孔壁或轴间距",
                            picks, tuple(centers))

    if tool in {"line_angle", "face_angle", "line_plane_angle"}:
        first_reader = _plane if tool == "face_angle" else _line
        second_reader = _line if tool == "line_angle" else _plane
        first = first_reader(document, picks[0], shapes[0])[1]
        second = second_reader(document, picks[1], shapes[1])[1]
        cosine = min(1.0, max(0.0, abs(_dot(first, second))))
        value = math.degrees(math.asin(cosine) if tool == "line_plane_angle" else math.acos(cosine))
        definition = {
            "line_angle": "两条非退化 CAD 直线方向的无向较小夹角，范围 0..90°",
            "face_angle": "两个真实 CAD 平面法向的无向较小夹角，范围 0..90°；面朝向不影响结果",
            "line_plane_angle": "真实 CAD 直线与平面的无向较小夹角 asin(abs(直线单位方向·平面单位法向))，范围 0..90°；平行为0，垂直为90，面朝向不影响结果",
        }[tool]
        return _measurement(tool, value, definition, picks, angle=True)

    if tool.startswith("axis_"):
        axis, source = _axis(document, picks[0], shapes[0])
        definition = source + "（无限延伸；不自动认定为功能孔）与"
        if tool == "axis_axis":
            other, other_source = _axis(document, picks[1], shapes[1])
            if all(p.kind == "face" for p in picks) and math.hypot(*_cross(axis[1], other[1])) == 0:
                # Anchor near the clicks, not at the (possibly remote) cone apex.
                points = [p.point for p in picks if p.point is not None]
                origin = axis[0]
                if points:
                    mid = tuple(sum(coords) / len(points) for coords in zip(*points))
                    origin = _point_line(mid, axis)[1]
                path = _point_line(origin, other)
                from ima.cad.measurements import _result
                return [_result("孔中心距", math.dist(*path), "mm",
                                source + "与" + other_source + "的垂直距离（平行轴）",
                                picks, (path,))]
            path = _line_line(axis, other)
            definition += other_source + "（无限延伸）的最短距离"
        elif tool == "axis_point":
            point = point_for_pick(document, picks[1])
            path = tuple(reversed(_point_line(point, axis)))
            definition += "确切 CAD 点的最短距离"
        elif reference == "support":
            reader = _line if tool == "axis_line" else _plane
            other = reader(document, picks[1], shapes[1])
            path = (_line_line if tool == "axis_line" else _line_plane)(axis, other)
            definition += ("无限支承直线" if tool == "axis_line" else "无限支承平面") + "的最短距离"
        else:
            (_edge if tool == "axis_line" else _face)(document, picks[1], shapes[1])
            origin, direction = axis
            infinite_edge = BRepBuilderAPI_MakeEdge(gp_Lin(gp_Pnt(*origin), gp_Dir(*direction))).Edge()
            value, path = _native_distance(infinite_edge, shapes[1])
            definition += ("有限修剪 CAD 边" if tool == "axis_line" else "有限修剪 CAD 面") + "的精确最短距离"
            return _measurement(tool, value, definition, picks, path, reference=reference)
        return _measurement(tool, math.dist(*path), definition, picks, path, reference=reference)

    first_kind, second_kind = tool.split("_")
    if reference == "support":
        readers = {"line": _line, "face": _plane}
        if first_kind == "point":
            first = point_for_pick(document, picks[0])
            point_name = "确切 CAD 点"
        else:
            first = readers[first_kind](document, picks[0], shapes[0])
            point_name = "无限支承直线" if first_kind == "line" else "无限支承平面"
        second = readers[second_kind](document, picks[1], shapes[1])
        operation = {"point_line": _point_line, "point_face": _point_plane,
                     "line_line": _line_line, "line_face": _line_plane, "face_face": _plane_plane}[tool]
        path = operation(first, second)
        definition = point_name + "与" + ("无限支承直线" if second_kind == "line" else "无限支承平面") + "的最短距离；显式延伸参考"
        return _measurement(tool, math.dist(*path), definition, picks, path, reference=reference)

    finite_shapes = list(shapes)
    names = []
    for index, kind in enumerate((first_kind, second_kind)):
        if kind == "point":
            point = point_for_pick(document, picks[index])
            finite_shapes[index] = BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Vertex()
            names.append("确切 CAD 点")
        else:
            (_edge if kind == "line" else _face)(document, picks[index], shapes[index])
            names.append("有限修剪 CAD 边" if kind == "line" else "有限修剪 CAD 面")
    value, path = _native_distance(*finite_shapes)
    return _measurement(tool, value, "与".join(names) + "集合的精确最短距离；不延伸，不代表物理壁厚", picks, path)
