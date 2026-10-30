import math

import pytest
from OCP.BRepMesh import BRepMesh_IncrementalMesh

from tests.cad_fixtures import plate
from tests.view_cad_fixtures import bezier_face, parsed_document, plane_face


def test_parsed_plate_properties_use_unique_topology_and_face_mesh_counts(tmp_path):
    from ima.cad.model_properties import properties
    document = parsed_document(tmp_path, plate())
    body_id, geometry = next(iter(document.geometries.items()))
    BRepMesh_IncrementalMesh(geometry.shape, .08, False, .25, False)
    result = properties(document, body_id)
    assert result["bbox_mm"] == pytest.approx([0, 0, 0, 20, 10, 2])
    assert result["dimensions_mm"] == pytest.approx([20, 10, 2])
    assert result["area_mm2"] == pytest.approx(520)
    assert result["volume_mm3"] == pytest.approx(400)
    assert result["topology"] == {"vertices": 8, "edges": 12, "faces": 6}
    assert result["mesh"]["nodes"] == 24
    assert result["mesh"]["triangles"] == 12
    assert "共边" in str(result["details"])
    assert result["units"]["length"] == "mm"
    assert result["source_units"] == document.project.source_units


def test_mass_requires_explicit_density_and_nonempty_source(tmp_path):
    from ima.cad.model_properties import properties
    document = parsed_document(tmp_path, plate())
    body = document.project.bodies[0]
    body.settings.material = {"family": "PC", "density_g_cm3": 1.2}
    result = properties(document, body.id)
    assert result["mass_g"] is None
    assert "来源" in result["mass_reason"]
    body.settings.material["density_source"] = "合成测试材料数据单"
    assert properties(document, body.id)["mass_g"] == pytest.approx(.48)
    for density in [0, -1, math.nan, math.inf, True, "1.2"]:
        body.settings.material["density_g_cm3"] = density
        assert properties(document, body.id)["mass_g"] is None


def test_overall_assembly_uses_all_original_objects_and_no_boolean_union(tmp_path):
    from ima.cad.model_properties import properties
    document = parsed_document(tmp_path, plate(), plate(x=5, z=1))
    for body in document.project.bodies:
        body.visible = False
        body.included = False
        body.settings.material = {"density_g_cm3": 1.2, "density_source": "合成测试数据"}
    result = properties(document)
    assert result["bbox_mm"] == pytest.approx([0, 0, 0, 25, 10, 3])
    assert result["area_mm2"] == pytest.approx(1040)
    assert result["volume_mm3"] == pytest.approx(800)
    assert result["mass_g"] == pytest.approx(.96)
    assert result["topology"] == {"vertices": 16, "edges": 24, "faces": 12}
    assert "全部" in str(result["details"]) and "求和" in str(result["details"])


def test_mixed_solid_and_surface_cannot_claim_complete_volume_or_mass(tmp_path):
    from ima.cad.model_properties import properties
    document = parsed_document(tmp_path, plate(), bezier_face())
    result = properties(document)
    assert result["volume_mm3"] is None
    assert result["mass_g"] is None
    assert any(term in result["volume_reason"] for term in ("开放", "曲面", "完整"))
    assert result["details"]["known_valid_volume_mm3"] == pytest.approx(400)
    assert result["area_mm2"] > 520
    solid = next(body for body in document.project.bodies if body.kind == "solid")
    solid.valid = False
    assert properties(document, solid.id)["volume_mm3"] is None


def test_pick_properties_include_exact_point_edge_length_and_face_area(tmp_path):
    from ima.cad.model_properties import properties
    from ima.cad.selection import GeometryPick, subshapes
    document = parsed_document(tmp_path, plate())
    body_id, geometry = next(iter(document.geometries.items()))
    face_id = plane_face(geometry, 2, 2)
    result = properties(document, pick=GeometryPick(body_id, "point", face_id, (3, 4, 2)))
    assert result["details"]["point_mm"] == [3, 4, 2]
    assert result["bbox_mm"] == pytest.approx([3, 4, 2, 3, 4, 2])
    assert result["volume_mm3"] is None
    result = properties(document, pick=GeometryPick(body_id, "face", face_id))
    assert result["area_mm2"] == pytest.approx(200)
    assert result["details"]["surface_type"] == "平面"
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_AbscissaPoint
    edge = subshapes(geometry, "edge")[0]
    result = properties(document, pick=GeometryPick(body_id, "edge", 1))
    assert result["details"]["length_mm"] == pytest.approx(GCPnts_AbscissaPoint.Length_s(BRepAdaptor_Curve(edge)))
    assert result["topology"] == {"vertices": 2, "edges": 1, "faces": 0}


def test_unknown_object_and_mismatched_pick_are_rejected(tmp_path):
    from ima.cad.model_properties import properties
    from ima.cad.selection import GeometryPick
    document = parsed_document(tmp_path, plate())
    with pytest.raises(ValueError, match="对象|引用"):
        properties(document, "missing")
    with pytest.raises(ValueError, match="对象|一致"):
        properties(document, "missing", GeometryPick(document.project.bodies[0].id, "body"))


def test_density_outside_float_range_remains_unknown_without_raising(tmp_path):
    from ima.cad.model_properties import properties
    document = parsed_document(tmp_path, plate())
    body = document.project.bodies[0]
    body.settings.material = {"density_g_cm3": 10 ** 400, "density_source": "非法数值测试"}
    assert properties(document, body.id)["mass_g"] is None


def test_reversed_solid_cannot_report_positive_volume_or_mass_from_absolute_value(tmp_path):
    from ima.cad.model_properties import properties
    from ima.cad.topology import faces
    from OCP.BRepCheck import BRepCheck_Analyzer
    document = parsed_document(tmp_path, plate())
    body = document.project.bodies[0]
    geometry = document.geometries[body.id]
    geometry.shape = geometry.shape.Reversed()
    geometry.faces = faces(geometry.shape)
    assert BRepCheck_Analyzer(geometry.shape).IsValid()
    body.settings.material = {"density_g_cm3": 1.2, "density_source": "合成测试材料数据单"}
    result = properties(document, body.id)
    assert result["volume_mm3"] is None
    assert result["mass_g"] is None
    assert any(term in result["volume_reason"] for term in ("有限材料域", "无穷远", "方向"))
    overall = properties(document)
    assert overall["volume_mm3"] is None and overall["mass_g"] is None
