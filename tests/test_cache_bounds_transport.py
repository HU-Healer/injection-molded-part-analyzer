"""Decoded CAD bounds have their own validated, runtime-only transport seed."""
import copy
import hashlib
import json
import math

import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.TopLoc import TopLoc_Location
from OCP.gp import gp_Trsf, gp_Vec

from ima.cad import topology
from ima.cad.cache_identity import expected_face_identities
from ima.cad.import_cache import load_display_cache, prepare_display_cache
from ima.cad.topology import BodyGeometry, faces
from tests.test_cache_transport import document_for


def native_bounds_calls(monkeypatch):
    calls = []
    native = topology.bounds

    def record(shape):
        calls.append(1)
        return native(shape)

    monkeypatch.setattr(topology, "bounds", record)
    return calls


def bbox_binding(item, values):
    payload = {"body_id": item["body_id"], "binary_sha256": item["sha256"],
               "face_identities": item["face_identities"], "bounds_mm": values}
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def test_seeded_native_bounds_are_immutable_and_follow_root_epoch(monkeypatch):
    shape = BRepPrimAPI_MakeBox(8, 6, 2).Shape()
    geometry = BodyGeometry(shape, faces(shape))
    values = topology.bounds(shape)
    calls = native_bounds_calls(monkeypatch)
    geometry.seed_exact_bounds(values)
    values[0] = 900
    assert geometry.exact_bounds() == pytest.approx((0, 0, 0, 8, 6, 2))
    assert isinstance(geometry.exact_bounds(), tuple)
    assert calls == []
    offset = gp_Trsf()
    offset.SetTranslation(gp_Vec(10, 20, -3))
    geometry.shape.Move(TopLoc_Location(offset))
    assert geometry.exact_bounds() == pytest.approx((10, 20, -3, 18, 26, -1))
    assert len(calls) == 1
    geometry.shape.Reverse()
    geometry.exact_bounds()
    assert len(calls) == 2
    geometry.shape = BRepPrimAPI_MakeBox(3, 4, 5).Shape()
    assert geometry.exact_bounds() == pytest.approx((0, 0, 0, 3, 4, 5))
    assert len(calls) == 3
    geometry.invalidate_exact_properties()
    geometry.exact_bounds()
    assert len(calls) == 4


@pytest.mark.parametrize("bad", [
    [], [0, 0, 0, 1, 1], [0, 0, 0, 1, 1, 1, 1],
    [False, 0, 0, 1, 1, 1], ["0", 0, 0, 1, 1, 1],
    [0, 0, 0, math.nan, 1, 1], [0, 0, 0, math.inf, 1, 1],
    [0, 0, 0, 10 ** 400, 1, 1], [2, 0, 0, 1, 1, 1],
])
def test_exact_bounds_seed_rejects_invalid_values(bad):
    shape = BRepPrimAPI_MakeBox(8, 6, 2).Shape()
    geometry = BodyGeometry(shape, faces(shape))
    with pytest.raises(ValueError, match="包围盒|范围|有限|数值"):
        geometry.seed_exact_bounds(bad)


def test_worker_decoded_bounds_seed_ignores_editable_project_bbox(tmp_path, monkeypatch):
    document = document_for(BRepPrimAPI_MakeBox(8, 6, 2).Shape())
    manifest = prepare_display_cache(document, tmp_path / "cache")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    item = data["items"][0]
    assert set(item["exact_bbox"]) == {"bounds_mm", "binding_sha256"}
    assert item["exact_bbox"]["binding_sha256"] == bbox_binding(item, item["exact_bbox"]["bounds_mm"])
    assert data["timings"]["cache_prediction_bounds_s"] > 0
    data["project"]["bodies"][0]["bbox"] = [900.] * 6
    manifest.write_text(json.dumps(data), encoding="utf-8")
    calls = native_bounds_calls(monkeypatch)
    restored = load_display_cache(manifest)
    assert restored.project.bodies[0].bbox == [900.] * 6
    assert restored.geometries["synthetic"].exact_bounds() == pytest.approx((0, 0, 0, 8, 6, 2))
    assert calls == []


