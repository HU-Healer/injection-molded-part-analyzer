"""Synthetic OCCT fixtures with known dimensions; no user's STEP is uploaded."""
import math

import pytest
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf

from ima.cad.topology import BodyGeometry, area, bounds, faces, volume
from ima.domain.models import Body, Feature


def box(x, y, z, dx, dy, dz):
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), dx, dy, dz).Shape()


def fuse(*shapes):
    result = shapes[0]
    for shape in shapes[1:]:
        result = BRepAlgoAPI_Fuse(result, shape).Shape()
    return result


def model(shape, body_id="part"):
    face_list = faces(shape)
    body = Body(id=body_id, name="解析样件", kind="solid", bbox=bounds(shape),
                face_count=len(face_list), area_mm2=area(shape), volume_mm3=volume(shape))
    return body, BodyGeometry(shape, face_list)


def boss_shape(inner_x=0):
    # The bore continues through the 2 mm base; only z=2..12 is boss shell.
    base = box(-10, -10, 0, 20, 20, 2)
    outer = BRepPrimAPI_MakeCylinder(6, 12).Shape()
    bore = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(inner_x, 0, 0), gp_Dir(0, 0, 1)), 4, 12).Shape()
    return BRepAlgoAPI_Cut(fuse(base, outer), bore).Shape()


def rib_shape():
    return fuse(box(0, 0, 0, 20, 20, 2), box(3, 9.5, 2, 14, 1, 8))


def snap_shape():
    # Root at x=0, 20 mm arm, 2 mm thickness, 6 mm width, 2 mm end hook.
    return fuse(box(-3, 0, 0, 3, 8, 8), box(0, 1, 4, 20, 6, 2), box(18, 1, 6, 2, 6, 2))


def recognize(shape):
    from ima.features.recognizer import recognize as run
    body, geometry = model(shape)
    return run(body, geometry)


def test_complete_coaxial_boss_pairs_radii_at_same_height():
    features = [f for f in recognize(boss_shape()) if f.kind == "boss"]
    assert len(features) == 1
    boss = features[0]
    assert boss.id == "part/boss:1"
    assert boss.state == "candidate"
    assert boss.origin == "auto"
    assert boss.dimensions["outer_diameter_mm"] == pytest.approx(12)
    assert boss.dimensions["inner_diameter_mm"] == pytest.approx(8)
    assert boss.dimensions["wall_mm"] == pytest.approx(2)
    assert boss.dimensions["height_mm"] == pytest.approx(10)
    assert boss.dimensions["axis"] == pytest.approx([0, 0, 1])
    assert len(boss.face_ids) >= 2 and min(boss.face_ids) >= 1
    assert "同高度" in boss.evidence and "待确认" in boss.evidence
    assert "%" not in boss.evidence


def test_eccentric_bore_is_not_coaxial_boss():
    assert not [f for f in recognize(boss_shape(inner_x=0.5)) if f.kind == "boss"]


def test_single_hole_in_flat_plate_is_not_boss_or_rib():
    shape = BRepAlgoAPI_Cut(box(-10, -10, 0, 20, 20, 2), BRepPrimAPI_MakeCylinder(3, 2).Shape()).Shape()
    assert recognize(shape) == []


def test_joined_cylinder_patches_and_trimmed_rib():
    # An attached web interrupts the outer cylinder, and its sides follow
    # the cylindrical tangency instead of having rectangular boundaries.
    base = box(-17, -12, 0, 34, 24, 2)
    wall = BRepPrimAPI_MakeCylinder(5, 14).Shape()
    web = box(4, -.5, 2, 10, 1, 8)
    bore = BRepPrimAPI_MakeCylinder(3, 14).Shape()
    shape = BRepAlgoAPI_Cut(fuse(base, wall, web), bore).Shape()
    result = recognize(shape)
    bosses = [f for f in result if f.kind == 'boss']
    assert len(bosses) == 1
    assert bosses[0].dimensions['wall_mm'] == pytest.approx(2)
    assert any(f.kind == 'rib' for f in result)


def test_step_notched_rib_does_not_require_exact_rectangles():
    shape = BRepAlgoAPI_Cut(rib_shape(), box(9, 9, 7, 2, 2, 4)).Shape()
    ribs = [f for f in recognize(shape) if f.kind == 'rib']
    assert len(ribs) == 1
    assert ribs[0].dimensions['thickness_mm'] == pytest.approx(1)
    assert ribs[0].state == 'candidate'


def test_independent_plate_has_no_rib_without_base():
    assert recognize(box(0, 0, 0, 20, 10, 1)) == []


