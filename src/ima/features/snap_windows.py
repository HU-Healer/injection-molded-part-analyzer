"""Match a flat hook nose and its lead-in to the actual trimmed window land."""
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Section
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Line, GeomAbs_Plane, GeomAbs_BSplineSurface
from OCP.TopAbs import TopAbs_EDGE, TopAbs_REVERSED, TopAbs_FACE
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Trsf, gp_Vec, gp_Pnt, gp_Pln, gp_Dir
from ima.cad.topology import EdgeKey, explore, area
from ima.geometry.thickness import AnalysisCancelled
from .assembly_snaps import SnapPair


def _index(g, cancel):
    adjacent, normals, edges, cylinders, lands = {}, {}, {}, set(), []
    for i, f in enumerate(g.faces, 1):
        if cancel():
            raise AnalysisCancelled()
        s = BRepAdaptor_Surface(f)
        kind = s.GetType()
        if kind == GeomAbs_Cylinder:
            cylinders.add(i)
        elif kind not in (GeomAbs_Plane, GeomAbs_BSplineSurface):
            continue
        edges[i] = []
        for e in explore(f, TopAbs_EDGE):
            adjacent.setdefault(EdgeKey(e), []).append(i)
            edges[i].append(TopoDS.Edge_s(e))
        if i in cylinders:
            continue
        if kind == GeomAbs_Plane:
            n = np.array(s.Plane().Axis().Direction().Coord())
            p = np.array(s.Plane().Location().Coord())
        else:
            bs = s.BSpline()
            if bs.NbUPoles()*bs.NbVPoles() > 256:
                continue
            pts = np.array([bs.Pole(u,v).Coord() for u in range(1,bs.NbUPoles()+1)
                            for v in range(1,bs.NbVPoles()+1)])
            p = pts[0]
            n = np.cross(pts[bs.NbVPoles()]-p, pts[1]-p)
            if np.linalg.norm(n) < 1e-10:
                continue
            n /= np.linalg.norm(n)
            if np.max(abs((pts-p)@n)) > 0.0001:
                continue
        normals[i] = -n if f.Orientation() == TopAbs_REVERSED else n
        if len(edges[i]) == 4:
            lands.append((i, p, normals[i]))
    return adjacent, normals, edges, cylinders, lands


def _noses(index):
    adj, normals, edges, cylinders, lands = index
    def neighbors(i):
        return {j for e in edges[i] for j in adj[EdgeKey(e)] if j != i}
    for i, _, n in lands:
        for e in edges[i]:
            c = BRepAdaptor_Curve(e)
            if c.GetType() != GeomAbs_Line:
                continue
            a,b = (np.array(c.Value(t).Coord()) for t in (c.FirstParameter(),c.LastParameter()))
            length = np.linalg.norm(b-a)
            if length < .1:
                continue
            for nose in adj[EdgeKey(e)]:
                if nose == i or nose not in normals:
                    continue
                d = normals[nose]
                if abs(d@n) > 1e-5:
                    continue
                near = neighbors(nose)
                for fillet in near & cylinders:
                    near.update(neighbors(fillet))
                for r in sorted(near & normals.keys()):
                    ramp = normals[r]
                    if .02 < ramp@d < .99999 and ramp@n < -.01 and abs(ramp@(b-a)) < 1e-5:
                        yield i,nose,r,n,d,(b-a)/length,(a+b)/2
                        break


def _overlap(f, seat, n, d, width, tip, gap):
    move = gp_Trsf()
    move.SetTranslation(gp_Vec(*(-gap*n)))
    shifted = BRepBuilderAPI_Transform(seat,move,True).Shape()
    common = BRepAlgoAPI_Common(f,shifted)
    if not common.IsDone() or not explore(common.Shape(),TopAbs_FACE):
        common.SetFuzzyValue(.0001)
        common.Build()
    if not common.IsDone():
        return
    patches = explore(common.Shape(),TopAbs_FACE)
    if len(patches) != 1:
        return
    patch = patches[0]
    points = []
    for edge in explore(patch,TopAbs_EDGE):
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        points.extend(np.array(curve.Value(t).Coord()) for t in np.linspace(curve.FirstParameter(),curve.LastParameter(),9))
    if not points:
        return
    spans = (np.array(points)-tip)@width
    mid = tip + width*(spans.min()+spans.max())/2
    section = BRepAlgoAPI_Section(patch,gp_Pln(gp_Pnt(*mid),gp_Dir(*width)))
    cuts = explore(section.Shape(),TopAbs_EDGE)
    if len(cuts) != 1:
        return
    c = BRepAdaptor_Curve(TopoDS.Edge_s(cuts[0]))
    a,b = (np.array(c.Value(t).Coord()) for t in (c.FirstParameter(),c.LastParameter()))
    depth, span = abs((a-b)@d), np.ptp(spans)
    if min(depth,span) < .01 or abs(max((a-mid)@d,(b-mid)@d)) > 1e-4:
        return
    if area(patch) < .75*span*depth:
        return
    return depth,span,tuple((a+b+gap*n)/2)


def window_pairs(parts, found, cancel, progress, neighbors=None):
    if neighbors is None:
        from .assembly_snaps import nearby_parts
        neighbors = nearby_parts(parts, cancel)
    progress('核对扣头、圆角和窗口挡面')
    indices = {k:_index(g,cancel) for k,g in parts.items() if neighbors[k]}
    known = {(p.hook,p.hook_faces[0],p.seat,p.seat_face) for p in found}
    for key,index in indices.items():
        for i,nose,r,n,d,width,tip in _noses(index):
            if cancel():
                raise AnalysisCancelled()
            for other in neighbors[key]:
                target = indices[other]
                for j,p,m in target[-1]:
                    if n@m > -.99999999 or (key,i,other,j) in known:
                        continue
                    gap = (p-tip)@n
                    if not -.00001 <= gap <= .500001:
                        continue
                    f,seat = parts[key].faces[i-1],parts[other].faces[j-1]
                    if not all(BRepCheck_Analyzer(x).IsValid() for x in (f,seat,parts[key].faces[nose-1],parts[key].faces[r-1])):
                        continue
                    result = _overlap(f,seat,n,d,width,tip,gap)
                    if result:
                        depth,span,anchor = result
                        found.append(SnapPair(key,other,(i,nose,r),j,depth,span,0.,max(0.,gap),anchor,tuple(d),tuple(n)))
                        known.add((key,i,other,j))
    return found
