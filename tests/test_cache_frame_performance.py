"""Successful frame proofs are local and retain every native dependency."""
import copy
import hashlib
import io
import json
import math

import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BinTools import BinTools
from OCP.Geom import Geom_Plane
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape
from OCP.gp import gp_Ax1, gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec

from ima.cad import cache_geometry
from ima.cad.cache_identity import (
    CacheIdentityError, _matrix, _native_state, expected_face_identities,
)
from ima.cad.import_cache import load_display_cache, prepare_display_cache
from tests.test_cache_transport import document_for


BBOX = [-40.0, -40.0, -40.0, 40.0, 40.0, 40.0]
PREDICTION_STAGES = {
    "cache_prediction_native_decode_s", "cache_prediction_face_enumeration_s",
    "cache_prediction_root_snapshot_s", "cache_prediction_structure_s",
    "cache_prediction_validity_s", "cache_prediction_geometry_s",
    "cache_prediction_bounds_s", "cache_prediction_face_identity_s",
}


def guard_calls(monkeypatch):
    calls = []
    native = cache_geometry._guard_frame

    def record(transform, bbox):
        calls.append(1)
        return native(transform, bbox)

    monkeypatch.setattr(cache_geometry, "_guard_frame", record)
    return calls


def test_identical_complete_native_frames_reuse_successful_guard(monkeypatch):
    calls = guard_calls(monkeypatch)
    check = cache_geometry._GeometryCheck(BBOX)
    for face_id in range(1, 41):
        # Fresh wrappers must still share a proof of the complete state.
        check.frame(gp_Trsf(), TopLoc_Location().Transformation(), face_id)
    assert len(calls) == 1
    assert check.report["frame_references"] == 40
    assert check.report["frame_guard_calls"] == 1
    assert check.report["frame_proof_hits"] == 39


def test_successful_proofs_do_not_survive_a_validator(monkeypatch):
    calls = guard_calls(monkeypatch)
    for _ in range(2):
        check = cache_geometry._GeometryCheck(BBOX)
        check.frame(gp_Trsf(), gp_Trsf(), 1)
        check.frame(gp_Trsf(), gp_Trsf(), 2)
    assert len(calls) == 2


@pytest.mark.parametrize("side", ["before", "after"])
def test_changed_matrix_does_not_reuse_a_successful_frame(side, monkeypatch):
    calls = guard_calls(monkeypatch)
    check = cache_geometry._GeometryCheck(BBOX)
    before, after = gp_Trsf(), gp_Trsf()
    check.frame(before, after, 1)
    changed = before if side == "before" else after
    changed.SetTranslation(gp_Vec(1e-3, 0, 0))
    with pytest.raises(CacheIdentityError) as failure:
        check.frame(before, after, 9)
    assert failure.value.face_id == 9
    assert len(calls) == 2


class StateView:
    """Fault injection for independently observable native decomposition fields."""
    def __init__(self, transform, state):
        self.transform, self.state = transform, state

    def Value(self, row, col):
        return self.transform.Value(row, col)

    def Inverted(self):
        return self.transform.Inverted()

    def Form(self):
        return self.state["form"]

    def ScaleFactor(self):
        return self.state["scale"]

    def HVectorialPart(self):
        values = self.state["hvector"]

        class MatrixView:
            def Value(self, row, col):
                return values[(row - 1) * 3 + col - 1]

        return MatrixView()

    def TranslationPart(self):
        return gp_Vec(*self.state["translation"])


@pytest.mark.parametrize("field", ["form", "scale", "hvector", "translation"])
@pytest.mark.parametrize("side", ["before", "after"])
def test_equal_value_matrix_does_not_hide_changed_native_state(field, side, monkeypatch):
    calls = guard_calls(monkeypatch)
    check = cache_geometry._GeometryCheck(BBOX)
    before, after = gp_Trsf(), gp_Trsf()
    check.frame(before, after, 1)
    state = copy.deepcopy(_native_state(before))
    if field == "form":
        state[field] += ":changed"
    elif field == "scale":
        state[field] = math.nextafter(state[field], math.inf)
    else:
        state[field][0] = math.nextafter(state[field][0], math.inf)
    changed = StateView(before, state)
    assert _matrix(changed) == _matrix(before)
    check.frame(changed if side == "before" else before,
                changed if side == "after" else after, 2)
    # A safe tiny difference can pass, but it needs its own complete proof.
    assert len(calls) == 2


@pytest.mark.parametrize("field", ["scale", "hvector", "translation"])
@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_nonfinite_native_state_cannot_hit_an_existing_proof(field, bad):
    check = cache_geometry._GeometryCheck(BBOX)
    before, after = gp_Trsf(), gp_Trsf()
    check.frame(before, after, 1)
    state = copy.deepcopy(_native_state(after))
    if field == "scale":
        state[field] = bad
    else:
        state[field][0] = bad
    with pytest.raises(CacheIdentityError) as failure:
        check.frame(before, StateView(after, state), 7)
    assert failure.value.face_id == 7


def test_nonfinite_value_matrix_cannot_hit_an_existing_proof():
    check = cache_geometry._GeometryCheck(BBOX)
    before, after = gp_Trsf(), gp_Trsf()
    check.frame(before, after, 1)
    after.SetTranslation(gp_Vec(math.nan, 0, 0))
    with pytest.raises(CacheIdentityError, match="位置传输"):
        check.frame(before, after, 2)


