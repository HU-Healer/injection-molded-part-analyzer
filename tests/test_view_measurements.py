import math

import pytest
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeSphere
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Cylinder
from OCP.gp import gp_Pnt, gp_Ax2, gp_Dir

from tests.cad_fixtures import plate, tube
from tests.view_cad_fixtures import bezier_face, parsed_document, plane_face


def api():
    from ima.cad.selection import GeometryPick, pick_from_ray, resolve_pick, subshapes
    from ima.cad.measurements import measure
    return GeometryPick, pick_from_ray, resolve_pick, subshapes, measure


def test_parsed_plate_area_volume_and_exact_face_points(tmp_path):
    Pick, _, _, _, measure = api()
    document = parsed_document(tmp_path, plate())
    body_id, geometry = next(iter(document.geometries.items()))
    bottom, top = plane_face(geometry, 2, 0), plane_face(geometry, 2, 2)
    picks = [Pick(body_id, "point", bottom, (10, 5, 0)),
             Pick(body_id, "point", top, (10, 5, 2))]
    distance = measure(document, "point_distance", picks)[0]
    assert distance.value == pytest.approx(2)
    assert distance.unit == "mm"
    assert distance.paths == (((10, 5, 0), (10, 5, 2)),)
    assert distance.picks == tuple(picks)
    assert measure(document, "area", [Pick(body_id, "face", top)])[0].value == pytest.approx(200)
    assert measure(document, "area", [Pick(body_id, "body")])[0].value == pytest.approx(520)
    assert measure(document, "volume", [Pick(body_id, "body")])[0].value == pytest.approx(400)


def test_unique_topology_indices_and_native_vertex_pick(tmp_path):
    Pick, pick_ray, resolve, subshapes, _ = api()
    document = parsed_document(tmp_path, plate())
    body_id, geometry = next(iter(document.geometries.items()))
    assert len(subshapes(geometry, "vertex")) == 8
    assert len(subshapes(geometry, "edge")) == 12
    assert len(subshapes(geometry, "face")) == 6
    pick = pick_ray(document, body_id, "vertex", 1, (-10, -10, 20), (1, 1, -1))
    from OCP.BRep import BRep_Tool
    assert pick.point == pytest.approx(BRep_Tool.Pnt_s(resolve(document, pick)).Coord())
    with pytest.raises(ValueError, match="编号|引用"):
        resolve(document, Pick(body_id, "edge", 0))


def test_ray_intersection_respects_face_hole_and_half_ray(tmp_path):
    Pick, pick_ray, resolve, _, _ = api()
    block = BRepPrimAPI_MakeBox(20, 10, 2).Shape()
    hole = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(10, 5, -1), gp_Dir(0, 0, 1)), 2, 4).Shape()
    document = parsed_document(tmp_path, BRepAlgoAPI_Cut(block, hole).Shape())
    body_id, geometry = next(iter(document.geometries.items()))
    top = plane_face(geometry, 2, 2)
    hit = pick_ray(document, body_id, "point", top, (3, 4, 10), (0, 0, -1))
    assert hit == Pick(body_id, "point", top, (3, 4, 2))
    for origin, direction in [((10, 5, 10), (0, 0, -1)), ((3, 4, 10), (0, 0, 1))]:
        with pytest.raises(ValueError, match="相交|命中"):
            pick_ray(document, body_id, "point", top, origin, direction)
    for xyz in [(10, 5, 2), (3, 4, 2.01), (21, 4, 2)]:
        with pytest.raises(ValueError, match="修剪|面上|表面"):
            resolve(document, Pick(body_id, "point", top, xyz))


