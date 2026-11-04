"""Strict decoded face identities and independent source-to-codec constraints.

Native decoding reconstructs locations and analytic axes. The worker verifies
that reconstruction before recording the expected, complete face identities.
The receiver never normalizes its input again. Source project fingerprints
remain separate and unchanged.
"""
import hashlib
import io
import itertools
import json
import math
import sys
import time

from OCP.BRep import BRep_Tool
from OCP.BRepTools import BRepTools_ShapeSet
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BinTools import BinTools
from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Shape
from OCP.gp import gp_Trsf

from ima.cad.topology import explore, faces, BodyGeometry
from ima.domain.errors import TaskCancelled


WORLD_GUARD_MM = 1e-7
IDENTITY_VERSION = "occt-7.8-decoded-face-2"


class CacheIdentityError(ValueError):
    def __init__(self, face_id, reason):
        self.face_id = face_id
        super().__init__(f"面 F{face_id}：{reason}")


def _matrix(transform):
    return [transform.Value(i, j) for i in range(1, 4) for j in range(1, 5)]


def _native_state(transform):
    # Value() alone hides a scale/H-matrix decomposition change. OCCT point
    # evaluation uses this native decomposition even for equal Value matrices.
    matrix = transform.HVectorialPart()
    return {"form": str(transform.Form()), "scale": transform.ScaleFactor(),
            "hvector": [matrix.Value(i, j) for i in range(1, 4) for j in range(1, 4)],
            "translation": list(transform.TranslationPart().Coord())}


def _shape_snapshot(shape):
    shapes = BRepTools_ShapeSet(False, False)
    shapes.SetFormatNb(3)
    shapes.Add(shape)
    stream = io.BytesIO()
    shapes.Write(stream)
    shapes.Write(shape, stream)  # Root orientation/TShape/Location reference.
    data = stream.getvalue()
    lines = data.splitlines(keepends=True)
    if len(lines) < 3 or not lines[1].startswith(b"CASCADE Topology V3,") or not lines[2].startswith(b"Locations "):
        raise ValueError("不支持的面序列化版本")
    count = int(lines[2].split()[1])
    cursor = 3
    strict, locations, elementary = lines[:3], [], []
    for index in range(1, count + 1):
        record = lines[cursor]
        fields = record.split()
        strict.append(record)
        cursor += 1
        if fields == [b"1"]:
            rows = lines[cursor:cursor + 3]
            if len(rows) != 3 or any(len(row.split()) != 4 for row in rows):
                raise ValueError("位置矩阵序列化不完整")
            transform = shapes.Locations().Location(index).Transformation()
            values = _matrix(transform)
            elementary.append(index)
            strict.append(f"<native-matrix-{index}>\n".encode("ascii"))
            cursor += 3
        elif not fields or fields[0] != b"2":
            raise ValueError("不支持的位置表记录")
        transform = shapes.Locations().Location(index).Transformation()
        locations.append({"index": index, "matrix": _matrix(transform), "state": _native_state(transform)})
        # Compound location indexes, powers and ordering stay byte-exact.
    return data, shapes, b"".join(strict), locations, elementary


def _fingerprint(face):
    data, _, _, locations, _ = _shape_snapshot(face)
    return {"version": IDENTITY_VERSION, "brep_sha256": hashlib.sha256(data).hexdigest(), "locations": locations}


def decoded_root_digest(snapshot):
    """Bind full raw root bytes and complete native location decompositions."""
    payload = {"version": "occt-7.8-decoded-root-1",
               "brep_sha256": hashlib.sha256(snapshot[0]).hexdigest(),
               "locations": snapshot[3]}
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _source_structure(data, location_structure):
    """Only fixed V3 section boundaries; no rounding or numeric text editing."""
    def boundary(name):
        return data.index(b"\n" + name + b" ") + 1
    curve2d, curves = boundary(b"Curve2ds"), boundary(b"Curves")
    polygons, surfaces = boundary(b"Polygon3D"), boundary(b"Surfaces")
    shapes = boundary(b"TShapes")
    curve_header = data[curves:data.index(b"\n", curves) + 1]
    surface_header = data[surfaces:data.index(b"\n", surfaces) + 1]
    # Includes all pcurves, topology references, ranges, tolerances, flags and
    # root orientation. False/False streams do NOT certify display mesh data.
    return b"".join([location_structure, data[curve2d:curves], curve_header,
                     data[polygons:surfaces], surface_header, data[shapes:]])


