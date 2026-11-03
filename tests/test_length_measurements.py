"""Analytical CAD length cases; no display meshes or private STEP input."""
from copy import deepcopy
import importlib.util
import math

import pytest
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeSphere
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Cylinder
from OCP.TopAbs import TopAbs_EDGE, TopAbs_WIRE
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.TopoDS import TopoDS, TopoDS_Edge, TopoDS_Wire
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Lin, gp_Pln, gp_Pnt

from ima.cad.selection import GeometryPick, pick_from_ray, point_for_pick, resolve_pick, subshapes
from ima.cad.step_reader import CadDocument
from ima.cad.topology import BodyGeometry, bounds, face_fingerprints, faces
from ima.domain.models import Body, Project
from tests.view_cad_fixtures import parsed_document, plane_face


def length_api():
    assert importlib.util.find_spec("ima.cad.length_measurements") is not None, "精确长度服务尚未实现"
    from ima.cad.length_measurements import measure_length
    return measure_length


def native_document(shape):
    """Keep deliberate duplicate and degenerate topology unmodified by STEP."""
    geometry = BodyGeometry(shape, faces(shape))
    body = Body(id="synthetic", name="合成长度样件", kind="surface", face_count=len(geometry.faces))
    return CadDocument(Project(bodies=[body]), {body.id: geometry})


def rectangle_wire(x=0, y=0, width=40, height=20):
    polygon = BRepBuilderAPI_MakePolygon()
    for point in ((x, y, 0), (x + width, y, 0), (x + width, y + height, 0), (x, y + height, 0)):
        polygon.Add(gp_Pnt(*point))
    polygon.Close()
    return polygon.Wire()


def unique_edges(shape):
    mapping = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, mapping)
    return [TopoDS.Edge_s(mapping.FindKey(index)) for index in range(1, mapping.Extent() + 1)]


def test_parsed_rectangle_wire_perimeter_is_120_and_references_are_stable(tmp_path):
    measure = length_api()
    document = parsed_document(tmp_path, BRepPrimAPI_MakeBox(40, 20, 2).Shape())
    body_id, geometry = next(iter(document.geometries.items()))
    project_before = deepcopy(document.project.to_dict())
    hashes_before = face_fingerprints(geometry)
    faces_before = list(geometry.faces)
    top = plane_face(geometry, 2, 2)
    expected = BRepTools.OuterWire_s(geometry.face(top))
    wires = subshapes(geometry, "wire")
    assert len(wires) == 6
    wire_index = next(i for i, wire in enumerate(wires, 1) if wire.IsSame(expected))
    pick = GeometryPick(body_id, "wire", wire_index)
    assert resolve_pick(document, pick).IsSame(expected)
    result = measure(document, "wire_perimeter", [pick])[0]
    from ima.cad.measurements import Measurement
    assert isinstance(result, Measurement)
    assert result.value == pytest.approx(120)
    assert result.unit == "mm"
    assert result.picks == (pick,)
    assert "唯一" in result.definition and "CAD" in result.definition
    assert document.project.to_dict() == project_before
    assert face_fingerprints(geometry) == hashes_before
    assert all(first.IsEqual(second) for first, second in zip(faces_before, subshapes(geometry, "face")))


def test_wire_map_matches_native_unique_one_based_map(tmp_path):
    document = parsed_document(tmp_path, BRepPrimAPI_MakeCylinder(5, 7).Shape())
    body_id, geometry = next(iter(document.geometries.items()))
    expected = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(geometry.shape, TopAbs_WIRE, expected)
    actual = subshapes(geometry, "wire")
    assert len(actual) == expected.Extent()
    for index, wire in enumerate(actual, 1):
        assert resolve_pick(document, GeometryPick(body_id, "wire", index)).IsEqual(expected.FindKey(index))


