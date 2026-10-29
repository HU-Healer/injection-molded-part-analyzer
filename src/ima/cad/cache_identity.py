"""Ordered face identity for the pinned OCCT binary transport.

BinTools reads elementary locations using gp_Trsf.SetValues, which may
orthogonalize a matrix by a few ULPs. Predict that exact native result instead
of comparing its 15-digit ASCII rendering or relaxing every geometry number.
Source STEP/project fingerprints remain a separate, unchanged contract.
"""
import hashlib
import io
import itertools
import math
import sys

from OCP.BRep import BRep_Tool
from OCP.BRepTools import BRepTools_ShapeSet
from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Trsf

from ima.cad.topology import explore


WORLD_GUARD_MM = 1e-7
IDENTITY_VERSION = "occt-7.8-face-transport-1"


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


def _fingerprint(face, predict_decode):
    shapes = BRepTools_ShapeSet(False, False)
    shapes.SetFormatNb(3)
    shapes.Add(face)
    stream = io.BytesIO()
    shapes.Write(stream)
    shapes.Write(face, stream)  # Root orientation/TShape/Location reference.
    lines = stream.getvalue().splitlines(keepends=True)
    if len(lines) < 3 or not lines[1].startswith(b"CASCADE Topology V3,") or not lines[2].startswith(b"Locations "):
        raise ValueError("不支持的面序列化版本")
    count = int(lines[2].split()[1])
    cursor = 3
    strict, locations = lines[:3], []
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
            if predict_decode:
                decoded = gp_Trsf()
                # Same input doubles and same pinned native implementation as
                # BinTools_LocationSet::Read; actual values are NOT normalized.
                decoded.SetValues(*values)
                transform = TopLoc_Location(decoded).Transformation()
                values = _matrix(decoded)
            locations.append({"index": index, "matrix": values, "state": _native_state(transform)})
            strict.append(f"<native-matrix-{index}>\n".encode("ascii"))
            cursor += 3
        elif not fields or fields[0] != b"2":
            raise ValueError("不支持的位置表记录")
        # Compound location indexes, powers and ordering stay byte-exact.
    strict.extend(lines[cursor:])
    return {"version": IDENTITY_VERSION, "brep_sha256": hashlib.sha256(b"".join(strict)).hexdigest(), "locations": locations}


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


def expected_face_identities(geometry, bbox):
    if len(bbox) != 6 or not all(math.isfinite(value) for value in bbox):
        raise ValueError("显示缓存缺少有限的世界坐标范围")
    result = []
    for face in geometry.faces:
        identity = _fingerprint(face, True)
        frames, points = _frames_and_points(face)
        identity["world_frames"] = [_guard_frame(frame, bbox) for frame in frames]
        identity["world_vertices"] = points
        result.append(identity)
    return result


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
        actual = _fingerprint(face, False)
        if not isinstance(identity, dict) or identity.get("version") != IDENTITY_VERSION or actual["brep_sha256"] != identity.get("brep_sha256"):
            raise CacheIdentityError(face_id, "显示缓存面序、拓扑或几何校验失败")
        locations = identity.get("locations")
        if not isinstance(locations, list) or any(not isinstance(item, dict) or type(item.get("index")) is not int or not _finite_vector(item.get("matrix"), 12) or not _finite_state(item.get("state")) for item in locations) or actual["locations"] != locations:
            raise CacheIdentityError(face_id, "显示缓存位置解码校验失败")
        frames, points = _frames_and_points(face)
        source_frames = identity.get("world_frames")
        vertices = identity.get("world_vertices")
        if not isinstance(source_frames, list) or len(source_frames) != len(frames) or any(frame is not None and not isinstance(frame, dict) for frame in source_frames):
            raise CacheIdentityError(face_id, "显示缓存世界变换记录无效")
        frame_error = max((_frame_error(before, after) for before, after in zip(source_frames, frames)), default=0.0)
        if not isinstance(vertices, list) or len(vertices) != len(points) or any(not _finite_vector(point, 3) for point in vertices) or any(not _finite_vector(point, 3) for point in points):
            raise CacheIdentityError(face_id, "显示缓存顶点记录无效")
        vertex_error = max((math.dist(before, after) for before, after in zip(vertices, points)), default=0.0)
        if not math.isfinite(frame_error) or not math.isfinite(vertex_error) or max(frame_error, vertex_error) > WORLD_GUARD_MM:
            raise CacheIdentityError(face_id, "位置传输偏差超出1e-7 mm保护阈值，停止绑定旧面引用")
