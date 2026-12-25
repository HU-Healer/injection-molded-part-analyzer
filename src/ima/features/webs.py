"""Find narrow webs through a shared planar crest, in the part's local frame."""
from collections import defaultdict
from itertools import combinations
from math import cos, radians

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface, BRepAdaptor_Curve
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_BSplineSurface, GeomAbs_Line, GeomAbs_BSplineCurve
from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX, TopAbs_REVERSED, TopAbs_IN
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt, gp_Vec, gp_Lin, gp_Dir

from ima.cad.topology import EdgeKey, explore


def _normal(face):
    surface = BRepAdaptor_Surface(face, True)
    if surface.GetType() == GeomAbs_Plane:
        n = surface.Plane().Axis().Direction()
    elif surface.GetType() == GeomAbs_BSplineSurface:
        u = (surface.FirstUParameter()+surface.LastUParameter())/2
        v = (surface.FirstVParameter()+surface.LastVParameter())/2
        du, dv = gp_Vec(), gp_Vec()
        surface.D1(u, v, gp_Pnt(), du, dv)
        n = du.Crossed(dv)
        if n.Magnitude() < 1.e-10:
            return None
        n.Normalize()
    else:
        return None
    return np.array(n.Coord()) * (-1 if face.Orientation() == TopAbs_REVERSED else 1)


def _sides(face, cap, h, owners, normals):
    for edge in explore(face, TopAbs_EDGE):
        others = owners[EdgeKey(edge)] - {cap}
        if len(others) != 1:
            continue
        i, = others
        n = normals[i]
        if n is None or not -.002 < n@h < .09:
            continue
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        if curve.GetType() not in (GeomAbs_Line, GeomAbs_BSplineCurve):
            continue
        a, b = curve.FirstParameter(), curve.LastParameter()
        start, end = (np.array(curve.Value(u).Coord()) for u in (a,b))
        size = np.linalg.norm(end-start)
        if size < 1.e-4:
            continue
        along = (end-start)/size
        if abs(n@along) > .02:
            continue
        if curve.GetType() != GeomAbs_Line and any(
                np.linalg.norm(np.cross(along, np.array(curve.Value(a+t*(b-a)).Coord())-start))
                > .001*size for t in (.25,.5,.75)):
            continue
        yield i, n, start, end, along


def _pairs(geometry, planes, draft):
    owners = {}
    normals = {}
    points = {}
    for i, face in enumerate(geometry.faces, 1):
        try:
            normals[i] = _normal(face)
        except (ValueError, RuntimeError):
            normals[i] = None
        for edge in explore(face, TopAbs_EDGE):
            owners.setdefault(EdgeKey(edge), set()).add(i)
        if normals[i] is not None:
            points[i] = np.array([BRep_Tool.Pnt_s(TopoDS.Vertex_s(v)).Coord()
                                  for v in explore(face, TopAbs_VERTEX)])
            if not points[i].size:
                normals[i] = None
    for cap in planes:
        h = normals[cap.id]
        if h is None or (draft is not None and abs(h@draft) < .999):
            continue
        top = geometry.face(cap.id)
        sides = _sides(top, cap.id, h, owners, normals)
        for (i, a, p, q, u), (j, b, r, s, v) in combinations(sides, 2):
            if i == j or a@b > -cos(radians(10)) or abs(u@v) < .99999:
                continue
            n = np.cross(h, u)
            if a@n < 0:
                n = -n
            t = (p-r)@n
            if t < .05:
                continue
            lo = max(0., min((r-p)@u, (s-p)@u))
            hi = min((q-p)@u, max((r-p)@u, (s-p)@u))
            length = hi-lo
            if length < t*.65:
                continue
            height = min((p@h-(points[k]@h).min()) for k in (i,j))
            if height < 1.5*t or height*length < t*t*3:
                continue
            center = p + u*((lo+hi)/2) - n*t/2
            if any(BRepClass_FaceClassifier(top, gp_Pnt(*(center+f*length*u)), 1.e-7).State()
                   != TopAbs_IN for f in (0., -.3, .3)):
                continue
            yield i, j, cap.id, center, n, h, u, t, length, height


def _support(rays, c, n, h, u, t, length, height):
    """Verify continuity to a wider base at two or more cross sections."""
    line_dir = gp_Dir(*(-h))
    def depths(point):
        rays.Perform(gp_Lin(gp_Pnt(*point), line_dir), -1.e-5, 2*height+5*t)
        if not rays.IsDone() or rays.NbPnt() < 2:
            return None
        return rays.WParameter(1), rays.WParameter(2)

    samples = []
    for f in (0., -.23, .23):
        point = c+u*(length*f)
        mid = depths(point)
        if not mid or abs(mid[0]) > 1.e-6:
            continue
        left, right = (depths(point+n*dx) for dx in (-t,t))
        if not left or not right:
            continue
        low, high = sorted((left[0], right[0]))
        if low < max(1.5*t, .55*height) or high-low > max(1.2*t, .12*height):
            continue
        base = min(mid[1]-high, left[1]-left[0], right[1]-right[0])
        if base < .85*t:
            continue
        samples.append(((low+high)/2, base))
    if len(samples) < 2:
        return None
    return np.median(samples, axis=0)


