"""Geometric screening, not recognition of a part's engineering function.

Supported candidates: complete coaxial cylindrical annuli with overlapping axial
intervals; orthogonal rectangular straight fins attached to a wider base; and
rectangular cantilevers with a root and a one-sided rectangular end hook. Plane
frames follow straight CAD edges, so a rigid world rotation does not change these
measurements. Sampled solid membership rejects air and standalone plates.

Split circular patches and trimmed webs with a common boundary are screened
separately. Drafted webs require a shared crest and base probes. Tapered
posts are read-only screening candidates. Curved hooks are unsupported. Membership sampling is screening rather than a proof of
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
from OCP.TopAbs import TopAbs_EDGE, TopAbs_IN, TopAbs_SOLID, TopAbs_VERTEX, TopAbs_REVERSED
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt

from ima.cad.topology import BodyGeometry, EdgeKey, area, explore
from ima.domain.models import Body, Feature

TOL = 1e-6


def _dot(a, b):
    return a[0]*b[0] + a[1]*b[1] + a[2]*b[2]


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
    outward: tuple


class _Solid:
    def __init__(self, shape):
        self.probes = {}
        self.classifier = BRepClass3d_SolidClassifier(shape)

    def inside(self, point):
        if point in self.probes:
            return self.probes[point]
        self.classifier.Perform(gp_Pnt(*point), TOL / 10)
        self.probes[point] = self.classifier.State() == TopAbs_IN
        return self.probes[point]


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
        sign = -1 if face.Orientation() == TopAbs_REVERSED else 1
        outward = tuple(sign * c for c in surf.Plane().Axis().Direction().Coord())
        result.append(_Plane(index, normal, _dot(points[0], normal), points, directions[0][1], area(face), outward))
    return result


def _rectangles(planes):
    from functools import lru_cache

    @lru_cache(maxsize=4096)
    def extent(index, u, v):
        plane = planes[index]
        result = _span(plane.points, u), _span(plane.points, v)
        if abs(plane.area - _width(result[0]) * _width(result[1])) <= 1e-5 * max(1, plane.area):
            return result

    indices = {p.id: i for i, p in enumerate(planes)}
    axes = {p.id: (p.tangent, _axis(_cross(p.normal, p.tangent))) for p in planes}
    for first, second in itertools.combinations(planes, 2):
        if _dot(first.normal, second.normal) < 1 - TOL:
            continue
        n = first.normal
        nr = sorted([first.offset, second.offset])
        if _width(nr) <= TOL:
            continue
        u, v = axes[first.id]
        ar = extent(indices[first.id], u, v)
        if ar is None:
            continue
        br = extent(indices[second.id], u, v)
        # Holes, L shapes and trimmed planes are not rectangular patches.
        if br is None:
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


def _ribs(body, solid, rectangles):
    result = []
    draft = body.settings.draft_axis if body.settings.draft_confirmed else None
    draft = _axis(draft) if draft and len(draft) == 3 and _norm(draft) > TOL else None
    for a, b, n, nr, u, v, ar, br in rectangles:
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


def _snaps(solid, planes, rectangles):
    result = []
    for a, b, n, nr, u, v, ar, br in rectangles:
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
    # STEP exporters can split both sides at seams, intersections and webs.
    # Keep separated axial intervals distinct even on a common spindle.
    groups = []
    for index, face in enumerate(geometry.faces, 1):
        surf = BRepAdaptor_Surface(face, True)
        if surf.GetType() != GeomAbs_Cylinder:
            continue
        cylinder = surf.Cylinder()
        direction = cylinder.Axis().Direction().Coord()
        axis = _axis(direction)
        origin = tuple(cylinder.Location().Coord())
        radius = cylinder.Radius()
        values = [surf.FirstVParameter(), surf.LastVParameter()]
        if not all(math.isfinite(x) for x in values):
            continue
        axial = sorted(_dot(origin, axis) + value * _dot(axis, direction) for value in values)
        radial_origin = _sub(origin, _point((axis, _dot(origin, axis))))
        bore = face.Orientation() == TopAbs_REVERSED
        for ids, direction, origin, r, span, is_bore in groups:
            if (is_bore == bore and abs(radius - r) < TOL and _dot(direction, axis) > 1 - TOL
                    and _norm(_sub(origin, radial_origin)) < TOL
                    and min(span[1], axial[1]) > max(span[0], axial[0]) + TOL):
                ids.append(index)
                span[:] = min(span[0], axial[0]), max(span[1], axial[1])
                break
        else:
            groups.append(([index], axis, radial_origin, radius, axial, bore))
    for ids, axis, origin, radius, axial, bore in groups:
        if _width(axial) <= TOL:
            continue
        coverage = sum(area(geometry.face(i)) for i in ids) / (math.tau * radius * _width(axial))
        if coverage >= (.94 if bore else .45):
            yield ids, axis, origin, radius, axial, bore, coverage


def _bosses(solid, geometry):
    result = []
    for a, b in itertools.combinations(_cylinders(geometry), 2):
        if _dot(a[1], b[1]) < 1 - TOL or _norm(_sub(a[2], b[2])) > TOL:
            continue
        inner, outer = (a, b) if a[3] < b[3] else (b, a)
        if not inner[5] or outer[5]:
            continue
        wall = outer[3] - inner[3]
        zr = max(a[4][0], b[4][0]), min(a[4][1], b[4][1])
        if wall <= TOL or _width(zr) <= TOL:
            continue
        axis, origin = inner[1], inner[2]
        seed = min(((1, 0, 0), (0, 1, 0), (0, 0, 1)), key=lambda x: abs(_dot(x, axis)))
        u, v = _axis(_cross(axis, seed)), None
        v = _cross(axis, u)

        def radial(radius, z, angle, origin=origin, axis=axis, u=u, v=v):
            return tuple(origin[i] + axis[i] * z + radius * (math.cos(angle) * u[i] + math.sin(angle) * v[i]) for i in range(3))

        epsilon = min(wall / 10, max(TOL * 20, wall * .01))
        angles = [(i + .5) * math.pi / 4 for i in range(8)]
        zmid = _mid(zr)
        if not all(not solid.inside(radial(inner[3] - epsilon, zmid, angle))
                   and solid.inside(radial(inner[3] + epsilon, zmid, angle))
                   and solid.inside(radial(outer[3] - epsilon, zmid, angle)) for angle in angles):
            continue
        exposed = sum(not solid.inside(radial(outer[3] + epsilon, zmid, angle)) for angle in angles)
        if exposed < 4 or not all(solid.inside(radial(inner[3] + .5 * wall, zr[0] + g * _width(zr), angle))
                                  for g, angle in itertools.product((.25, .5, .75), angles)):
            continue
        center = [origin[i] + axis[i] * zmid for i in range(3)]
        result.append(("boss", sorted(a[0] + b[0]), {"outer_diameter_mm": outer[3] * 2,
                       "inner_diameter_mm": inner[3] * 2, "height_mm": _width(zr), "wall_mm": wall,
                       "axis": list(axis), "center": center, "axial_interval_mm": list(zr), "coaxial_same_section": True},
                       f"同轴柱面归组，内外径在同高度配对，8 个方位中有 {exposed} 个外壁露出，环壁截面材内采样成立。"
                       "高度为内外圆柱面的重叠区间，非螺钉啮合长度。可能为普通环孔，BOSS/紧固用途待确认；缺口、圆锥和复杂过渡未测。"))
    return result


def _trimmed_ribs(body, geometry, planes, solid, known):
    """Find webs joined to the shell, with trimmed sides sharing an end or tip."""
    edges = {}
    adjacent = {i: set() for i in range(1, len(geometry.faces) + 1)}
    for i, face in enumerate(geometry.faces, 1):
        for edge in explore(face, TopAbs_EDGE):
            owners = edges.setdefault(EdgeKey(edge), set())
            for other in owners - {i}:
                adjacent[i].add(other)
                adjacent[other].add(i)
            owners.add(i)
    draft = body.settings.draft_axis if body.settings.draft_confirmed else None
    vertices = [p for plane in planes for p in plane.points]
    extremes = {}
    def exterior(plane):
        key = tuple(round(c, 7) for c in plane.outward)
        if key not in extremes:
            extremes[key] = max(_dot(p, plane.outward) for p in vertices)
        return extremes[key] - _dot(plane.points[0], plane.outward) < 1e-4
    used = {idx for pair in known for idx in pair}
    for a, b in itertools.combinations(planes, 2):
        if a.id in used or b.id in used or _dot(a.outward, b.outward) > -1 + TOL:
            continue
        n = a.outward
        top, bottom = _dot(a.points[0], n), _dot(b.points[0], n)
        t = top - bottom
        if t <= TOL or t*t*6 > min(a.area, b.area):
            continue
        common = adjacent[a.id] & adjacent[b.id]
        if not common:
            continue
        if exterior(a) or exterior(b):
            continue
        u, v = a.tangent, _axis(_cross(n, a.tangent))
        spans = []
        for axis in (u, v):
            x, y = _span(a.points, axis), _span(b.points, axis)
            spans.append((max(x[0], y[0]), min(x[1], y[1])))
        narrow, long = sorted(map(_width, spans))
        overlap = narrow * long
        if narrow < 1.5*t or (narrow < 2.4*t and long < 7*t):
            continue
        # A rib can end at a crossing on only one side. Require broad overlap
        # of the smaller face before accepting an asymmetric pair.
        if min(a.area,b.area) < .5 * max(a.area,b.area) and overlap < .85 * min(a.area,b.area):
            continue
        # Require actual material between both side faces, clear space outside,
        # and a wider supporting wall at one end of the shared section.
        middle = (top + bottom) / 2
        for h, hr, w, wr in ((v, spans[1], u, spans[0]), (u, spans[0], v, spans[1])):
            if draft and abs(_dot(h, draft)) < 1 - TOL:
                continue
            ok = False
            for root, sign in ((hr[0], 1), (hr[1], -1)):
                valid = []
                for fraction in (.2, .5, .8):
                    wc = wr[0] + _width(wr) * fraction
                    def inside(nc, hc, n=n, h=h, w=w, wc=wc):
                        return solid.inside(_point((n, nc), (h, hc), (w, wc)))
                    hc = root + sign * min(1.5*t, _width(hr)*.4)
                    if not inside(middle, hc) or inside(top + t*.12, hc) or inside(bottom - t*.12, hc):
                        continue
                    if all(inside(nc, root - sign*t*.25) for nc in (bottom-.15*t, middle, top+.15*t)):
                        valid.append(wc)
                if len(valid) >= (3 if narrow < 2.4*t else 2):
                    ok = True
                    break
            if ok:
                used.update((a.id,b.id))
                center = _point((n, middle), (h, _mid(hr)), (w, _mid(wr)))
                yield ("rib", [a.id, b.id], {"thickness_mm": t, "height_mm": _width(hr),
                    "length_mm": _width(wr), "height_axis": [sign*x for x in h], "center": list(center)},
                    "相对平行侧面有共同邻面，截面材内与加宽基座采样成立。可能为隔板或连接筋，待确认。"
                    "厚度为侧面间距，高度和长度为侧面公共投影范围，局部缺口和圆角需复核。")
                break


def _tapered_posts(geometry):
    """Read-only candidates: coaxial inner and outer walls overlapping in height."""
    from OCP.GeomAbs import GeomAbs_Cone
    walls = {}
    for i, f in enumerate(geometry.faces, 1):
        surf = BRepAdaptor_Surface(f, True)
        kind = surf.GetType()
        if kind not in (GeomAbs_Cone, GeomAbs_Cylinder):
            continue
        conical = kind == GeomAbs_Cone
        part = surf.Cone() if conical else surf.Cylinder()
        if conical and abs(part.SemiAngle()) > math.radians(8):
            continue
        direction = part.Axis().Direction().Coord()
        origin = part.Location().Coord()
        axis = _axis(direction)
        center = _sub(origin, _point((axis, _dot(axis, origin))))
        v = (surf.FirstVParameter(), surf.LastVParameter())
        factor = math.cos(part.SemiAngle()) if conical else 1.
        interval = sorted(_dot(origin, axis) + u*factor*_dot(axis, direction) for u in v)
        if _width(interval) < 1.:
            continue
        radius = part.RefRadius() if conical else part.Radius()
        slope = math.tan(part.SemiAngle())*_dot(axis, direction) if conical else 0.
        walls[i] = (axis, center, interval, f.Orientation() == TopAbs_REVERSED,
                    conical, radius-slope*_dot(axis, origin), slope)
    seen = set()
    posts = []
    for i, (axis, center, span, bore, _, offset, slope) in walls.items():
        if not bore or i in seen:
            continue
        group = []
        for j, (other, origin, extent, inner, _, base, gradient) in walls.items():
            if _dot(axis, other) < 1-TOL or _norm(_sub(origin, center)) > TOL:
                continue
            lo, hi = max(span[0], extent[0]), min(span[1], extent[1])
            if hi-lo <= 1.:
                continue
            gaps = [base-offset+(gradient-slope)*z for z in (lo, hi)]
            if (inner and max(map(abs, gaps)) < TOL) or (not inner and min(gaps) > TOL):
                group.append(j)
        if not any(not walls[j][3] for j in group) or not any(walls[j][4] for j in group):
            continue
        seen.update(group)
        # A stepped bore may share an outer wall across several levels.
        merged = set(group)
        for other in posts.copy():
            if other & merged:
                posts.remove(other)
                merged.update(other)
        posts.append(merged)
    for post in posts:
        # A half-round cutout is open. Count angular coverage at one
        # bore level rather than summing a succession of counterbores.
        def coverage(z, post=post):
            return sum(s.LastUParameter()-s.FirstUParameter() for k in post
                       if walls[k][3] and walls[k][2][0] < z < walls[k][2][1]
                       for s in [BRepAdaptor_Surface(geometry.face(k), True)])
        if not any(coverage(_mid(walls[k][2])) >= math.tau - 1.e-5
                   for k in post if walls[k][3]):
            continue
        yield ('boss', sorted(post), {}, '同轴内外壁高度重叠，含拔模锥面。仅供定位，柱壁厚度和用途待复核。')


def boss_candidates(geometry):
    return _bosses(_Solid(geometry.shape), geometry)


def structure_candidates(body: Body, geometry: BodyGeometry, *, report=lambda text: None, include_bosses=True, screening=False):
    """Return stable, 1-based-face candidates for one solid without mutating input."""
    solids = explore(geometry.shape, TopAbs_SOLID)
    if len(solids) != 1:
        return []
    if not body.valid:
        from ima.cad.section_cap import has_closed_shells
        if not screening or body.kind != 'solid' or not has_closed_shells(geometry.shape):
            return []
    solid, planes = _Solid(solids[0]), _planes(geometry)
    rectangles = tuple(_rectangles(planes))
    report('识别 BOSS 柱')
    candidates = _bosses(solid, geometry) if include_bosses else []
    if screening and include_bosses:
        candidates.extend(_tapered_posts(geometry))
    report('检查加强筋和卡扣')
    candidates.extend(_ribs(body, solid, rectangles))
    candidates.extend(_snaps(solid, planes, rectangles))
    report('检查与壳体相连的筋位')
    known = {tuple(c[1]) for c in candidates if c[0] == "rib"}
    candidates.extend(_trimmed_ribs(body, geometry, planes, solid, known))
    from ima.features.webs import drafted_webs, partition
    candidates = [c for c in candidates if c[0] != 'rib' or not partition(c, planes, solid)]
    report('检查带拔模斜度的筋顶和根部')
    known = {tuple(sorted(c[1])) for c in candidates if c[0] == 'rib'}
    candidates.extend(drafted_webs(body, geometry, planes, known))
    return candidates


def recognize(body: Body, geometry: BodyGeometry, *, report=lambda text: None, screening=False) -> list[Feature]:
    features = build_features(body, structure_candidates(body, geometry, report=report, screening=screening))
    if not body.valid:
        for feature in features:
            feature.evidence = '实体校验告警，仅作几何候选。' + feature.evidence
    return features


def build_features(body, candidates):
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
