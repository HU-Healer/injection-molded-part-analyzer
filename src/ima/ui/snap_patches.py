"""Display-only boundaries for isolated latch highlights."""
import numpy as np
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform, BRepBuilderAPI_MakeFace
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.TopoDS import TopoDS
from ima.cad.topology import EdgeKey, bounds, explore


def shell_panel(box, width):
    # A broad panel behind both uprights, remote from the retaining lip.
    lo, hi = box
    return (hi[1] < -max(3., width) and hi[1]-lo[1] > width*.75
            and lo[2] < -width*.5 and hi[2] > width*.5)


def loops(edges):
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    from OCP.TopTools import TopTools_HSequenceOfShape
    source, wires = TopTools_HSequenceOfShape(), TopTools_HSequenceOfShape()
    for edge in edges:
        source.Append(edge)
    ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(source, 1e-6, True, wires)
    return [TopoDS.Wire_s(wires.Value(i)) for i in range(1, wires.Length()+1)
            if BRep_Tool.IsClosed_s(wires.Value(i))]


def ordered(wire):
    from OCP.BRepTools import BRepTools_WireExplorer
    walk = BRepTools_WireExplorer(wire)
    edges = []
    while walk.More():
        edges.append(walk.Current())
        walk.Next()
    return edges


def curve_chain(edges):
    from OCP.Geom import Geom_TrimmedCurve
    from OCP.GeomConvert import GeomConvert_CompCurveToBSplineCurve
    from OCP.TopAbs import TopAbs_REVERSED
    chain = GeomConvert_CompCurveToBSplineCurve()
    for e in edges:
        c = BRepAdaptor_Curve(e)
        segment = Geom_TrimmedCurve(BRep_Tool.Curve_s(e, 0., 0.), c.FirstParameter(), c.LastParameter())
        if e.Orientation() == TopAbs_REVERSED:
            segment.Reverse()
        if not chain.Add(segment, 1e-5, True):
            raise RuntimeError('根部曲线不连续')
    return chain.BSplineCurve()


def curved_strip(wire, frame, fraction=.65):
    """Interpolate four actual boundary chains, including curved cross edges."""
    from OCP.GeomFill import GeomFill_BSplineCurves, GeomFill_StretchStyle
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.TopExp import TopExp
    edges = ordered(wire)
    if not 4 <= len(edges) <= 32:
        return []
    pts = np.array([BRep_Tool.Pnt_s(TopExp.FirstVertex_s(e, True)).Transformed(frame).Coord()
                    for e in edges])
    # Two opposite transverse arcs and their two side profiles.
    for axis in (2, 1, 0):
        span = np.ptp(pts[:, axis])
        if span < .05:
            continue
        cross = np.flatnonzero(abs(np.roll(pts[:,axis], -1)-pts[:,axis]) > fraction*span)
        if len(cross) == 2 and 1 < cross[1]-cross[0] < len(edges)-1:
            a,b = cross
            break
    else:
        return []
    groups = [edges[a:a+1], edges[a+1:b], edges[b:b+1], edges[b+1:]+edges[:a]]
    if not all(groups):
        return []
    surface = GeomFill_BSplineCurves(*(curve_chain(group) for group in groups),
                                    GeomFill_StretchStyle).Surface()
    face = BRepBuilderAPI_MakeFace(surface, 1e-6).Face()
    lo,hi = np.array(bounds(wire)).reshape(2,3)
    start,end = np.array(bounds(face)).reshape(2,3)
    if np.any(start < lo-.02) or np.any(end > hi+.02) or not BRepCheck_Analyzer(face).IsValid():
        return []
    # Split at tangent discontinuities. Otherwise OCCT shades through the
    # corners of a stepped profile and may skip short segments when meshing.
    from itertools import pairwise
    def spans(count, knot, multiplicity, degree):
        return list(pairwise([knot(i) for i in range(1,count+1)
                              if i in (1,count) or multiplicity(i)>=degree]))
    u = spans(surface.NbUKnots(),surface.UKnot,surface.UMultiplicity,surface.UDegree())
    v = spans(surface.NbVKnots(),surface.VKnot,surface.VMultiplicity,surface.VDegree())
    if len(u)*len(v) > 64:
        return []
    pieces = []
    for u0,u1 in u:
        for v0,v1 in v:
            patch = surface.Copy()
            patch.Segment(u0,u1,v0,v1)
            pieces.append(BRepBuilderAPI_MakeFace(patch,1e-6).Face())
    return pieces


