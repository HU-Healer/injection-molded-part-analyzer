"""Geometric screening, not recognition of a part's engineering function.

Supported candidates: complete coaxial cylindrical annuli with overlapping axial
intervals; orthogonal rectangular straight fins attached to a wider base; and
rectangular cantilevers with a root and a one-sided rectangular end hook. Plane
frames follow straight CAD edges, so a rigid world rotation does not change these
measurements. Sampled solid membership rejects air and standalone plates.

These deliberately conservative tests do not cover split/partial cylinders,
conical or notched BOSS, filleted/tapered/curved/intersecting ribs, curved hooks,
or arbitrary topology. Membership sampling is screening rather than a proof of
every interior path. A cylindrical annulus may be an ordinary ring, and a hooked
ledge may have another purpose. All results need manual review; no probability,
fastening function, mating displacement or strength is inferred. Empty output
means no candidate was found within this scope, never confirmed absence.

The caller owns merging auto candidates with manual/rejected records. This module
does not change Body.features, settings, or original_dimensions of existing data.
"""
from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy
import itertools
import math

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Line, GeomAbs_Plane
from OCP.TopAbs import TopAbs_EDGE, TopAbs_IN, TopAbs_SOLID, TopAbs_VERTEX
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt

from ima.cad.topology import BodyGeometry, area, explore
from ima.domain.models import Body, Feature

TOL = 1e-6


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _norm(a):
    return math.sqrt(_dot(a, a))


def _axis(vector):
    length = _norm(vector)
    result = tuple(c / length for c in vector)
    sign = next((1 if c > 0 else -1 for c in result if abs(c) > TOL), 1)
    return tuple(c * sign for c in result)


def _point(*terms):
    return tuple(sum(axis[i] * position for axis, position in terms) for i in range(3))


def _span(points, axis):
    values = [_dot(p, axis) for p in points]
    return min(values), max(values)


def _same(a, b):
    return all(abs(x - y) <= TOL * max(1, abs(x), abs(y)) for x, y in zip(a, b))


def _mid(interval):
    return sum(interval) / 2


def _width(interval):
    return interval[1] - interval[0]


@dataclass
class _Plane:
    id: int
    normal: tuple
    offset: float
    points: list
    tangent: tuple
    area: float


class _Solid:
    def __init__(self, shape):
        self.classifier = BRepClass3d_SolidClassifier(shape)

    def inside(self, point):
        self.classifier.Perform(gp_Pnt(*point), TOL / 10)
        return self.classifier.State() == TopAbs_IN


def _planes(geometry):
    result = []
    for index, face in enumerate(geometry.faces, 1):
        surf = BRepAdaptor_Surface(face, True)
        if surf.GetType() != GeomAbs_Plane:
            continue
        points = [tuple(BRep_Tool.Pnt_s(TopoDS.Vertex_s(v)).Coord()) for v in explore(face, TopAbs_VERTEX)]
        directions = []
        for edge in explore(face, TopAbs_EDGE):
            curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
            if curve.GetType() != GeomAbs_Line:
                continue
            length = abs(curve.LastParameter() - curve.FirstParameter())
            if math.isfinite(length) and length > TOL:
                directions.append((length, _axis(curve.Line().Direction().Coord())))
        if len(points) < 4 or not directions:
            continue
        normal = _axis(surf.Plane().Axis().Direction().Coord())
        directions.sort(key=lambda item: (-round(item[0], 6), tuple(round(x, 6) for x in item[1])))
        result.append(_Plane(index, normal, _dot(points[0], normal), points, directions[0][1], area(face)))
    return result


def _rectangles(planes):
    for first, second in itertools.combinations(planes, 2):
        if _dot(first.normal, second.normal) < 1 - TOL:
            continue
        n = first.normal
        nr = sorted([first.offset, second.offset])
        if _width(nr) <= TOL:
            continue
        u, v = first.tangent, _axis(_cross(n, first.tangent))
        ar = (_span(first.points, u), _span(first.points, v))
        br = (_span(second.points, u), _span(second.points, v))
        # Holes, L shapes and trimmed planes are not rectangular patches.
        if any(abs(p.area - _width(r[0]) * _width(r[1])) > 1e-5 * max(1, p.area)
               for p, r in ((first, ar), (second, br))):
            continue
        yield first, second, n, nr, u, v, ar, br


def _section_material(solid, n, nr, h, hr, w, wr):
    return all(solid.inside(_point((n, nr[0] + f * _width(nr)), (h, hr[0] + g * _width(hr)),
                                  (w, wr[0] + k * _width(wr))))
               for f, g, k in itertools.product((0.25, 0.5, 0.75), repeat=3))


def _base(solid, n, nr, h, root, sign, w, wr):
    probe = max(_width(nr) * 0.2, TOL * 20)
    return all(solid.inside(_point((n, nc), (h, root - sign * probe), (w, wr[0] + f * _width(wr))))
               for nc in (nr[0] - probe, _mid(nr), nr[1] + probe) for f in (0.25, 0.5, 0.75))


