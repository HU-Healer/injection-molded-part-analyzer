"""Constrain geometry changes made by the pinned native binary decoder.

This worker-side check is independent of the face identity of the predicted
body. Only a direct analytic primitive may rebuild its axis, and that rebuild
must equal a fresh single-primitive native decode. Every other geometry field
stays exact. The world-coordinate checks are conservative transport guards,
not a proof of every possible kernel evaluation error.
"""
import io
import itertools
import math
import sys
import time

from OCP.BRep import BRep_Tool
from OCP.BinTools import BinTools_CurveSet, BinTools_SurfaceSet
from OCP.Geom import Geom_Curve, Geom_Surface
from OCP.Geom2d import Geom2d_Curve
from OCP.GeomTools import (
    GeomTools_Curve2dSet, GeomTools_CurveSet, GeomTools_SurfaceSet,
)
from OCP.Precision import Precision
from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS

from ima.cad.cache_identity import (
    CacheIdentityError, WORLD_GUARD_MM, _frame_error, _frames_and_points,
    _guard_frame, _matrix, _native_state,
)
from ima.cad.topology import BodyGeometry, explore


_ANALYTIC_SURFACES = frozenset({
    "Geom_Plane", "Geom_CylindricalSurface", "Geom_ConicalSurface",
    "Geom_SphericalSurface", "Geom_ToroidalSurface",
})
_ANALYTIC_CURVES = frozenset({
    "Geom_Line", "Geom_Circle", "Geom_Ellipse", "Geom_Hyperbola", "Geom_Parabola",
})
_ANALYTIC = _ANALYTIC_SURFACES | _ANALYTIC_CURVES
_EPSILON = sys.float_info.epsilon


def _finite(values):
    return all(type(value) in (float, int) and math.isfinite(value) for value in values)


def _finite_transform(transform):
    state = _native_state(transform)
    return (_finite(_matrix(transform)) and _finite([state["scale"],
            *state["hvector"], *state["translation"]]))


def _frame_signature(transform):
    state = _native_state(transform)
    values = [*_matrix(transform), state["scale"],
              *state["hvector"], *state["translation"]]
    if not _finite(values):
        return None
    # Value() alone does not describe OCCT's native point evaluation. Retain
    # the unrounded scale/H-matrix decomposition and Form as well.
    return (state["form"], *values)


def _same_count(before, after, face_id, label):
    if len(before) != len(after):
        raise CacheIdentityError(face_id, f"{label}数量不一致，停止绑定旧面引用")


def _serialize_geometry(geometry):
    # The single-object GeomTools.Write_s overload inherits ostream's default
    # six-digit precision. Set.Write explicitly selects 17 significant digits
    # and includes the complete raw axis, including the derived Y direction.
    if isinstance(geometry, Geom_Surface):
        table = GeomTools_SurfaceSet()
    elif isinstance(geometry, Geom_Curve):
        table = GeomTools_CurveSet()
    elif isinstance(geometry, Geom2d_Curve):
        table = GeomTools_Curve2dSet()
    else:
        raise ValueError("不支持的原生几何引用")
    table.Add(geometry)
    stream = io.BytesIO()
    table.Write(stream)
    return stream.getvalue()


def _validate_finite_geometry(value):
    # The native text stream exposes all geometry numbers, including poles,
    # weights and wrapper parameters, without reconstructing their geometry.
    for token in value.split():
        try:
            number = float(token)
        except ValueError:
            # Windows ostream can emit nan(ind), nan(snan), or legacy 1.#
            # spellings with suffixes; Python float() cannot parse them.
            # None of the geometry-set headers uses these prefixes.
            if token.lower().lstrip(b"+-").startswith((b"nan", b"inf", b"1.#")):
                raise ValueError("原生几何包含非有限数字") from None
        else:
            if not math.isfinite(number):
                raise ValueError("原生几何包含非有限数字")