def root_cover(edges, support, frame):
    from OCP.BRep import BRep_Builder
    from OCP.BRepCheck import BRepCheck_Analyzer
    wires = loops(edges)
    if len(wires) != 1 or len(ordered(wires[0])) != len(edges):
        return []
    wire = wires[0]
    if support is not None:
        # Retain the original surface, location and edge p-curves.
        face = TopoDS.Face_s(support.EmptyCopied())
        BRep_Builder().Add(face, wire)
        if BRepCheck_Analyzer(face).IsValid():
            return [face]
    cap = BRepBuilderAPI_MakeFace(wire, True)
    if cap.IsDone():
        return [cap.Face()]
    return curved_strip(wire, frame)


def local_box(shape, frame):
    return np.array(bounds(BRepBuilderAPI_Transform(shape, frame, False).Shape())).reshape(2,3)


def shared_back(face, frame, outer, rim):
    """Trim the original common backing surface, preserving its window.

    Use the side draft to extend the trim up to the shell junction. The
    cutting prism is bounded by the existing supporting face in local Y.
    """
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeEdge
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopExp import TopExp
    from OCP.TopAbs import TopAbs_WIRE
    # Avoid an unbounded extension into the next feature.
    low,high = local_box(outer, frame)
    end = local_box(face, frame)[0,1]
    if not low[1] - .5*(high[2]-low[2]) < end < low[1]:
        return []
    borders = [e for e in ordered(outer) if EdgeKey(e) in rim]
    if len(borders) != 3:
        return []
    sides = [e for e in borders if np.ptp(local_box(e,frame)[:,2]) < .1*(high[2]-low[2])]
    if len(sides) != 2:
        return []
    poly = BRepBuilderAPI_MakePolygon()
    inv = frame.Inverted()
    for side, ys in zip(sides, [(end-.01,high[1]+.01),(high[1]+.01,end-.01)]):
        c = BRepAdaptor_Curve(side)
        u,v = [np.array(c.Value(t).Transformed(frame).Coord()) for t in (c.FirstParameter(), c.LastParameter())]
        if abs(v[1]-u[1]) < .1:
            return []
        for y in ys:
            z = u[2] + (v[2]-u[2])*(y-u[1])/(v[1]-u[1])
            poly.Add(gp_Pnt(low[0]-1,y,z).Transformed(inv))
    poly.Close()
    block = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(poly.Wire()).Face(),
                                  gp_Vec(high[0]-low[0]+2,0,0).Transformed(inv)).Shape()
    common = BRepAlgoAPI_Common(face, block)
    pieces = explore(common.Shape(), TopAbs_FACE)
    if len(pieces) != 1 or len(explore(pieces[0],TopAbs_WIRE)) < 2:
        return []
    # Replace only the shared backing part of the outer contour by its
    # cropped edges. The remaining rim follows the stepped side faces.
    from OCP.BRepTools import BRepTools
    backing = ordered(BRepTools.OuterWire_s(TopoDS.Face_s(pieces[0])))
    top = [e for e in backing if local_box(e,frame)[1,1] < low[1]]
    if len(top) != 1:
        return pieces
    edge = top[0]
    tail = [e for e in ordered(outer) if EdgeKey(e) not in rim]
    ends = [TopExp.FirstVertex_s(edge,True),TopExp.LastVertex_s(edge,True)]
    # Do not interpolate across both recessed side profiles: that would
    # sweep the shoulder through the window. Close each side independently.
    cross = [e for e in tail if np.ptp(local_box(e,frame)[:,2]) > .6*(high[2]-low[2])]
    if len(cross) != 1:
        return pieces
    opposite = cross[0]
    span = [edge,opposite]
    for e in sides:
        node = min((TopExp.FirstVertex_s(e,True),TopExp.LastVertex_s(e,True)),
                   key=lambda t:BRep_Tool.Pnt_s(t).Transformed(frame).Y())
        def distance(t, node=node):
            return BRep_Tool.Pnt_s(t).Distance(BRep_Tool.Pnt_s(node))
        other = min(ends,key=distance)
        corner = min((TopExp.FirstVertex_s(opposite,True), TopExp.LastVertex_s(opposite,True)),
                     key=distance)
        join = BRepBuilderAPI_MakeEdge(other,corner).Edge()
        span.append(join)
        sign = BRep_Tool.Pnt_s(node).Transformed(frame).Z()
        flank = [t for t in tail if np.all(local_box(t,frame)[:,2]*sign>0)]
        side = loops(flank+[join,BRepBuilderAPI_MakeEdge(node,other).Edge()])
        if len(side)==1:
            flat = BRepBuilderAPI_MakeFace(side[0],True)
            pieces.extend([flat.Face()] if flat.IsDone() else curved_strip(side[0],frame,.55))
    boundary = loops(span)
    if len(boundary)==1:
        pieces.extend(curved_strip(boundary[0],frame))
    return pieces