def _ribs(body, solid, planes):
    result = []
    draft = body.settings.draft_axis if body.settings.draft_confirmed else None
    draft = _axis(draft) if draft and len(draft) == 3 and _norm(draft) > TOL else None
    for a, b, n, nr, u, v, ar, br in _rectangles(planes):
        if not (_same(ar[0], br[0]) and _same(ar[1], br[1])):
            continue
        thickness = _width(nr)
        if thickness > 0.4 * min(_width(ar[0]), _width(ar[1])):
            continue
        for h, hr, w, wr in ((u, ar[0], v, ar[1]), (v, ar[1], u, ar[0])):
            if draft and abs(_dot(h, draft)) < 1 - TOL:
                continue
            for root, tip, sign in ((hr[0], hr[1], 1), (hr[1], hr[0], -1)):
                if not _base(solid, n, nr, h, root, sign, w, wr):
                    continue
                probe = max(thickness * 0.2, TOL * 20)
                if solid.inside(_point((n, _mid(nr)), (h, tip + sign * probe), (w, _mid(wr)))):
                    continue
                if not _section_material(solid, n, nr, h, hr, w, wr):
                    continue
                center = _point((n, _mid(nr)), (h, _mid(hr)), (w, _mid(wr)))
                evidence = ("两张平行矩形侧面近对，材内截面采样及根端加宽基座连接成立；直筋用途待确认。"
                            "厚度为无圆角侧面间距；复杂圆角/交叉筋未测。")
                evidence += "以已确认出模轴作为筋高方向假设。" if draft else "筋高方向由基座连接推定，尚非已确认出模轴。"
                result.append(("rib", [a.id, b.id], {"thickness_mm": thickness, "height_mm": _width(hr),
                               "length_mm": _width(wr), "height_axis": [sign * x for x in h], "center": list(center)}, evidence))
                break
            else:
                continue
            break
    return result


def _front_sections(planes, h, tip, w, wr, n):
    """Collect contiguous coplanar strips, including unrefined boolean seams."""
    strips = []
    for front in planes:
        if abs(_dot(front.normal, h)) < 1 - TOL:
            continue
        if not _same(_span(front.points, h), (tip, tip)) or not _same(_span(front.points, w), wr):
            continue
        fn = _span(front.points, n)
        if abs(front.area - _width(fn) * _width(wr)) <= 1e-5 * max(1, front.area):
            strips.append((fn, front.id))
    strips.sort()
    interval, ids = None, []
    for (low, high), face_id in strips:
        if interval is not None and low > interval[1] + TOL:
            yield ids, interval
            interval, ids = None, []
        interval = [low, high] if interval is None else [interval[0], max(high, interval[1])]
        ids.append(face_id)
    if interval is not None:
        yield ids, interval


def _snaps(solid, planes):
    result = []
    for a, b, n, nr, u, v, ar, br in _rectangles(planes):
        for index, h, w in ((0, u, v), (1, v, u)):
            if not _same(ar[1 - index], br[1 - index]) or _same(ar[index], br[index]):
                continue
            wr = ar[1 - index]
            short, long, short_face = (ar[index], br[index], a) if _width(ar[index]) < _width(br[index]) else (br[index], ar[index], b)
            thickness = _width(nr)
            if _width(short) < 3 * thickness or _width(wr) < thickness:
                continue
            if abs(short[0] - long[0]) < TOL:
                root, hook_root, tip, sign = short[0], short[1], long[1], 1
            elif abs(short[1] - long[1]) < TOL:
                root, hook_root, tip, sign = short[1], short[0], long[0], -1
            else:
                continue
            hook_length = abs(tip - hook_root)
            if hook_length <= TOL or hook_length > _width(short) * 0.5:
                continue
            if not _base(solid, n, nr, h, root, sign, w, wr):
                continue
            if not _section_material(solid, n, nr, h, short, w, wr):
                continue
            hook_sign = 1 if abs(short_face.offset - nr[1]) < TOL else -1
            for front_ids, fn in _front_sections(planes, h, tip, w, wr, n):
                height = fn[1] - nr[1] if hook_sign > 0 else nr[0] - fn[0]
                if height <= TOL or abs((fn[0] - nr[0]) if hook_sign > 0 else (fn[1] - nr[1])) > TOL:
                    continue
                hook_n = (nr[1] + height / 2) if hook_sign > 0 else (nr[0] - height / 2)
                if not all(solid.inside(_point((n, hook_n), (h, (tip + hook_root) / 2), (w, wr[0] + f * _width(wr))))
                           for f in (0.25, 0.5, 0.75)):
                    continue
                if solid.inside(_point((n, hook_n), (h, _mid(short)), (w, _mid(wr)))):
                    continue
                center = _point((n, _mid(nr)), (h, _mid(long)), (w, _mid(wr)))
                result.append(("snap", sorted([a.id, b.id] + front_ids),
                               {"effective_length_mm": _width(short), "length_mm": _width(long), "width_mm": _width(wr),
                                "thickness_mm": thickness, "hook_height_mm": height, "hook_length_mm": hook_length,
                                "length_axis": [sign * x for x in h], "center": list(center)},
                               "矩形薄臂、加宽根部连接和末端单侧矩形钩凸出均有材内采样证据；卡扣用途待确认。"
                               "有效臂长暂取根部至钩根；弯曲方向/根部柔度需人工复核；没有配合件，扣合位移未知。"))
                break
    return result