def test_trimmed_quarter_circle_uses_arc_length_and_cached_exact_property(tmp_path):
    measure = length_api()
    document = parsed_document(tmp_path, BRepPrimAPI_MakeCylinder(5, 7, math.pi / 2).Shape())
    body_id, geometry = next(iter(document.geometries.items()))
    index, edge = next((i, edge) for i, edge in enumerate(subshapes(geometry, "edge"), 1)
                       if BRepAdaptor_Curve(edge).GetType() == GeomAbs_Circle)
    pick = GeometryPick(body_id, "edge", index)
    result = measure(document, "edge_length", [pick])[0]
    assert result.value == pytest.approx(5 * math.pi / 2, abs=1e-8)
    assert result.value != pytest.approx(5 * math.sqrt(2))
    assert "弧长" in result.label
    assert any(key.IsEqual(edge) and values.get("length") == pytest.approx(result.value)
               for key, values in geometry._exact_cache)


def test_straight_edge_length_uses_original_assembly_coordinates(tmp_path):
    measure = length_api()
    document = parsed_document(tmp_path, BRepPrimAPI_MakeBox(gp_Pnt(100, -30, 7), 40, 20, 2).Shape())
    body_id, geometry = next(iter(document.geometries.items()))
    index = next(i for i, edge in enumerate(subshapes(geometry, "edge"), 1)
                 if bounds(edge)[3] - bounds(edge)[0] == pytest.approx(40))
    result = measure(document, "edge_length", [GeometryPick(body_id, "edge", index)])[0]
    assert result.value == pytest.approx(40)
    assert "长度" in result.label and "修剪" in result.definition


def test_face_outer_and_all_boundaries_differ_by_hole_circumference(tmp_path):
    measure = length_api()
    block = BRepPrimAPI_MakeBox(40, 20, 2).Shape()
    hole = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(20, 10, -1), gp_Dir(0, 0, 1)), 3, 4).Shape()
    document = parsed_document(tmp_path, BRepAlgoAPI_Cut(block, hole).Shape())
    body_id, geometry = next(iter(document.geometries.items()))
    pick = GeometryPick(body_id, "face", plane_face(geometry, 2, 2))
    outer = measure(document, "face_outer_perimeter", [pick])[0]
    all_boundaries = measure(document, "face_perimeter", [pick])[0]
    assert outer.value == pytest.approx(120)
    assert all_boundaries.value == pytest.approx(120 + 6 * math.pi)
    assert "外环" in outer.label and "外环" in outer.definition
    assert "全部" in all_boundaries.label and "内" in all_boundaries.definition


def test_wire_repeated_shared_edges_are_counted_once_including_reversed_occurrences():
    measure = length_api()
    wire = TopoDS_Wire()
    builder = BRep_Builder()
    builder.MakeWire(wire)
    for edge in unique_edges(rectangle_wire()):
        builder.Add(wire, edge)
        builder.Add(wire, edge.Reversed())
    document = native_document(wire)
    result = measure(document, "wire_perimeter", [GeometryPick("synthetic", "wire", 1)])[0]
    assert result.value == pytest.approx(120)


def test_cylinder_seam_is_not_counted_twice_for_wire_or_face(tmp_path):
    measure = length_api()
    document = parsed_document(tmp_path, BRepPrimAPI_MakeCylinder(5, 7).Shape())
    body_id, geometry = next(iter(document.geometries.items()))
    face_id, face = next((i, face) for i, face in enumerate(geometry.faces, 1)
                         if BRepAdaptor_Surface(face).GetType() == GeomAbs_Cylinder)
    wire = BRepTools.OuterWire_s(face)
    occurrences = TopExp_Explorer(wire, TopAbs_EDGE)
    count = 0
    while occurrences.More():
        count += 1
        occurrences.Next()
    assert count == 4 and len(unique_edges(wire)) == 3
    wire_id = next(i for i, item in enumerate(subshapes(geometry, "wire"), 1) if item.IsSame(wire))
    expected = 20 * math.pi + 7
    assert measure(document, "wire_perimeter", [GeometryPick(body_id, "wire", wire_id)])[0].value == pytest.approx(expected)
    assert measure(document, "face_perimeter", [GeometryPick(body_id, "face", face_id)])[0].value == pytest.approx(expected)


