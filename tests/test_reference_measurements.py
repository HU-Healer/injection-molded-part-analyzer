"""Analytical reference geometry; generated CAD only, with independent truths."""
import importlib
import importlib.util
import math

import pytest
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeVertex,
)
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeSphere
from OCP.GeomAbs import GeomAbs_Cylinder
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt

from ima.cad.selection import GeometryPick, subshapes
from ima.cad.step_reader import CadDocument
from ima.cad.topology import BodyGeometry, bounds, faces
from ima.domain.models import Body, Project
from tests.cad_fixtures import tube
from tests.view_cad_fixtures import bezier_face, parsed_document, plane_face


def api():
    assert importlib.util.find_spec("ima.cad.reference_measurements") is not None, (
        "新增 CAD 参考测量 API 尚未实现"
    )
    module = importlib.import_module("ima.cad.reference_measurements")
    assert callable(getattr(module, "measure_references", None)), "缺少参考测量入口"
    return module.measure_references


def native_document(*shapes):
    """Use actual native B-reps, including edges STEP's display reader omits."""
    project = Project()
    geometries = {}
    for index, shape in enumerate(shapes):
        body_id = f"synthetic-{index}"
        shape_faces = faces(shape)
        project.bodies.append(Body(body_id, body_id, "surface", bbox=bounds(shape),
                                   face_count=len(shape_faces)))
        geometries[body_id] = BodyGeometry(shape, shape_faces)
    return CadDocument(project, geometries)


def edge(start, end):
    return BRepBuilderAPI_MakeEdge(gp_Pnt(*start), gp_Pnt(*end)).Edge()


def vertex(point):
    return BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Vertex()


def patch(*corners):
    wire = BRepBuilderAPI_MakePolygon()
    for corner in corners:
        wire.Add(gp_Pnt(*corner))
    wire.Close()
    return BRepBuilderAPI_MakeFace(wire.Wire()).Face()


def xy_patch(x=0, y=0, z=0, size=1):
    return patch((x, y, z), (x + size, y, z),
                 (x + size, y + size, z), (x, y + size, z))


def circle(center=(0, 0, 0), normal=(0, 0, 1), radius=2, end=2 * math.pi):
    return BRepBuilderAPI_MakeEdge(
        gp_Circ(gp_Ax2(gp_Pnt(*center), gp_Dir(*normal)), radius), 0, end
    ).Edge()


def pick(index, kind, subindex=1, point=None):
    return GeometryPick(f"synthetic-{index}", kind, subindex, point)


def one(document, tool, picks, reference="finite"):
    results = api()(document, tool, picks, reference=reference)
    from ima.cad.measurements import Measurement
    assert len(results) == 1 and isinstance(results[0], Measurement)
    assert results[0].picks == tuple(picks)
    return results[0]


def check_distance(result, expected):
    assert result.unit == "mm"
    assert math.isfinite(result.value) and result.value >= 0
    assert result.value == pytest.approx(expected, abs=1e-7)
    assert len(result.paths) == 1
    first, second = result.paths[0]
    assert all(math.isfinite(c) for point in (first, second) for c in point)
    assert math.dist(first, second) == pytest.approx(expected, abs=1e-7)


def test_point_to_trimmed_segment_differs_from_infinite_support():
    doc = native_document(vertex((3, 4, 0)), edge((0, 0, 0), (1, 0, 0)))
    picks = [pick(0, "vertex"), pick(1, "edge")]
    finite = one(doc, "point_line", picks)
    support = one(doc, "point_line", picks, "support")
    check_distance(finite, math.sqrt(20))
    check_distance(support, 4)
    assert finite.paths[0][1] == pytest.approx((1, 0, 0))
    assert support.paths[0][1] == pytest.approx((3, 0, 0))
    assert "有限" in finite.definition and "修剪" in finite.definition
    assert "无限" in support.definition and "支承直线" in support.definition
    assert "支承直线" in support.label


def test_point_to_curve_uses_trimmed_arc_instead_of_chord_or_full_circle():
    doc = native_document(vertex((0, -3, 0)), circle(end=math.pi / 2))
    picks = [pick(0, "vertex"), pick(1, "edge")]
    check_distance(one(doc, "point_line", picks), math.sqrt(13))
    with pytest.raises(ValueError, match="直线|曲线|延伸"):
        api()(doc, "point_line", picks, reference="support")