def test_trimmed_circle_arc_length_radius_and_diameter_are_cad_values(tmp_path):
    Pick, _, _, subshapes, measure = api()
    document = parsed_document(tmp_path, BRepPrimAPI_MakeCylinder(5, 7, math.pi / 2).Shape())
    body_id, geometry = next(iter(document.geometries.items()))
    circle = next(i for i, edge in enumerate(subshapes(geometry, "edge"), 1)
                  if BRepAdaptor_Curve(edge).GetType() == GeomAbs_Circle)
    pick = Pick(body_id, "edge", circle)
    length = measure(document, "length", [pick])[0]
    assert length.value == pytest.approx(5 * math.pi / 2)
    assert "弧长" in length.label
    assert measure(document, "radius", [pick])[0].value == pytest.approx(5)
    assert measure(document, "diameter", [pick])[0].value == pytest.approx(10)
    face_index = next(i for i, face in enumerate(geometry.faces, 1)
                      if BRepAdaptor_Surface(face).GetType() == GeomAbs_Cylinder)
    assert measure(document, "radius", [Pick(body_id, "face", face_index)])[0].value == pytest.approx(5)
    assert len(measure(document, "quick", [pick])) >= 3


def test_sphere_radius_and_freeform_radius_rejection(tmp_path):
    Pick, _, _, _, measure = api()
    document = parsed_document(tmp_path, BRepPrimAPI_MakeSphere(3).Shape())
    body_id = document.project.bodies[0].id
    assert measure(document, "radius", [Pick(body_id, "face", 1)])[0].value == pytest.approx(3)
    document = parsed_document(tmp_path, bezier_face())
    body_id = document.project.bodies[0].id
    with pytest.raises(ValueError, match="圆|球|不适用"):
        measure(document, "radius", [Pick(body_id, "face", 1)])


def test_face_and_line_angles_and_three_point_angle_have_clear_domains(tmp_path):
    Pick, _, _, subshapes, measure = api()
    document = parsed_document(tmp_path, plate())
    body_id, geometry = next(iter(document.geometries.items()))
    bottom = plane_face(geometry, 2, 0)
    top = plane_face(geometry, 2, 2)
    side = plane_face(geometry, 0, 0)
    angle = measure(document, "angle", [Pick(body_id, "face", bottom), Pick(body_id, "face", top)])[0]
    assert angle.value == pytest.approx(0)
    assert "0" in angle.definition and "90" in angle.definition
    assert measure(document, "angle", [Pick(body_id, "face", bottom), Pick(body_id, "face", side)])[0].value == pytest.approx(90)
    edge_picks = []
    directions = set()
    for i, edge in enumerate(subshapes(geometry, "edge"), 1):
        axis = tuple(round(abs(c)) for c in BRepAdaptor_Curve(edge).Line().Direction().Coord())
        if axis not in directions:
            edge_picks.append(Pick(body_id, "edge", i))
            directions.add(axis)
    assert measure(document, "angle", edge_picks[:2])[0].value == pytest.approx(90)
    points = [Pick(body_id, "point", bottom, xyz) for xyz in [(0, 0, 0), (10, 0, 0), (15, 5, 0)]]
    assert measure(document, "angle", points)[0].value == pytest.approx(135)
    with pytest.raises(ValueError, match="重合|退化"):
        measure(document, "angle", [points[0], points[0], points[2]])


def test_shortest_distance_can_span_objects_without_visibility_filter(tmp_path):
    Pick, _, _, _, measure = api()
    document = parsed_document(tmp_path, plate(), plate(z=10))
    bodies = sorted(document.project.bodies, key=lambda body: body.bbox[2])
    bodies[1].visible = False
    bodies[1].included = False
    result = measure(document, "distance", [Pick(body.id, "body") for body in bodies])[0]
    assert result.value == pytest.approx(8)
    assert math.dist(*result.paths[0]) == pytest.approx(8)
    assert "最短" in result.definition


def test_local_thickness_uses_selected_point_and_first_cavity_boundary(tmp_path):
    Pick, _, _, _, measure = api()
    outer = BRepPrimAPI_MakeBox(20, 10, 12).Shape()
    cavity = BRepPrimAPI_MakeBox(gp_Pnt(2, 2, 2), 16, 6, 11).Shape()
    document = parsed_document(tmp_path, BRepAlgoAPI_Cut(outer, cavity).Shape(), plate(x=21))
    body = next(body for body in document.project.bodies if body.bbox[0] < 1)
    face_id = plane_face(document.geometries[body.id], 0, 0)
    pick = Pick(body.id, "point", face_id, (0, 5, 7))
    result = measure(document, "thickness", [pick])[0]
    assert result.value == pytest.approx(2)
    assert result.paths[0][0] == pytest.approx((0, 5, 7))
    assert result.paths[0][1] == pytest.approx((2, 5, 7))
    assert "局部" in result.definition and "全局" in result.definition