def test_supported_rectangular_rib_is_candidate_with_real_dimensions():
    ribs = [f for f in recognize(rib_shape()) if f.kind == "rib"]
    assert len(ribs) == 1
    assert ribs[0].dimensions["thickness_mm"] == pytest.approx(1)
    assert ribs[0].dimensions["height_mm"] == pytest.approx(8)
    assert ribs[0].dimensions["length_mm"] == pytest.approx(14)
    assert ribs[0].state == "candidate"
    assert "基座" in ribs[0].evidence


def test_confirmed_draft_axis_is_explicit_rib_direction_assumption():
    from ima.features.recognizer import recognize as run
    body, geometry = model(rib_shape())
    body.settings.draft_axis = [0, 0, 1]
    body.settings.draft_confirmed = True
    rib = next(f for f in run(body, geometry) if f.kind == "rib")
    assert "已确认出模轴" in rib.evidence


def test_rotated_rib_measures_in_local_plane_frame():
    transform = gp_Trsf()
    transform.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 1, 1)), 0.63)
    shape = BRepBuilderAPI_Transform(rib_shape(), transform, True).Shape()
    ribs = [f for f in recognize(shape) if f.kind == "rib"]
    assert len(ribs) == 1
    assert [ribs[0].dimensions[k] for k in ("thickness_mm", "height_mm", "length_mm")] == pytest.approx([1, 8, 14])


def test_end_hook_and_root_produce_snap_candidate_without_invented_displacement():
    snaps = [f for f in recognize(snap_shape()) if f.kind == "snap"]
    assert len(snaps) == 1
    snap = snaps[0]
    assert snap.state == "candidate"
    assert snap.dimensions["thickness_mm"] == pytest.approx(2)
    assert snap.dimensions["width_mm"] == pytest.approx(6)
    assert snap.dimensions["effective_length_mm"] == pytest.approx(18)
    assert snap.dimensions["hook_height_mm"] == pytest.approx(2)
    assert "required_displacement_mm" not in snap.dimensions
    assert "扣合位移" in snap.evidence


def test_arm_without_hook_is_not_snap():
    shape = fuse(box(-3, 0, 0, 3, 8, 8), box(0, 1, 4, 20, 6, 2))
    assert not [f for f in recognize(shape) if f.kind == "snap"]


def test_recognition_is_stable_and_does_not_replace_manual_records():
    from ima.features.recognizer import recognize as run
    body, geometry = model(boss_shape())
    manual = Feature("manual", body.id, "boss", dimensions={"wall_mm": 1.9}, state="confirmed", origin="manual")
    body.features = [manual]
    first = run(body, geometry)
    second = run(body, geometry)
    assert [f.id for f in first] == [f.id for f in second]
    assert body.features == [manual]
    assert body.features[0].dimensions == {"wall_mm": 1.9}


def test_original_auto_measurements_do_not_alias_editable_coordinate_lists():
    boss = next(f for f in recognize(boss_shape()) if f.kind == "boss")
    original = list(boss.original_dimensions["axis"])
    boss.dimensions["axis"][0] = 1
    assert boss.original_dimensions["axis"] == original


def test_open_surface_does_not_get_solid_features():
    assert recognize(faces(box(0, 0, 0, 20, 10, 1))[0]) == []


def test_draft_recommendation_is_area_normal_heuristic_and_needs_confirmation():
    from ima.features.draft import recommend
    body, geometry = model(box(0, 0, 0, 20, 10, 2))
    candidates = recommend(body, geometry)
    assert len(candidates) == 3
    by_axis = {tuple(c["axis"]): c for c in candidates}
    assert by_axis[(1, 0, 0)]["projected_area_mm2"] == pytest.approx(20)
    assert by_axis[(0, 1, 0)]["projected_area_mm2"] == pytest.approx(40)
    assert by_axis[(0, 0, 1)]["projected_area_mm2"] == pytest.approx(200)
    assert all("未" in c["reason"] and "倒扣" in c["reason"] and "确认" in c["reason"] for c in candidates)
    assert body.settings.draft_axis is None


def test_draft_curve_normals_use_more_than_one_surface_normal():
    from ima.features.draft import recommend
    body, geometry = model(BRepPrimAPI_MakeCylinder(5, 10).Shape())
    by_axis = {tuple(c["axis"]): c["projected_area_mm2"] for c in recommend(body, geometry)}
    assert by_axis[(1, 0, 0)] == pytest.approx(100, rel=0.01)
    assert by_axis[(0, 1, 0)] == pytest.approx(100, rel=0.01)
    assert by_axis[(0, 0, 1)] == pytest.approx(25 * math.pi, rel=0.01)
