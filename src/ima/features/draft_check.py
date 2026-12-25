"""Local, sampled two-sided straight-pull screen on a single solid."""
from dataclasses import dataclass
from math import asin, degrees, dist, isfinite, hypot

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.IntCurveSurface import IntCurveSurface_In
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.Standard import Standard_NullObject
from OCP.TopAbs import TopAbs_IN, TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt, gp_Pnt2d, gp_Vec
from ima.geometry.thickness import AnalysisCancelled


@dataclass
class DraftReport:
    body_id: str
    angles: dict
    groups: dict


def _points(face, surface, accepted):
    # UV grid plus trimmed triangle interiors for narrow or perforated faces.
    grid = (.5, .12, .88, .02, .98)
    for a in grid:
        for b in grid:
            yield (surface.FirstUParameter()*(1-a) + surface.LastUParameter()*a,
                   surface.FirstVParameter()*(1-b) + surface.LastVParameter()*b)
    if len(accepted) >= 3:
        return
    mesh = BRep_Tool.Triangulation_s(face, TopLoc_Location())
    if mesh and mesh.HasUVNodes():
        for i in range(1, mesh.NbTriangles()+1, max(1, mesh.NbTriangles()//8)):
            pts = [mesh.UVNode(j) for j in mesh.Triangle(i).Get()]
            yield sum(p.X() for p in pts)/3, sum(p.Y() for p in pts)/3


def _sample(face, axis, rays, length):
    surface = BRepAdaptor_Surface(face, True)
    angles = []
    blocked = False
    casts = 0
    for u, v in _points(face, surface, angles):
        if BRepClass_FaceClassifier(face, gp_Pnt2d(u, v), 1e-7).State() != TopAbs_IN:
            continue
        p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
        surface.D1(u, v, p, du, dv)
        normal = du.Crossed(dv)
        if normal.Magnitude() < 1e-12:
            continue
        if face.Orientation() == TopAbs_REVERSED:
            normal.Reverse()
        dot = normal.Normalized().Dot(axis)
        angle = degrees(asin(max(-1., min(1., dot))))
        angles.append(angle)
        if abs(angle) > .01 and casts < 3 and not blocked:
            casts += 1
            direction = gp_Dir(axis if dot > 0 else axis.Reversed())
            rays.Perform(gp_Lin(p, direction), 1e-4, length)
            if not rays.IsDone():
                return [], False
            blocked = any(rays.State(i) == TopAbs_IN and rays.Transition(i) == IntCurveSurface_In
                          for i in range(1, rays.NbPnt()+1))
    return angles, blocked


def check_draft(body, geometry, direction, limit, cancel=lambda: False, progress=lambda _: None):
    from ima.cad.section_cap import has_closed_shells
    if body.kind != 'solid' or (not body.valid and not has_closed_shells(geometry.shape)):
        raise ValueError('请选择有效的封闭实体')
    if not .01 < limit < 90 or len(direction) != 3 or not 0 < hypot(*direction) < float('inf'):
        raise ValueError('请检查出模方向和目标角度')
    axis = gp_Vec(*direction).Normalized()
    from ima.cad.topology import bounds
    box = body.bbox or bounds(geometry.shape)
    length = dist(box[:3], box[3:]) * 1.1
    rays = IntCurvesFace_ShapeIntersector()
    rays.Load(geometry.shape, 1e-7)
    report = DraftReport(body.id, {}, {})
    for i, face in enumerate(geometry.faces, 1):
        if cancel():
            raise AnalysisCancelled('拔模检查已取消')
        if i % 50 == 1:
            progress(f'正在检查斜度与直线出模遮挡 · {i} / {len(geometry.faces)}')
        try:
            angles, blocked = _sample(face, axis, rays, length)
        except (RuntimeError, ValueError, ArithmeticError, Standard_NullObject):
            angles = []
        key = 'unknown'
        if angles and all(map(isfinite, angles)):
            lo, hi = min(angles), max(angles)
            report.angles[i] = (lo, hi)
            smallest = min(map(abs, angles))
            if blocked:
                key = 'blocked'
            elif lo < -.01 and hi > .01:
                key = 'mixed'
            elif smallest <= .01:
                key = 'zero'
            elif smallest < limit - 1e-8:
                key = 'low'
            else:
                key = 'plus' if hi > 0 else 'minus'
        report.groups.setdefault(key, []).append(i)
    return report