def _strict_geometry(geometry):
    value = _serialize_geometry(geometry)
    _validate_finite_geometry(value)
    return value


def _native_prediction(geometry, name):
    table = BinTools_SurfaceSet() if name in _ANALYTIC_SURFACES else BinTools_CurveSet()
    table.Add(geometry)
    stream = io.BytesIO()
    table.Write(stream)
    decoded = type(table)()
    decoded.Read(io.BytesIO(stream.getvalue()))
    return decoded.Surface(1) if name in _ANALYTIC_SURFACES else decoded.Curve(1)


def _raw_axis(geometry, name):
    # Read the stored gp_Ax* values directly. Constructing a new gp_Dir or
    # adapting a surface here would normalize away precisely the change being
    # checked. Geom_Line has a single direction and a finite parameter domain.
    position = geometry.Position()
    origin = list(position.Location().Coord())
    if name == "Geom_Line":
        basis = [list(position.Direction().Coord())]
    else:
        basis = [list(position.XDirection().Coord()),
                 list(position.YDirection().Coord()),
                 list(position.Direction().Coord())]
    if not _finite([*origin, *itertools.chain.from_iterable(basis)]):
        raise ValueError("解析几何轴包含非有限数字")
    return origin, basis


def _world_axis(axis, transform):
    origin, basis = axis
    matrix = _matrix(transform)
    linear, translation, origin_terms, basis_terms = [], [], [], []
    for row in range(3):
        offset = row * 4
        translation.append(math.fsum([matrix[offset + 3],
                           *[matrix[offset + col] * origin[col] for col in range(3)]]))
        linear.append([math.fsum(matrix[offset + k] * vector[k] for k in range(3)) for vector in basis])
        # Keep the pre-cancellation terms. A small composed translation can
        # conceal a very large primitive origin and an opposing outer offset.
        origin_terms.append(abs(matrix[offset + 3]) + math.fsum(abs(matrix[offset + col]) * abs(origin[col]) for col in range(3)))
        basis_terms.append([math.fsum(abs(matrix[offset + k]) * abs(vector[k]) for k in range(3)) for vector in basis])
    return linear, translation, origin_terms, basis_terms


def _local_extents(linear, translation, bbox):
    # Pure affine inversion preserves the raw basis; gp_Trsf.SetValues or
    # gp_Ax* reconstruction could perform another native orthogonalization.
    (a, b, c), (d, e, f), (g, h, i) = linear
    cofactors = [
        [math.fsum([e * i, -f * h]), math.fsum([c * h, -b * i]), math.fsum([b * f, -c * e])],
        [math.fsum([f * g, -d * i]), math.fsum([a * i, -c * g]), math.fsum([c * d, -a * f])],
        [math.fsum([d * h, -e * g]), math.fsum([b * g, -a * h]), math.fsum([a * e, -b * d])],
    ]
    determinant = math.fsum([a * cofactors[0][0], b * cofactors[1][0], c * cofactors[2][0]])
    if not math.isfinite(determinant) or determinant == 0:
        raise ValueError("解析几何轴不可逆")
    inverse = [[value / determinant for value in row] for row in cofactors]
    offset = [-math.fsum(inverse[row][col] * translation[col] for col in range(3)) for row in range(3)]
    condition = max(sum(map(abs, row)) for row in linear) * max(sum(map(abs, row)) for row in inverse)
    if not _finite([*itertools.chain.from_iterable(inverse), *offset, condition]):
        raise ValueError("解析几何局部范围非有限")
    extents = [0.0, 0.0, 0.0]
    for corner in itertools.product(*[(bbox[k], bbox[k + 3]) for k in range(3)]):
        for row in range(3):
            value = math.fsum([offset[row], *[inverse[row][col] * corner[col] for col in range(3)]])
            terms = abs(offset[row]) + math.fsum(abs(inverse[row][col]) * abs(corner[col]) for col in range(3))
            padding = 128 * _EPSILON * max(1.0, condition) * terms + WORLD_GUARD_MM
            extents[row] = max(extents[row], math.nextafter(abs(value) + padding, math.inf))
    if not _finite(extents):
        raise ValueError("解析几何局部范围非有限")
    return extents


