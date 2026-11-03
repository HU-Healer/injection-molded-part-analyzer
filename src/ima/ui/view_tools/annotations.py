"""Unselectable CAD-space measurement marks, excluded from camera fitting."""
import math

from OCP.AIS import AIS_Shape, AIS_Point, AIS_TextLabel
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.Geom import Geom_CartesianPoint
from OCP.gp import gp_Pnt
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.TCollection import TCollection_ExtendedString

from ima.cad.selection import resolve_pick


class MeasurementAnnotations:
    def __init__(self, viewport):
        self.viewport = viewport
        self.results = []
        self.pending = []
        self._clips = {}
        self._owners = {}
        self._anchors = {}
        self._records = {}

    @property
    def actors(self):
        return self.results + self.pending

    def _add(self, actor, pending=False, bodies=(), anchor=None, record_id=None):
        actor.SetInfiniteState(True)
        self.viewport.context.Display(actor, 0, -1, False)
        self.viewport.context.Deactivate(actor)
        (self.pending if pending else self.results).append(actor)
        self._owners[id(actor)] = frozenset(bodies)
        self._anchors[id(actor)] = anchor
        self._records[id(actor)] = record_id

    def _remove(self, collection):
        for actor in collection:
            if self.viewport.context:
                self.viewport.context.Remove(actor, False)
            self._clips.pop(id(actor), None)
            self._owners.pop(id(actor), None)
            self._anchors.pop(id(actor), None)
            self._records.pop(id(actor), None)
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
            actor = AIS_Shape(resolve_pick(document, pick))
            actor.SetColor(Quantity_Color(.96, .55, .10, Quantity_TOC_RGB))
            actor.SetWidth(3.)
            self._add(actor, pending=True, bodies=(pick.body_id,))
            if pick.point is not None:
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
                    actor.SetColor(Quantity_Color(.93, .38, .05, Quantity_TOC_RGB))
                    actor.SetWidth(3.)
                    self._add(actor, pending=pending, bodies=bodies, record_id=record_id)
            if position is None:
                position = next((pick.point for pick in result.picks if pick.point is not None), None)
        if position is not None:
            marker = AIS_Point(Geom_CartesianPoint(gp_Pnt(*position)))
            marker.SetColor(Quantity_Color(.93, .38, .05, Quantity_TOC_RGB))
            self._add(marker, pending=pending, bodies=bodies, anchor=position, record_id=record_id)
            text = AIS_TextLabel()
            text.SetText(TCollection_ExtendedString('\n'.join(f'{result.label}: {result.value:.5g} {result.unit}' for result in measurements), True))
            text.SetFont('Microsoft YaHei')
            text.SetHeight(15. * self.viewport.devicePixelRatioF())
            text.SetColor(Quantity_Color(.54, .22, .02, Quantity_TOC_RGB))
            text.SetPosition(gp_Pnt(*position))
            self._add(text, pending=pending, bodies=bodies, anchor=position, record_id=record_id)
        self.synchronize_clip()

    def remove_record(self, record_id):
        removed = [actor for actor in self.results if self._records.get(id(actor)) == record_id]
        self.results[:] = [actor for actor in self.results if self._records.get(id(actor)) != record_id]
        self._remove(removed)
        self._redraw()

    def refresh_scale(self):
        for actor in self.actors:
            if isinstance(actor, AIS_TextLabel):
                actor.SetHeight(15. * self.viewport.devicePixelRatioF())
                self.viewport.context.Redisplay(actor, False)
        self._redraw()

    def synchronize_clip(self):
        clip = self.viewport.scene.clip_plane
        visible_bodies = {body.id for body in self.viewport.document.project.bodies if body.visible} if self.viewport.document else set()
        for actor in self.actors:
            previous = self._clips.get(id(actor))
            if previous is not clip:
                if previous is not None:
                    actor.RemoveClipPlane(previous)
                if clip is not None:
                    actor.AddClipPlane(clip)
                self._clips[id(actor)] = clip
            anchor = self._anchors.get(id(actor))
            visible = self._owners[id(actor)] <= visible_bodies and (anchor is None or self.viewport.scene.visible_point(anchor))
            if visible and not self.viewport.context.IsDisplayed(actor):
                self.viewport.context.Display(actor, 0, -1, False)
                self.viewport.context.Deactivate(actor)
            elif not visible and self.viewport.context.IsDisplayed(actor):
                self.viewport.context.Erase(actor, False)
        self._redraw()

    def _redraw(self):
        if self.viewport.view:
            self.viewport.view.Redraw()