def test_thin_cavity_boundary_is_never_skipped_for_remote_exit(tmp_path):
    Pick, _, _, _, measure = api()
    outer = BRepPrimAPI_MakeBox(20, 10, 12).Shape()
    cavity = BRepPrimAPI_MakeBox(gp_Pnt(2, 2, 2), 1e-6, 6, 8).Shape()
    document = parsed_document(tmp_path, BRepAlgoAPI_Cut(outer, cavity).Shape())
    body_id, geometry = next(iter(document.geometries.items()))
    pick = Pick(body_id, "point", plane_face(geometry, 0, 0), (0, 5, 7))
    try:
        result = measure(document, "thickness", [pick])[0]
    except ValueError as error:
        assert any(term in str(error) for term in ("不确定", "确认", "边界"))
    else:
        assert result.value == pytest.approx(2, abs=1e-7)


def test_tube_normal_thickness_and_open_surface_rejection(tmp_path):
    Pick, pick_ray, _, _, measure = api()
    document = parsed_document(tmp_path, tube())
    body_id, geometry = next(iter(document.geometries.items()))
    outer = next(i for i, face in enumerate(geometry.faces, 1)
                 if BRepAdaptor_Surface(face).GetType() == GeomAbs_Cylinder
                 and BRepAdaptor_Surface(face).Cylinder().Radius() == pytest.approx(6))
    pick = pick_ray(document, body_id, "point", outer, (0, 10, 6), (0, -1, 0))
    assert measure(document, "thickness", [pick])[0].value == pytest.approx(2)
    document = parsed_document(tmp_path, bezier_face())
    body_id = document.project.bodies[0].id
    for tool in ["volume", "thickness"]:
        pick = Pick(body_id, "body") if tool == "volume" else Pick(body_id, "point", 1, (0, 0, 0))
        with pytest.raises(ValueError, match="封闭|实体|不适用"):
            measure(document, tool, [pick])


@pytest.mark.parametrize("tool,pick_count", [("point_distance", 1), ("distance", 1), ("angle", 1)])
def test_incomplete_measurements_report_chinese_input_error(tmp_path, tool, pick_count):
    Pick, _, _, _, measure = api()
    document = parsed_document(tmp_path, plate())
    with pytest.raises(ValueError, match="选择|需要"):
        measure(document, tool, [Pick(document.project.bodies[0].id, "body")] * pick_count)


def test_exact_points_and_ray_direction_must_be_finite(tmp_path):
    Pick, pick_ray, resolve, _, _ = api()
    document = parsed_document(tmp_path, plate())
    body_id, geometry = next(iter(document.geometries.items()))
    face_id = plane_face(geometry, 2, 2)
    with pytest.raises(ValueError, match="有限|坐标"):
        resolve(document, Pick(body_id, "point", face_id, (math.nan, 0, 2)))
    with pytest.raises(ValueError, match="方向|退化"):
        pick_ray(document, body_id, "point", face_id, (1, 1, 5), (0, 0, 0))


def test_ray_visibility_predicate_selects_first_accepted_exact_cad_hit(tmp_path):
    _, pick_ray, _, _, _ = api()
    document = parsed_document(tmp_path, plate())
    body_id = document.project.bodies[0].id
    first = pick_ray(document, body_id, "body", 0, (3, 4, 10), (0, 0, -5))
    assert first.point == pytest.approx((3, 4, 2))
    visible = pick_ray(document, body_id, "body", 0, (3, 4, 10), (0, 0, -5),
                       accept_point=lambda point: point[2] < 1)
    assert visible.point == pytest.approx((3, 4, 0))
    for kind, index in [("body", 0), ("edge", 1), ("vertex", 1)]:
        with pytest.raises(ValueError, match="命中|可见"):
            pick_ray(document, body_id, kind, index, (3, 4, 10), (0, 0, -1),
                     accept_point=lambda point: False)
    document = parsed_document(tmp_path, tube())
    body_id, geometry = next(iter(document.geometries.items()))
    face_id = next(i for i, face in enumerate(geometry.faces, 1)
                   if BRepAdaptor_Surface(face).GetType() == GeomAbs_Cylinder
                   and BRepAdaptor_Surface(face).Cylinder().Radius() == pytest.approx(6))
    visible = pick_ray(document, body_id, "point", face_id, (0, 10, 6), (0, -1, 0),
                       accept_point=lambda point: point[1] < 0)
    assert visible.point == pytest.approx((0, -6, 6))