def _primitive_error(before, after, before_transform, after_transform, name, bbox, parameters):
    before_axis, after_axis = _raw_axis(before, name), _raw_axis(after, name)
    if not _finite_transform(before_transform) or not _finite_transform(after_transform):
        return math.inf
    before_matrix, after_matrix = _matrix(before_transform), _matrix(after_transform)
    left = _world_axis(before_axis, before_transform)
    right = _world_axis(after_axis, after_transform)
    if not _finite([*itertools.chain.from_iterable(left[0]), *left[1], *left[2],
                    *itertools.chain.from_iterable(left[3]),
                    *itertools.chain.from_iterable(right[0]), *right[1], *right[2],
                    *itertools.chain.from_iterable(right[3])]):
        return math.inf
    # Check the composed values before taking an unchanged-axis shortcut:
    # finite raw origins and offsets can still overflow in world coordinates.
    # Equal effective Value matrices do not imply equal native evaluation:
    # scale and HVectorialPart may still have changed their decomposition.
    if (before_axis == after_axis and before_matrix == after_matrix
            and _native_state(before_transform) == _native_state(after_transform)):
        return 0.0
    if name == "Geom_Line":
        # These are the actual edge range or point-representation parameter,
        # never a fabricated range for an infinite line. A unit extent also
        # protects its world direction when both endpoints have parameter 0.
        if not parameters or not _finite(parameters) or any(Precision.IsInfinite_s(value) for value in parameters):
            return math.inf
        extents = [max(1.0, *map(abs, parameters))]
    else:
        extents = _local_extents(left[0], left[1], bbox)
    errors = []
    for row in range(3):
        induced = abs(right[1][row] - left[1][row]) + math.fsum(abs(right[0][row][col] - left[0][row][col]) * extents[col] for col in range(len(extents)))
        terms = left[2][row] + right[2][row] + math.fsum((left[3][row][col] + right[3][row][col]) * extents[col] for col in range(len(extents)))
        errors.append(induced + 64 * _EPSILON * terms)
    return math.hypot(*errors)


