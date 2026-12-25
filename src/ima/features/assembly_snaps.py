"""Assembly snap screening v1: extruded straight hooks with planar seats (mm)."""
from dataclasses import dataclass
from math import asin, degrees, atan2
from OCP.BRepCheck import BRepCheck_Analyzer
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Line, GeomAbs_Plane
from OCP.TopAbs import TopAbs_EDGE, TopAbs_REVERSED
from OCP.TopoDS import TopoDS
from ima.cad.topology import EdgeKey, explore
from ima.geometry.thickness import AnalysisCancelled


@dataclass(frozen=True)
class SnapPair:
    hook: str
    seat: str
    hook_faces: tuple[int, ...]
    seat_face: int
    depth: float
    width: float
    angle: float
    gap: float
    anchor: tuple = ()
    depth_axis: tuple = ()
    normal: tuple = ()

    @property
    def kind(self):
        # Shape only. A shallow back slope is ambiguous without friction data.
        if self.angle <= 0.01:
            return '疑似死扣'
        return '疑似活扣' if self.angle >= 10 else '待确认'


@dataclass(eq=False)
class Plate:
    index: int
    normal: np.ndarray
    points: np.ndarray
    edges: list


def _plates(geometry, cancel):
    plates, adjacent = [], {}
    for i, face in enumerate(geometry.faces, 1):
        if cancel():
            raise AnalysisCancelled()
        surface = BRepAdaptor_Surface(face, True)
        if surface.GetType() != GeomAbs_Plane:
            continue
        normal = np.array(surface.Plane().Axis().Direction().Coord())
        if face.Orientation() == TopAbs_REVERSED:
            normal *= -1
        edges = []
        for shape in explore(face, TopAbs_EDGE):
            edge = TopoDS.Edge_s(shape)
            curve = BRepAdaptor_Curve(edge)
            if curve.GetType() == GeomAbs_Line:
                a, b = (np.array(curve.Value(t).Coord()) for t in (curve.FirstParameter(), curve.LastParameter()))
                if np.linalg.norm(a-b) > 1e-6:
                    edges.append((edge, a, b))
        if not edges:
            continue
        plate = Plate(i, normal, np.array([p for _, a, b in edges for p in (a,b)]), edges)
        for edge, _, _ in edges:
            adjacent.setdefault(EdgeKey(edge), []).append(plate)
        if len(edges) == 4 and len(explore(face, TopAbs_EDGE)) == 4:
            u = edges[0][2] - edges[0][1]
            u /= np.linalg.norm(u)
            if all(min(abs(u @ (b-a)), np.linalg.norm(np.cross(u,b-a))) < 1e-6 for _,a,b in edges):
                plates.append(plate)
    return plates, adjacent


def _hooks(plates, adjacent):
    for lock in plates:
        for edge, a, b in lock.edges:
            width = (b-a)/np.linalg.norm(b-a)
            across = lock.points.mean(axis=0) - (a+b)/2
            length = np.linalg.norm(across)
            if not np.isfinite(length) or length < 1e-7:
                continue
            across /= length
            for arm in adjacent[EdgeKey(edge)]:
                if arm is lock or arm.normal @ across < .5:
                    continue
                # Re-entrant root: arm extends towards the locking normal.
                if (arm.points.mean(axis=0)-a) @ lock.normal <= 1e-5:
                    continue
                for opp, p, q in lock.edges:
                    if (p-a) @ across < 1e-5 or (q-a) @ across < 1e-5:
                        continue
                    tip = [f for f in adjacent[EdgeKey(opp)] if f is not lock]
                    if not tip:
                        continue
                    ramp = tip[0]
                    if ramp.normal @ arm.normal > .99999 and ramp in plates:
                        # Optional flat nose between the shoulder and lead-in.
                        far = next((e for e,x,y in ramp.edges if not e.IsSame(opp) and abs((x-y) @ width) > 1e-5), None)
                        if far is None:
                            continue
                        ramp = next((f for f in adjacent[EdgeKey(far)] if f is not tip[0]), None)
                        if ramp is None:
                            continue
                    if not .02 < ramp.normal @ arm.normal < .99999 or ramp.normal @ lock.normal >= -.01:
                        continue
                    if (ramp.points.mean(axis=0)-p) @ lock.normal >= -1e-5:
                        continue
                    yield lock, arm, ramp, width, across, a


