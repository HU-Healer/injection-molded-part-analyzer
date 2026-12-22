"""Temporary per-body transparency and CAD edge visibility.

The controller changes AIS appearance only. It never displays an erased actor,
changes a selection/display mode or writes source/project data.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import math

from PySide6.QtCore import QObject, Signal


def _fraction(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("透明度必须是 0–1 的有限数值") from error
    if not math.isfinite(number) or not 0 <= number <= 1:
        raise ValueError("透明度必须是 0–1 的有限数值")
    return number


def _scope(value):
    if value not in ("current", "all"):
        raise ValueError("外观范围必须是 current 或 all")
    return value


@dataclass(frozen=True)
class BodyAppearance:
    transparent: bool = False
    transparency: float = 0.5
    edges: bool = True

    def __post_init__(self):
        if not isinstance(self.transparent, bool) or not isinstance(self.edges, bool):
            raise ValueError("透明与CAD边线开关必须为布尔值")
        object.__setattr__(self, "transparency", _fraction(self.transparency))

    @property
    def actual_transparency(self):
        return self.transparency if self.transparent else 0.0


class ModelAppearance(QObject):
    changed = Signal()

    def __init__(self, viewport):
        super().__init__(viewport if isinstance(viewport, QObject) else None)
        self.viewport = viewport
        self.scope = "current"
        self.body_id = None
        self._states = {}

    def _body_ids(self):
        document = self.viewport.document
        return [body.id for body in document.project.bodies] if document is not None else []

    def _targets(self, scope, body_id):
        return [key for key in self._body_ids() if scope == "all" or key == body_id]

    def state_for(self, body_id):
        return self._states.get(body_id, BodyAppearance())

    def configure(self, scope="current", body_id=None, transparent=None, transparency=None, edges=None):
        scope = _scope(scope)
        changes = {}
        if transparent is not None:
            changes["transparent"] = transparent
        if transparency is not None:
            changes["transparency"] = _fraction(transparency)
        if edges is not None:
            changes["edges"] = edges
        # Validate even an empty/no-document target before changing UI state.
        replace(BodyAppearance(), **changes)
        updates = {key: replace(self.state_for(key), **changes)
                   for key in self._targets(scope, body_id)}
        self.scope, self.body_id = scope, body_id
        self._states.update(updates)
        self.apply_all()
        self.changed.emit()
        return self.report()

    def bind_document(self, reset=True):
        body_ids = self._body_ids()
        if reset:
            self._states.clear()
            self.scope, self.body_id = "current", None
        self._states = {key: self.state_for(key) for key in body_ids}
        # A newly created actor already has the default opaque, edged style.
        if not (reset and getattr(self.viewport, 'batching', False)):
            self.apply_all()
        self.changed.emit()

    def snapshot(self):
        return {"version": 1, "scope": self.scope, "body_id": self.body_id,
                "states": {key: asdict(state) for key, state in self._states.items()}}

    def restore(self, state):
        if state.get("version") != 1:
            raise ValueError("不支持的模型外观状态版本")
        scope = _scope(state.get("scope"))
        states = {key: BodyAppearance(**value) for key, value in state["states"].items()}
        self.scope, self.body_id = scope, state.get("body_id")
        self._states = {key: states.get(key, BodyAppearance()) for key in self._body_ids()}
        self.apply_all()
        self.changed.emit()

    def apply_all(self):
        context = self.viewport.context
        for key in self._body_ids():
            actor = self.viewport.actors.get(key)
            if actor is None:
                continue
            state = self.state_for(key)
            actor.SetTransparency(state.actual_transparency)
            drawer = actor.Attributes()
            drawer.SetFaceBoundaryDraw(state.edges)
            drawer.SetFreeBoundaryDraw(state.edges)
            drawer.SetUnFreeBoundaryDraw(state.edges)
            drawer.SetWireDraw(state.edges)
            if context is not None:
                # Redisplay preserves erased/displayed status and selection.
                context.Redisplay(actor, False)
        if self.viewport.view is not None:
            if not getattr(self.viewport, "batching", False):
                self.viewport.view.Redraw()

    def reset(self, scope="all", body_id=None):
        scope = _scope(scope)
        for key in self._targets(scope, body_id):
            self._states[key] = BodyAppearance()
        self.scope, self.body_id = scope, body_id
        self.apply_all()
        self.changed.emit()
        return self.report()

    def report(self):
        targets = self._targets(self.scope, self.body_id)
        states = [self.state_for(key) for key in targets] or [BodyAppearance()]
        values = {}
        for key in ("transparent", "transparency", "edges", "actual_transparency"):
            entries = [getattr(state, key) for state in states]
            values[key] = entries[0] if all(value == entries[0] for value in entries) else None
        return {"scope": self.scope, "body_id": self.body_id, "body_ids": targets,
                "mixed": len(set(states)) > 1,
                "scope_label": "全部对象（含隐藏对象）" if self.scope == "all" else "当前对象",
                **values}