class _GeometryCheck:
    def __init__(self, bbox, *, timings=None):
        self.bbox = tuple(bbox)
        self.timings = timings
        if timings is not None:
            for name in ("cache_geometry_serialize_s", "cache_geometry_finite_scan_s",
                         "cache_geometry_primitive_guard_s"):
                timings.setdefault(name, 0.0)
        # Handles themselves remain keys, avoiding id reuse and repeated large
        # BSpline writes. A proof is shared; each world reference is guarded.
        self.proofs = {}
        # The bounds are immutable for this validator. Only complete frame
        # pairs that passed the original world guard may share its proof.
        self._frame_proofs = set()
        self._primitive_proofs = set()
        self.report = {"faces": 0, "edge_representations": 0,
                       "point_representations": 0, "geometry_references": 0,
                       "geometry_pairs": 0, "axis_reconstructions": 0,
                       "frame_references": 0, "frame_guard_calls": 0,
                       "frame_proof_hits": 0, "geometry_serializations": 0,
                       "finite_scans": 0, "primitive_references": 0,
                       "primitive_guard_calls": 0, "primitive_proof_hits": 0}

    def _measured(self, name, operation, *args):
        if self.timings is None:
            return operation(*args)
        started = time.perf_counter()
        try:
            return operation(*args)
        finally:
            self.timings[name] += time.perf_counter() - started

    def _serialized(self, geometry):
        self.report["geometry_serializations"] += 1
        return self._measured("cache_geometry_serialize_s", _serialize_geometry, geometry)

    def _finite_bytes(self, value):
        self.report["finite_scans"] += 1
        self._measured("cache_geometry_finite_scan_s", _validate_finite_geometry, value)

    def _strict(self, geometry):
        if self.timings is None:
            self.report["geometry_serializations"] += 1
            self.report["finite_scans"] += 1
            return _strict_geometry(geometry)
        value = self._serialized(geometry)
        self._finite_bytes(value)
        return value

    def frame(self, before, after, face_id):
        self.report["frame_references"] += 1
        key = None
        if before is None or after is None:
            error = 0.0 if before is None and after is None else math.inf
        else:
            first = _frame_signature(before)
            second = _frame_signature(after) if first is not None else None
            if first is None or second is None:
                error = math.inf
            else:
                key = (first, second)
                if key in self._frame_proofs:
                    self.report["frame_proof_hits"] += 1
                    return key
                self.report["frame_guard_calls"] += 1
                error = _frame_error(_guard_frame(before, self.bbox), after)
        if not math.isfinite(error) or error > WORLD_GUARD_MM:
            raise CacheIdentityError(face_id, "位置传输偏差超出1e-7 mm保护阈值，停止绑定旧面引用")
        if key is not None:
            self._frame_proofs.add(key)
        return key

    def _primitive_guard(self, before, after, face_id, before_transform,
                         after_transform, name, parameters, frame_key):
        self.report["primitive_references"] += 1
        # Native handles may recur in different world references. Read their
        # complete raw axes again before reusing a proof, including finite
        # checks, so an in-place axis edit cannot hide behind the same handle.
        first, second = _raw_axis(before, name), _raw_axis(after, name)
        first_axis = (*first[0], *itertools.chain.from_iterable(first[1]))
        second_axis = (*second[0], *itertools.chain.from_iterable(second[1]))
        if parameters is not None and not _finite(parameters):
            raise CacheIdentityError(face_id, "几何参数范围包含非有限数字")
        key = (before, after, name, frame_key, first_axis, second_axis,
               None if parameters is None else tuple(parameters))
        if key in self._primitive_proofs:
            self.report["primitive_proof_hits"] += 1
            return
        self.report["primitive_guard_calls"] += 1
        error = _primitive_error(before, after, before_transform, after_transform,
                                 name, self.bbox, parameters)
        if not math.isfinite(error) or error > WORLD_GUARD_MM:
            raise CacheIdentityError(face_id, "解析几何轴传输偏差超出1e-7 mm保护阈值，停止绑定旧面引用")
        self._primitive_proofs.add(key)

    def geometry(self, before, after, face_id, before_transform=None, after_transform=None, parameters=None):
        self.report["geometry_references"] += 1
        if before is None or after is None:
            if before is not None or after is not None:
                raise CacheIdentityError(face_id, "原生几何引用存在性不一致")
            return
        name = before.DynamicType().Name()
        if name != after.DynamicType().Name():
            raise CacheIdentityError(face_id, "原生几何引用类型不一致")
        key = (before, after)
        if key not in self.proofs:
            source_bytes, actual_bytes = self._strict(before), self._serialized(after)
            self.report["geometry_pairs"] += 1
            if source_bytes != actual_bytes:
                # Equal bytes inherit the complete source finite proof. A
                # different stream still undergoes the same full scan before
                # any native analytic-axis reconstruction may be accepted.
                self._finite_bytes(actual_bytes)
                if name not in _ANALYTIC:
                    raise CacheIdentityError(face_id, "非解析几何或二维曲线发生变化")
                # Restoring the exact stored source axis must restore every
                # byte. This independently constrains radii, angles, focal
                # lengths and every other non-axis primitive field.
                restored = after.Copy()
                restored.SetPosition(before.Position())
                if self._strict(restored) != source_bytes:
                    raise CacheIdentityError(face_id, "解析几何参数发生非轴变化")
                prediction = _native_prediction(before, name)
                if self._strict(prediction) != actual_bytes:
                    raise CacheIdentityError(face_id, "解析几何轴不符合原生解码预测")
                self.report["axis_reconstructions"] += 1
            self.proofs[key] = name
        if before_transform is not None or after_transform is not None:
            frame_key = self.frame(before_transform, after_transform, face_id)
            if name in _ANALYTIC:
                if before_transform is None or after_transform is None:
                    raise CacheIdentityError(face_id, "解析几何世界引用存在性不一致")
                self._measured("cache_geometry_primitive_guard_s", self._primitive_guard,
                               before, after, face_id, before_transform, after_transform,
                               name, parameters, frame_key)

    def parameters(self, before, after, face_id):
        if not _finite(before) or not _finite(after) or before != after:
            raise CacheIdentityError(face_id, "几何参数范围发生变化或包含非有限数字")
        return before

    def physical_face(self, before, after, face_id):
        source_frames, source_points = _frames_and_points(before)
        actual_frames, actual_points = _frames_and_points(after)
        _same_count(source_frames, actual_frames, face_id, "世界变换引用")
        _same_count(source_points, actual_points, face_id, "世界顶点引用")
        for first, second in zip(source_frames, actual_frames):
            self.frame(first, second, face_id)
        for first, second in zip(source_points, actual_points):
            if not _finite(first) or not _finite(second) or math.dist(first, second) > WORLD_GUARD_MM:
                raise CacheIdentityError(face_id, "顶点传输偏差超出1e-7 mm保护阈值，停止绑定旧面引用")

    def edge(self, before, after, face_id):
        self.frame(before.Location().Transformation(), after.Location().Transformation(), face_id)
        source_reps, actual_reps = list(before.TShape().Curves()), list(after.TShape().Curves())
        _same_count(source_reps, actual_reps, face_id, "边几何引用")
        for source, actual in zip(source_reps, actual_reps):
            self.report["edge_representations"] += 1
            if source.DynamicType().Name() != actual.DynamicType().Name():
                raise CacheIdentityError(face_id, "边几何引用类型不一致")
            first = before.Location().Multiplied(source.Location()).Transformation()
            second = after.Location().Multiplied(actual.Location()).Transformation()
            if source.IsCurve3D():
                source_curve, actual_curve = source.Curve3D(), actual.Curve3D()
                if source_curve is None and actual_curve is None:
                    # BinTools omits the meaningless range of a null 3D
                    # representation and reads its default +/-DBL_MAX. The
                    # active pcurve keeps the actual degenerate-edge range.
                    if not _finite([*source.Range(), *actual.Range()]):
                        raise CacheIdentityError(face_id, "空曲线范围包含非有限数字")
                    parameters = None
                else:
                    parameters = self.parameters(list(source.Range()), list(actual.Range()), face_id)
                self.geometry(source_curve, actual_curve, face_id, first, second, parameters)
            elif source.IsCurveOnSurface():
                self.parameters(list(source.Range()), list(actual.Range()), face_id)
                self.geometry(source.PCurve(), actual.PCurve(), face_id)
                if source.IsCurveOnClosedSurface():
                    self.geometry(source.PCurve2(), actual.PCurve2(), face_id)
                self.geometry(source.Surface(), actual.Surface(), face_id, first, second)
            elif source.IsRegularity():
                self.geometry(source.Surface(), actual.Surface(), face_id, first, second)
                first2 = before.Location().Multiplied(source.Location2()).Transformation()
                second2 = after.Location().Multiplied(actual.Location2()).Transformation()
                self.geometry(source.Surface2(), actual.Surface2(), face_id, first2, second2)
            elif source.IsPolygonOnSurface():
                self.geometry(source.Surface(), actual.Surface(), face_id, first, second)
            elif not (source.IsPolygon3D() or source.IsPolygonOnTriangulation()):
                raise CacheIdentityError(face_id, "不支持的边几何引用类型")

    def vertex(self, before, after, face_id):
        self.frame(before.Location().Transformation(), after.Location().Transformation(), face_id)
        source_point, actual_point = list(before.TShape().Pnt().Coord()), list(after.TShape().Pnt().Coord())
        if not _finite(source_point) or not _finite(actual_point) or source_point != actual_point:
            raise CacheIdentityError(face_id, "原生顶点几何发生变化或包含非有限数字")
        source_reps, actual_reps = list(before.TShape().Points()), list(after.TShape().Points())
        _same_count(source_reps, actual_reps, face_id, "顶点几何引用")
        for source, actual in zip(source_reps, actual_reps):
            self.report["point_representations"] += 1
            if source.DynamicType().Name() != actual.DynamicType().Name():
                raise CacheIdentityError(face_id, "顶点几何引用类型不一致")
            parameters = self.parameters([source.Parameter()], [actual.Parameter()], face_id)
            first = before.Location().Multiplied(source.Location()).Transformation()
            second = after.Location().Multiplied(actual.Location()).Transformation()
            if source.IsPointOnCurve():
                self.geometry(source.Curve(), actual.Curve(), face_id, first, second, parameters)
            elif source.IsPointOnCurveOnSurface():
                self.geometry(source.PCurve(), actual.PCurve(), face_id)
                self.geometry(source.Surface(), actual.Surface(), face_id, first, second)
            elif source.IsPointOnSurface():
                self.parameters([source.Parameter2()], [actual.Parameter2()], face_id)
                self.geometry(source.Surface(), actual.Surface(), face_id, first, second)
            else:
                raise CacheIdentityError(face_id, "不支持的顶点几何引用类型")


