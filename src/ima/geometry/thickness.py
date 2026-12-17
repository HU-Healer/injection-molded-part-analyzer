"""Sampled inward-normal, first-contiguous-material-segment thickness.

The intersector is loaded with exactly one solid. The first material exit is
used; no distance to another body or across a void is ever accumulated. This
estimates local normal chords, not the global rolling-ball minimum thickness.
UV quadrature and per-face area weights are approximate on curved surfaces.
"""
import math
from collections import defaultdict

from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
from OCP.IntCurveSurface import IntCurveSurface_Out, IntCurveSurface_In
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.TopAbs import TopAbs_IN, TopAbs_REVERSED, TopAbs_SOLID
from OCP.gp import gp_Pnt, gp_Pnt2d, gp_Vec, gp_Dir, gp_Lin
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane

from ima.cad.topology import BodyGeometry, area, explore


from ima.domain.errors import TaskCancelled as AnalysisCancelled


ALGORITHM_VERSION = "normal-chord-2.0"


def _quantile(samples, q):
    ordered = sorted(samples, key=lambda s: s["thickness_mm"])
    threshold = sum(s["weight"] for s in ordered) * q
    running = 0.0
    for sample in ordered:
        running += sample["weight"]
        if running >= threshold:
            return sample["thickness_mm"]
    return ordered[-1]["thickness_mm"]


