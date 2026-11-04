"""Exact geometry proof reuse never bypasses finite/world guards."""
import io
import math
import struct
import time

import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BinTools import BinTools
from OCP.Geom import Geom_BezierSurface, Geom_Line, Geom_Plane
from OCP.TColgp import TColgp_Array2OfPnt
from OCP.TopoDS import TopoDS_Shape
from OCP.gp import gp_Ax1, gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec

from ima.cad import cache_geometry as cg
from ima.cad.cache_identity import CacheIdentityError, _native_state
from ima.cad.topology import BodyGeometry, faces
from tests.test_cache_frame_performance import StateView


BBOX = [-40.0, -40.0, -40.0, 40.0, 40.0, 40.0]


def strict_calls(monkeypatch):
    calls = []
    native = cg._strict_geometry

    def record(*args, **kwargs):
        calls.append(1)
        return native(*args, **kwargs)

    monkeypatch.setattr(cg, "_strict_geometry", record)
    return calls


def primitive_calls(monkeypatch):
    calls = []
    native = cg._primitive_error

    def record(*args, **kwargs):
        calls.append(1)
        return native(*args, **kwargs)

    monkeypatch.setattr(cg, "_primitive_error", record)
    return calls


def surface(z=.12345678901234567):
    points = TColgp_Array2OfPnt(1, 2, 1, 2)
    for i in (1, 2):
        for j in (1, 2):
            points.SetValue(i, j, gp_Pnt(i, j, z))
    return Geom_BezierSurface(points)


def line_pair():
    axis = gp_Ax3(gp_Pnt(3, 7, 11), gp_Dir(.6888437030500962,
        .515908805880605, -.15885683833831), gp_Dir(.31, .97, .231))
    source = Geom_Line(gp_Ax1(axis.Location(), axis.Direction()))
    return source, cg._native_prediction(source, "Geom_Line")


def test_equal_exact_geometry_bytes_need_only_one_complete_finite_scan(monkeypatch):
    calls = strict_calls(monkeypatch)
    before = surface()
    check = cg._GeometryCheck(BBOX)
    check.geometry(before, before.Copy(), 1)
    assert len(calls) == 1
    assert check.report["geometry_serializations"] == 2
    assert check.report["finite_scans"] == 1


@pytest.mark.parametrize("value", [0., -0., math.ulp(0.), -math.ulp(0.),
                                 float.fromhex("0x1.fffffffffffffp+1023")])
def test_equal_geometry_at_finite_double_extremes_keeps_exact_bytes(value):
    before = surface(value)
    expected = cg._strict_geometry(before)
    check = cg._GeometryCheck(BBOX)
    check.geometry(before, before.Copy(), 1)
    assert cg._strict_geometry(before) == expected


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf,
    *[struct.unpack("<d", bytes.fromhex(value))[0] for value in (
        "000000000000f8ff", "010000000000f07f", "010000000000f0ff")]])
@pytest.mark.parametrize("side", ["source", "actual", "both"])
def test_equal_byte_fast_path_never_accepts_nonfinite_geometry(bad, side):
    first = surface(bad if side in ("source", "both") else 0.)
    second = surface(bad if side in ("actual", "both") else 0.)
    with pytest.raises(ValueError, match="非有限"):
        cg._GeometryCheck(BBOX).geometry(first, second, 1)


def test_primitive_world_guard_reuses_only_successful_complete_proof(monkeypatch):
    calls = primitive_calls(monkeypatch)
    source = Geom_Plane(gp_Ax3())
    actual = source.Copy()
    check = cg._GeometryCheck(BBOX)
    for face_id in range(1, 41):
        check.geometry(source, actual, face_id, gp_Trsf(), gp_Trsf())
    assert len(calls) == 1
    assert check.report["primitive_references"] == 40
    assert check.report["primitive_guard_calls"] == 1
    assert check.report["primitive_proof_hits"] == 39


def test_primitive_proofs_do_not_survive_a_validator(monkeypatch):
    calls = primitive_calls(monkeypatch)
    source = Geom_Plane(gp_Ax3())
    actual = source.Copy()
    for _ in range(2):
        check = cg._GeometryCheck(BBOX)
        for face_id in (1, 2):
            check.geometry(source, actual, face_id, gp_Trsf(), gp_Trsf())
    assert len(calls) == 2


def test_primitive_proof_key_keeps_native_geometry_objects(monkeypatch):
    calls = primitive_calls(monkeypatch)
    source = Geom_Plane(gp_Ax3())
    actual = source.Copy()
    check = cg._GeometryCheck(BBOX)
    check.geometry(source, actual, 1, gp_Trsf(), gp_Trsf())
    check.geometry(source.Copy(), actual.Copy(), 2, gp_Trsf(), gp_Trsf())
    assert len(calls) == 2


@pytest.mark.parametrize("field", ["form", "scale", "hvector", "translation"])
def test_primitive_proof_keeps_hidden_native_frame_state(field, monkeypatch):
    calls = primitive_calls(monkeypatch)
    source = Geom_Plane(gp_Ax3())
    actual = source.Copy()
    check = cg._GeometryCheck(BBOX)
    transform = gp_Trsf()
    check.geometry(source, actual, 1, transform, transform)
    state = _native_state(transform)
    if field == "form":
        state[field] += ":changed"
    elif field == "scale":
        state[field] = math.nextafter(state[field], math.inf)
    else:
        state[field][0] = math.nextafter(state[field][0], math.inf)
    changed = StateView(transform, state)
    check.geometry(source, actual, 2, changed, changed)
    assert len(calls) == 2