def validate_geometry_prediction(source: BodyGeometry, predicted: BodyGeometry,
                                 bbox: list[float], *, timings=None) -> dict:
    """Validate ordered raw geometry references against a whole-body decode.

    Returns only aggregate check counts; no model coordinates, names or paths
    are recorded. Optional timing children are disjoint and already included
    in the caller's geometry-validation total. Source/project fingerprints
    remain a separate contract.
    """
    if (not isinstance(bbox, list) or len(bbox) != 6 or not _finite(bbox)
            or any(bbox[index] > bbox[index + 3] for index in range(3))):
        raise CacheIdentityError(1, "显示缓存缺少有效的有限世界坐标范围")
    _same_count(source.faces, predicted.faces, 1, "面引用")
    check = _GeometryCheck(bbox, timings=timings)
    for face_id, (before, after) in enumerate(zip(source.faces, predicted.faces), 1):
        try:
            check.physical_face(before, after, face_id)
            first, second = TopLoc_Location(), TopLoc_Location()
            source_surface = BRep_Tool.Surface_s(before, first)
            actual_surface = BRep_Tool.Surface_s(after, second)
            check.geometry(source_surface, actual_surface, face_id, first.Transformation(), second.Transformation())
            source_edges, actual_edges = explore(before, TopAbs_EDGE), explore(after, TopAbs_EDGE)
            _same_count(source_edges, actual_edges, face_id, "边引用")
            for source_edge, actual_edge in zip(source_edges, actual_edges):
                check.edge(TopoDS.Edge_s(source_edge), TopoDS.Edge_s(actual_edge), face_id)
            source_vertices, actual_vertices = explore(before, TopAbs_VERTEX), explore(after, TopAbs_VERTEX)
            _same_count(source_vertices, actual_vertices, face_id, "顶点引用")
            for source_vertex, actual_vertex in zip(source_vertices, actual_vertices):
                check.vertex(TopoDS.Vertex_s(source_vertex), TopoDS.Vertex_s(actual_vertex), face_id)
            check.report["faces"] += 1
        except CacheIdentityError:
            raise
        except Exception:
            # Native exception text can contain user geometry. Keep it out of
            # worker progress, cache manifests, and diagnostic logs.
            raise CacheIdentityError(face_id, "原生几何验证失败或包含非有限数字") from None
    return check.report
