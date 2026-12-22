"""Transient assembly appearance and camera for inspecting a mated pair."""
import numpy as np
from OCP.Graphic3d import Graphic3d_Camera
from OCP.gp import gp_Pnt, gp_Dir


class SnapFocus:
    def __init__(self, v):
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
                v.context.SetTransparency(actor, .83, False)
                v.context.Redisplay(actor, False)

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
        radius = max(5., pair.width*.8, pair.depth*4)
        for _ in range(3):
            neighbors = set()
            for i in frontier:
                for edge in explore(geometry.face(i), TopAbs_EDGE):
                    neighbors.update(by_edge[EdgeKey(edge)])
            frontier = set()
            for i in neighbors - seen:
                box = np.array(bounds(geometry.face(i))).reshape(2, 3)
                if np.max(np.abs(box - pair.anchor)) <= radius:
                    frontier.add(i)
            seen.update(neighbors)
            result.update(frontier)
        return result

    def aim(self, pair):
        v = self.v
        x = np.array(pair.depth_axis)
        z = np.cross(x, pair.normal)
        z /= np.linalg.norm(z)
        y = np.cross(z, x)
        c = np.array(pair.anchor)
        cam = v.view.Camera()
        cam.SetProjectionType(Graphic3d_Camera.Projection_Orthographic)
        tilt = 1.25 if pair.width < 2*pair.depth + .5 else .58
        cam.SetEyeAndCenter(gp_Pnt(*(c + 350*(-z + tilt*x - .21*y))), gp_Pnt(*c))
        cam.SetUp(gp_Dir(*(-y)))
        cam.OrthogonalizeUp()
        cam.SetScale(max(17., 3.65*pair.width)*max(1., v.height()/max(1, v.width())))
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