def test_point_to_trimmed_face_differs_from_infinite_support():
    doc = native_document(vertex((3, 4, 5)), xy_patch())
    picks = [pick(0, "vertex"), pick(1, "face")]
    finite = one(doc, "point_face", picks)
    support = one(doc, "point_face", picks, "support")
    check_distance(finite, math.sqrt(38))
    check_distance(support, 5)
    assert finite.paths[0][1] == pytest.approx((1, 1, 0))
    assert support.paths[0][1] == pytest.approx((3, 4, 0))
    assert "支承平面" in support.definition and "无限" in support.definition
    assert "支承平面" in support.label


def test_imported_annular_face_preserves_trimmed_hole_and_verified_cad_points(tmp_path):
    doc = parsed_document(tmp_path, tube())
    body_id, geometry = next(iter(doc.geometries.items()))
    top = plane_face(geometry, 2, 12)
    bottom = plane_face(geometry, 2, 0)
    picks = [GeometryPick(body_id, "point", bottom, (5, 0, 0)),
             GeometryPick(body_id, "face", top)]
    check_distance(one(doc, "point_face", picks), 12)
    check_distance(one(doc, "point_face", picks, "support"), 12)
    # A second real native body supplies a vertex above the circular void.
    point_doc = native_document(vertex((0, 0, 15)))
    doc.project.bodies.extend(point_doc.project.bodies)
    doc.geometries.update(point_doc.geometries)
    picks[0] = pick(0, "vertex")
    check_distance(one(doc, "point_face", picks), 5)  # 3 vertical, radius 4.
    check_distance(one(doc, "point_face", picks, "support"), 3)


@pytest.mark.parametrize("other,finite,support", [
    (((3, 2, 0), (4, 2, 0)), math.sqrt(8), 2),  # Parallel.
    (((3, 2, 0), (3, 3, 0)), math.sqrt(8), 0),  # Extensions intersect.
    (((5, 2, 3), (5, 3, 3)), math.sqrt(29), 3),  # Skew.
    (((3, 0, 0), (4, 0, 0)), 2, 0),  # Coincident support lines.
])
def test_line_pairs_have_exact_finite_and_infinite_definitions(other, finite, support):
    doc = native_document(edge((0, 0, 0), (1, 0, 0)), edge(*other))
    picks = [pick(0, "edge"), pick(1, "edge")]
    check_distance(one(doc, "line_line", picks), finite)
    check_distance(one(doc, "line_line", picks, "support"), support)


def test_nearly_parallel_support_lines_can_intersect_very_far_from_trims():
    doc = native_document(edge((0, 0, 0), (1, 0, 0)),
                          edge((0, 1, 0), (1, 1 + 1e-9, 0)))
    result = one(doc, "line_line", [pick(0, "edge"), pick(1, "edge")], "support")
    check_distance(result, 0)
    assert abs(result.paths[0][0][0]) > 1e8


@pytest.mark.parametrize("line,finite,support", [
    (((3, 4, 5), (3, 4, 6)), math.sqrt(38), 0),
    (((0, 0, 5), (1, 0, 5)), 5, 5),
    (((0.5, 0.5, -1), (0.5, 0.5, 1)), 0, 0),
])
def test_line_to_face_handles_parallel_intersection_and_finite_bounds(line, finite, support):
    doc = native_document(edge(*line), xy_patch())
    picks = [pick(0, "edge"), pick(1, "face")]
    check_distance(one(doc, "line_face", picks), finite)
    check_distance(one(doc, "line_face", picks, "support"), support)


def test_curve_to_face_is_valid_only_for_finite_distance():
    doc = native_document(circle(center=(0, 0, 5), end=math.pi / 2), xy_patch(size=3))
    picks = [pick(0, "edge"), pick(1, "face")]
    check_distance(one(doc, "line_face", picks), 5)
    with pytest.raises(ValueError, match="直线|曲线|延伸"):
        api()(doc, "line_face", picks, reference="support")


