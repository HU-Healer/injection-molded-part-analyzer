"""Temporary section fill for a solid that failed whole-body validation.

Work only on the detached worker copy. Never infer thickness, change validity,
or bridge gaps in open contours. A section through a hole needs an inner wire.
"""
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.GeomAbs import GeomAbs_Line, GeomAbs_BSplineCurve, GeomAbs_Circle, GeomAbs_Ellipse, GeomAbs_Hyperbola
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepTools import BRepTools
from OCP.Precision import Precision
from OCP.TopExp import TopExp
from OCP.TopAbs import TopAbs_SHELL, TopAbs_EDGE, TopAbs_IN, TopAbs_OUT, TopAbs_VERTEX
from OCP.TopoDS import TopoDS, TopoDS_Compound

from .section_validation import valid_face
from .topology import EdgeKey, bounds, explore


def has_closed_shells(shape):
    """Stencil parity needs a watertight boundary, even for display only."""
    shells = explore(shape, TopAbs_SHELL)
    return bool(shells) and all(s.Closed() and BRep_Tool.IsClosed_s(s) for s in shells)


def _closed_parts(section, cancelled):
    """Collect disconnected cycles separately. Never invent a closing edge."""
    edges, incident = [], {}
    for raw in explore(section, TopAbs_EDGE):
        if cancelled():
            return [], []
        edge = TopoDS.Edge_s(raw)
        if BRep_Tool.Degenerated_s(edge):
            continue
        ends = (TopExp.FirstVertex_s(edge), TopExp.LastVertex_s(edge))
        if any(v.IsNull() for v in ends):
            return [], []
        a, b = (EdgeKey(v) for v in ends)
        incident.setdefault(a, []).append(len(edges))
        incident.setdefault(b, []).append(len(edges))
        edges.append((edge, a, b))

    pending = set(range(len(edges)))
    rings, uncertain = [], []
    while pending:
        if cancelled():
            return [], []
        start = pending.pop()
        todo = [start]
        group = []
        simple = True
        while todo:
            i = todo.pop()
            group.append(i)
            for key in edges[i][1:]:
                simple &= len(incident[key]) == 2
                for neighbor in incident[key]:
                    if neighbor in pending:
                        todo.append(neighbor)
                        pending.remove(neighbor)

        if simple:
            wire = _ordered_ring(edges, incident, group)
            if wire is not None:
                rings.append(wire)
                continue
        uncertain.extend(bounds(edges[k][0]) for k in group)
    return rings, uncertain


def _ordered_ring(edges, incident, group):
    pending = set(group)
    first, start, end = edges[pending.pop()]
    maker = BRepBuilderAPI_MakeWire(first)
    while end != start:
        i, = (n for n in incident[end] if n in pending)
        pending.remove(i)
        edge, a, b = edges[i]
        maker.Add(edge)
        end = b if end == a else a
    if not pending and maker.IsDone() and BRep_Tool.IsClosed_s(maker.Wire()):
        return maker.Wire()
    return None


def _overlap(a, b, tol):
    return all(a[i] <= b[i+3] + tol and b[i] <= a[i+3] + tol for i in range(3))


def closed_cap(section, plane, cancelled=lambda: False):
    """Build even-depth regions and subtract only their direct children."""
    rings, uncertain = _closed_parts(section, cancelled)
    # Validate each completed planar face including all its wires in one
    # pass. Invalid or ambiguous input needs the original per-wire checks
    # to isolate good regions from broken ones.
    if not uncertain and len(rings) > 1:
        try:
            result = _assemble(plane, rings, [], cancelled, combined=True)
            if result is not None:
                return result
        except (RuntimeError, ValueError):
            pass
    return _assemble(plane, rings, uncertain, cancelled, combined=False)


def _boundary_boxes(face, axes, tol):
    """Bound the true curves and endpoint gaps. Never use the viewport mesh."""
    parts = []
    for raw in explore(face, TopAbs_EDGE):
        edge = TopoDS.Edge_s(raw)
        curve = BRepAdaptor_Curve(edge)
        if curve.GetType() not in (GeomAbs_Line, GeomAbs_Circle, GeomAbs_Ellipse, GeomAbs_Hyperbola, GeomAbs_BSplineCurve):
            return None
        a, b = TopExp.FirstVertex_s(edge), TopExp.LastVertex_s(edge)
        box = Bnd_Box()
        BRepBndLib.Add_s(edge, box, False)
        start, end = BRep_Tool.Pnt_s(a), BRep_Tool.Pnt_s(b)
        box.Add(start)
        box.Add(end)
        box.Enlarge(max(tol, BRep_Tool.Tolerance_s(a), BRep_Tool.Tolerance_s(b),
                        BRep_Tool.Tolerance_s(edge)) * 2)
        bounds3 = box.Get()
        i, j = axes
        parts.append((bounds3[i], bounds3[j], bounds3[i+3], bounds3[j+3],
                      start.Coord()[j], end.Coord()[j]))
    return parts