def test_old_format3_without_bbox_uses_native_bounds_once(tmp_path, monkeypatch):
    document = document_for(BRepPrimAPI_MakeBox(8, 6, 2).Shape())
    manifest = prepare_display_cache(document, tmp_path / "legacy")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["items"][0].pop("exact_bbox", None)
    manifest.write_text(json.dumps(data), encoding="utf-8")
    calls = native_bounds_calls(monkeypatch)
    geometry = load_display_cache(manifest).geometries["synthetic"]
    assert calls == []
    for _ in range(2):
        assert geometry.exact_bounds() == pytest.approx((0, 0, 0, 8, 6, 2))
    assert len(calls) == 1


@pytest.mark.parametrize("change", ["value", "digest", "missing_field", "unknown_field", "null"])
def test_damaged_new_bbox_metadata_is_rejected_without_fallback(tmp_path, change):
    document = document_for(BRepPrimAPI_MakeBox(8, 6, 2).Shape())
    manifest = prepare_display_cache(document, tmp_path / "damaged")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    item = data["items"][0]
    if change == "value":
        item["exact_bbox"]["bounds_mm"][0] += .1
    elif change == "digest":
        item["exact_bbox"]["binding_sha256"] = "0" * 64
    elif change == "missing_field":
        del item["exact_bbox"]["binding_sha256"]
    elif change == "unknown_field":
        item["exact_bbox"]["extra"] = 1
    else:
        item["exact_bbox"] = None
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="包围盒"):
        load_display_cache(manifest)


@pytest.mark.parametrize("bad", [[False, 0, 0, 8, 6, 2], [9, 0, 0, 8, 6, 2]])
def test_bound_digest_does_not_replace_numeric_validation(tmp_path, bad):
    document = document_for(BRepPrimAPI_MakeBox(8, 6, 2).Shape())
    manifest = prepare_display_cache(document, tmp_path / "invalid")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    item = data["items"][0]
    item["exact_bbox"] = {"bounds_mm": bad, "binding_sha256": bbox_binding(item, bad)}
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="包围盒"):
        load_display_cache(manifest)


@pytest.mark.parametrize("different_shape", [False, True])
def test_bbox_metadata_from_another_object_is_rejected(tmp_path, different_shape):
    first = document_for(BRepPrimAPI_MakeBox(8, 6, 2).Shape())
    second = document_for(BRepPrimAPI_MakeBox(7 if different_shape else 8, 6, 2).Shape())
    second.project.bodies[0].id = "another-object"
    second.geometries["another-object"] = second.geometries.pop("synthetic")
    first_manifest = prepare_display_cache(first, tmp_path / "first")
    second_manifest = prepare_display_cache(second, tmp_path / "second")
    data = json.loads(first_manifest.read_text(encoding="utf-8"))
    other = json.loads(second_manifest.read_text(encoding="utf-8"))
    data["items"][0]["exact_bbox"] = copy.deepcopy(other["items"][0]["exact_bbox"])
    first_manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="包围盒"):
        load_display_cache(first_manifest)


def test_optional_decoded_statistics_preserve_face_identity_and_source(tmp_path):
    from OCP.BinTools import BinTools
    document = document_for(BRepPrimAPI_MakeBox(8, 6, 2).Shape())
    geometry = document.geometries["synthetic"]
    encoded = tmp_path / "body.bin"
    assert BinTools.Write_s(geometry.shape, str(encoded))
    expected = expected_face_identities(geometry, document.project.bodies[0].bbox, encoded)
    statistics, timings = {}, {}
    measured = expected_face_identities(geometry, document.project.bodies[0].bbox,
                                        encoded, statistics=statistics, timings=timings)
    assert measured == expected
    assert statistics == {"bounds_mm": pytest.approx((0, 0, 0, 8, 6, 2))}
    assert timings["cache_prediction_bounds_s"] > 0