def analyze_thickness(geometry: BodyGeometry, cancel=lambda: False, grid: int = 5, max_samples: int = 6000, *, report=None, face_range=None) -> dict | tuple:
    if cancel():
        raise AnalysisCancelled("分析已取消")
    base = _base()
    if len(explore(geometry.shape, TopAbs_SOLID)) != 1 or not BRepCheck_Analyzer(geometry.shape).IsValid():
        return {**base, "reason": "仅支持有效的单个封闭实体；曲面或无效 B-rep 无物理厚度"}
    box = geometry.exact_bounds()
    diagonal = math.sqrt(sum((box[i + 3] - box[i]) ** 2 for i in range(3)))
    tolerance = max(1e-7, diagonal * 1e-9)
    intersector = IntCurvesFace_ShapeIntersector()
    intersector.Load(geometry.shape, tolerance)

    samples = []
    attempted = 0
    unsupported = []
    examined_faces = 0
    ambiguous_paths = 0
    for face_id, face in enumerate(geometry.faces, 1):
        if cancel():
            raise AnalysisCancelled("分析已取消，已丢弃本次部分结果")
        if attempted >= max_samples:
            break
        if face_range and face_id >= face_range[1]:
            break
        if report and (face_id-1) % max(1, len(geometry.faces)//50) == 0:
            report(face_id, len(geometry.faces))
        examined_faces += 1
        surface = BRepAdaptor_Surface(face, True)
        u0, u1, v0, v1 = surface.FirstUParameter(), surface.LastUParameter(), surface.FirstVParameter(), surface.LastVParameter()
        if not all(math.isfinite(x) and abs(x) < 1e100 for x in [u0, u1, v0, v1]):
            unsupported.append(face_id)
            continue
        classifier = BRepTopAdaptor_FClass2d(face, tolerance)
        points = []
        for i in range(grid):
            for j in range(grid):
                u = u0 + (u1 - u0) * (i + 0.5) / grid
                v = v0 + (v1 - v0) * (j + 0.5) / grid
                if classifier.Perform(gp_Pnt2d(u, v), False) != TopAbs_IN:
                    continue
                points.append((u, v))
        # Share the budget across the complete body, including late faces.
        # Use stratified UV positions and reassign unused slots to later faces.
        remaining = len(geometry.faces) - face_id + 1
        quota = math.ceil((max_samples - attempted) / remaining)
        if len(points) > quota:
            points = [points[int((i + .5) * len(points) / quota)] for i in range(quota)]
        # Reproduce the serial quota, including unused slots on earlier faces.
        if face_range and face_id < face_range[0]:
            attempted += len(points)
            continue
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
            vec = normal if face.Orientation() == TopAbs_REVERSED else normal.Reversed()
            line = gp_Lin(p, gp_Dir(vec))
            # Short query for thin walls. Retry the full chord for distant or
            # borderline exits so the third-hit ambiguity test stays valid.
            reach = diagonal * .05
            intersector.Perform(line, -tolerance, reach)
            if (not intersector.IsDone() or intersector.NbPnt() < 2
                    or intersector.WParameter(2) >= reach - 4*tolerance):
                intersector.Perform(line, -tolerance, diagonal * 1.01)
            # Require an entry on this exact face followed by an unambiguous
            # exit. Never jump past a tangent, seam or unresolved thin void.
            if not intersector.IsDone() or intersector.NbPnt() < 2:
                ambiguous_paths += 1
                continue
            distance = intersector.WParameter(2)
            if (abs(intersector.WParameter(1)) > tolerance
                    or not intersector.Face(1).IsSame(face)
                    or intersector.Transition(1) != IntCurveSurface_In
                    or distance <= 2 * tolerance or intersector.State(2) != TopAbs_IN
                    or intersector.Transition(2) != IntCurveSurface_Out
                    or (intersector.NbPnt() > 2 and intersector.WParameter(3) - distance <= 2 * tolerance)):
                ambiguous_paths += 1
                continue
            samples.append({"face_id": face_id, "start": list(p.Coord()), "end": list(p.Translated(vec.Multiplied(distance)).Coord()), "thickness_mm": distance, "weight": weight, "surface": surface_type})
    if face_range:
        return samples, attempted, unsupported, examined_faces, ambiguous_paths
    return _summarize(base, samples, attempted, unsupported, examined_faces, ambiguous_paths, len(geometry.faces), grid)


def _base():
    return {"status": "not_applicable", "samples": [], "coverage": 0.0, "nominal_mm": None, "definition": "单实体内，面内采样点沿内法向到首次材料出口的连续弦长；不是全局最小壁厚", "coverage_definition": "有效法向样本 / 修剪面内尝试样本；不等于整个表面面积的已验证覆盖率", "algorithm_version": ALGORITHM_VERSION}


def merge_ranges(parts, face_count, grid=5):
    # Each partition reports cumulative attempted/unsupported counts for its prefix.
    samples = [sample for part in parts for sample in part[0]]
    _, attempted, unsupported, examined, _ = parts[-1]
    return _summarize(_base(), samples, attempted, unsupported, examined,
                      sum(part[4] for part in parts), face_count, grid)


def _summarize(base, samples, attempted, unsupported, examined_faces, ambiguous_paths, face_count, grid):
    sampled_faces = {sample['face_id'] for sample in samples}
    if not samples:
        return {**base, "status": "insufficient", "reason": "没有可确认的材料内法向路径", "attempted": attempted, "unsupported_face_ids": unsupported}
    bins = defaultdict(list)
    for sample in samples:
        # Log bins tolerate 2% variation; this is a nominal-wall proposal only.
        bins[round(math.log(sample["thickness_mm"]) / math.log(1.02))].append(sample)
    dominant = max(bins.values(), key=lambda group: sum(s["weight"] for s in group))
    return {**base, "status": "sampled", "samples": samples, "coverage": len(samples) / max(1, attempted), "attempted": attempted, "valid_samples": len(samples), "ambiguous_paths": ambiguous_paths, "nominal_mm": _quantile(dominant, 0.5), "min_mm": min(s["thickness_mm"] for s in samples), "p05_mm": _quantile(samples, 0.05), "p50_mm": _quantile(samples, 0.5), "p95_mm": _quantile(samples, 0.95), "max_mm": max(s["thickness_mm"] for s in samples), "sampled_faces": len(sampled_faces), "face_count": face_count, "unexamined_faces": face_count - examined_faces, "unsupported_face_ids": unsupported, "grid": grid, "reason": "名义厚度为面积近似加权众数候选，需人工确认；圆角、交汇和薄小特征需局部复核。相邻交点无法可靠区分时保守拒绝样本；达到样本上限时未检查面另列。"}