def _classify(face, point, tol, boxes, axes):
    # Project along the dominant normal axis. A curve confined to one side
    # of the ray origin has the same crossing parity as its endpoints, even
    # with several crossings. If a box straddles the point, ask OCCT.
    if boxes:
        i, j = axes
        x, y = point.Coord()[i], point.Coord()[j]
        inside = False
        for left, bottom, right, top, y1, y2 in boxes:
            if right < x or y < bottom or y > top:
                continue
            if left <= x:
                break
            inside ^= (y1 > y) != (y2 > y)
        else:
            return TopAbs_IN if inside else TopAbs_OUT
        return BRepClass_FaceClassifier(face, point, tol, True).State()
    return BRepClass_FaceClassifier(face, point, tol).State()


def _assemble(plane, rings, uncertain, cancelled, *, combined):
    tol = Precision.Confusion_s()
    loops = []
    corners = {}
    suspect = set()
    for wire in rings:
        if cancelled():
            return None
        maker = BRepBuilderAPI_MakeFace(plane, wire, True)
        if not maker.IsDone() or (not combined and not valid_face(maker.Face())):
            if combined:
                return None
            uncertain.append(bounds(wire))
            continue
        face = maker.Face()
        vertices = explore(wire, TopAbs_VERTEX)
        # Different vertices can coincide away from either classification point.
        for vertex in vertices:
            point = BRep_Tool.Pnt_s(TopoDS.Vertex_s(vertex))
            other = corners.setdefault(point.Coord(), len(loops))
            if other != len(loops):
                if combined:
                    return None
                suspect.update((other, len(loops)))
        loops.append((face, BRep_Tool.Pnt_s(TopoDS.Vertex_s(vertices[0]))))

    normal = plane.Axis().Direction().Coord()
    omit = max(range(3), key=lambda i: abs(normal[i]))
    axes = tuple(i for i in range(3) if i != omit)
    boxes = [_boundary_boxes(f, axes, tol) if combined else None for f, _ in loops]
    parents = []
    for i, (_, point) in enumerate(loops):
        if cancelled():
            return None
        containing = set()
        for j, (face, _) in enumerate(loops):
            if i == j:
                continue
            state = _classify(face, point, tol, boxes[j], axes)
            if state == TopAbs_IN:
                containing.add(j)
            elif state != TopAbs_OUT:
                if combined:
                    return None
                suspect.update((i, j))
        parents.append(containing)

    # Direct parents must form one strict chain, even on the isolation path.
    for i, containers in enumerate(parents):
        if containers and sum(parents[j] == containers - {j} for j in containers) != 1:
            if combined:
                return None
            suspect.add(i)
            suspect.update(containers)
    uncertain.extend(bounds(loops[i][0]) for i in suspect)

    accepted = []
    for i, (outer, _) in enumerate(loops):
        if i in suspect or len(parents[i]) % 2:
            continue
        if cancelled():
            return None
        if uncertain:
            extent = bounds(outer)
            if any(_overlap(extent, box, tol) for box in uncertain):
                continue
        children = [face for j, (face, _) in enumerate(loops)
                    if parents[j] == parents[i] | {i}]
        # The copy constructor initializes a builder but does not mark it
        # done until Add(). Check a standalone face here in combined mode.
        if not children:
            if combined and not valid_face(outer):
                return None
            accepted.append(outer)
            continue
        maker = BRepBuilderAPI_MakeFace(outer)
        for inner in children:
            hole = BRepTools.OuterWire_s(inner).Reversed()
            maker.Add(TopoDS.Wire_s(hole))
        if not maker.IsDone() or not valid_face(maker.Face()):
            if combined:
                return None
            uncertain.append(bounds(outer))
            continue
        accepted.append(maker.Face())

    # A bad region may be discovered after an overlapping island. Filter
    # only when all uncertain boxes are known, independent of wire order.
    builder = BRep_Builder()
    result = TopoDS_Compound()
    builder.MakeCompound(result)
    for face in accepted:
        if uncertain:
            extent = bounds(face)
            if any(_overlap(extent, box, tol) for box in uncertain):
                continue
        builder.Add(result, face)
    return result if result.NbChildren() else None
