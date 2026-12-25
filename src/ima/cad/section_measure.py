"""Temporary exact contours, independent of the STEP edge index."""
from dataclasses import dataclass
import math

from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.gp import gp_Pnt
from OCP.TopoDS import TopoDS
from ima.cad.measurements import Measurement
from ima.cad.measurement_choices import MeasurementChoice


def contours(shape, plane):
    operation = BRepAlgoAPI_Section(shape, plane, False)
    operation.SetNonDestructive(True)
    operation.SetRunParallel(True)
    operation.Build()
    if not operation.IsDone():
        raise ValueError('截面轮廓生成失败，请调整剖切位置')
    return operation.Shape()


@dataclass(frozen=True, eq=False)
class SectionPick:
    body_id: str
    edge: object
    point: tuple
    kind = 'section'
    index = 0


def _nearest(point, edge):
    vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Vertex()
    projection = BRepExtrema_DistShapeShape(vertex, edge)
    if projection.IsDone() and projection.NbSolution():
        return projection.PointOnShape2(1).Coord()


def distance_choice(first, second):
    if first.edge.IsSame(second.edge):
        raise ValueError('请选另一条截面边')
    solver = BRepExtrema_DistShapeShape(TopoDS.Edge_s(first.edge), TopoDS.Edge_s(second.edge))
    if not solver.IsDone() or not solver.NbSolution():
        raise ValueError('无法计算截面间距，请重新选边')
    paths = [(solver.PointOnShape1(i).Coord(), solver.PointOnShape2(i).Coord())
             for i in range(1, solver.NbSolution()+1)]
    # Parallel lines and concentric arcs have many minima. Prefer the clicked region.
    for a, b in ((first, second), (second, first)):
        start = _nearest(a.point, a.edge)
        end = _nearest(start, b.edge) if start else None
        if end and abs(math.dist(start, end) - solver.Value()) <= 1e-7:
            paths.append((start, end) if a is first else (end, start))
    path = min(paths, key=lambda p: math.dist(first.point, p[0])+math.dist(second.point, p[1]))
    result = Measurement('截面间距', solver.Value(), 'mm', '两条截面边的最短距离，斜切时可能大于实际壁厚',
                         (first, second), (path,))
    return MeasurementChoice('section', result.label, 'section', 'finite', (result,))
