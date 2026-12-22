"""Local cut in the hook's depth/lock-normal frame, in assembly mm."""
import numpy as np
from OCP.gp import gp_Pnt, gp_Dir, gp_Ax3, gp_Pln
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepTools import BRepTools_WireExplorer
from OCP.TopAbs import TopAbs_WIRE, TopAbs_REVERSED
from OCP.TopoDS import TopoDS
from .topology import explore


def local_solids(parts, pair, scale=1.):
    """Keep a short length behind the mid-plane so the rest cannot occlude it."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Ax2
    from OCP.TopTools import TopTools_ListOfShape
    from OCP.TopAbs import TopAbs_SOLID
    x = np.array(pair.depth_axis)
    z = np.cross(x, pair.normal)
    z /= np.linalg.norm(z)
    y = np.cross(z,x)
    r = max(2.7,2.5*pair.depth,4*pair.gap)*scale
    corner = np.array(pair.anchor)-r*(x+y)
    frame = gp_Ax2(gp_Pnt(*corner),gp_Dir(*z),gp_Dir(*x))
    box = BRepPrimAPI_MakeBox(frame,2*r,2*r,min(r*.65,pair.width*.45)).Shape()
    tools = TopTools_ListOfShape()
    tools.Append(box)
    shapes = []
    for key in (pair.hook,pair.seat):
        args = TopTools_ListOfShape()
        args.Append(parts[key].shape)
        op = BRepAlgoAPI_Common()
        op.SetArguments(args)
        op.SetTools(tools)
        op.SetNonDestructive(True)
        op.Build()
        if not op.IsDone() or not explore(op.Shape(),TopAbs_SOLID):
            raise ValueError('无法取得两个局部实体，请核对扣位')
        shapes.append(op.Shape())
    return shapes,x,y,z,r


def profiles(parts, pair):
    origin = np.array(pair.anchor)
    x = np.array(pair.depth_axis)
    z = np.cross(x, pair.normal)
    z /= np.linalg.norm(z)
    y = np.cross(z, x)
    axes = np.stack((x,y),axis=1)
    plane = gp_Pln(gp_Ax3(gp_Pnt(*origin),gp_Dir(*z),gp_Dir(*x)))
    radius = max(10.,6*pair.depth,6*pair.gap)
    patch = BRepBuilderAPI_MakeFace(plane,-radius,radius,-radius,radius).Face()
    result = []
    for key in (pair.hook,pair.seat):
        op = BRepAlgoAPI_Common()
        from OCP.TopTools import TopTools_ListOfShape
        objects, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
        objects.Append(parts[key].shape)
        tools.Append(patch)
        op.SetArguments(objects)
        op.SetTools(tools)
        op.SetNonDestructive(True)
        op.Build()
        if not op.IsDone():
            raise ValueError('无法生成实体剖面')
        loops = []
        for wire in explore(op.Shape(),TopAbs_WIRE):
            it = BRepTools_WireExplorer(TopoDS.Wire_s(wire))
            points = []
            while it.More():
                edge = it.Current()
                curve = BRepAdaptor_Curve(edge)
                ts = np.linspace(curve.FirstParameter(),curve.LastParameter(),33)
                if edge.Orientation() == TopAbs_REVERSED:
                    ts = ts[::-1]
                points.extend((np.array(curve.Value(t).Coord())-origin)@axes for t in ts)
                it.Next()
            if points and np.linalg.norm(points[0]-points[-1]) < .001:
                loops.append(np.array(points))
        if not loops:
            raise ValueError('该位置未得到闭合剖面')
        result.append(loops)
    return result
