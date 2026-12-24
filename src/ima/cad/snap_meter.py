from OCP.TopAbs import TopAbs_EDGE
from OCP.GeomAbs import GeomAbs_Line
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.GCPnts import GCPnts_AbscissaPoint
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.TopoDS import TopoDS
from .topology import EdgeKey, explore
from OCP.BRep import BRep_Tool


def contours(result, anchor):
    shapes,x,y,z,r = result
    frame = np.column_stack((x,y,z))
    seen = set()
    for owner,shape in enumerate(shapes):
        for raw in explore(shape,TopAbs_EDGE):
            edge = TopoDS.Edge_s(raw)
            key = EdgeKey(edge)
            if key in seen or BRep_Tool.Degenerated_s(edge):
                continue
            seen.add(key)
            curve = BRepAdaptor_Curve(edge)
            line = curve.GetType() == GeomAbs_Line
            params = np.linspace(curve.FirstParameter(),curve.LastParameter(),2 if line else 41)
            points = np.array([curve.Value(t).Coord() for t in params])
            local = (points-anchor) @ frame
            if abs(local[:,2]).max()>1e-5 or np.ptp(local,axis=0).max()<1e-6:
                continue
            if any(np.max(abs(local[:,i]-s*r))<1e-5 for i in (0,1) for s in (-1,1)):
                continue
            yield edge,points,abs(local[:,:2]).max()>=r-1e-5,owner


def measure(mode, first, second=None):
    edge,points,trim,owner = first
    if mode=='长度':
        if trim:
            raise ValueError('这条边被截断，请扩大范围后重选')
        curve = BRepAdaptor_Curve(edge)
        length = GCPnts_AbscissaPoint.Length_s(curve)
        return f'边长  {length:.4f} mm',points[len(points)//2] if len(points)>2 else points.mean(axis=0),[]
    other,q,_,other_owner = second
    if edge.IsSame(other):
        raise ValueError('请选择另一条边')
    if mode=='角度':
        if len(points)!=2 or len(q)!=2:
            raise ValueError('夹角需要两条直边')
        a,b = points[1]-points[0],q[1]-q[0]
        degrees = np.degrees(np.arctan2(np.linalg.norm(np.cross(a,b)),abs(a@b)))
        return f'两边夹角  {degrees:.4f}°', (points.mean(axis=0)+q.mean(axis=0))/2,[]
    if owner!=other_owner:
        raise ValueError('测厚请选同一零件上的两条对边')
    dist = BRepExtrema_DistShapeShape(edge,other)
    if not dist.IsDone() or dist.NbSolution() < 1 or dist.Value()<1e-6:
        raise ValueError('请选择两条分离的对边')
    a,b = (np.array(p.Coord()) for p in (dist.PointOnShape1(1),dist.PointOnShape2(1)))
    return f'厚度 · 最短距离  {dist.Value():.4f} mm',(a+b)/2,[(a,b)]
