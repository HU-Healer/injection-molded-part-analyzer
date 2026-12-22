"""Original-assembly world AABB, owned solely by the display controller.

Bounds come from exact B-reps rather than editable project summaries. Helpers
are infinite, nonselectable and never enter the viewport's model actor map.
"""
from __future__ import annotations

from itertools import product
import math

from PySide6.QtCore import QObject, Signal
from OCP.AIS import AIS_Shape, AIS_TextLabel
from OCP.Aspect import Aspect_TOL_SOLID
from OCP.BRep import BRep_Builder
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.Graphic3d import Graphic3d_HTA_CENTER, Graphic3d_VTA_CENTER, Graphic3d_ZLayerId_TopOSD
from OCP.Prs3d import Prs3d_LineAspect
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.TCollection import TCollection_ExtendedString
from OCP.TopoDS import TopoDS_Compound
from OCP.gp import gp_Pnt

_ORANGE = (0.92, 0.30, 0.035)


def _scope(value):
    if value not in ("current", "all"):
        raise ValueError("包围盒范围必须是 current 或 all")
    return value


def _segments(box):
    """Twelve logical box edges collapse to unique nonzero display segments."""
    result = []
    seen = set()
    for axis in range(3):
        other = [index for index in range(3) if index != axis]
        for ends in product((0, 3), repeat=2):
            start = [box[index] for index in range(3)]
            for index, end in zip(other, ends):
                start[index] = box[index + end]
            finish = start.copy()
            finish[axis] = box[axis + 3]
            pair = (tuple(start), tuple(finish))
            if pair[0] == pair[1] or pair in seen:
                continue
            seen.add(pair)
            result.append(pair)
    return result