def test_primitive_proof_keeps_all_matrix_and_parameter_dependencies(monkeypatch):
    calls = primitive_calls(monkeypatch)
    source = Geom_Line(gp_Ax1())
    actual = source.Copy()
    check = cg._GeometryCheck(BBOX)
    transform = gp_Trsf()
    check.geometry(source, actual, 1, transform, transform, [-5., 9.])
    transform.SetTranslation(gp_Vec(1, 2, 3))
    check.geometry(source, actual, 2, transform, transform, [-5., 9.])
    check.geometry(source, actual, 3, transform, transform, [-5., 12.])
    assert len(calls) == 3


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, True])
def test_nonfinite_parameters_fail_before_a_possible_primitive_hit(bad):
    source = Geom_Line(gp_Ax1())
    actual = source.Copy()
    check = cg._GeometryCheck(BBOX)
    check.geometry(source, actual, 1, gp_Trsf(), gp_Trsf(), [0., 1.])
    with pytest.raises(CacheIdentityError, match="参数|有限"):
        check.geometry(source, actual, 2, gp_Trsf(), gp_Trsf(), [0., bad])


@pytest.mark.parametrize("side", ["source", "actual"])
def test_mutating_a_native_axis_cannot_reuse_its_old_proof(side, monkeypatch):
    calls = primitive_calls(monkeypatch)
    source = Geom_Plane(gp_Ax3())
    actual = source.Copy()
    check = cg._GeometryCheck(BBOX)
    check.geometry(source, actual, 1, gp_Trsf(), gp_Trsf())
    changed = source if side == "source" else actual
    changed.SetPosition(gp_Ax3(gp_Pnt(1e-3, 0, 0), gp_Dir(0, 0, 1)))
    with pytest.raises(CacheIdentityError, match="轴传输"):
        check.geometry(source, actual, 7, gp_Trsf(), gp_Trsf())
    assert len(calls) == 2


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_nonfinite_axis_is_checked_before_primitive_reuse(bad, monkeypatch):
    calls = primitive_calls(monkeypatch)
    source = Geom_Plane(gp_Ax3())
    actual = source.Copy()
    check = cg._GeometryCheck(BBOX)
    check.geometry(source, actual, 1, gp_Trsf(), gp_Trsf())
    actual.SetPosition(gp_Ax3(gp_Pnt(bad, 0, 0), gp_Dir(0, 0, 1)))
    with pytest.raises(ValueError, match="有限"):
        check.geometry(source, actual, 2, gp_Trsf(), gp_Trsf())
    assert len(calls) == 1


def test_a_longer_actual_line_range_cannot_hit_a_short_range_proof():
    source, actual = line_pair()
    check = cg._GeometryCheck(BBOX)
    check.geometry(source, actual, 1, gp_Trsf(), gp_Trsf(), [-5., 9.])
    with pytest.raises(CacheIdentityError, match="轴传输"):
        check.geometry(source, actual, 2, gp_Trsf(), gp_Trsf(), [1e14, 1e14 + 20])


def test_failed_primitive_guard_is_rechecked_with_the_current_face(monkeypatch):
    calls = primitive_calls(monkeypatch)
    point = gp_Pnt(1e14, 2e14, -3e14)
    axis = gp_Ax3(point, gp_Dir(.6888437030500962, .515908805880605,
        -.15885683833831), gp_Dir(.31, .97, .231))
    source = Geom_Plane(axis)
    actual = cg._native_prediction(source, "Geom_Plane")
    offset = gp_Trsf()
    offset.SetTranslation(gp_Vec(-point.X(), -point.Y(), -point.Z()))
    check = cg._GeometryCheck(BBOX)
    for face_id in (3, 8):
        with pytest.raises(CacheIdentityError) as failure:
            check.geometry(source, actual, face_id, offset, offset)
        assert failure.value.face_id == face_id
    assert len(calls) == 2


def test_optional_geometry_timings_do_not_change_report_or_double_count():
    shape = BRepPrimAPI_MakeBox(8, 6, 2).Shape()
    stream = io.BytesIO()
    BinTools.Write_s(shape, stream)
    decoded = TopoDS_Shape()
    BinTools.Read_s(decoded, io.BytesIO(stream.getvalue()))
    source, actual = BodyGeometry(shape, faces(shape)), BodyGeometry(decoded, faces(decoded))
    expected = cg.validate_geometry_prediction(source, actual, BBOX)
    timings = {}
    started = time.perf_counter()
    measured = cg.validate_geometry_prediction(source, actual, BBOX, timings=timings)
    elapsed = time.perf_counter() - started
    assert measured == expected
    assert set(timings) == {"cache_geometry_serialize_s", "cache_geometry_finite_scan_s",
                            "cache_geometry_primitive_guard_s"}
    assert all(math.isfinite(value) and value >= 0 for value in timings.values())
    assert sum(timings.values()) <= elapsed