@pytest.mark.parametrize("scale", [1e-13, 1e308])
def test_ray_direction_scale_does_not_change_exact_hit(tmp_path, scale):
    _, pick_ray, _, _, _ = api()
    document = parsed_document(tmp_path, plate())
    body_id, geometry = next(iter(document.geometries.items()))
    face_id = plane_face(geometry, 2, 2)
    hit = pick_ray(document, body_id, "point", face_id, (3, 4, 10), (0, 0, -scale))
    assert hit.point == pytest.approx((3, 4, 2))


@pytest.mark.parametrize("origin,direction,expected", [
    ((-10, 0, 7), (1, 0, 0), (-5, 0, 7)),
    ((10, 0, 7), (-1, 0, 0), (5, 0, 7)),
])
def test_circle_edge_ray_chooses_nearest_depth_among_equal_distance_solutions(tmp_path, origin, direction, expected):
    _, pick_ray, _, subshapes, _ = api()
    document = parsed_document(tmp_path, BRepPrimAPI_MakeCylinder(5, 7).Shape())
    body_id, geometry = next(iter(document.geometries.items()))
    edge_id = next(i for i, edge in enumerate(subshapes(geometry, "edge"), 1)
                   if BRepAdaptor_Curve(edge).GetType() == GeomAbs_Circle
                   and abs(BRepAdaptor_Curve(edge).Circle().Location().Z() - 7) < 1e-6)
    hit = pick_ray(document, body_id, "edge", edge_id, origin, direction)
    assert hit.point == pytest.approx(expected)


def test_circle_edge_ray_can_choose_later_visible_equal_distance_solution(tmp_path):
    _, pick_ray, _, subshapes, _ = api()
    document = parsed_document(tmp_path, BRepPrimAPI_MakeCylinder(5, 7).Shape())
    body_id, geometry = next(iter(document.geometries.items()))
    edge_id = next(i for i, edge in enumerate(subshapes(geometry, "edge"), 1)
                   if BRepAdaptor_Curve(edge).GetType() == GeomAbs_Circle
                   and abs(BRepAdaptor_Curve(edge).Circle().Location().Z() - 7) < 1e-6)
    hit = pick_ray(document, body_id, "edge", edge_id, (10, 0, 7), (-1, 0, 0),
                   accept_point=lambda point: point[0] < 0)
    assert hit.point == pytest.approx((-5, 0, 7))
    # A different, non-minimal distance to the ray is not an available exact
    # closest solution. Clipping must not invent that alternative curve point.
    with pytest.raises(ValueError, match="可见|命中"):
        pick_ray(document, body_id, "edge", edge_id, (-10, 6, 7), (1, 0, 0),
                 accept_point=lambda point: point[1] < 0)


@pytest.mark.parametrize("tool", ["volume", "thickness"])
def test_reversed_solid_is_not_a_finite_material_domain(tmp_path, tool):
    Pick, _, _, _, measure = api()
    from ima.cad.topology import faces
    document = parsed_document(tmp_path, plate())
    body_id, geometry = next(iter(document.geometries.items()))
    # STEP transfer commonly corrects orientation. Reverse the actual in-memory
    # solid after import to preserve the inside-out finite-domain failure.
    geometry.shape = geometry.shape.Reversed()
    geometry.faces = faces(geometry.shape)
    pick = (Pick(body_id, "body") if tool == "volume" else
            Pick(body_id, "point", plane_face(geometry, 2, 0), (10, 5, 0)))
    with pytest.raises(ValueError, match="有限材料域|无穷远|方向"):
        measure(document, tool, [pick])