def _frames_and_points(face):
    # Face root also positions display triangles; the effective surface frame
    # includes the internal TFace location, which may differ from the root.
    frames = [face.Location().Transformation()]
    location = TopLoc_Location()
    surface = BRep_Tool.Surface_s(face, location)
    frames.append(location.Transformation() if surface is not None else None)
    for shape in explore(face, TopAbs_EDGE):
        location = TopLoc_Location()
        curve = BRep_Tool.Curve_s(TopoDS.Edge_s(shape), location, 0.0, 0.0)
        # A legitimate degenerate/pcurve-only edge need not have a 3D curve.
        frames.append(location.Transformation() if curve is not None else None)
    points = [list(BRep_Tool.Pnt_s(TopoDS.Vertex_s(shape)).Coord()) for shape in explore(face, TopAbs_VERTEX)]
    return frames, points


def _guard_frame(transform, bbox):
    if transform is None:
        return None
    inverse = _matrix(transform.Inverted())
    extents = [0.0, 0.0, 0.0]
    for corner in itertools.product(*[(bbox[i], bbox[i + 3]) for i in range(3)]):
        for row in range(3):
            value = math.fsum([inverse[row * 4 + 3], *[inverse[row * 4 + col] * corner[col] for col in range(3)]])
            extents[row] = max(extents[row], abs(value))
    # Outward padding for deriving local extents from floating transforms.
    extents = [math.nextafter(value * (1 + 32 * sys.float_info.epsilon) + WORLD_GUARD_MM, math.inf) for value in extents]
    return {"matrix": _matrix(transform), "state": _native_state(transform), "local_extents": extents}


def expected_face_identities(geometry, bbox, encoded_path, *, source_valid=True,
                             timings=None, statistics=None, bounds_provider=None):
    if len(bbox) != 6 or not all(math.isfinite(value) for value in bbox):
        raise ValueError("显示缓存缺少有限的世界坐标范围")
    phase_started = time.perf_counter() if timings is not None else 0.0

    def record_phase(name):
        nonlocal phase_started
        if timings is not None:
            now = time.perf_counter()
            timings[name] = timings.get(name, 0.0) + now - phase_started
            phase_started = now

    decoded = TopoDS_Shape()
    if not BinTools.Read_s(decoded, str(encoded_path)) or decoded.IsNull():
        raise CacheIdentityError(1, "原生显示缓存预测读取失败")
    record_phase("cache_prediction_native_decode_s")
    predicted = BodyGeometry(decoded, faces(decoded))
    if decoded.ShapeType() != geometry.shape.ShapeType() or len(predicted.faces) != len(geometry.faces):
        raise CacheIdentityError(1, "原生解码改变对象类型或面数")
    record_phase("cache_prediction_face_enumeration_s")
    before = _shape_snapshot(geometry.shape)
    after = _shape_snapshot(decoded)
    record_phase("cache_prediction_root_snapshot_s")
    if _source_structure(before[0], before[2]) != _source_structure(after[0], after[2]):
        raise CacheIdentityError(1, "原生解码改变拓扑、面序、引用、修剪或pcurve数据")
    if before[4] != after[4] or len(before[3]) != len(after[3]):
        raise CacheIdentityError(1, "原生解码改变位置表结构")
    for index in before[4]:
        transform = before[1].Locations().Location(index).Transformation()
        expected = gp_Trsf()
        expected.SetValues(*_matrix(transform))
        expected = TopLoc_Location(expected).Transformation()
        record = after[3][index - 1]
        if record["matrix"] != _matrix(expected) or record["state"] != _native_state(expected):
            raise CacheIdentityError(1, "原生位置解码不符合固定版本预测")
    record_phase("cache_prediction_structure_s")
    if bool(BRepCheck_Analyzer(decoded).IsValid()) != bool(source_valid):
        raise CacheIdentityError(1, "原生解码改变B-rep有效性，停止沿用原分析标记")
    record_phase("cache_prediction_validity_s")
    from ima.cad.cache_geometry import validate_geometry_prediction
    report = validate_geometry_prediction(geometry, predicted, bbox, timings=timings)
    record_phase("cache_prediction_geometry_s")
    identities = [_fingerprint(face) for face in predicted.faces]
    record_phase("cache_prediction_face_identity_s")
    if statistics is not None:
        try:
            # This is the predicted native decode, not the editable Project
            # bbox or the slightly different pre-codec source geometry. A
            # child is consulted only after every strict check has completed.
            supplied = bounds_provider(decoded_root_digest(after)) if bounds_provider is not None else None
            if supplied is not None:
                predicted.seed_exact_bounds(supplied)
            statistics["bounds_mm"] = list(predicted.exact_bounds())
        except TaskCancelled:
            raise
        except Exception:
            raise CacheIdentityError(1, "原生显示缓存包围盒统计失败或包含非有限数字") from None
    record_phase("cache_prediction_bounds_s")
    if timings is not None:
        # Aggregate counts only: no coordinates or native references leave
        # the validator. Timing children are included in prediction's total.
        for name, count in report.items():
            key = "cache_prediction_" + name
            timings[key] = timings.get(key, 0) + count
    return identities


