"""Display-only boundaries for isolated latch highlights."""
import numpy as np
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform, BRepBuilderAPI_MakeFace
from OCP.TopoDS import TopoDS
from ima.cad.topology import EdgeKey, bounds, explore


def shell_panel(box, width):
    # A broad panel behind both uprights, remote from the retaining lip.
    lo, hi = box
    return (hi[1] < -max(3., width) and hi[1]-lo[1] > width*.75
            and lo[2] < -width*.5 and hi[2] > width*.5)


def root_cover(edges):
    # Only a single closed attachment loop. Never cap paired window rims.
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    from OCP.TopTools import TopTools_HSequenceOfShape
    from OCP.BRep import BRep_Tool
    source, wires = TopTools_HSequenceOfShape(), TopTools_HSequenceOfShape()
    for e in edges:
        source.Append(e)
    ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(source, 1e-6, True, wires)
    if wires.Length() != 1 or not BRep_Tool.IsClosed_s(wires.First()):
        return []
    cap = BRepBuilderAPI_MakeFace(TopoDS.Wire_s(wires.First()), True)
    if cap.IsDone():
        return [cap.Face()]
    # A warped attachment loop can cause a spline fill to overshoot the
    # entire assembly. Triangulate in the best-fit plane, retaining the
    # original 3D vertices so every triangle stays inside the root bounds.
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    from OCP.gp import gp_Pnt
    walk = BRepTools_WireExplorer(TopoDS.Wire_s(wires.First()))
    points = []
    while walk.More():
        points.append(BRep_Tool.Pnt_s(walk.CurrentVertex()).Coord())
        walk.Next()
    if len(points) != len(edges):
        return []
    result = []
    for triangle in triangulate(np.array(points)):
        wire = BRepBuilderAPI_MakePolygon(*(gp_Pnt(*points[i]) for i in triangle), True)
        result.append(BRepBuilderAPI_MakeFace(wire.Wire()).Face())
    return result


def triangulate(points):
    centered = points - points.mean(0)
    coords = centered @ np.linalg.svd(centered, full_matrices=False)[2].T
    for slope in (0., .25, -.25, 1., -1.):
        triangles = _ears(coords[:, :2] + coords[:, 2:] * [0., slope])
        if triangles:
            return triangles
    return []


def _ears(uv):
    def turn(i, j, k):
        a, b = uv[j]-uv[i], uv[k]-uv[i]
        return a[0]*b[1]-a[1]*b[0]
    ring = list(range(len(uv)))
    if sum(turn(0,i-1,i) for i in ring) < 0:
        ring.reverse()
    triangles = []
    while len(ring) >= 3:
        for n, j in enumerate(ring):
            i, k = ring[n-1], ring[(n+1)%len(ring)]
            if turn(i,j,k) <= 1e-10:
                continue
            if any(min(turn(i,j,t),turn(j,k,t),turn(k,i,t)) >= -1e-10
                   for t in ring if t not in (i,j,k)):
                continue
            triangles.append((i,j,k))
            ring.pop(n)
            break
        else:
            return []
    return triangles


def patches(focus, body, kind, ids, pair):
    from .snap_focus import latch_frame
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    geometry = focus.v.document.geometries[body]
    bordering = {}
    for i in ids:
        for edge in explore(geometry.face(i), TopAbs_EDGE):
            for neighbor in focus.adjacency[body][EdgeKey(edge)] - ids:
                bordering.setdefault(neighbor, []).append(edge)
    if kind == 'hook':
        edges = [e for group in bordering.values() for e in group]
        return root_cover(edges) if 3 <= len(edges) <= 20 else []
    frame = latch_frame(pair)
    result = []
    for index, edges in bordering.items():
        # Trim shared shell faces at the window, only where the adjoining
        # edges reach both sides. A lone outer rim is not a missing face.
        if len(edges) < 3:
            continue
        boxes = np.array([bounds(BRepBuilderAPI_Transform(e, frame, False).Shape())
                          for e in edges]).reshape(-1, 3)
        lo, hi = boxes.min(0), boxes.max(0)
        if lo[2] >= 0 or hi[2] <= 0 or hi[1] < -max(4.,pair.width*1.2):
            continue
        cutter = BRepPrimAPI_MakeBox(gp_Pnt(*(lo-.01)), gp_Pnt(*(hi+.01))).Shape()
        cutter = BRepBuilderAPI_Transform(cutter, frame.Inverted(), False).Shape()
        common = BRepAlgoAPI_Common(geometry.face(index), cutter)
        if common.IsDone():
            result.extend(explore(common.Shape(), TopAbs_FACE))
    return result
