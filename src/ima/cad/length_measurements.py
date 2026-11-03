"""Exact lengths of original, trimmed B-rep edges and boundaries."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_Line
from OCP.Precision import Precision
from OCP.Standard import Standard_NullObject
from OCP.TopAbs import TopAbs_EDGE, TopAbs_WIRE
from OCP.TopoDS import TopoDS

from ima.cad.selection import _body_geometry, _unique_shapes, resolve_pick

if TYPE_CHECKING:
    from ima.cad.measurements import Measurement


_KINDS = {
    "edge_length": "edge",
    "wire_perimeter": "wire",
    "face_outer_perimeter": "face",
    "face_perimeter": "face",
}


def _edge_properties(geometry, edge):
    if BRep_Tool.Degenerated_s(edge):
        return None, geometry.exact_length(edge)
    try:
        curve = BRepAdaptor_Curve(edge)
    except Standard_NullObject:
        raise ValueError("所选 CAD 边没有真实三维曲线，无法计算修剪长度") from None
    parameters = (curve.FirstParameter(), curve.LastParameter())
    if any(not math.isfinite(value) or Precision.IsInfinite_s(value) for value in parameters):
        raise ValueError("所选 CAD 边没有有限修剪范围，无法计算有限长度")
    value = geometry.exact_length(edge)
    if not math.isfinite(value) or value < 0:
        raise ValueError("CAD 边长不是有效有限数值")
    return curve, value


def _boundary_length(geometry, shape):
    # MapShapes ignores orientation and repeated occurrences of the same
    # TShape/location. A seam is consequently integrated only once.
    edges = [TopoDS.Edge_s(item) for item in _unique_shapes(shape, TopAbs_EDGE)]
    lengths = [_edge_properties(geometry, edge)[1] for edge in edges]
    value = math.fsum(lengths)
    # Collapsed native edges contribute zero, but cannot define a length by
    # themselves. Do not infer a missing boundary from a box or surface area.
    if not math.isfinite(value) or value <= 1e-10:
        raise ValueError("所选边界没有非退化 CAD 边，无法计算长度")
    return value


def _outer_wire(face):
    # OuterWire alone chooses one wire even on malformed faces with multiple
    # disjoint outside loops. Require a valid trimmed face before trusting it.
    wires = _unique_shapes(face, TopAbs_WIRE)
    if not wires or not BRepCheck_Analyzer(face).IsValid():
        raise ValueError("所选面缺少有效、唯一且可靠的 CAD 外环")
    outer = BRepTools.OuterWire_s(face)
    if outer.IsNull() or sum(item.IsSame(outer) for item in wires) != 1:
        raise ValueError("无法确认所选面具有唯一可靠的 CAD 外环")
    return outer


def measure_length(document, tool, picks) -> list[Measurement]:
    """Return existing Measurement records without changing source geometry.

    Wire values are unique-edge sums, including open wires (with an explicit
    definition). A face's outer loop and all inner/outer boundaries are separate
    tools; a three-dimensional body has no implicit, unique perimeter.
    """
    # The main dispatcher may import this service lazily. Keep the record
    # dependency lazy as well so it cannot introduce a dispatcher import cycle.
    from ima.cad.measurements import _result

    if tool not in _KINDS:
        raise ValueError("不支持的长度测量工具")
    picks = tuple(picks)
    if len(picks) != 1:
        raise ValueError("此长度测量需要选择 1 项 CAD 几何")
    pick = picks[0]
    shape = resolve_pick(document, pick)
    if pick.kind == "body":
        raise ValueError("三维实体对象没有唯一周长；请选择原生 CAD 边、wire 或面")
    if pick.kind != _KINDS[tool]:
        raise ValueError({
            "edge": "线测量需要选择一条原生 CAD 边",
            "wire": "wire 周长需要选择一个原生 CAD wire",
            "face": "面边界周长需要选择一张原生 CAD 面",
        }[_KINDS[tool]])
    geometry = _body_geometry(document, pick.body_id)[1]
    if tool == "edge_length":
        edge = TopoDS.Edge_s(shape)
        curve, value = _edge_properties(geometry, edge)
        if not math.isfinite(value) or value <= 1e-10:
            raise ValueError("所选 CAD 边退化，无法计算长度")
        straight = curve.GetType() == GeomAbs_Line
        paths = ((tuple(curve.Value(curve.FirstParameter()).Coord()),
                  tuple(curve.Value(curve.LastParameter()).Coord())),) if straight else ()
        return [_result("直线长度" if straight else "曲线弧长", value, "mm",
                        "所选原生修剪 CAD 边的精确直线长度" if straight else
                        "所选原生修剪 CAD 曲线的真实弧长；不是端点弦长", picks, paths)]
    if tool == "wire_perimeter":
        definition = "所选原生 CAD wire 按唯一 CAD 边的真实修剪长度求和；重复共边和接缝边只累计一次"
        if not BRep_Tool.IsClosed_s(shape):
            definition += "；开放 wire 的路径总长度，不补造闭合边"
        return [_result("wire 轮廓周长", _boundary_length(geometry, shape), "mm", definition, picks)]
    if tool == "face_outer_perimeter":
        boundary = _outer_wire(TopoDS.Face_s(shape))
        return [_result("面外环周长", _boundary_length(geometry, boundary), "mm",
                        "所选原生修剪 CAD 面经可靠外环识别的唯一外环；按唯一 CAD 边真实长度求和，不包含内环", picks)]
    return [_result("面全部边界周长", _boundary_length(geometry, shape), "mm",
                    "所选原生修剪 CAD 面的全部外环与内环边界；按唯一 CAD 边真实长度求和，重复共边和接缝边只累计一次", picks)]