def _edge_depth(rays, item, anchor, side):
    """Require the inner gap to share the anchor's floor and backing face."""
    _, _, _, c, n, h, u, t, length, height = item
    _, _, _, origin, axis, _, _, width, _, depth = anchor
    direction = gp_Dir(*(-h))

    def hits(point):
        rays.Perform(gp_Lin(gp_Pnt(*point), direction), -1.e-5, 2*height+5*t)
        if not rays.IsDone():
            return None
        return [(rays.WParameter(k), rays.Face(k)) for k in range(1, min(rays.NbPnt(), 2)+1)]

    outward = n if side*(n@axis) > 0 else -n
    depths = []
    for f in (0., -.23, .23):
        p = c + u*(length*f)
        # A failed probe or a single hit is not evidence of an opening.
        if hits(p+outward*t) != []:
            continue
        middle, inner = hits(p), hits(p-outward*t)
        neighbor = hits(origin + u*(length*f) + side*axis*width)
        if any(not pair or len(pair) != 2 for pair in (middle, inner, neighbor)):
            continue
        floor = inner[0][0]
        if (abs(middle[0][0]) > 1.e-6 or abs(floor-depth) > .08*depth
                or min(middle[1][0], inner[1][0])-floor < .85*t
                or not inner[0][1].IsSame(neighbor[0][1])
                or not inner[1][1].IsSame(neighbor[1][1])
                or not middle[1][1].IsSame(inner[1][1])):
            continue
        depths.append(floor)
    return float(np.median(depths)) if len(depths) >= 2 else None


def _opening_ends(geometry, rays, anchors, missing):
    """Recover matched end fins only around a fully supported short web."""
    for anchor in anchors:
        _, _, _, origin, axis, up, along, width, span, depth = anchor
        if span > 4*width or depth < 7*width:
            continue
        ends = {}
        for item in missing:
            i, j, _, c, n, h, u, t, length, height = item
            delta = c-origin
            gap = delta@axis
            if (not 1.5*width < abs(gap) < 6*width or abs(delta@up) > .15*width
                    or abs(delta@along) > .25*width or h@up < .9999 or abs(n@axis) < .999
                    or abs(t-width) > .12*width or abs(length-span) > .15*span
                    or abs(height-depth) > .12*depth):
                continue
            # A small top edge on a long partition must never paint its whole side.
            if any(abs((np.asarray(BRep_Tool.Pnt_s(TopoDS.Vertex_s(v)).Coord())-c)@u)
                   > length/2+t for k in (i,j) for v in explore(geometry.face(k), TopAbs_VERTEX)):
                continue
            side = 1 if gap > 0 else -1
            measured = _edge_depth(rays, item, anchor, side)
            if measured is None or _bridges_walls(rays, c, h, u, t, length, measured):
                continue
            if side in ends:
                break  # ambiguous pattern
            ends[side] = (abs(gap), (*item[:-1], measured))
        else:
            if len(ends) == 2 and abs(ends[1][0]-ends[-1][0]) < .3*width:
                yield ends[-1][1]
                yield ends[1][1]


def _groups(strips):
    """Connect split sides and collinear spans separated by crossing webs."""
    groups = []
    for item in strips:
        i,j,_,c,n,h,u,t,length,_ = item
        joined = [item]
        for group in groups.copy():
            for a,b,_,p,m,k,v,width,span,_ in group:
                if abs(n@m) < .999 or h@k < .999:
                    continue
                delta = c-p
                if (i in (a,b) or j in (a,b) or
                        (abs(delta@n) < .2*t and abs(delta@h) < .25*t
                         and abs(delta@u) < (span+length)/2+2*max(t,width))):
                    joined.extend(group)
                    groups.remove(group)
                    break
        groups.append(joined)
    return groups


