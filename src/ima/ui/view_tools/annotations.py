"""Unselectable CAD-space measurement marks, excluded from camera fitting."""
import math

from OCP.AIS import AIS_Shape, AIS_Point
from OCP.Graphic3d import Graphic3d_ZLayerId_Topmost, Graphic3d_ZLayerId_Top
from OCP.Prs3d import Prs3d_PointAspect
from OCP.Aspect import Aspect_TOM_BALL, Aspect_POM_Fill
from OCP.TopAbs import TopAbs_FACE
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.Geom import Geom_CartesianPoint
from OCP.gp import gp_Pnt
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB

from ima.cad.selection import resolve_pick
from ima.ui.view_tools.callout import Callout


class MeasurementAnnotations:
    def __init__(self, viewport):
        self.viewport = viewport
        self.labels = {}
        self.results = []
        self.pending = []
        self._clips = {}
        self._owners = {}
        self._anchors = {}
        self._records = {}
        self._section_marks = set()

    @property
    def actors(self):
        return self.results + self.pending

    @staticmethod
    def _display_mode(actor):
        return int(isinstance(actor, AIS_Shape) and actor.Shape().ShapeType() == TopAbs_FACE)

    def _add(self, actor, pending=False, bodies=(), anchor=None, record_id=None):
        if isinstance(actor, AIS_Point):
            actor.SetMarker(Aspect_TOM_BALL)
            size = 2. if id(actor) in self._section_marks else 10.
            actor.Attributes().SetPointAspect(Prs3d_PointAspect(Aspect_TOM_BALL, Quantity_Color(1.,.12,.005,Quantity_TOC_RGB), size))
            actor.SetZLayer(Graphic3d_ZLayerId_Topmost)
        if not self._display_mode(actor):
            actor.SetInfiniteState(True)
        self.viewport.context.Display(actor, self._display_mode(actor), -1, False)
        self.viewport.context.Deactivate(actor)
        (self.pending if pending else self.results).append(actor)
        self._owners[id(actor)] = frozenset(bodies)
        self._anchors[id(actor)] = anchor
        self._records[id(actor)] = record_id

    def _remove(self, collection):
        for actor in collection:
            if self.viewport.context:
                self.viewport.context.Remove(actor, False)
            label = self.labels.pop(id(actor), None)
            if label:
                label.dispose()
            self._clips.pop(id(actor), None)
            self._owners.pop(id(actor), None)
            self._anchors.pop(id(actor), None)
            self._records.pop(id(actor), None)
            self._section_marks.discard(id(actor))
        collection.clear()

    def clear_pending(self):
        self._remove(self.pending)

    def clear(self):
        self._remove(self.pending)
        self._remove(self.results)
        self._redraw()

    def mark_pending(self, document, picks):
        self.clear_pending()
        if not self.viewport.context:
            return
        for pick in picks:
            actor = AIS_Shape(pick.edge if pick.kind == 'section' else resolve_pick(document, pick))
            actor.SetColor(Quantity_Color(.015, .87, .19, Quantity_TOC_RGB))
            if pick.kind == 'section':
                actor.SetWidth(4.)
                actor.SetZLayer(Graphic3d_ZLayerId_Topmost)
                self._section_marks.add(id(actor))
            elif pick.kind == 'face':
                actor.SetZLayer(Graphic3d_ZLayerId_Top)
                actor.Attributes().SetFaceBoundaryDraw(True)
                actor.SetPolygonOffsets(int(Aspect_POM_Fill), 0., -6.)
            else:
                actor.SetWidth(3.)
            self._add(actor, pending=True, bodies=(pick.body_id,))
            if pick.point is not None and pick.kind not in ('face', 'section'):
                marker = AIS_Point(Geom_CartesianPoint(gp_Pnt(*pick.point)))
                marker.SetColor(Quantity_Color(.95, .38, .08, Quantity_TOC_RGB))
                self._add(marker, pending=True, bodies=(pick.body_id,), anchor=pick.point)
        self.synchronize_clip()

    def add_results(self, measurements, *, pending=False, record_id=None):
        if not self.viewport.context:
            return
        position = None
        bodies = {pick.body_id for result in measurements for pick in result.picks}
        for result in measurements:
            for start, end in result.paths:
                position = tuple((a + b) / 2 for a, b in zip(start, end))
                if math.dist(start, end) > 1e-9:
                    actor = AIS_Shape(BRepBuilderAPI_MakeEdge(gp_Pnt(*start), gp_Pnt(*end)).Shape())
                    actor.SetColor(Quantity_Color(.93, .12, .005, Quantity_TOC_RGB))
                    actor.SetZLayer(Graphic3d_ZLayerId_Topmost)
                    actor.SetWidth(3.)
                    if result.picks and result.picks[0].kind == 'section':
                        self._section_marks.add(id(actor))
                    self._add(actor, pending=pending, bodies=bodies, record_id=record_id)
            if position is None:
                position = next((pick.point for pick in result.picks if pick.point is not None), None)
        if position is not None:
            marker = AIS_Point(Geom_CartesianPoint(gp_Pnt(*position)))
            if measurements[0].picks and measurements[0].picks[0].kind == 'section':
                self._section_marks.add(id(marker))
            marker.SetColor(Quantity_Color(.93, .38, .05, Quantity_TOC_RGB))
            self._add(marker, pending=pending, bodies=bodies, anchor=position, record_id=record_id)
            self.labels[id(marker)] = Callout(self.viewport, position, measurements, len(self.labels),
                                              getattr(self, 'dismiss_preview', None) if pending else None)
        self.synchronize_clip()

    def remove_record(self, record_id):
        removed = [actor for actor in self.results if self._records.get(id(actor)) == record_id]
        self.results[:] = [actor for actor in self.results if self._records.get(id(actor)) != record_id]
        self._remove(removed)
        self._redraw()

    def refresh_scale(self):
        for label in self.labels.values():
            label.sync()
        self._redraw()

    def synchronize_clip(self):
        visible_bodies = {body.id for body in self.viewport.document.project.bodies if body.visible} if self.viewport.document else set()
        for actor in self.actors:
            clip = None if id(actor) in self._section_marks else self.viewport.scene.clip_plane
            previous = self._clips.get(id(actor))
            if previous is not clip:
                if previous is not None:
                    actor.RemoveClipPlane(previous)
                if clip is not None:
                    actor.AddClipPlane(clip)
                self._clips[id(actor)] = clip
            anchor = self._anchors.get(id(actor))
            visible = self._owners[id(actor)] <= visible_bodies and (anchor is None or self.viewport.scene.visible_point(anchor))
            label = self.labels.get(id(actor))
            if label:
                label.setVisible(visible)
                if visible:
                    label.sync()
                else:
                    label.remove_line()
            if visible and not self.viewport.context.IsDisplayed(actor):
                self.viewport.context.Display(actor, self._display_mode(actor), -1, False)
                self.viewport.context.Deactivate(actor)
            elif not visible and self.viewport.context.IsDisplayed(actor):
                self.viewport.context.Erase(actor, False)
        self._redraw()

    def _redraw(self):
        if self.viewport.view:
            if not getattr(self.viewport, "batching", False):
                self.viewport.view.Redraw()