def test_open_wire_reports_unique_native_edge_sum_without_invented_closing_segment():
    measure = length_api()
    polygon = BRepBuilderAPI_MakePolygon(gp_Pnt(0, 0, 0), gp_Pnt(3, 0, 0), gp_Pnt(3, 4, 0))
    document = native_document(polygon.Wire())
    result = measure(document, "wire_perimeter", [GeometryPick("synthetic", "wire", 1)])[0]
    assert result.value == pytest.approx(7)
    assert "开放" in result.definition


@pytest.mark.parametrize("tool,kind", [
    ("edge_length", "face"), ("wire_perimeter", "edge"),
    ("face_outer_perimeter", "wire"), ("face_perimeter", "vertex"),
])
def test_each_length_tool_rejects_inapplicable_geometry(tmp_path, tool, kind):
    measure = length_api()
    document = parsed_document(tmp_path, BRepPrimAPI_MakeBox(40, 20, 2).Shape())
    with pytest.raises(ValueError, match="需要|适用|选择"):
        measure(document, tool, [GeometryPick(document.project.bodies[0].id, kind, 1)])


@pytest.mark.parametrize("tool", ["wire_perimeter", "face_outer_perimeter", "face_perimeter"])
def test_body_has_no_unique_perimeter(tmp_path, tool):
    measure = length_api()
    document = parsed_document(tmp_path, BRepPrimAPI_MakeBox(40, 20, 2).Shape())
    with pytest.raises(ValueError, match="实体|对象|唯一周长"):
        measure(document, tool, [GeometryPick(document.project.bodies[0].id, "body")])


def test_missing_or_ambiguous_face_outer_boundary_is_rejected():
    measure = length_api()
    plane = gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1))
    unbounded = BRepBuilderAPI_MakeFace(plane).Face()
    document = native_document(unbounded)
    with pytest.raises(ValueError, match="外环|边界|唯一"):
        measure(document, "face_outer_perimeter", [GeometryPick("synthetic", "face", 1)])
    # Two disjoint outer loops do not define one valid trimmed face.
    invalid = BRepBuilderAPI_MakeFace(plane, rectangle_wire(), True).Face()
    BRep_Builder().Add(invalid, rectangle_wire(x=50))
    document = native_document(invalid)
    with pytest.raises(ValueError, match="外环|边界|唯一|有效"):
        measure(document, "face_outer_perimeter", [GeometryPick("synthetic", "face", 1)])


def test_degenerate_edge_and_empty_wire_are_rejected():
    measure = length_api()
    document = native_document(BRepPrimAPI_MakeSphere(3).Shape())
    geometry = document.geometries["synthetic"]
    index = next(i for i, edge in enumerate(subshapes(geometry, "edge"), 1) if BRep_Tool.Degenerated_s(edge))
    with pytest.raises(ValueError, match="退化|长度"):
        measure(document, "edge_length", [GeometryPick("synthetic", "edge", index)])
    wire = TopoDS_Wire()
    BRep_Builder().MakeWire(wire)
    with pytest.raises(ValueError, match="退化|边界|边|长度"):
        measure(native_document(wire), "wire_perimeter", [GeometryPick("synthetic", "wire", 1)])


@pytest.mark.parametrize("tool", ["edge_length", "wire_perimeter"])
@pytest.mark.parametrize("edge_kind", ["missing_curve", "unbounded"])
def test_missing_curve_and_unbounded_native_edges_are_not_finite_lengths(tool, edge_kind):
    measure = length_api()
    if edge_kind == "missing_curve":
        edge = TopoDS_Edge()
        BRep_Builder().MakeEdge(edge)
    else:
        edge = BRepBuilderAPI_MakeEdge(gp_Lin(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0))).Edge()
    shape = edge
    if tool == "wire_perimeter":
        shape = TopoDS_Wire()
        builder = BRep_Builder()
        builder.MakeWire(shape)
        builder.Add(shape, edge)
    document = native_document(shape)
    kind = "edge" if tool == "edge_length" else "wire"
    with pytest.raises(ValueError, match="曲线|有限|修剪|退化"):
        measure(document, tool, [GeometryPick("synthetic", kind, 1)])


@pytest.mark.parametrize("index", [0, -1, 999, 1.0, True])
def test_wire_invalid_indices_are_rejected(index):
    document = native_document(rectangle_wire())
    with pytest.raises(ValueError, match="编号|引用"):
        resolve_pick(document, GeometryPick("synthetic", "wire", index))