def patches(focus, body, kind, ids, pair):
    from .snap_focus import latch_frame
    geometry = focus.v.document.geometries[body]
    bordering = {}
    for i in ids:
        for edge in explore(geometry.face(i), TopAbs_EDGE):
            for neighbor in focus.adjacency[body][EdgeKey(edge)] - ids:
                bordering.setdefault(neighbor, []).append(edge)
    frame = latch_frame(pair)
    edges = [e for group in bordering.values() for e in group]
    if kind == 'hook':
        support = geometry.face(next(iter(bordering))) if len(bordering)==1 else None
        return root_cover(edges, support, frame) if 3 <= len(edges) <= 20 else []
    if not 3 <= len(edges) <= 40:
        return []
    wires = loops(edges)
    if sum(len(ordered(w)) for w in wires) != len(edges):
        return []
    if len(wires) == 2:
        boxes = [local_box(w,frame) for w in wires]
        if all(lo[2]*hi[2] > 0 for lo,hi in boxes) and boxes[0][0,2]*boxes[1][0,2]<0:
            # Independent upright ends, not two rims of a through hole.
            return [patch for wire in wires for patch in curved_strip(wire,frame)]
        for index,group in bordering.items():
            keys = {EdgeKey(e) for e in group}
            for i,w in enumerate(wires):
                if all(EdgeKey(e) in keys for e in ordered(w)) and len(keys)>len(ordered(w)):
                    return shared_back(geometry.face(index),frame,wires[1-i],keys)
        return []
    if len(wires)!=1:
        return []
    wire = wires[0]
    # A single through-opening on a shared wall has no attachment to close.
    if len(bordering) == 1:
        return []
    if len(edges) <= 10:
        return curved_strip(wire,frame)
    return stepped_support(wire, bordering, frame)


def stepped_support(wire, bordering, frame):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.TopExp import TopExp
    # A planar window sill can merge into a much wider adjacent wall.
    # Split its recessed contour at the two shoulders before capping the root.
    outline = ordered(wire)
    vertices = [TopExp.FirstVertex_s(e, True) for e in outline]
    points = np.array([BRep_Tool.Pnt_s(t).Transformed(frame).Coord() for t in vertices])
    for group in bordering.values():
        if len(group)<5:
            continue
        keys = {EdgeKey(e) for e in group}
        for i in range(len(outline)):
            middle = (i+1)%len(outline)
            if not all(EdgeKey(outline[(i+n)%len(outline)]) in keys for n in range(3)):
                continue
            left,right = points[i],points[(i+3)%len(outline)]
            if left[2]*right[2]>=0 or abs(left[0]-right[0])>.05 or abs(left[1]-right[1])>.05:
                continue
            if abs(points[middle,0]-left[0])<.1:
                continue
            chord = BRepBuilderAPI_MakeEdge(vertices[i],vertices[(i+3)%len(outline)]).Edge()
            chain = outline[i:]+outline[:i]
            lip = loops(chain[:3]+[chord])
            upper = loops(chain[3:]+[chord])
            if len(lip)==len(upper)==1:
                flat = BRepBuilderAPI_MakeFace(lip[0],True)
                if flat.IsDone():
                    return [flat.Face()]+curved_strip(upper[0],frame)
    # A connected U-shaped support needs separate caps on each upright.
    # Connecting their tips would incorrectly highlight the shell in between.
    width = np.ptp(points[:,2])
    transverse = np.flatnonzero(abs(np.roll(points[:,2],-1)-points[:,2])>.6*width)
    if len(transverse)==2:
        a,b = transverse
        result = []
        for chain in (outline[a+1:b],outline[b+1:]+outline[:a]):
            if len(chain)<3:
                return []
            first,last = TopExp.FirstVertex_s(chain[0],True),TopExp.LastVertex_s(chain[-1],True)
            if BRep_Tool.Pnt_s(first).Distance(BRep_Tool.Pnt_s(last))>width*.4:
                return []
            closed = loops(chain+[BRepBuilderAPI_MakeEdge(first,last).Edge()])
            if len(closed)!=1:
                return []
            result.extend(curved_strip(closed[0],frame))
        center = loops([outline[a],outline[b]]+[BRepBuilderAPI_MakeEdge(
            TopExp.LastVertex_s(outline[i],True),TopExp.FirstVertex_s(outline[j],True)).Edge()
            for i,j in ((a,b),(b,a))])
        if len(center)==1:
            result.extend(curved_strip(center[0],frame))
        return result
    return []