def _finite_vector(values, count):
    return isinstance(values, list) and len(values) == count and all(type(value) in (float, int) and math.isfinite(value) for value in values)


def _finite_state(state):
    return isinstance(state, dict) and isinstance(state.get("form"), str) and type(state.get("scale")) in (float, int) and math.isfinite(state["scale"]) and _finite_vector(state.get("hvector"), 9) and _finite_vector(state.get("translation"), 3)


def _frame_error(frame, actual):
    if frame is None or actual is None:
        return 0.0 if frame is None and actual is None else math.inf
    before, extents = frame.get("matrix"), frame.get("local_extents")
    if not _finite_vector(before, 12) or not _finite_vector(extents, 3) or any(value < 0 for value in extents):
        return math.inf
    after = _matrix(actual)
    state = _native_state(actual)
    if not _finite_vector(after, 12) or not _finite_state(state) or not _finite_state(frame.get("state")):
        return math.inf
    if before == after and frame["state"] == state:
        return 0.0
    axis_errors = []
    for row in range(3):
        offset = row * 4
        induced = abs(after[offset + 3] - before[offset + 3]) + math.fsum(abs(after[offset + col] - before[offset + col]) * extents[col] for col in range(3))
        # Conservative evaluation budget when the two effective frames differ.
        # This is a numeric transport guard, not a proof of all kernel error.
        terms = math.fsum((abs(after[offset + col]) + abs(before[offset + col])) * extents[col] for col in range(3))
        terms += abs(after[offset + 3]) + abs(before[offset + 3])
        axis_errors.append(induced + 32 * sys.float_info.epsilon * terms)
    return math.hypot(*axis_errors)


def validate_face_identities(geometry, expected):
    if not isinstance(expected, list) or len(expected) != len(geometry.faces):
        raise CacheIdentityError(1, "显示缓存面引用数量无效")
    for face_id, (face, identity) in enumerate(zip(geometry.faces, expected), 1):
        actual = _fingerprint(face)
        if not isinstance(identity, dict) or identity.get("version") != IDENTITY_VERSION or actual["brep_sha256"] != identity.get("brep_sha256"):
            raise CacheIdentityError(face_id, "显示缓存面序、拓扑或几何校验失败")
        locations = identity.get("locations")
        if not isinstance(locations, list) or any(not isinstance(item, dict) or type(item.get("index")) is not int or not _finite_vector(item.get("matrix"), 12) or not _finite_state(item.get("state")) for item in locations) or actual["locations"] != locations:
            raise CacheIdentityError(face_id, "显示缓存位置解码校验失败")