def drafted_webs(body, geometry, planes, known):
    """Conservative screening. Dimensions describe the sampled section only."""
    draft = body.settings.draft_axis if body.settings.draft_confirmed else None
    if draft is not None:
        draft = np.asarray(draft, dtype=float)
        magnitude = np.linalg.norm(draft)
        if not np.isfinite(magnitude) or not magnitude:
            return
        draft = draft/magnitude
    pairs = list(_pairs(geometry, planes, draft))
    if not pairs:
        return
    # Prefer the dominant opening direction inferred from the crest faces.
    # This also rejects pairs sharing a chamfer instead of a free tip.
    weights = defaultdict(float)
    short, missing = [], []
    rays = IntCurvesFace_ShapeIntersector()
    rays.Load(geometry.shape, 1.e-7)
    strips = []
    for i,j,cap,c,n,h,u,t,length,height in pairs:
        if tuple(sorted((i,j))) in known:
            continue
        # A short wall enclosing a pocket is not enough on its own.
        if length < 2.5*height and height < 7*t:
            short.append((i,j,cap,c,n,h,u,t,length,height))
            continue
        support = _support(rays, c, n, h, u, t, length, height)
        if support is None:
            if length <= 4*t and height >= 7*t:
                missing.append((i,j,cap,c,n,h,u,t,length,height))
            continue
        depth, base = support
        # Tall, long blades between compartments are ambiguous. Retain
        # short buttresses, thin low-profile grids and wall-to-post webs.
        if depth > 3*base and length > max(10*t, 5*base):
            continue
        if length > 6*t and _bridges_walls(rays, c, h, u, t, length, depth):
            continue
        strips.append((i,j,cap,c,n,h,u,t,length,depth))
        weights[tuple(np.round(h, 3))] += length*depth
    if not strips:
        return
    direction = max(weights, key=weights.get)
    accepted = [item for item in strips if abs(item[5]@direction) > .999]
    # Never seed another recovery from a partially supported candidate.
    recovered = {item[2]: item for item in _opening_ends(geometry, rays, accepted, missing)}
    # Recover a short continuation only across a shared side of a verified web.
    for i,j,cap,c,n,h,u,t,length,height in short:
        if not any((i in part[:2] or j in part[:2]) and abs(n@part[4]) > .999
                   and h@part[5] > .999 for part in accepted):
            continue
        support = _support(rays, c, n, h, u, t, length, height)
        if support is not None:
            accepted.append((i,j,cap,c,n,h,u,t,length,support[0]))
    accepted.extend(recovered.values())
    for group in _groups(accepted):
        ids = sorted({idx for item in group for idx in item[:2]})
        _,_,_,c,n,h,u,t,length,depth = max(group, key=lambda x:x[8])
        limits = [float((s[3]-c)@u + sign*s[8]/2) for s in group for sign in (-1,1)]
        center = c + u*(max(limits)+min(limits))/2 - h*depth/2
        evidence = ('开口边缘短筋，与中间筋共用基座，内侧多点支撑且外侧临空。'
                    if any(s[2] in recovered for s in group)
                    else '同一筋顶连接相对侧面，两侧有空间且根部加宽。')
        yield ('rib', ids, dict(thickness_mm=float(t), length_mm=max(limits)-min(limits),
               height_mm=float(depth), height_axis=h.tolist(), center=center.tolist()),
               evidence + '厚度取代表段顶宽，高度按基面采样估计，交叉段按同向合并。待复核。')


def _bridges_walls(rays, c, h, u, t, length, depth):
    """A divider abuts walls extending at least to its top on both ends."""
    for sign in (-1, 1):
        point = c + sign*u*(length/2+.3*t)
        rays.Perform(gp_Lin(gp_Pnt(*(point+h*depth)), gp_Dir(*(-h))), -depth, 2*depth)
        if not rays.IsDone() or rays.NbPnt() < 2:
            return False
        if not any(rays.WParameter(k) <= depth+.05*t and rays.WParameter(k+1) > 1.5*depth
                   for k in range(1, rays.NbPnt(), 2)):
            return False
    return True


def partition(candidate, planes, solid):
    """Apply the same through-wall exclusion to legacy parallel ribs."""
    _, ids, dims, _ = candidate
    side = next(p for p in planes if p.id == ids[0])
    c, h = np.asarray(dims['center']), np.asarray(dims['height_axis'])
    t, length = dims['thickness_mm'], dims['length_mm']
    u = np.cross(h, side.outward)
    # Require surrounding material beyond the full length on both sides.
    # Reject a plate spanning the entire stock even when split at the rim.
    positions = np.array([q for p in planes for q in p.points]) @ u
    if length > .97*np.ptp(positions):
        return True
    return (length > 6*t and all(solid.inside(tuple(c+sign*u*(length/2+.3*t)))
                                 for sign in (-1, 1)))


