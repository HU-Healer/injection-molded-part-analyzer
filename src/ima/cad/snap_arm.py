"""Local arm estimates for trial sizing only, never engineering inputs."""
from dataclasses import dataclass
from statistics import median

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.TopAbs import TopAbs_VERTEX
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt

from .snap_frame import latch_axes
from .topology import explore
from ima.geometry.thickness import AnalysisCancelled


@dataclass(frozen=True)
class ArmEstimate:
    body_id: str
    side: str
    length: float | None
    thickness: float


def _trace(ray, origin, direction, across, target, cancel, *, probe=False):
    """March from the locking plane to the first enlargement or end of a wall."""
    def interval(distance):
        if cancel():
            raise AnalysisCancelled()
        ray.Perform(gp_Lin(gp_Pnt(*(origin + direction * distance)), across), -100., 100.)
        if not ray.IsDone():
            return None
        hits = sorted(ray.WParameter(i) for i in range(1, ray.NbPnt()+1))
        if len(hits) % 2:
            return None
        return next(((a, b) for a, b in zip(hits[::2], hits[1::2])
                     if a < target < b and .05 < b-a < 20), None)

    sample = interval(.2)
    if probe:
        return sample
    if not sample:
        return None
    low, high = sample
    h = high-low
    # Stop at a shoulder, not at the remote outer edge of a broad shell.
    def on_arm(distance):
        span = interval(distance)
        return span and max(abs(span[0]-low), abs(span[1]-high)) < .45*h

    step = max(.15, min(.5, h/4))
    for i in range(1, 161):
        end = .2 + step*i
        if on_arm(end):
            continue
        start = end-step
        for _ in range(9):
            mid = (start+end)/2
            if on_arm(mid):
                start = mid
            else:
                end = mid
        if start < h:
            return None
        return start, h
    return None, h


def _limits(geometry, index, origin, axis):
    coords = [(np.asarray(BRep_Tool.Pnt_s(TopoDS.Vertex_s(v)).Coord()) - origin) @ axis
              for v in explore(geometry.face(index), TopAbs_VERTEX)]
    return min(coords), max(coords)


def _estimate(parts, pair, rays, cancel):
    x, y, z, n, _ = latch_axes(pair)
    center = np.asarray(pair.anchor)
    estimates = []
    for key, sign, name in ((pair.hook, 1, '公扣'), (pair.seat, -1, '母扣窗口')):
        geo = parts[key]
        if key not in rays:
            ray = IntCurvesFace_ShapeIntersector()
            ray.Load(geo.shape, 1.e-7)
            rays[key] = ray
        origin = center - sign*n*pair.gap/2
        if key == pair.hook:
            # Probe behind the shoulder, never through the protruding nose.
            base, _ = _limits(geo, pair.hook_faces[0], origin, x)
            target = base - .1
            positions = (-.22*pair.width, .22*pair.width)
        else:
            # Two rails outside the opening. The centre of a window is air.
            left, right = _limits(geo, pair.seat_face, origin, z)
            target = sum(_limits(geo, pair.seat_face, origin, x))/2
            positions = (left-.6, right+.6)
        if key == pair.hook:
            # Continuous wall behind the catch is not an isolated beam.
            a, b = _limits(geo, pair.hook_faces[0], origin, z)
            if all(_trace(rays[key], origin+z*pos, y, gp_Dir(*x), target, cancel,
                          probe=True) for pos in (a-.6, b+.6)):
                continue
        samples = [_trace(rays[key], origin+z*pos, sign*y, gp_Dir(*x), target, cancel)
                   for pos in positions]
        if not all(samples):
            continue
        (a, h), (b, k) = samples
        if abs(h-k) > .15*max(h, k):
            continue
        length = None
        if a and b and abs(a-b) < .15*max(a, b):
            length = median((a, b))
        estimates.append(ArmEstimate(key, name, length, median((h, k))))
        if length and key == pair.hook:
            break
    return next((e for e in estimates if e.length), estimates[0] if estimates else None)


def estimate_arms(parts, pairs, cancel=lambda: False):
    """Run serially on the inspection worker's detached CAD, one ray index per body."""
    rays, result = {}, []
    for pair in pairs:
        try:
            result.append(_estimate(parts, pair, rays, cancel))
        except AnalysisCancelled:
            raise
        except Exception:
            # A failed optional local probe must not lose the detected latch.
            result.append(None)
    return result