@pytest.mark.parametrize("other,finite,support", [
    (xy_patch(3, 0, 2), math.sqrt(8), 2),
    (patch((3, 0, 2), (3, 1, 2), (3, 1, 3), (3, 0, 3)), math.sqrt(8), 0),
    (xy_patch(3, 0, 0), 2, 0),
])
def test_face_pairs_handle_parallel_and_intersecting_support_planes(other, finite, support):
    doc = native_document(xy_patch(), other)
    picks = [pick(0, "face"), pick(1, "face")]
    check_distance(one(doc, "face_face", picks), finite)
    check_distance(one(doc, "face_face", picks, "support"), support)


def test_nonparallel_plane_path_is_an_actual_intersection_of_both_planes():
    # Plane 1: z=2. Plane 2: y+z=10. Shared line y=8,z=2.
    tilted = patch((0, 10, 0), (1, 10, 0), (1, 9, 1), (0, 9, 1))
    doc = native_document(xy_patch(z=2), tilted)
    result = one(doc, "face_face", [pick(0, "face"), pick(1, "face")], "support")
    check_distance(result, 0)
    for point in result.paths[0]:
        assert point[2] == pytest.approx(2)
        assert point[1] + point[2] == pytest.approx(10)


def test_centers_of_arc_edges_in_different_planes_are_true_3d_centers():
    doc = native_document(circle((1, 2, 3), end=math.pi / 3),
                          circle((4, 6, 15), (1, 0, 0), end=math.pi / 2))
    picks = [pick(0, "edge"), pick(1, "edge")]
    result = one(doc, "center_distance", picks)
    check_distance(result, 13)
    assert result.paths[0][0] == pytest.approx((1, 2, 3))
    assert result.paths[0][1] == pytest.approx((4, 6, 15))
    assert "圆心" in result.definition and "三维" in result.definition


def test_imported_cylinder_axis_is_infinite_and_does_not_claim_hole_recognition(tmp_path):
    shape = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(2, 3, 0), gp_Dir(0, 0, 1)), 2, 1).Shape()
    doc = parsed_document(tmp_path, shape)
    body_id, geometry = next(iter(doc.geometries.items()))
    index = next(i for i, face in enumerate(geometry.faces, 1)
                 if BRepAdaptor_Surface(face).GetType() == GeomAbs_Cylinder)
    point_doc = native_document(vertex((5, 7, 1e6)))
    doc.project.bodies.extend(point_doc.project.bodies)
    doc.geometries.update(point_doc.geometries)
    result = one(doc, "axis_point", [GeometryPick(body_id, "face", index), pick(0, "vertex")])
    check_distance(result, 5)
    assert result.paths[0][0] == pytest.approx((2, 3, 1e6))
    assert "无限" in result.definition and "数学轴" in result.definition
    assert "功能孔" in result.definition
    assert "无限轴" in result.label


def test_circle_normal_defines_axis_even_for_partial_arc_in_a_different_plane():
    doc = native_document(circle((2, 3, 4), (1, 0, 0), end=math.pi / 3),
                          vertex((9, 6, 8)))
    result = one(doc, "axis_point", [pick(0, "edge"), pick(1, "vertex")])
    check_distance(result, 5)
    assert result.paths[0][0] == pytest.approx((9, 3, 4))
    assert "圆" in result.definition


@pytest.mark.parametrize("center,normal,expected", [
    ((0, 0, 1000), (0, 0, 1), 0),  # Same mathematical axis, different centers.
    ((3, 4, 1000), (0, 0, 1), 5),  # Parallel offset.
    ((0, 3, 1000), (1, 0, 0), 3),  # Skew axes.
    ((0, 0, 1000), (1, 0, 0), 0),  # Intersecting axes.
])
def test_axis_axis_uses_infinite_axes_and_not_three_dimensional_circle_centers(center, normal, expected):
    doc = native_document(circle(), circle(center, normal, end=math.pi / 2))
    result = one(doc, "axis_axis", [pick(0, "edge"), pick(1, "edge")])
    check_distance(result, expected)
    assert "无限" in result.definition and "数学轴" in result.definition
    assert "无限轴" in result.label


def test_axis_axis_can_mix_real_cylindrical_faces_and_circular_arcs():
    cylinder = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(3, 4, 0), gp_Dir(0, 0, 1)), 2, 7).Shape()
    doc = native_document(cylinder, circle((0, 0, 1000), end=math.pi / 3))
    index = next(i for i, face in enumerate(doc.geometries["synthetic-0"].faces, 1)
                 if BRepAdaptor_Surface(face).GetType() == GeomAbs_Cylinder)
    check_distance(one(doc, "axis_axis", [pick(0, "face", index), pick(1, "edge")]), 5)


