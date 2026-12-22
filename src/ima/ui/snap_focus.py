"""Transient assembly appearance and camera for inspecting a mated pair."""
import numpy as np
from OCP.Graphic3d import Graphic3d_Camera
from OCP.gp import gp_Pnt, gp_Dir


class SnapFocus:
    def __init__(self, v, percent):
        self.v = v
        self.camera = Graphic3d_Camera(v.view.Camera())
        self.original = {}
        self.adjacency = {}
        v.snap_detail = True
        v.context.ClearDetected(False)
        v.context.ClearSelected(False)
        for actor in v.actors.values():
            if v.context.IsDisplayed(actor):
                drawer = actor.Attributes()
                self.original[actor] = actor.Transparency(), drawer.FaceBoundaryDraw()
                drawer.SetFaceBoundaryDraw(False)
                v.context.SetTransparency(actor, percent/100, False)
                v.context.Redisplay(actor, False)

    def transparency(self, percent):
        for actor in self.original:
            self.v.context.SetTransparency(actor, percent/100, False)
        self.v.view.Redraw()

    def local_faces(self, body, seeds, pair):
        """Extend display only along shared edges. Stop before large shell walls."""
        from OCP.TopAbs import TopAbs_EDGE
        from ima.cad.topology import EdgeKey, bounds, explore
        geometry = self.v.document.geometries[body]
        if body not in self.adjacency:
            by_edge = {}
            for i, face in enumerate(geometry.faces, 1):
                for edge in explore(face, TopAbs_EDGE):
                    by_edge.setdefault(EdgeKey(edge), set()).add(i)
            self.adjacency[body] = by_edge
        by_edge = self.adjacency[body]
        result = set(seeds)
        seen = result.copy()
        frontier = result.copy()
        radius = max(6., pair.width*1.25, pair.depth*5)
        across = np.cross(pair.depth_axis, pair.normal)
        across /= np.linalg.norm(across)
        from OCP.TopAbs import TopAbs_VERTEX
        from OCP.BRep import BRep_Tool
        from OCP.TopoDS import TopoDS
        while frontier:
            neighbors = set()
            for i in frontier:
                for edge in explore(geometry.face(i), TopAbs_EDGE):
                    neighbors.update(by_edge[EdgeKey(edge)])
            frontier = set()
            for i in neighbors - seen:
                box = np.array(bounds(geometry.face(i))).reshape(2, 3)
                if np.max(np.abs(box - pair.anchor)) <= radius:
                    # A short return wall can lie inside the world box at an
                    # oblique corner. Stop at the lateral limits of the latch.
                    vertices = explore(geometry.face(i), TopAbs_VERTEX)
                    side_limit = max(4., pair.width/2 + 2.5)
                    if all(abs((np.array(BRep_Tool.Pnt_s(TopoDS.Vertex_s(t)).Coord())
                                - pair.anchor) @ across) <= side_limit for t in vertices):
                        frontier.add(i)
            seen.update(neighbors)
            result.update(frontier)
        return result

    def aim(self, pair):
        v = self.v
        v.snap_pivot = pair.anchor
        x = np.array(pair.depth_axis)
        z = np.cross(x, pair.normal)
        z /= np.linalg.norm(z)
        y = np.cross(z, x)
        c = np.array(pair.anchor)
        cam = v.view.Camera()
        cam.SetProjectionType(Graphic3d_Camera.Projection_Orthographic)
        tilt = 1.85
        cam.SetEyeAndCenter(gp_Pnt(*(c + 350*(-z + tilt*x - .21*y))), gp_Pnt(*c))
        cam.SetUp(gp_Dir(*(-y)))
        cam.OrthogonalizeUp()
        cam.SetScale(max(15., 3.1*pair.width)*max(1., v.height()/max(1, v.width())))
        v.view.ZFitAll()
        v.camera_moved.emit()
        v.view.Redraw()

    def restore(self):
        v = self.v
        v.snap_detail = False
        for actor, (alpha, edges) in self.original.items():
            if actor in v.actors.values():
                actor.Attributes().SetFaceBoundaryDraw(edges)
                v.context.SetTransparency(actor, alpha, False)
                v.context.Redisplay(actor, False)
        v.view.SetCamera(self.camera)
        v.camera_moved.emit()
        v.view.Redraw()