def test_length_count_unknown_tool_and_stale_body_are_rejected():
    measure = length_api()
    document = native_document(rectangle_wire())
    pick = GeometryPick("synthetic", "wire", 1)
    for picks in ([], [pick, pick]):
        with pytest.raises(ValueError, match="选择|需要"):
            measure(document, "wire_perimeter", picks)
    with pytest.raises(ValueError, match="不支持|工具"):
        measure(document, "invented_length", [pick])
    with pytest.raises(ValueError, match="引用|失效"):
        measure(document, "wire_perimeter", [GeometryPick("removed", "wire", 1)])


def test_wire_point_validation_uses_exact_native_edges():
    document = native_document(rectangle_wire())
    good = GeometryPick("synthetic", "wire", 1, (20, 0, 0))
    assert point_for_pick(document, good) == pytest.approx((20, 0, 0))
    assert resolve_pick(document, good).IsSame(document.geometries["synthetic"].shape)
    for point in ((20, 10, 0), (20, 0, .01), (math.nan, 0, 0)):
        with pytest.raises(ValueError, match="几何|CAD|有限|坐标"):
            resolve_pick(document, GeometryPick("synthetic", "wire", 1, point))


@pytest.mark.parametrize("origin,direction,expected", [
    ((-10, 0, 0), (1, 0, 0), (-5, 0, 0)),
    ((10, 0, 0), (-1, 0, 0), (5, 0, 0)),
])
def test_circle_wire_ray_uses_nearest_depth_among_equal_minimum_solutions(origin, direction, expected):
    edge = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 5)).Edge()
    wire = TopoDS_Wire()
    builder = BRep_Builder()
    builder.MakeWire(wire)
    builder.Add(wire, edge)
    builder.Add(wire, edge.Reversed())
    document = native_document(wire)
    hit = pick_from_ray(document, "synthetic", "wire", 1, origin, direction)
    assert hit.point == pytest.approx(expected)


def test_wire_ray_visibility_only_filters_global_minimum_native_solutions():
    document = native_document(rectangle_wire(width=10, height=10))
    hit = pick_from_ray(document, "synthetic", "wire", 1, (-5, 5, 0), (1, 0, 0),
                        accept_point=lambda point: point[0] > 5)
    assert hit.point == pytest.approx((10, 5, 0))
    # The top/bottom edges are farther from this ray. They cannot replace the
    # clipped-away global minima on the two vertical edges.
    with pytest.raises(ValueError, match="可见|最近|命中"):
        pick_from_ray(document, "synthetic", "wire", 1, (-5, 5, 0), (1, 0, 0),
                      accept_point=lambda point: point[1] > 9)


def test_wire_ray_is_finite_forward_and_stays_on_trimmed_geometry():
    document = native_document(rectangle_wire(width=10, height=10))
    # The infinite line crosses both side edges behind the origin. A half-ray
    # starts at x=20; its nearest native wire point is x=10, not x=0.
    hit = pick_from_ray(document, "synthetic", "wire", 1, (20, 5, 0), (1, 0, 0))
    assert hit.point == pytest.approx((10, 5, 0))
    assert point_for_pick(document, hit) == pytest.approx(hit.point)
    with pytest.raises(ValueError, match="方向|退化"):
        pick_from_ray(document, "synthetic", "wire", 1, (0, 0, 5), (0, 0, 0))


def test_wire_ray_respects_trimmed_arc_instead_of_infinite_support_circle():
    edge = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 5),
                                  0, math.pi / 2).Edge()
    wire = TopoDS_Wire()
    builder = BRep_Builder()
    builder.MakeWire(wire)
    builder.Add(wire, edge)
    document = native_document(wire)
    # The support circle intersects the ray at (-5, 0, 0), outside this arc.
    # The exact trimmed arc's nearest point is its endpoint at (0, 5, 0).
    hit = pick_from_ray(document, "synthetic", "wire", 1, (-5, 0, 10), (0, 0, -1))
    assert hit.point == pytest.approx((0, 5, 0), abs=1e-7)