@pytest.mark.parametrize("line,finite,support", [
    (((10, 0, 1e6), (20, 0, 1e6)), 10, 0),
    (((3, 4, 1e6), (3, 4, 1e6 + 1)), 5, 5),
    (((0, 0, 1e6), (0, 0, 1e6 + 1)), 0, 0),
])
def test_infinite_axis_to_finite_or_support_line_without_large_segment_approximation(line, finite, support):
    doc = native_document(circle(), edge(*line))
    picks = [pick(0, "edge"), pick(1, "edge")]
    finite_result = one(doc, "axis_line", picks)
    support_result = one(doc, "axis_line", picks, "support")
    check_distance(finite_result, finite)
    check_distance(support_result, support)
    assert "无限" in finite_result.definition and "有限" in finite_result.definition
    assert "支承直线" in support_result.definition
    assert "无限轴" in finite_result.label and "有限边" in finite_result.label
    assert "无限轴" in support_result.label and "支承直线" in support_result.label


def test_infinite_axis_to_finite_circle_has_native_curve_minimum():
    doc = native_document(circle(radius=2), circle((0, 0, 1e6), radius=5))
    picks = [pick(0, "edge"), pick(1, "edge")]
    check_distance(one(doc, "axis_line", picks), 5)
    with pytest.raises(ValueError, match="直线|曲线|延伸"):
        api()(doc, "axis_line", picks, reference="support")


def test_infinite_axis_to_finite_or_support_face_has_distinct_path():
    doc = native_document(circle(), xy_patch(3, 4, 1e6))
    picks = [pick(0, "edge"), pick(1, "face")]
    finite = one(doc, "axis_face", picks)
    support = one(doc, "axis_face", picks, "support")
    check_distance(finite, 5)
    check_distance(support, 0)
    assert finite.paths[0][1] == pytest.approx((3, 4, 1e6))
    assert support.paths[0][1] == pytest.approx((0, 0, 1e6))
    assert "支承平面" in support.definition
    assert "无限轴" in finite.label and "有限面" in finite.label
    assert "无限轴" in support.label and "支承平面" in support.label


def test_axis_crossing_trimmed_face_hole_measures_to_inner_rim_not_support_plane():
    doc = native_document(circle(), tube())
    top = plane_face(doc.geometries["synthetic-1"], 2, 12)
    picks = [pick(0, "edge"), pick(1, "face", top)]
    check_distance(one(doc, "axis_face", picks), 4)
    check_distance(one(doc, "axis_face", picks, "support"), 0)


def test_finite_freeform_face_remains_a_real_cad_distance_reference():
    # All Bezier surface coordinates satisfy x,y,z>=0 and include (0,0,0),
    # hence (-3,-4,0) has a unique minimum distance 5 at that native corner.
    doc = native_document(vertex((-3, -4, 0)), bezier_face())
    check_distance(one(doc, "point_face", [pick(0, "vertex"), pick(1, "face")]), 5)


def test_infinite_axis_to_cylindrical_trimmed_face_is_valid_finite_distance():
    cylinder = BRepPrimAPI_MakeCylinder(5, 7).Shape()
    doc = native_document(circle(), cylinder)
    face_index = next(i for i, face in enumerate(doc.geometries["synthetic-1"].faces, 1)
                      if BRepAdaptor_Surface(face).GetType() == GeomAbs_Cylinder)
    picks = [pick(0, "edge"), pick(1, "face", face_index)]
    check_distance(one(doc, "axis_face", picks), 5)
    with pytest.raises(ValueError, match="平面|曲面|延伸"):
        api()(doc, "axis_face", picks, reference="support")


@pytest.mark.parametrize("angle,expected", [(0, 0), (30, 30), (90, 90), (120, 60), (180, 0)])
def test_line_angle_is_unoriented_smaller_angle(angle, expected):
    radians = math.radians(angle)
    doc = native_document(edge((0, 0, 0), (1, 0, 0)),
                          edge((3, 0, 0), (3 + math.cos(radians), math.sin(radians), 0)))
    result = one(doc, "line_angle", [pick(0, "edge"), pick(1, "edge")])
    assert result.value == pytest.approx(expected, abs=1e-6)
    assert result.unit == "deg"
    assert "无向" in result.definition and "0..90" in result.definition