def test_failed_frame_proofs_are_rechecked_with_the_current_face_id(monkeypatch):
    calls = guard_calls(monkeypatch)
    check = cache_geometry._GeometryCheck(BBOX)
    before, after = gp_Trsf(), gp_Trsf()
    after.SetTranslation(gp_Vec(1e-3, 0, 0))
    for face_id in (3, 8):
        with pytest.raises(CacheIdentityError) as failure:
            check.frame(before, after, face_id)
        assert failure.value.face_id == face_id
    assert len(calls) == 2


def test_real_native_hidden_decomposition_still_fails_at_large_coordinates():
    before = gp_Trsf()
    before.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(
        .7160594486272742, -.8950391231113886, .508363982317569)),
        1.0675697346625794)
    shape = BRepPrimAPI_MakeBox(2, 3, 4).Shape().Moved(TopLoc_Location(before))
    stream = io.BytesIO()
    BinTools.Write_s(shape, stream)
    decoded = TopoDS_Shape()
    BinTools.Read_s(decoded, io.BytesIO(stream.getvalue()))
    assert not decoded.IsNull()
    after = decoded.Location().Transformation()
    assert _matrix(before) == _matrix(after)
    assert _native_state(before) != _native_state(after)
    check = cache_geometry._GeometryCheck([-1e14] * 3 + [1e14] * 3)
    check.frame(before, before, 1)
    with pytest.raises(CacheIdentityError, match="位置传输"):
        check.frame(before, after, 2)


def test_successful_frame_proof_does_not_skip_large_primitive_cancellation():
    point = gp_Pnt(1e14, 2e14, -3e14)
    axis = gp_Ax3(point, gp_Dir(.6888437030500962, .515908805880605,
                              -.15885683833831), gp_Dir(.31, .97, .231))
    source = Geom_Plane(axis)
    predicted = cache_geometry._native_prediction(source, "Geom_Plane")
    offset = gp_Trsf()
    offset.SetTranslation(gp_Vec(-point.X(), -point.Y(), -point.Z()))
    check = cache_geometry._GeometryCheck(BBOX)
    check.frame(offset, offset, 1)
    with pytest.raises(CacheIdentityError, match="解析几何轴传输"):
        check.geometry(source, predicted, 2, offset, offset)


def test_prediction_timings_do_not_change_identity_or_binary(tmp_path):
    document = document_for(BRepPrimAPI_MakeBox(8, 6, 2).Shape())
    geometry = document.geometries["synthetic"]
    encoded = tmp_path / "body.bin"
    assert BinTools.Write_s(geometry.shape, str(encoded))
    binary_hash = hashlib.sha256(encoded.read_bytes()).digest()
    original_project = document.project.to_dict()
    expected = expected_face_identities(geometry, BBOX, encoded)
    timings = {}
    measured = expected_face_identities(geometry, BBOX, encoded, timings=timings)
    assert measured == expected
    assert document.project.to_dict() == original_project
    assert hashlib.sha256(encoded.read_bytes()).digest() == binary_hash
    assert PREDICTION_STAGES <= timings.keys()
    assert all(math.isfinite(timings[key]) and timings[key] >= 0
               for key in PREDICTION_STAGES)
    assert timings["cache_prediction_frame_references"] > 0
    assert timings["cache_prediction_frame_proof_hits"] > 0


def test_prediction_timing_sink_preserves_strict_rejection(tmp_path):
    document = document_for(BRepPrimAPI_MakeBox(8, 6, 2).Shape())
    geometry = document.geometries["synthetic"]
    encoded = tmp_path / "reversed.bin"
    assert BinTools.Write_s(geometry.shape.Reversed(), str(encoded))
    failures = []
    for sink in (None, {}):
        with pytest.raises(CacheIdentityError) as failure:
            expected_face_identities(geometry, BBOX, encoded, timings=sink)
        failures.append((failure.value.face_id, str(failure.value)))
    assert failures[0] == failures[1]


def test_cache_stage_timings_keep_top_level_bounds_and_results(tmp_path):
    document = document_for(BRepPrimAPI_MakeBox(8, 6, 2).Shape())
    project = document.project.to_dict()
    manifest = prepare_display_cache(document, tmp_path / "cache")
    recorded = json.loads(manifest.read_text(encoding="utf-8"))["timings"]
    restored = load_display_cache(manifest)
    assert restored.project.to_dict() == project
    assert restored.draft_candidates == document.draft_candidates
    timings = restored.timings
    write_stages = {"cache_write_native_encode_s", "cache_write_prediction_s",
                    "cache_write_exact_properties_s", "cache_write_hash_s",
                    "cache_write_bbox_binding_s"}
    read_stages = {"cache_read_hash_s", "cache_read_native_decode_s",
                   "cache_read_face_enumeration_s", "cache_read_face_identity_s",
                   "cache_read_exact_properties_s", "cache_read_exact_bounds_s"}
    assert write_stages | PREDICTION_STAGES <= recorded.keys()
    assert read_stages | {"cache_read_manifest_s", "cache_read_project_s"} <= timings.keys()
    for fields, total in [(write_stages, "cache_write_s"),
                          (read_stages, "cache_read_s"),
                          (PREDICTION_STAGES, "cache_write_prediction_s")]:
        assert all(math.isfinite(timings[key]) and timings[key] >= 0 for key in fields)
        assert sum(timings[key] for key in fields) <= timings[total]