def _cylinders(geometry):
    result = []
    for index, face in enumerate(geometry.faces, 1):
        surf = BRepAdaptor_Surface(face, True)
        if surf.GetType() != GeomAbs_Cylinder or abs(surf.LastUParameter() - surf.FirstUParameter() - 2 * math.pi) > TOL:
            continue
        cylinder = surf.Cylinder()
        direction = cylinder.Axis().Direction().Coord()
        axis = _axis(direction)
        origin = tuple(cylinder.Location().Coord())
        radius = cylinder.Radius()
        values = [surf.FirstVParameter(), surf.LastVParameter()]
        if not all(math.isfinite(x) for x in values):
            continue
        if abs(area(face) - 2 * math.pi * radius * abs(values[1] - values[0])) > 1e-5 * max(1, area(face)):
            continue
        axial = sorted(_dot(origin, axis) + value * _dot(axis, direction) for value in values)
        radial_origin = _sub(origin, _point((axis, _dot(origin, axis))))
        result.append((index, axis, radial_origin, radius, axial))
    return result


def _bosses(solid, geometry):
    result = []
    for a, b in itertools.combinations(_cylinders(geometry), 2):
        if _dot(a[1], b[1]) < 1 - TOL or _norm(_sub(a[2], b[2])) > TOL:
            continue
        inner, outer = (a, b) if a[3] < b[3] else (b, a)
        wall = outer[3] - inner[3]
        zr = max(a[4][0], b[4][0]), min(a[4][1], b[4][1])
        if wall <= TOL or _width(zr) <= TOL:
            continue
        axis, origin = inner[1], inner[2]
        seed = min(((1, 0, 0), (0, 1, 0), (0, 0, 1)), key=lambda x: abs(_dot(x, axis)))
        u, v = _axis(_cross(axis, seed)), None
        v = _cross(axis, u)

        def radial(radius, z, angle):
            return tuple(origin[i] + axis[i] * z + radius * (math.cos(angle) * u[i] + math.sin(angle) * v[i]) for i in range(3))

        epsilon = min(wall / 10, max(TOL * 20, wall * 1e-4))
        angles = [i * math.pi / 4 for i in range(8)]
        zmid = _mid(zr)
        boundary_ok = all(solid.inside(radial(inner[3] + epsilon, zmid, angle))
                          and not solid.inside(radial(inner[3] - epsilon, zmid, angle))
                          and solid.inside(radial(outer[3] - epsilon, zmid, angle))
                          and not solid.inside(radial(outer[3] + epsilon, zmid, angle)) for angle in angles)
        if not boundary_ok:
            continue
        if not all(solid.inside(radial(inner[3] + f * wall, zr[0] + g * _width(zr), angle))
                   for f, g, angle in itertools.product((0.25, 0.5, 0.75), (0.25, 0.5, 0.75), angles)):
            continue
        center = [origin[i] + axis[i] * zmid for i in range(3)]
        result.append(("boss", sorted([a[0], b[0]]), {"outer_diameter_mm": outer[3] * 2,
                       "inner_diameter_mm": inner[3] * 2, "height_mm": _width(zr), "wall_mm": wall,
                       "axis": list(axis), "center": center, "axial_interval_mm": list(zr), "coaxial_same_section": True},
                       "完整同轴圆柱内外边界、共同轴向区间及材内截面采样成立；内外径在同高度配对。"
                       "高度为内外圆柱面的重叠区间，非螺钉啮合长度。可能为普通环孔，BOSS/紧固用途待确认；缺口、圆锥和复杂过渡未测。"))
    return result


def recognize(body: Body, geometry: BodyGeometry) -> list[Feature]:
    """Return stable, 1-based-face candidates for one solid without mutating input."""
    solids = explore(geometry.shape, TopAbs_SOLID)
    if not body.valid or len(solids) != 1:
        return []
    solid, planes = _Solid(solids[0]), _planes(geometry)
    candidates = _bosses(solid, geometry) + _ribs(body, solid, planes) + _snaps(solid, planes)
    candidates.sort(key=lambda c: (c[0], tuple(round(x, 6) for x in c[2].get("center", [])), c[1]))
    counts, seen, result = {}, set(), []
    for kind, face_ids, dimensions, evidence in candidates:
        key = kind, tuple(face_ids)
        if key in seen:
            continue
        seen.add(key)
        counts[kind] = counts.get(kind, 0) + 1
        result.append(Feature(id=f"{body.id}/{kind}:{counts[kind]}", body_id=body.id, kind=kind,
                              face_ids=face_ids, dimensions=dimensions, original_dimensions=deepcopy(dimensions),
                              evidence=evidence, state="candidate", origin="auto"))
    return result