def nearby_parts(parts, cancel, margin=.6):
    """Sweep expanded world-space boxes, preserving the original pair order."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    boxes = {}
    graph = {k: set() for k in parts}
    for key, part in parts.items():
        if cancel():
            raise AnalysisCancelled()
        box = Bnd_Box()
        BRepBndLib.Add_s(part.shape, box, False)
        if not box.IsVoid():
            box.Enlarge(margin)
            boxes[key] = box.Get()
    active = {}
    for key in sorted(boxes, key=lambda k: boxes[k][0]):
        if cancel():
            raise AnalysisCancelled()
        b = boxes[key]
        active = {k: a for k, a in active.items() if a[3] >= b[0]}
        for k, a in active.items():
            if a[4] >= b[1] and b[4] >= a[1] and a[5] >= b[2] and b[5] >= a[2]:
                graph[key].add(k)
                graph[k].add(key)
        active[key] = b
    order = {k: i for i, k in enumerate(parts)}
    return {k: sorted(v, key=order.get) for k, v in graph.items()}


def inspect_snaps(geometries, cancel=lambda: False, progress=lambda text: None):
    neighbors = nearby_parts(geometries, cancel)
    data = {}
    for i, (key, geometry) in enumerate(geometries.items(), 1):
        if not neighbors[key]:
            continue
        progress(f'查找扣钩与台阶 · {i}/{len(geometries)}')
        data[key] = _plates(geometry, cancel)
    found = []
    for key, group in data.items():
        for lock, arm, ramp, width, across, root in _hooks(*group):
            if cancel():
                raise AnalysisCancelled()
            progress('核对公母扣的重叠范围')
            for other in neighbors[key]:
                seats, _ = data[other]
                for seat in seats:
                    if cancel():
                        raise AnalysisCancelled()
                    if seat.normal @ lock.normal > -.9999999:
                        continue
                    gap = (seat.points-root) @ lock.normal
                    if gap.min() < -1e-5 or gap.max() > .5+1e-6:
                        continue
                    if not all(min(abs(width @ (b-a)),abs(across @ (b-a))) < 1e-5 for _,a,b in seat.edges):
                        continue
                    def overlap(axis, lock=lock, seat=seat):
                        x, y = lock.points @ axis, seat.points @ axis
                        return min(x.max(), y.max()) - max(x.min(), y.min())
                    # Project onto arm normal, not the sloping contact length.
                    depth = overlap(arm.normal)
                    span = overlap(width)
                    if depth <= 1e-5 or span <= 1e-5 or overlap(across) <= 1e-5:
                        continue
                    angle = degrees(asin(float(np.clip(arm.normal @ lock.normal, -1, 1))))
                    if not all(BRepCheck_Analyzer(geometries[k].faces[f.index-1]).IsValid()
                               for k,f in ((key,lock),(key,arm),(key,ramp),(other,seat))):
                        continue
                    anchor = root + lock.normal*gap.mean()/2
                    for axis in (width,across):
                        x,y = lock.points@axis,seat.points@axis
                        anchor += axis*((max(x.min(),y.min())+min(x.max(),y.max()))/2-root@axis)
                    found.append(SnapPair(key, other, (lock.index, arm.index, ramp.index),
                                          seat.index, depth, span, angle, max(0., float(gap.mean())),tuple(anchor),
                                          tuple(arm.normal),tuple(lock.normal)))
    from .snap_windows import window_pairs
    window_pairs(geometries, found, cancel, progress, neighbors)
    if found:
        x,y,_ = np.mean([p.anchor for p in found],axis=0)
        found.sort(key=lambda p: atan2(x-p.anchor[0],p.anchor[1]-y) % (2*np.pi))
    return found
