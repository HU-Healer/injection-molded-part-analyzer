"""Selectable section wires, active only in automatic measurement mode."""
from OCP.AIS import AIS_Shape
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.TopAbs import TopAbs_EDGE
from ima.cad.section_measure import SectionPick, contours


class SectionEdges:
    def __init__(self, viewport):
        self.viewport = viewport
        self.actors = {}
        self.key = None

    def sync(self):
        v = self.viewport
        clip = v.scene.clip_plane
        key = None
        if (getattr(v, 'smart_distance', False) and v.selection_mode == 'auto' and clip is not None
                and v.context and v.document and not v.scene.explosion_percent and not v.scene.dragging_section):
            bodies = [b for b in v.document.project.bodies if b.visible and b.valid and b.kind == 'solid']
            plane = clip.ToPlane()
            key = (id(v.document), plane.Coefficients(), tuple(b.id for b in bodies))
        if key == self.key:
            return
        self.key = key
        if v.context:
            v._edge_preview(None)
            for actor in self.actors:
                v.context.Remove(actor, False)
        self.actors.clear()
        if key:
            for body in bodies:
                try:
                    shape = contours(v.document.geometries[body.id].shape, plane)
                except (RuntimeError, ValueError):
                    v.measurement_hint.emit('未能生成截面边，请调整剖切位置')
                    continue
                actor = AIS_Shape(shape)
                actor.SetColor(Quantity_Color(.12, .055, .012, Quantity_TOC_RGB))
                actor.SetWidth(1.8)
                v.context.Display(actor, 0, AIS_Shape.SelectionMode_s(TopAbs_EDGE), False)
                self.actors[actor] = body.id
        if v.view:
            v.view.Redraw()

    def detected(self):
        v = self.viewport
        if not self.actors or not v.context.HasDetected():
            return None
        owner = v.context.DetectedOwner()
        body = self.actors.get(owner.Selectable())
        if body:
            return SectionPick(body, owner.Shape(), v.context.MainSelector().PickedPoint(1).Coord())
