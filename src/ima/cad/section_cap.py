"""Temporary section fill for a solid that failed whole-body validation.

Work only on the detached worker copy. Never infer thickness, change validity,
or bridge gaps in open contours. A section through a hole needs an inner wire.
"""
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepTools import BRepTools
from OCP.Precision import Precision
from OCP.TopExp import TopExp
from OCP.TopAbs import TopAbs_EDGE, TopAbs_IN, TopAbs_OUT, TopAbs_VERTEX
from OCP.TopoDS import TopoDS, TopoDS_Compound

from .topology import EdgeKey, explore


def _rings(section):
    # A section operation shares vertices. Identity preserves seams and avoids
    # joining two unrelated contours merely because they are close in space.
    edges = []
    incident = {}
    for raw in explore(section, TopAbs_EDGE):
        edge = TopoDS.Edge_s(raw)
        if BRep_Tool.Degenerated_s(edge):
            continue
        ends = (TopExp.FirstVertex_s(edge), TopExp.LastVertex_s(edge))
        if any(v.IsNull() for v in ends):
            raise ValueError('截面边缺少端点')
        a, b = (EdgeKey(v) for v in ends)
        incident.setdefault(a, []).append(len(edges))
        incident.setdefault(b, []).append(len(edges))
        edges.append((edge, a, b))
    if any(len(ids) != 2 for ids in incident.values()):
        raise ValueError('截面有开口或分叉')
    pending = set(range(len(edges)))
    while pending:
        i = pending.pop()
        first, start, end = edges[i]
        maker = BRepBuilderAPI_MakeWire(first)
        while end != start:
            j, = (n for n in incident[end] if n in pending)
            pending.remove(j)
            edge, a, b = edges[j]
            maker.Add(edge)
            end = b if end == a else a
        if not maker.IsDone() or not BRep_Tool.IsClosed_s(maker.Wire()):
            raise ValueError('截面未闭合')
        yield maker.Wire()


def closed_cap(section, plane, cancelled=lambda: False):
    """Build even-depth regions and subtract only their direct children."""
    tol = Precision.Confusion_s()
    try:
        rings = list(_rings(section))
    except ValueError:
        return None
    loops = []
    for wire in rings:
        if cancelled():
            return None
        maker = BRepBuilderAPI_MakeFace(plane, wire, True)
        if not maker.IsDone() or not BRepCheck_Analyzer(maker.Face()).IsValid():
            return None
        face = maker.Face()
        vertex = TopoDS.Vertex_s(explore(wire, TopAbs_VERTEX)[0])
        loops.append((face, BRep_Tool.Pnt_s(vertex)))

    parents = []
    for i, (_, point) in enumerate(loops):
        if cancelled():
            return None
        containing = set()
        for j, (face, _) in enumerate(loops):
            if i == j:
                continue
            state = BRepClass_FaceClassifier(face, point, tol).State()
            if state == TopAbs_IN:
                containing.add(j)
            elif state != TopAbs_OUT:
                return None
        parents.append(containing)

    builder = BRep_Builder()
    result = TopoDS_Compound()
    builder.MakeCompound(result)
    for i, (outer, _) in enumerate(loops):
        if len(parents[i]) % 2:
            continue
        if cancelled():
            return None
        children = [face for j, (face, _) in enumerate(loops)
                    if parents[j] == parents[i] | {i}]
        # The copy constructor initializes a builder but does not mark it
        # done until Add(). A hole-free outer is already a checked face.
        if not children:
            builder.Add(result, outer)
            continue
        maker = BRepBuilderAPI_MakeFace(outer)
        for inner in children:
            hole = BRepTools.OuterWire_s(inner).Reversed()
            maker.Add(TopoDS.Wire_s(hole))
        if not maker.IsDone() or not BRepCheck_Analyzer(maker.Face()).IsValid():
            return None
        builder.Add(result, maker.Face())
    return result if result.NbChildren() else None
