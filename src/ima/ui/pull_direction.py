"""Read a placed CAD edge and draw a non-pickable model-space arrow."""
from math import dist
from OCP.AIS import AIS_Shape
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeCone
from OCP.GeomAbs import GeomAbs_Line
from OCP.Graphic3d import Graphic3d_ZLayerId_Topmost
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from ima.cad.selection import subshapes
from ima.cad.topology import bounds


def straight_edge(geometry, index):
    edges = subshapes(geometry, 'edge')
    if not 1 <= index <= len(edges):
        raise ValueError('未找到所选边')
    edge = edges[index-1]
    curve = BRepAdaptor_Curve(edge)
    if curve.GetType() != GeomAbs_Line:
        raise ValueError('弧线或曲线没有唯一方向，请另选直边')
    a = curve.Value(curve.FirstParameter()).Coord()
    b = curve.Value(curve.LastParameter()).Coord()
    length = dist(a, b)
    if length < 1e-7:
        raise ValueError('边长过小，请另选直边')
    return [(y-x)/length for x,y in zip(a,b)], [(x+y)/2 for x,y in zip(a,b)], edge


def show_arrow(view, body, direction, anchor=None, edge=None):
    if not view.context:
        return
    box = body.bbox or bounds(view.document.geometries[body.id].shape)
    length = dist(box[:3], box[3:]) * .22
    center = anchor or [(a+b)/2 for a,b in zip(box[:3],box[3:])]
    unit = gp_Dir(*direction)
    def frame(t):
        return gp_Ax2(gp_Pnt(*(c+t*length*d for c,d in zip(center, unit.Coord()))), unit)
    shaft = BRepPrimAPI_MakeCylinder(frame(-.5), length*.023, length*.72).Shape()
    tip = BRepPrimAPI_MakeCone(frame(.22), length*.085, 0., length*.28).Shape()
    for shape in (edge, shaft, tip):
        if shape is None:
            continue
        actor = AIS_Shape(shape)
        actor.SetColor(Quantity_Color(*((.01,.6,.95) if shape is edge else (.95,.08,.25)), Quantity_TOC_RGB))
        actor.SetWidth(3.)
        actor.SetZLayer(Graphic3d_ZLayerId_Topmost)
        view.context.Display(actor, 0 if shape is edge else 1, -1, False)
        view.context.Deactivate(actor)
        view._register_overlay(actor, body.id)
    view.view.Redraw()
