"""Exact-property reuse with real synthetic CAD; spies keep native results."""
import json

import pytest
from OCP.BRepGProp import BRepGProp
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.GCPnts import GCPnts_AbscissaPoint
from OCP.TopLoc import TopLoc_Location
from OCP.gp import gp_Trsf, gp_Vec

from ima.cad.import_cache import prepare_display_cache, load_display_cache
from ima.cad.measurements import measure
from ima.cad.model_properties import properties
from ima.cad.selection import GeometryPick
from ima.cad.step_reader import CadDocument
from ima.cad.topology import BodyGeometry, faces
from ima.domain.models import Body, Project
from tests.cad_fixtures import plate
from tests.view_cad_fixtures import parsed_document, plane_face


def native_call_counts(monkeypatch):
    counts = {"area": 0, "volume": 0, "length": 0}
    for cls, name, key in [(BRepGProp, "SurfaceProperties_s", "area"),
                           (BRepGProp, "VolumeProperties_s", "volume"),
                           (GCPnts_AbscissaPoint, "Length_s", "length")]:
        native = getattr(cls, name)

        def record(*args, _native=native, _key=key, **kwargs):
            counts[_key] += 1
            return _native(*args, **kwargs)

        monkeypatch.setattr(cls, name, record)
    return counts


def memory_document():
    shape = plate()
    # Untrusted project statistics must never become the exact cache source.
    body = Body("memory", "合成内存板件", "solid", area_mm2=999, volume_mm3=888)
    return CadDocument(Project(bodies=[body], source_units=["mm"]),
                       {body.id: BodyGeometry(shape, faces(shape))})


def test_real_step_source_properties_are_reused_from_first_refresh(tmp_path, monkeypatch):
    document = parsed_document(tmp_path, plate())
    before = document.project.to_dict()
    counts = native_call_counts(monkeypatch)
    for _ in range(2):
        result = properties(document)
        assert result["area_mm2"] == pytest.approx(520)
        assert result["volume_mm3"] == pytest.approx(400)
    assert counts == {"area": 0, "volume": 0, "length": 0}
    assert document.project.to_dict() == before


def test_unseeded_memory_geometry_computes_once_and_ignores_project_numbers(monkeypatch):
    document = memory_document()
    counts = native_call_counts(monkeypatch)
    for _ in range(2):
        result = properties(document)
        assert result["area_mm2"] == pytest.approx(520)
        assert result["volume_mm3"] == pytest.approx(400)
    pick = GeometryPick("memory", "body")
    assert measure(document, "area", [pick])[0].value == pytest.approx(520)
    assert measure(document, "volume", [pick])[0].value == pytest.approx(400)
    assert counts == {"area": 1, "volume": 1, "length": 0}
    assert document.project.bodies[0].area_mm2 == 999


def test_face_and_edge_properties_share_exact_integrals_with_measurements(tmp_path, monkeypatch):
    document = parsed_document(tmp_path, plate())
    body_id, geometry = next(iter(document.geometries.items()))
    counts = native_call_counts(monkeypatch)
    face_pick = GeometryPick(body_id, "face", plane_face(geometry, 2, 2))
    for _ in range(2):
        result = properties(document, pick=face_pick)
        assert result["area_mm2"] == pytest.approx(200)
        assert result["details"]["area_mm2"] == pytest.approx(200)
    assert measure(document, "area", [face_pick])[0].value == pytest.approx(200)
    edge_pick = GeometryPick(body_id, "edge", 1)
    first = properties(document, pick=edge_pick)["details"]["length_mm"]
    assert properties(document, pick=edge_pick)["details"]["length_mm"] == pytest.approx(first)
    assert measure(document, "length", [edge_pick])[0].value == pytest.approx(first)
    assert counts == {"area": 1, "volume": 0, "length": 1}


def test_shape_key_detects_in_place_location_orientation_and_replacement(monkeypatch):
    document = memory_document()
    body, geometry = document.project.bodies[0], document.geometries["memory"]
    body.settings.material = {"density_g_cm3": 1.2, "density_source": "合成数据单"}
    counts = native_call_counts(monkeypatch)
    assert properties(document)["mass_g"] == pytest.approx(.48)
    shift = gp_Trsf()
    shift.SetTranslation(gp_Vec(100, 20, -3))
    geometry.shape.Move(TopLoc_Location(shift))
    geometry.faces = faces(geometry.shape)
    moved = properties(document)
    assert moved["bbox_mm"] == pytest.approx([100, 20, -3, 120, 30, -1])
    assert moved["volume_mm3"] == pytest.approx(400)
    assert counts["area"] == 2 and counts["volume"] == 2
    geometry.shape.Reverse()
    geometry.faces = faces(geometry.shape)
    reversed_result = properties(document)
    assert reversed_result["volume_mm3"] is None and reversed_result["mass_g"] is None
    with pytest.raises(ValueError, match="有限材料域|无穷远|方向"):
        measure(document, "volume", [GeometryPick(body.id, "body")])
    assert counts["area"] == 3 and counts["volume"] == 2
    geometry.shape = BRepPrimAPI_MakeBox(4, 5, 6).Shape()
    geometry.faces = faces(geometry.shape)
    replaced = properties(document)
    assert replaced["area_mm2"] == pytest.approx(148)
    assert replaced["volume_mm3"] == pytest.approx(120)
    assert counts["area"] == 4 and counts["volume"] == 3