@pytest.mark.parametrize("angle", [0, 30, 90])
@pytest.mark.parametrize("reverse", [False, True])
def test_face_angle_is_orientation_independent(angle, reverse):
    radians = math.radians(angle)
    tilted = patch((0, 0, 3), (1, 0, 3),
                   (1, math.cos(radians), 3 + math.sin(radians)),
                   (0, math.cos(radians), 3 + math.sin(radians)))
    if reverse:
        tilted = tilted.Reversed()
    doc = native_document(xy_patch(), tilted)
    result = one(doc, "face_angle", [pick(0, "face"), pick(1, "face")])
    assert result.value == pytest.approx(angle, abs=1e-6)
    assert result.unit == "deg" and "0..90" in result.definition


@pytest.mark.parametrize("angle", [0, 30, 90])
@pytest.mark.parametrize("reverse", [False, True])
def test_line_plane_angle_measures_plane_inclination_and_not_normal_angle(angle, reverse):
    radians = math.radians(angle)
    face = xy_patch()
    if reverse:
        face = face.Reversed()
    doc = native_document(edge((0, 0, 2), (math.cos(radians), 0, 2 + math.sin(radians))), face)
    result = one(doc, "line_plane_angle", [pick(0, "edge"), pick(1, "face")])
    assert result.value == pytest.approx(angle, abs=1e-6)
    assert result.unit == "deg"
    assert "0..90" in result.definition and "直线" in result.definition


@pytest.mark.parametrize("tool,kinds", [
    ("point_line", ("vertex", "face")), ("point_face", ("vertex", "edge")),
    ("line_line", ("edge", "face")), ("line_face", ("face", "face")),
    ("face_face", ("edge", "face")), ("center_distance", ("edge", "face")),
    ("axis_line", ("edge", "face")), ("axis_face", ("edge", "edge")),
    ("line_angle", ("face", "face")), ("face_angle", ("edge", "face")),
    ("line_plane_angle", ("face", "edge")),
])
def test_reference_tools_reject_wrong_topology_kind(tool, kinds):
    from tests.cad_fixtures import plate
    doc = native_document(plate())
    with pytest.raises(ValueError, match="点|边|线|面|圆|选择"):
        api()(doc, tool, [pick(0, kind) for kind in kinds])


@pytest.mark.parametrize("tool", ["center_distance", "axis_point"])
def test_non_circular_edge_cannot_supply_circle_center_or_axis(tool):
    doc = native_document(edge((0, 0, 0), (1, 0, 0)), vertex((2, 3, 4)))
    second = pick(0, "edge") if tool == "center_distance" else pick(1, "vertex")
    with pytest.raises(ValueError, match="圆|轴|不适用"):
        api()(doc, tool, [pick(0, "edge"), second])


def test_cylinder_surface_does_not_have_one_unique_circle_center():
    doc = native_document(BRepPrimAPI_MakeCylinder(2, 3).Shape(), circle())
    index = next(i for i, face in enumerate(doc.geometries["synthetic-0"].faces, 1)
                 if BRepAdaptor_Surface(face).GetType() == GeomAbs_Cylinder)
    with pytest.raises(ValueError, match="圆|边|圆心"):
        api()(doc, "center_distance", [pick(0, "face", index), pick(1, "edge")])


@pytest.mark.parametrize("tool", ["point_face", "face_face", "face_angle", "line_plane_angle", "axis_point"])
def test_freeform_face_cannot_be_a_plane_or_cylinder_reference(tool):
    doc = native_document(bezier_face(), vertex((3, 4, 5)), edge((0, 0, 0), (1, 0, 0)), xy_patch())
    picks = {
        "point_face": [pick(1, "vertex"), pick(0, "face")],
        "face_face": [pick(0, "face"), pick(3, "face")],
        "face_angle": [pick(0, "face"), pick(3, "face")],
        "line_plane_angle": [pick(2, "edge"), pick(0, "face")],
        "axis_point": [pick(0, "face"), pick(1, "vertex")],
    }[tool]
    with pytest.raises(ValueError, match="平面|曲面|圆柱|不适用"):
        api()(doc, tool, picks, reference="support")