def _rounded_ends(geometry, i, j, cap, along, thickness):
    """Follow the small tip fillet onto the end face, up to the shorter root.

    A bank of fins can share a single comb-shaped end face. Use only its
    bounded strip between the two side edges, never the entire shared face.
    """
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace

    cache = geometry._values_for(geometry.shape)
    if 'web_neighbors' not in cache:
        adjacent = defaultdict(set)
        for index, face in enumerate(geometry.faces, 1):
            for e in explore(face, TopAbs_EDGE):
                adjacent[EdgeKey(e)].add(index)
        cache['web_neighbors'] = adjacent
    adjacent = cache['web_neighbors']

    def neighbors(index):
        return {idx: TopoDS.Edge_s(edge)
                for edge in explore(geometry.face(index), TopAbs_EDGE)
                for idx in adjacent[EdgeKey(edge)] if idx != index}

    left, right = neighbors(i), neighbors(j)
    shared = left.keys() & right.keys()
    for corner in shared & neighbors(cap).keys():
        fillet = geometry.face(corner)
        curve = BRepAdaptor_Surface(fillet)
        if curve.GetType() != GeomAbs_Cylinder or curve.Cylinder().Radius() > thickness:
            continue
        if len(explore(fillet, TopAbs_EDGE)) != 4:
            continue
        for end, edge in neighbors(corner).items():
            if end not in shared or end == cap:
                continue
            wall = geometry.face(end)
            if BRepAdaptor_Surface(wall).GetType() != GeomAbs_Plane or abs(_normal(wall)@along) < .99:
                continue
            tip = {EdgeKey(v) for v in explore(edge, TopAbs_VERTEX)}
            sides = []
            for line in (left[end], right[end]):
                if BRepAdaptor_Curve(line).GetType() != GeomAbs_Line:
                    break
                vertices = sorted(explore(line, TopAbs_VERTEX), key=lambda v: EdgeKey(v) not in tip)
                if len(vertices) != 2 or EdgeKey(vertices[0]) not in tip:
                    break
                sides.append([np.array(BRep_Tool.Pnt_s(TopoDS.Vertex_s(v)).Coord()) for v in vertices])
            if len(sides) != 2:
                continue
            depth = _normal(geometry.face(cap))
            lengths = [(a-b)@depth for a,b in sides]
            if min(lengths) < thickness or max(lengths) > 1.25*min(lengths):
                continue
            (a, b), (d, c) = [(a, a+(b-a)*min(lengths)/length)
                              for (a,b),length in zip(sides,lengths)]
            if max(np.linalg.norm(d-a), np.linalg.norm(c-b)) > 2*thickness:
                continue
            poly = BRepBuilderAPI_MakePolygon()
            for point in (a,b,c,d):
                poly.Add(gp_Pnt(*point))
            poly.Close()
            trim = BRepBuilderAPI_MakeFace(poly.Wire(), True)
            if trim.IsDone():
                patches = _clip(wall, trim.Face())
                if patches:
                    yield fillet
                    yield from patches


def _clip(face, strip):
    from OCP.TopTools import TopTools_ListOfShape
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from ima.cad.topology import faces

    op = BRepAlgoAPI_Common()
    args, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
    args.Append(face)
    tools.Append(strip)
    op.SetArguments(args)
    op.SetTools(tools)
    op.SetNonDestructive(True)
    op.Build()
    return faces(op.Shape()) if op.IsDone() else []


def crest_patches(geometry, ids):
    """Intersect narrow display strips with the actual top, leaving pockets open."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace
    from ima.features.recognizer import _planes

    cache = geometry._values_for(geometry.shape)
    if 'web_tops' not in cache:
        cache['web_tops'] = [(i, j, cap, c, n, u, t, length)
                             for i,j,cap,c,n,_,u,t,length,_ in _pairs(geometry, _planes(geometry), None)]
    for idx, (i,j,cap,c,n,u,t,length) in enumerate(cache['web_tops']):
        if i not in ids or j not in ids:
            continue
        key = ('crest', idx)
        if key not in cache:
            # Bridge to the centre of a verified crossing only. Common()
            # still clips each extension to the source face, including holes.
            ends = {}
            for sign in (-1,1):
                extension = 0.
                for a,b,top,mid,_,v,_,span in cache['web_tops']:
                    if a not in ids or b not in ids or top != cap or abs(u@v) > .01:
                        continue
                    gap = sign*((mid-c)@u)-length/2
                    if 0 < gap < t and abs((mid-c)@v) < span/2+t:
                        extension = max(extension, gap)
                ends[sign] = sign*(length/2+extension)
            corners = BRepBuilderAPI_MakePolygon()
            for a, b in ((1,1),(1,-1),(-1,-1),(-1,1)):
                corners.Add(gp_Pnt(*(c+ends[a]*u+b*n*t/2)))
            corners.Close()
            strip = BRepBuilderAPI_MakeFace(corners.Wire(), True)
            if not strip.IsDone():
                continue
            cache[key] = _clip(geometry.face(cap), strip.Face())
            if length <= 4*t:
                cache[key].extend(_rounded_ends(geometry, i, j, cap, u, t))
        yield from cache[key]