def test_material_flags_and_new_triangulation_remain_live(tmp_path, monkeypatch):
    document = parsed_document(tmp_path, plate())
    body, geometry = document.project.bodies[0], next(iter(document.geometries.values()))
    counts = native_call_counts(monkeypatch)
    body.settings.material = {"density_g_cm3": 1.2, "density_source": "合成数据单"}
    assert properties(document)["mass_g"] == pytest.approx(.48)
    body.settings.material["density_g_cm3"] = 2.0
    assert properties(document)["mass_g"] == pytest.approx(.8)
    body.settings.material["density_source"] = " "
    assert properties(document)["mass_g"] is None
    body.valid = False
    assert properties(document)["volume_mm3"] is None
    body.valid, body.kind = True, "surface"
    assert properties(document)["volume_mm3"] is None
    body.kind = "solid"
    assert properties(document)["volume_mm3"] == pytest.approx(400)
    assert properties(document)["mesh"]["triangles"] == 0
    BRepMesh_IncrementalMesh(geometry.shape, .08, False, .25, False)
    assert properties(document)["mesh"]["triangles"] == 12
    assert counts["area"] == 0 and counts["volume"] == 0


def test_strict_cache_worker_statistics_seed_receiver_without_reintegration(tmp_path, monkeypatch):
    document = parsed_document(tmp_path, plate())
    counts = native_call_counts(monkeypatch)
    manifest = prepare_display_cache(document, tmp_path / "cache")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    # The receiver's seed comes from separately recorded worker CAD statistics,
    # never the user-editable Project serialization.
    data["project"]["bodies"][0].update(area_mm2=999, volume_mm3=888)
    manifest.write_text(json.dumps(data), encoding="utf-8")
    restored = load_display_cache(manifest)
    result = properties(restored)
    assert result["area_mm2"] == pytest.approx(520)
    assert result["volume_mm3"] == pytest.approx(400)
    assert counts["area"] == 0 and counts["volume"] == 0


def test_legacy_cache_without_exact_statistics_computes_once(tmp_path, monkeypatch):
    document = parsed_document(tmp_path, plate())
    manifest = prepare_display_cache(document, tmp_path / "legacy-cache")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["items"][0].pop("exact_properties", None)
    manifest.write_text(json.dumps(data), encoding="utf-8")
    counts = native_call_counts(monkeypatch)
    restored = load_display_cache(manifest)
    for _ in range(2):
        result = properties(restored)
        assert result["area_mm2"] == pytest.approx(520)
        assert result["volume_mm3"] == pytest.approx(400)
    assert counts["area"] == 1 and counts["volume"] == 1


@pytest.mark.parametrize("statistics", [
    {"area_mm2": True, "volume_mm3": 400},
    {"area_mm2": 520, "volume_mm3": -400},
    {"area_mm2": float("nan"), "volume_mm3": 400},
    {"area_mm2": 520, "volume_mm3": 10 ** 400},
])
def test_cache_statistics_must_be_finite_numeric_and_in_range(tmp_path, statistics):
    document = parsed_document(tmp_path, plate())
    manifest = prepare_display_cache(document, tmp_path / "invalid-statistics")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["items"][0]["exact_properties"] = statistics
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="属性|统计|有限|范围"):
        load_display_cache(manifest)


def test_cache_statistics_cannot_bypass_strict_face_identity(tmp_path):
    document = parsed_document(tmp_path, plate())
    manifest = prepare_display_cache(document, tmp_path / "bad-identity")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["items"][0]["exact_properties"] = {"area_mm2": 520, "volume_mm3": 400}
    data["items"][0]["face_identities"][0]["brep_sha256"] = "0" * 64
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="面|校验"):
        load_display_cache(manifest)


def test_degenerate_sphere_edge_has_zero_length_and_an_explicit_reason(tmp_path):
    from OCP.BRep import BRep_Tool
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    from ima.cad.selection import subshapes
    document = parsed_document(tmp_path, BRepPrimAPI_MakeSphere(3).Shape())
    body_id, geometry = next(iter(document.geometries.items()))
    edge_id = next(i for i, edge in enumerate(subshapes(geometry, "edge"), 1)
                   if BRep_Tool.Degenerated_s(edge))
    pick = GeometryPick(body_id, "edge", edge_id)
    result = properties(document, pick=pick)
    assert result["details"]["length_mm"] == 0
    assert result["details"]["curve_type"] == "退化边"
    with pytest.raises(ValueError, match="退化"):
        measure(document, "length", [pick])