@pytest.mark.parametrize("tool", ["line_angle", "line_plane_angle"])
def test_circle_tangent_is_not_invented_for_angles(tool):
    doc = native_document(circle(), edge((0, 0, 0), (1, 0, 0)), xy_patch())
    second = pick(1, "edge") if tool == "line_angle" else pick(2, "face")
    with pytest.raises(ValueError, match="直线|曲线|切向"):
        api()(doc, tool, [pick(0, "edge"), second])


@pytest.mark.parametrize("tool", ["point_line", "line_angle", "center_distance", "axis_point"])
def test_degenerate_native_edges_are_rejected_before_curve_adaptation(tool):
    doc = native_document(BRepPrimAPI_MakeSphere(3).Shape(), vertex((3, 4, 5)),
                          edge((0, 0, 0), (1, 0, 0)))
    index = next(i for i, item in enumerate(subshapes(doc.geometries["synthetic-0"], "edge"), 1)
                 if BRep_Tool.Degenerated_s(item))
    degenerate = pick(0, "edge", index)
    picks = {
        "point_line": [pick(1, "vertex"), degenerate],
        "line_angle": [degenerate, pick(2, "edge")],
        "center_distance": [degenerate, degenerate],
        "axis_point": [degenerate, pick(1, "vertex")],
    }[tool]
    with pytest.raises(ValueError, match="退化"):
        api()(doc, tool, picks)


@pytest.mark.parametrize("invalid", [
    GeometryPick("missing", "edge", 1), GeometryPick("synthetic-1", "edge", 99),
    GeometryPick("synthetic-1", "edge", 0), GeometryPick("synthetic-1", "edge", True),
    GeometryPick("synthetic-1", "edge", 1, (5, 0, 0)),
])
def test_every_reference_pick_resolves_and_checks_attached_coordinates(invalid):
    doc = native_document(edge((0, 0, 0), (1, 0, 0)), edge((0, 1, 0), (1, 1, 0)))
    with pytest.raises(ValueError, match="引用|编号|点|几何"):
        api()(doc, "line_angle", [pick(0, "edge"), invalid])


def test_point_references_require_native_point_verification():
    doc = native_document(xy_patch(), edge((0, 0, 1), (1, 0, 1)))
    for point in [None, (math.nan, 0, 0), (0.5, 0.5, 0.1), (2, 2, 0)]:
        with pytest.raises(ValueError, match="确切|有限|坐标|修剪|面上|几何上"):
            api()(doc, "point_line", [pick(0, "point", point=point), pick(1, "edge")])


@pytest.mark.parametrize("tool,picks,reference", [
    ("unknown", [], "finite"), ("point_line", [], "finite"),
    ("point_line", [pick(0, "vertex")], "finite"),
    ("point_line", [pick(0, "vertex"), pick(1, "edge")], "guess"),
])
def test_bad_tool_count_or_reference_reports_clear_input_error(tool, picks, reference):
    doc = native_document(vertex((0, 1, 0)), edge((0, 0, 0), (1, 0, 0)))
    with pytest.raises(ValueError, match="工具|选择|需要|参考"):
        api()(doc, tool, picks, reference=reference)


@pytest.mark.parametrize("bad_value", [math.nan, math.inf, -1.0])
def test_native_extrema_nonfinite_or_negative_result_is_rejected(monkeypatch, bad_value):
    api()
    module = importlib.import_module("ima.cad.reference_measurements")

    class InvalidExtrema:
        def __init__(self, *args):
            pass

        def Perform(self):
            pass

        def IsDone(self):
            return True

        def NbSolution(self):
            return 1

        def Value(self):
            return bad_value

        def PointOnShape1(self, index):
            return gp_Pnt(0, 1, 0)

        def PointOnShape2(self, index):
            return gp_Pnt(0, 0, 0)

    monkeypatch.setattr(module, "BRepExtrema_DistShapeShape", InvalidExtrema)
    doc = native_document(vertex((0, 1, 0)), edge((0, 0, 0), (1, 0, 0)))
    with pytest.raises(ValueError, match="有限|负|有效"):
        api()(doc, "point_line", [pick(0, "vertex"), pick(1, "edge")])
