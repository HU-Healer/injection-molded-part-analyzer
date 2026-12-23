"""Transient assembly appearance and camera for inspecting a mated pair."""
import numpy as np
from OCP.Graphic3d import Graphic3d_Camera
from OCP.gp import gp_Pnt, gp_Dir


def latch_frame(pair):
    """Measure in the latch frame, independent of assembly orientation."""
    from OCP.gp import gp_Trsf
    x = np.array(pair.depth_axis)
    z = np.cross(x, pair.normal)
    z /= np.linalg.norm(z)
    axes = np.stack((x, np.cross(z, x), z))
    transform = gp_Trsf()
    transform.SetValues(*np.column_stack((axes, -axes @ pair.anchor)).flatten())
    return transform


def latch_limits(pair, seat):
    # A narrow window may have long supports. Allow travel along the
    # support, but not across the surrounding shell or into the next latch.
    depth = max(3., 3*pair.depth)
    length = max(8., 3.5*pair.width, 6*pair.depth)
    side = max(4., pair.width/2 + 2.5)
    if seat:
        side = max(side, pair.width + 1.5)
    return np.array([depth, length, side])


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
                self.ghost(actor, percent)

    def ghost(self, actor, percent):
        drawer = actor.Attributes()
        self.original.setdefault(actor, (actor.Transparency(), drawer.FaceBoundaryDraw()))
        drawer.SetFaceBoundaryDraw(False)
        self.v.context.SetTransparency(actor, percent/100, False)
        self.v.context.Redisplay(actor, False)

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
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        transform = latch_frame(pair)
        limits = latch_limits(pair, body == pair.seat)
        while frontier:
            neighbors = set()
            for i in frontier:
                for edge in explore(geometry.face(i), TopAbs_EDGE):
                    neighbors.update(by_edge[EdgeKey(edge)])
            frontier = set()
            for i in neighbors - seen:
                face = BRepBuilderAPI_Transform(geometry.face(i), transform, False).Shape()
                box = np.array(bounds(face)).reshape(2, 3)
                if np.all(np.abs(box) <= limits + 1e-5):
                    frontier.add(i)
            seen.update(neighbors)
            result.update(frontier)
        if body == pair.seat:
            from .snap_patches import shell_panel
            for i in result.difference(seeds):
                local = BRepBuilderAPI_Transform(geometry.face(i), transform, False).Shape()
                if shell_panel(np.array(bounds(local)).reshape(2, 3), pair.width):
                    result.remove(i)
        return result

    def aim(self, pair, groups, hook_only):
        v = self.v
        v.snap_pivot = pair.anchor
        x = np.array(pair.depth_axis)
        z = np.cross(x, pair.normal)
        z /= np.linalg.norm(z)
        y = np.cross(z, x)
        c = np.array(pair.anchor)
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from ima.cad.topology import bounds
        transform = latch_frame(pair)
        spans = []
        for (body, kind), ids in groups.items():
            if hook_only and kind != 'hook':
                continue
            geometry = v.document.geometries[body]
            for i in ids:
                local = BRepBuilderAPI_Transform(geometry.face(i), transform, False).Shape()
                spans.append(bounds(local))
        lo = min(0., min(b[1] for b in spans))
        hi = max(0., max(b[4] for b in spans))
        c += y * ((lo+hi)*.5)
        cam = v.view.Camera()
        cam.SetProjectionType(Graphic3d_Camera.Projection_Orthographic)
        tilt = .72 if hook_only else 1.45
        cam.SetEyeAndCenter(gp_Pnt(*(c + 350*(-z + tilt*x - .21*y))), gp_Pnt(*c))
        cam.SetUp(gp_Dir(*(-y)))
        cam.OrthogonalizeUp()
        height = max(6., 1.7*pair.width) if hook_only else max(13., 3.1*pair.width)
        cam.SetScale(max(height, 1.35*(hi-lo))*max(1., v.height()/max(1, v.width())))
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