class BoundingBoxOverlay(QObject):
    changed = Signal()

    def __init__(self, viewport):
        super().__init__(viewport if isinstance(viewport, QObject) else None)
        self.viewport = viewport
        self.enabled = False
        self.scope = "current"
        self.body_id = None
        self.edge_actor = None
        self.title_actor = None
        self.label_actors = []
        self.actors = []
        self._cache = {}
        self._display_context = None
        self._display_key = None
        self._explosion_reset = False

    def _bodies(self):
        document = self.viewport.document
        return document.project.bodies if document is not None else []

    def _selected_bodies(self):
        return [body for body in self._bodies()
                if self.scope == "all" or body.id == self.body_id]

    def _original_box(self, bodies):
        document = self.viewport.document
        boxes = []
        if document is None:
            return None
        for body in bodies:
            geometry = document.geometries.get(body.id)
            if geometry is None or geometry.shape.IsNull():
                continue
            shape = geometry.shape
            cached = self._cache.get(body.id)
            if cached is None or not cached[0].IsEqual(shape):
                box = tuple(geometry.exact_bounds())
                if len(box) != 6 or not all(math.isfinite(value) for value in box):
                    continue
                # Keep a separate root wrapper to catch in-place Move/Reverse.
                self._cache[body.id] = (shape.Located(shape.Location()), box)
            boxes.append(self._cache[body.id][1])
        if not boxes:
            return None
        return ([min(box[index] for box in boxes) for index in range(3)] +
                [max(box[index + 3] for box in boxes) for index in range(3)])

    def _exploded(self):
        scene = getattr(self.viewport, "scene", None)
        return scene is not None and scene.explosion_percent != 0

    def report(self):
        bodies = self._selected_bodies()
        lazy = not self.enabled and getattr(self.viewport.document, 'preview_only', False)
        box = None if lazy else self._original_box(bodies)
        visible = bool(self.enabled and box is not None and
                       self.viewport.context is not None and
                       any(body.visible for body in bodies) and not self._exploded())
        return {
            "enabled": self.enabled, "scope": self.scope, "body_id": self.body_id,
            "body_ids": [body.id for body in bodies], "bbox_mm": box,
            "dimensions_mm": [box[index + 3] - box[index] for index in range(3)] if box else None,
            "visible": visible, "includes_hidden": self.scope == "all",
            "scope_label": "整体（全部对象，含隐藏/未纳入分析）" if self.scope == "all" else "当前对象",
            "definition": "原装配AABB：原始CAD世界坐标轴对齐包围盒，非最小定向框；不随剖切裁剪",
            "logical_edge_count": 12 if box is not None else 0,
            "drawn_edge_count": len(_segments(box)) if visible else 0,
            "explosion_reset": self._explosion_reset,
            "temporarily_hidden_by_explosion": bool(self.enabled and self._exploded()),
        }

    def configure(self, enabled, scope="current", body_id=None):
        scope = _scope(scope)
        if not isinstance(enabled, bool):
            raise ValueError("包围盒开关必须为布尔值")
        self.enabled, self.scope, self.body_id = enabled, scope, body_id
        self._explosion_reset = bool(enabled and self._exploded())
        if self._explosion_reset:
            self.viewport.scene.set_explosion(0)
        self.synchronize()
        return self.report()

    def bind_document(self, reset=True):
        self._remove_display()
        self._cache.clear()
        if reset:
            self.enabled, self.scope, self.body_id = False, "current", None
            self._explosion_reset = False
        self.synchronize()

    def snapshot(self):
        return {"version": 1, "enabled": self.enabled,
                "scope": self.scope, "body_id": self.body_id}

    def restore(self, state):
        if state.get("version") != 1 or not isinstance(state.get("enabled"), bool):
            raise ValueError("不支持的包围盒状态")
        scope = _scope(state.get("scope"))
        self._remove_display()
        self._cache.clear()
        self.enabled, self.scope, self.body_id = state["enabled"], scope, state.get("body_id")
        self._explosion_reset = False
        # Restoring/import rollback must preserve the scene's explosion state.
        self.synchronize()

    def synchronize(self):
        report = self.report()
        if not report["visible"]:
            self._remove_display()
        else:
            key = (*report["bbox_mm"], self.viewport.devicePixelRatioF())
            context = self.viewport.context
            if self._display_key != key or self._display_context is not context or not self.actors:
                self._remove_display()
                self._display_context, self._display_key = context, key
                self._draw(report["bbox_mm"], report["dimensions_mm"])
        self._redraw()
        self.changed.emit()

    def _display(self, actor, mode):
        self._display_context.Display(actor, mode, -1, False)
        # Text Compute creates its presentation anew; set the native flag after
        # Display so both the AIS object and its presentation are infinite.
        actor.SetInfiniteState(True)
        self._display_context.Deactivate(actor)
        self.actors.append(actor)

    def _text(self, text, position, height=14):
        actor = AIS_TextLabel()
        actor.SetText(TCollection_ExtendedString(text, True))
        actor.SetFont("Microsoft YaHei")
        actor.SetHeight(height * self.viewport.devicePixelRatioF())
        actor.SetPosition(gp_Pnt(*position))
        ink = {'X': (.50,.055,.04), 'Y': (0.,.19,.11), 'Z': (.01,.10,.48)}
        actor.SetColor(Quantity_Color(*ink.get(text[0], (.02,.065,.14)), Quantity_TOC_RGB))
        actor.SetZoomable(False)
        actor.SetHJustification(Graphic3d_HTA_CENTER)
        actor.SetVJustification(Graphic3d_VTA_CENTER)
        actor.SetZLayer(Graphic3d_ZLayerId_TopOSD)
        self._display(actor, 0)
        return actor

    def _draw(self, box, dimensions):
        compound = TopoDS_Compound()
        builder = BRep_Builder()
        builder.MakeCompound(compound)
        segments = _segments(box)
        for start, finish in segments:
            edge = BRepBuilderAPI_MakeEdge(gp_Pnt(*start), gp_Pnt(*finish))
            if edge.IsDone():
                builder.Add(compound, edge.Edge())
        self.edge_actor = AIS_Shape(compound)
        self.edge_actor.SetColor(Quantity_Color(*_ORANGE, Quantity_TOC_RGB))
        self.edge_actor.Attributes().SetLineAspect(Prs3d_LineAspect(
            Quantity_Color(*_ORANGE, Quantity_TOC_RGB), Aspect_TOL_SOLID, 1.6))
        self._display(self.edge_actor, 0)
        x, y, z, xx, yy, zz = box
        dx, dy, _ = dimensions
        # OCCT includes zoom-persistent text anchors in its native FitAll even
        # for infinite presentations. Keep anchors inside the original CAD box
        # so they cannot enlarge it; the OSD layer keeps labels readable when
        # the model's shaded surfaces cover their world positions.
        positions = (((x + xx) / 2, y + dy * 0.10, (z + zz) / 2),
                     (x + dx * 0.10, (y + yy) / 2, (z + zz) / 2),
                     (xx - dx * 0.10, yy - dy * 0.20, (z + zz) / 2))
        self.label_actors = [self._text(f"{axis} {dimension:.6g} mm", position)
                             for axis, dimension, position in zip("XYZ", dimensions, positions)]
        self.title_actor = self._text("外形尺寸", ((x + xx) / 2, yy - dy * 0.10, zz), 12)

    def _remove_display(self):
        context = self._display_context
        if context is not None:
            for actor in self.actors:
                context.Remove(actor, False)
        self.actors.clear()
        self.edge_actor = self.title_actor = None
        self.label_actors.clear()
        self._display_context = self._display_key = None

    def clear(self):
        self._remove_display()
        self._cache.clear()
        self.enabled = False
        self._explosion_reset = False
        self._redraw()
        self.changed.emit()

    def _redraw(self):
        if self.viewport.view is not None:
            if not getattr(self.viewport, "batching", False):
                self.viewport.view.Redraw()
