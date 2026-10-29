"""Sampled inward-normal, first-contiguous-material-segment thickness.

The intersector is loaded with exactly one solid. The first material exit is
used; no distance to another body or across a void is ever accumulated. This
estimates local normal chords, not the global rolling-ball minimum thickness.
UV quadrature and per-face area weights are approximate on curved surfaces.
"""
import math
from collections import defaultdict

from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.TopAbs import TopAbs_IN, TopAbs_OUT, TopAbs_SOLID
from OCP.gp import gp_Pnt, gp_Pnt2d, gp_Vec, gp_Dir, gp_Lin
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane

from ima.cad.topology import BodyGeometry, area, bounds, explore


from ima.domain.errors import TaskCancelled as AnalysisCancelled


ALGORITHM_VERSION = "normal-chord-1.1"


def _quantile(samples, q):
    ordered = sorted(samples, key=lambda s: s["thickness_mm"])
    threshold = sum(s["weight"] for s in ordered) * q
    running = 0.0
    for sample in ordered:
        running += sample["weight"]
        if running >= threshold:
            return sample["thickness_mm"]
    return ordered[-1]["thickness_mm"]


def analyze_thickness(geometry: BodyGeometry, cancel=lambda: False, grid: int = 5, max_samples: int = 6000) -> dict:
    if cancel():
        raise AnalysisCancelled("分析已取消")
    base = {"status": "not_applicable", "samples": [], "coverage": 0.0, "nominal_mm": None, "definition": "单实体内，面内采样点沿内法向到首次材料出口的连续弦长；不是全局最小壁厚", "coverage_definition": "有效法向样本 / 修剪面内尝试样本；不等于整个表面面积的已验证覆盖率", "algorithm_version": ALGORITHM_VERSION}
    if len(explore(geometry.shape, TopAbs_SOLID)) != 1 or not BRepCheck_Analyzer(geometry.shape).IsValid():
        return {**base, "reason": "仅支持有效的单个封闭实体；曲面或无效 B-rep 无物理厚度"}
    box = bounds(geometry.shape)
    diagonal = math.sqrt(sum((box[i + 3] - box[i]) ** 2 for i in range(3)))
    tolerance = max(1e-7, diagonal * 1e-9)
    epsilon = max(2e-6, diagonal * 1e-7)
    intersector = IntCurvesFace_ShapeIntersector()
    intersector.Load(geometry.shape, tolerance)
    classifier = BRepClass3d_SolidClassifier(geometry.shape)

    def state(point):
        classifier.Perform(point, tolerance)
        return classifier.State()

    samples = []
    attempted = 0
    unsupported = []
    sampled_faces = set()
    examined_faces = 0
    ambiguous_paths = 0
    for face_id, face in enumerate(geometry.faces, 1):
        if cancel():
            raise AnalysisCancelled("分析已取消，已丢弃本次部分结果")
        if attempted >= max_samples:
            break
        examined_faces += 1
        surface = BRepAdaptor_Surface(face, True)
        u0, u1, v0, v1 = surface.FirstUParameter(), surface.LastUParameter(), surface.FirstVParameter(), surface.LastVParameter()
        if not all(math.isfinite(x) and abs(x) < 1e100 for x in [u0, u1, v0, v1]):
            unsupported.append(face_id)
            continue
        points = []
        for i in range(grid):
            for j in range(grid):
                u = u0 + (u1 - u0) * (i + 0.5) / grid
                v = v0 + (v1 - v0) * (j + 0.5) / grid
                if BRepClass_FaceClassifier(face, gp_Pnt2d(u, v), tolerance).State() != TopAbs_IN:
                    continue
                points.append((u, v))
        weight = area(face) / max(1, len(points))
        surface_type = "cylinder" if surface.GetType() == GeomAbs_Cylinder else "plane" if surface.GetType() == GeomAbs_Plane else "curved"
        for u, v in points:
            if cancel():
                raise AnalysisCancelled("分析已取消，已丢弃本次部分结果")
            if attempted >= max_samples:
                break
            attempted += 1
            p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
            surface.D1(u, v, p, du, dv)
            normal = du.Crossed(dv)
            if normal.Magnitude() < 1e-12:
                continue
            normal.Normalize()
            for sign in (-1, 1):
                vec = normal.Multiplied(sign)
                # Query all near-origin intersections before choosing probes.
                # A fixed epsilon can leap across a narrow internal void.
                intersector.Perform(gp_Lin(p, gp_Dir(vec)), -tolerance, diagonal * 1.01)
                if not intersector.IsDone():
                    continue
                self_hit = max(1e-10, diagonal * 1e-12)
                distances = sorted(set(intersector.WParameter(k) for k in range(1, intersector.NbPnt() + 1) if intersector.WParameter(k) > self_hit))
                if not distances:
                    continue
                distance = distances[0]
                before = min(epsilon, distance / 4)
                if before <= 2 * tolerance:
                    ambiguous_paths += 1
                    continue
                if state(p.Translated(vec.Multiplied(before))) != TopAbs_IN:
                    continue
                after = min(epsilon, (distances[1] - distance) / 4) if len(distances) > 1 else epsilon
                # Never skip an unconfirmed first boundary and accept a remote
                # exit: ambiguous near intersections make this sample unknown.
                if after <= 2 * tolerance:
                    ambiguous_paths += 1
                    break
                if state(p.Translated(vec.Multiplied(distance - before))) != TopAbs_IN or state(p.Translated(vec.Multiplied(distance + after))) != TopAbs_OUT:
                    ambiguous_paths += 1
                    break
                if not all(state(p.Translated(vec.Multiplied(distance * fraction))) == TopAbs_IN for fraction in (0.05, 0.25, 0.5, 0.75, 0.95)):
                    ambiguous_paths += 1
                    break
                samples.append({"face_id": face_id, "start": list(p.Coord()), "end": list(p.Translated(vec.Multiplied(distance)).Coord()), "thickness_mm": distance, "weight": weight, "surface": surface_type})
                sampled_faces.add(face_id)
                break
    if not samples:
        return {**base, "status": "insufficient", "reason": "没有可确认的材料内法向路径", "attempted": attempted, "unsupported_face_ids": unsupported}
    bins = defaultdict(list)
    for sample in samples:
        # Log bins tolerate 2% variation; this is a nominal-wall proposal only.
        bins[round(math.log(sample["thickness_mm"]) / math.log(1.02))].append(sample)
    dominant = max(bins.values(), key=lambda group: sum(s["weight"] for s in group))
    return {**base, "status": "sampled", "samples": samples, "coverage": len(samples) / max(1, attempted), "attempted": attempted, "valid_samples": len(samples), "ambiguous_paths": ambiguous_paths, "nominal_mm": _quantile(dominant, 0.5), "min_mm": min(s["thickness_mm"] for s in samples), "p05_mm": _quantile(samples, 0.05), "p50_mm": _quantile(samples, 0.5), "p95_mm": _quantile(samples, 0.95), "max_mm": max(s["thickness_mm"] for s in samples), "sampled_faces": len(sampled_faces), "face_count": len(geometry.faces), "unexamined_faces": len(geometry.faces) - examined_faces, "unsupported_face_ids": unsupported, "grid": grid, "reason": "名义厚度为面积近似加权众数候选，需人工确认；圆角、交汇和薄小特征需局部复核。相邻交点无法可靠区分时保守拒绝样本；达到样本上限时未检查面另列。"}
