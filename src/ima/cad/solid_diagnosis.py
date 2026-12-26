"""Read-only B-rep diagnosis and conservative two-edge sliver preview."""
from collections import Counter
from dataclasses import dataclass, replace
from math import isfinite

from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing
from OCP.BRepCheck import BRepCheck_Analyzer, BRepCheck_NoError, BRepCheck_Wire
from OCP.BRepLib import BRepLib
from OCP.TopAbs import TopAbs_EDGE, TopAbs_WIRE, TopAbs_SHELL, TopAbs_SOLID
from OCP.TopoDS import TopoDS, TopoDS_Edge

from ima.cad.selection import closed_solid_status
from ima.cad.topology import BodyGeometry, EdgeKey, area, bounds, explore, faces
from ima.features.assembly_snaps import inspect_snaps
from ima.features.recognizer import recognize
from ima.geometry.thickness import AnalysisCancelled


@dataclass(frozen=True)
class Issue:
    face: int
    edges: tuple
    neighbors: tuple
    reason: str
    size: float
    repairable: bool = False


def edge_map(geometry):
    return list(dict.fromkeys(EdgeKey(e) for face in geometry.faces
                              for e in explore(face, TopAbs_EDGE)))


def diagnose(g, cancel=lambda: False):
    check = BRepCheck_Analyzer(g.shape)
    numbers = {k: i for i, k in enumerate(edge_map(g), 1)}
    links = {}
    for i, face in enumerate(g.faces, 1):
        for e in explore(face, TopAbs_EDGE):
            links.setdefault(numbers[EdgeKey(e)], set()).add(i)
    issues = []
    for i, face in enumerate(g.faces, 1):
        if cancel():
            raise AnalysisCancelled()
        if check.IsValid(face):
            continue
        edges = []
        reason = '面或边界校验异常'
        wires = explore(face, TopAbs_WIRE)
        for w in wires:
            a, b = TopoDS_Edge(), TopoDS_Edge()
            status = BRepCheck_Wire(TopoDS.Wire_s(w)).SelfIntersect(face, a, b)
            if status.name == 'BRepCheck_SelfIntersectingWire':
                edges = [numbers[EdgeKey(e)] for e in (a, b) if not e.IsNull()]
                reason = '边界自交'
                break
        if not edges:
            for e in explore(face, TopAbs_EDGE):
                result = check.Result(e)
                if result and (any(t != BRepCheck_NoError for t in result.Status())
                               or any(t != BRepCheck_NoError for t in result.StatusOnShape(face))):
                    edges.append(numbers[EdgeKey(e)])
        around = sorted({j for k in edges for j in links[k]} - {i})
        size = abs(area(face))
        safe = (reason == '边界自交' and len(wires) == 1 and len(set(edges)) == 2
                and len(explore(face, TopAbs_EDGE)) == 2 and len(around) == 2
                and all(len(links[k]) == 2 for k in edges) and 0 < size <= 1e-4)
        issues.append(Issue(i, tuple(edges), tuple(around), reason, size, safe))
    return issues


def sew(body, g, issue):
    """Input is an isolated copy. Never alter or persist the source geometry."""
    if (not issue.repairable or body.kind != 'solid' or len(explore(g.shape, TopAbs_SOLID)) != 1
            or len(explore(g.shape, TopAbs_SHELL)) != 1):
        raise ValueError('仅支持单壳实体的孤立微小自交面')
    op = BRepBuilderAPI_Sewing(0.001)
    for i, face in enumerate(g.faces, 1):
        if i != issue.face:
            op.Add(face)
    op.Perform()
    shell = op.SewedShape()
    if (shell.IsNull() or shell.ShapeType() != TopAbs_SHELL or op.NbFreeEdges()
            or op.NbMultipleEdges() or op.NbDeletedFaces()):
        raise ValueError('缝合后边界不完整或存在额外丢面')
    solid = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(shell)).Solid()
    if not BRepLib.OrientClosedSolid_s(solid):
        raise ValueError('无法确认实体方向')
    result = BodyGeometry(solid, faces(solid))
    lookup = {EdgeKey(op.ModifiedSubShape(q) if op.IsModifiedSubShape(q) else q): i
              for i, q in enumerate(g.faces, 1) if i != issue.face}
    ids = {i: lookup.get(EdgeKey(q)) for i, q in enumerate(result.faces, 1)}
    if len(ids) != len(g.faces)-1 or set(ids.values()) != set(range(1, len(g.faces)+1)) - {issue.face}:
        raise ValueError('无法唯一对应其余面，停止预览')
    adjacent = [result.face(i) for i, old in ids.items() if old in issue.neighbors]
    seams = set(EdgeKey(e) for e in explore(adjacent[0], TopAbs_EDGE)) & set(
        EdgeKey(e) for e in explore(adjacent[1], TopAbs_EDGE))
    if not seams:
        raise ValueError('未找到缝合边')
    new_body = replace(body, valid=True, face_count=len(ids), bbox=bounds(solid))
    if not all(isfinite(x) and abs(x-y) <= .001 for x, y in zip(new_body.bbox, bounds(g.shape))):
        raise ValueError('外形变化超出缝合公差')
    ok, reason = closed_solid_status(new_body, result)
    if not ok:
        raise ValueError(reason)
    return new_body, result, ids, [k.edge for k in seams]


def signature(body, parts, ids, cancel):
    features = recognize(body, parts[body.id], screening=True)
    if cancel():
        raise AnalysisCancelled()
    values = {(f.kind, tuple(sorted(ids[i] for i in f.face_ids))): f.dimensions
              for f in features if f.kind in ('rib', 'boss')}
    pairs = inspect_snaps(parts, cancel) if len(parts) > 1 else []
    snaps = {}
    for pair in pairs:
        hook = tuple(ids[i] for i in pair.hook_faces) if pair.hook == body.id else pair.hook_faces
        seat = ids[pair.seat_face] if pair.seat == body.id else pair.seat_face
        snaps[pair.hook, hook, pair.seat, seat] = (
            pair.depth, pair.width, pair.gap, pair.angle, pair.kind)
    counts = Counter(key[0] for key in values)
    return (counts['rib'], counts['boss'], len(pairs) if len(parts) > 1 else None), values, snaps


def preview(body, parts, issue, cancel, progress):
    g = parts[body.id]
    before = signature(body, parts, {i:i for i in range(1, len(g.faces)+1)}, cancel)
    if cancel():
        raise AnalysisCancelled()
    progress('正在缝合副本并校验封闭性…')
    new_body, result, ids, seams = sew(body, g, issue)
    if cancel():
        raise AnalysisCancelled()
    progress('正在比对筋柱、卡扣及尺寸…')
    after = signature(new_body, {**parts, body.id: result}, ids, cancel)
    return result, ids, seams, before[0], after[0], before == after
