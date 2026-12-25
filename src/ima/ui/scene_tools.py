"""Display-only exploded assembly and interactive clipping plane.

Source B-reps, face identities and project settings never enter a transform.
All coordinates accepted by the clipping plane are displayed world coordinates.
Closed shells can use a temporary stencil while exact sections are checked.
Only valid solids keep a permanent stencil. Surfaces and overlays use a plain clip.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import math

from PySide6.QtCore import QObject, Signal
from OCP.AIS import (
    AIS_Manipulator, AIS_MM_Translation, AIS_MM_Rotation,
    AIS_MM_Scaling, AIS_MM_TranslationPlane, AIS_Shape,
)
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.Graphic3d import Graphic3d_ClipPlane
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.TopLoc import TopLoc_Location
from OCP.gp import gp_Ax2, gp_Dir, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec


def _vector(value, label="方向"):
    try:
        result = tuple(float(v) for v in value)
    except (ValueError, TypeError, OverflowError) as error:
        raise ValueError(f"{label}必须是三个有限数值") from error
    if len(result) != 3 or not all(math.isfinite(v) for v in result):
        raise ValueError(f"{label}必须是三个有限数值")
    return result


def _unit(value):
    values = _vector(value)
    if abs(math.hypot(*values) - 1.0) <= 4 * math.ulp(1.0):
        # Preserve already normalized native vectors bit for bit in snapshots.
        return values
    scale = max(abs(v) for v in values)
    if scale == 0:
        raise ValueError("剖切方向不能为零向量")
    scaled = tuple(v / scale for v in values)
    length = math.hypot(*scaled)
    return tuple(v / length for v in scaled)


def _fraction(value, maximum=1.0, label="剖切位置"):
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as error:
        raise ValueError(f"{label}必须是 0–{maximum:g} 的有限数值") from error
    if not math.isfinite(number) or not 0 <= number <= maximum:
        raise ValueError(f"{label}必须是 0–{maximum:g} 的有限数值")
    return number


@dataclass(frozen=True)
class SectionState:
    enabled: bool = False
    normal: tuple[float, float, float] = (0.0, 0.0, 1.0)
    fraction: float = 0.5
    reversed: bool = False
    show_plane: bool = True
    show_gizmo: bool = True

    def __post_init__(self):
        object.__setattr__(self, "normal", _unit(self.normal))
        object.__setattr__(self, "fraction", _fraction(self.fraction))


class SceneTools(QObject):
    """Own visual state against a viewport's current document and actors.

    Call ``bind_document(reset=False)`` after replacing actors or changing their
    visibility/selection modes. Snapshots contain numbers only, so restoring a
    failed import also works after the previous AIS objects have been removed.
    """

    changed = Signal()

    def __init__(self, viewport):
        super().__init__(viewport if isinstance(viewport, QObject) else None)
        self.viewport = viewport
        self.section = SectionState()
        self.explosion_percent = 0.0
        self.plane_actor = None
        self.manipulator = None
        self._clip = None
        self._solid_clip = None
        self._clipped = {}
        self._live_caps = frozenset()
        self._slider_drag = False
        self._offsets = {}
        self._directions = {}
        self._amplitude = 0.0
        self._plane_origin = None
        self._dragging = False
        self._drag_origin = None
        self._drag_normal = None

    def bind_document(self, reset=True):
        """Rebuild against the viewport's current document; never own geometry."""
        if reset:
            self._remove_section_display()
        else:
            self._remove_section_helpers()
            current_actors = tuple(self.viewport.actors.values())
            for actor in tuple(self._clipped):
                if actor not in current_actors:
                    actor.RemoveClipPlane(self._clipped.pop(actor))
        self._prepare_explosion()
        if reset:
            self.explosion_percent = 0.0
            self.section = SectionState()
            self._plane_origin = None
        elif len(self._directions) < 2:
            self.explosion_percent = 0.0
        self._apply_explosion()
        if self.section.enabled and self._plane_origin is None:
            self._position_from_fraction()
        self._sync_section()
        self._notify_section()

    def _bodies(self):
        doc = self.viewport.document
        return doc.project.bodies if doc is not None else []

    def reactivate_selection(self):
        """Restore manipulator owners after mode changes without rebuilding it."""
        if (self.manipulator is not None and self.section.enabled and self.section.show_gizmo
                and self.viewport.context is not None
                and self.viewport.context.IsDisplayed(self.manipulator)):
            self.manipulator.EnableMode(AIS_MM_Translation)
            self.manipulator.EnableMode(AIS_MM_Rotation)

    @staticmethod
    def _valid_box(box):
        return (len(box) == 6 and all(math.isfinite(v) for v in box)
                and all(box[i] <= box[i + 3] for i in range(3)))

    def _prepare_explosion(self):
        bodies = [body for body in self._bodies() if self._valid_box(body.bbox)]
        self._directions = {}
        self._offsets = {}
        if not bodies:
            self._amplitude = 0.0
            return
        box = [min(body.bbox[i] for body in bodies) for i in range(3)]
        box += [max(body.bbox[i + 3] for body in bodies) for i in range(3)]
        centre = tuple((box[i] + box[i + 3]) / 2 for i in range(3))
        diagonal = math.hypot(*(box[i + 3] - box[i] for i in range(3)))
        self._amplitude = max(diagonal * 0.6, 1e-9)
        tolerance = max(diagonal * 1e-12, 1e-12)
        for index, body in enumerate(bodies):
            outward = tuple((body.bbox[i] + body.bbox[i + 3]) / 2 - centre[i] for i in range(3))
            if math.hypot(*outward) <= tolerance:
                # A deterministic spherical sequence separates nested/coincident
                # object centres without consulting visibility or mutable IDs.
                z = 1 - 2 * (index + 0.5) / len(bodies)
                radius = math.sqrt(max(0.0, 1 - z * z))
                angle = index * math.pi * (3 - math.sqrt(5))
                outward = (radius * math.cos(angle), radius * math.sin(angle), z)
            self._directions[body.id] = _unit(outward)

    def set_explosion(self, percent):
        value = _fraction(percent, 100.0, "爆炸程度")
        if value and len(self._directions) < 2:
            raise ValueError("当前只有单个对象，没有可分离对象；至少需要两个对象")
        self.explosion_percent = value
        self._apply_explosion()
        if self.section.enabled:
            self._position_from_fraction()
            self._sync_section()
        self._notify_section()

    def _apply_explosion(self):
        context = self.viewport.context
        for body_id, direction in self._directions.items():
            distance = self._amplitude * self.explosion_percent / 100
            offset = tuple(component * distance for component in direction) if distance else (0.0, 0.0, 0.0)
            self._offsets[body_id] = offset
            actor = self.viewport.actors.get(body_id)
            if context is not None and actor is not None:
                if distance == 0:
                    context.ResetLocation(actor)
                else:
                    transform = gp_Trsf()
                    transform.SetTranslation(gp_Vec(*offset))
                    context.SetLocation(actor, TopLoc_Location(transform))

    def offset(self, body_id):
        return self._offsets.get(body_id, (0.0, 0.0, 0.0))

    @property
    def dragging_section(self):
        return self._dragging or self._slider_drag

    def slider_drag(self, active):
        self._slider_drag = active
        if self.section.enabled:
            self._notify_section()

    def _notify_section(self):
        # Synchronize overlays, remove stale geometry and update capping
        # before presenting a single coherent frame.
        v = self.viewport
        batching = getattr(v, 'batching', False)
        v.batching = True
        try:
            self.changed.emit()
        finally:
            v.batching = batching
        self._redraw()

    @property
    def clip_plane(self):
        """Current native plane, shareable by display annotations only."""
        return self._clip

    def display_bbox(self):
        """Bounds for FitAll include only visible source models plus AIS offsets."""
        return self._model_bbox(visible_only=True)

    def _model_bbox(self, *, visible_only=False):
        bodies = [body for body in self._bodies()
                  if (body.visible or not visible_only) and self._valid_box(body.bbox)]
        if not bodies:
            return None
        box = [min(body.bbox[i] + self.offset(body.id)[i] for body in bodies) for i in range(3)]
        return box + [max(body.bbox[i + 3] + self.offset(body.id)[i] for body in bodies) for i in range(3)]

    def _projection(self, normal):
        # Section controls use the complete assembly in display coordinates.
        # Visibility belongs to fitting/rendering and cannot move a world plane.
        box = self._model_bbox()
        if box is None:
            return None
        low = sum(normal[i] * box[i if normal[i] >= 0 else i + 3] for i in range(3))
        high = sum(normal[i] * box[i + 3 if normal[i] >= 0 else i] for i in range(3))
        centre = tuple((box[i] + box[i + 3]) / 2 for i in range(3))
        return low, high, centre

    def _position_from_fraction(self):
        projection = self._projection(self.section.normal)
        if projection is None:
            self._plane_origin = None
            return
        low, high, centre = projection
        target = low + self.section.fraction * (high - low)
        distance = sum(centre[i] * self.section.normal[i] for i in range(3))
        delta = target - distance
        if abs(delta) <= max(abs(target), abs(distance), 1.0) * 1e-14:
            self._plane_origin = centre
        else:
            self._plane_origin = tuple(centre[i] + delta * self.section.normal[i] for i in range(3))

    def configure_section(self, **kwargs):
        """Position inputs use all model bounds, including hidden objects.

        Display and selection changes preserve the existing world origin;
        explicit normal/fraction inputs or reset deliberately reposition it.
        """
        state = replace(self.section, **kwargs)
        self.section = state
        if self._plane_origin is None or "normal" in kwargs or "fraction" in kwargs:
            self._position_from_fraction()
        self._sync_section()
        self._notify_section()

    def disable_section(self):
        self.configure_section(enabled=False)

    def reset_section(self):
        enabled = self.section.enabled
        self.section = SectionState(enabled=enabled)
        self._position_from_fraction()
        self._sync_section()
        self._notify_section()

    def snapshot(self):
        return {"version": 1, "explosion_percent": self.explosion_percent,
                "section": asdict(self.section), "plane_origin": self._plane_origin}

    def restore(self, state):
        if state.get("version") != 1:
            raise ValueError("不支持的显示场景状态版本")
        section = SectionState(**state["section"])
        percent = _fraction(state["explosion_percent"], 100, "爆炸程度")
        origin = _vector(state["plane_origin"], "剖切平面位置") if state.get("plane_origin") is not None else None
        self._remove_section_display()
        self._prepare_explosion()
        self.section = section
        self.explosion_percent = percent if len(self._directions) > 1 else 0.0
        self._plane_origin = origin
        self._apply_explosion()
        if origin is None:
            self._position_from_fraction()
        self._sync_section()
        self._notify_section()

    def visible_point(self, point):
        point = _vector(point, "显示坐标")
        if not self.section.enabled or self._plane_origin is None:
            return True
        sign = -1 if self.section.reversed else 1
        distance = sign * sum((point[i] - self._plane_origin[i]) * self.section.normal[i] for i in range(3))
        return distance >= -max(self._amplitude * 1e-10, 1e-10)

    def _set_clip_equations(self, plane):
        self._clip.SetEquation(plane)
        self._solid_clip.SetEquation(plane)

    def set_live_caps(self, ids):
        ids = frozenset(ids)
        if self._live_caps != ids:
            self._live_caps = ids
            if self._clip is not None:
                self._route_planes()

    def _route_planes(self):
        solids = {body.id for body in self._bodies() if body.kind == 'solid' and (body.valid or body.id in self._live_caps)}
        for body_id, actor in self.viewport.actors.items():
            clip = self._solid_clip if body_id in solids else self._clip
            previous = self._clipped.get(actor)
            if previous is not clip:
                if previous is not None:
                    actor.RemoveClipPlane(previous)
                actor.AddClipPlane(clip)
                self._clipped[actor] = clip

    def _sync_section(self):
        context = self.viewport.context
        if context is None or not self.section.enabled or self._plane_origin is None:
            self._remove_section_display()
            return
        sign = -1 if self.section.reversed else 1
        direction = gp_Dir(*(sign * v for v in self.section.normal))
        plane = gp_Pln(gp_Pnt(*self._plane_origin), direction)
        if self._clip is None:
            self._clip = Graphic3d_ClipPlane(plane)
            self._solid_clip = Graphic3d_ClipPlane(plane)
            self._solid_clip.SetCappingColor(Quantity_Color(0.95, 0.52, 0.14, Quantity_TOC_RGB))
            self._solid_clip.SetCapping(True)
        else:
            self._set_clip_equations(plane)
        self._route_planes()
        if self.display_bbox() is None:
            self._remove_section_helpers()
            return
        display_plane = gp_Pln(gp_Pnt(*self._plane_origin), gp_Dir(*self.section.normal))
        if self.plane_actor is None:
            # AIS_Plane.SetSize/SetColor are unsafe before a linked drawer in
            # the supported OCP build. A finite, nonselectable display face is
            # an independent carrier; it is never added to document geometry.
            self.plane_actor = AIS_Shape(self._plane_shape(display_plane))
            self.plane_actor.SetColor(Quantity_Color(0.20, 0.65, 0.85, Quantity_TOC_RGB))
            self.plane_actor.SetTransparency(0.72)
            context.Display(self.plane_actor, 1, -1, False)
            context.Deactivate(self.plane_actor)
        else:
            context.ResetLocation(self.plane_actor)
            self.plane_actor.SetShape(self._plane_shape(display_plane))
            context.Redisplay(self.plane_actor, False)
        if self.manipulator is None:
            self.manipulator = AIS_Manipulator()
            self.manipulator.SetPart(AIS_MM_Scaling, False)
            self.manipulator.SetPart(AIS_MM_TranslationPlane, False)
            self.manipulator.SetModeActivationOnDetection(True)
            self.manipulator.Attach(self.plane_actor)
            self.plane_actor.SetInfiniteState(True)
            self.manipulator.SetInfiniteState(True)
            self.manipulator.SetZoomPersistence(True)
            self.manipulator.SetSize(110)
        self.manipulator.SetPosition(gp_Ax2(gp_Pnt(*self._plane_origin), gp_Dir(*self.section.normal)))
        if self.section.show_plane:
            context.Display(self.plane_actor, 1, -1, False)
            context.Deactivate(self.plane_actor)
        else:
            context.Erase(self.plane_actor, False)
        if self.section.show_gizmo:
            context.Display(self.manipulator, False)
            self.manipulator.EnableMode(AIS_MM_Translation)
            self.manipulator.EnableMode(AIS_MM_Rotation)
        else:
            context.Deactivate(self.manipulator)
            context.Erase(self.manipulator, False)

    def _plane_shape(self, plane):
        half_size = max(self._amplitude * 0.75, 0.5)
        return BRepBuilderAPI_MakeFace(plane, -half_size, half_size, -half_size, half_size).Shape()

    def _remove_section_helpers(self):
        """Hide controls while retaining the world plane and its native clip."""
        self._dragging = False
        if self.manipulator is not None:
            self.manipulator.Detach()
            self.manipulator = None
        context = self.viewport.context
        if self.plane_actor is not None and context is not None:
            context.Remove(self.plane_actor, False)
        self.plane_actor = None

    def _remove_section_display(self):
        self._live_caps = frozenset()
        self._slider_drag = False
        self._remove_section_helpers()
        for actor, clip in self._clipped.items():
            actor.RemoveClipPlane(clip)
        self._clip = None
        self._solid_clip = None
        self._clipped.clear()

    def _redraw(self):
        if self.viewport.view is not None:
            if not getattr(self.viewport, "batching", False):
                self.viewport.view.Redraw()

    def handle_press(self, x, y):
        if not self._detect_manipulator(x, y):
            return False
        self._drag_origin = self._plane_origin
        self._drag_normal = self.section.normal
        self.manipulator.StartTransform(int(x), int(y), self.viewport.view)
        self._dragging = True
        return True

    def handle_move(self, x, y):
        if not self._dragging:
            return self._detect_manipulator(x, y)
        transform = self.manipulator.Transform(int(x), int(y), self.viewport.view)
        self._plane_origin = gp_Pnt(*self._drag_origin).Transformed(transform).Coord()
        normal = _unit(gp_Dir(*self._drag_normal).Transformed(transform).Coord())
        low, high, _ = self._projection(normal)
        position = sum(normal[i] * self._plane_origin[i] for i in range(3))
        fraction = max(0.0, min(1.0, (position - low) / (high - low))) if high > low else 0.5
        if position < low or position > high:
            # Keep both the native carrier and the clip plane on the slider's
            # supported projection interval, retaining the native drag origin.
            shift = low + fraction * (high - low) - position
            displacement = tuple(shift * component for component in normal)
            self._plane_origin = tuple(self._plane_origin[i] + displacement[i] for i in range(3))
            correction = gp_Trsf()
            correction.SetTranslation(gp_Vec(*displacement))
            self.viewport.context.SetLocation(self.plane_actor, TopLoc_Location(correction.Multiplied(transform)))
            axes = self.manipulator.Position()
            axes.SetLocation(gp_Pnt(*self._plane_origin))
            self.manipulator.SetPosition(axes)
        self.section = replace(self.section, normal=normal, fraction=fraction)
        sign = -1 if self.section.reversed else 1
        self._set_clip_equations(gp_Pln(gp_Pnt(*self._plane_origin), gp_Dir(*(sign * v for v in normal))))
        self._notify_section()
        return True

    def handle_release(self, x, y):
        if not self._dragging:
            return False
        self.handle_move(x, y)
        self.manipulator.StopTransform(True)
        self.manipulator.DeactivateCurrentMode()
        self._dragging = False
        self._sync_section()
        self._notify_section()
        return True

    def _detect_manipulator(self, x, y):
        context, view = self.viewport.context, self.viewport.view
        if (context is None or view is None or self.manipulator is None
                or not self.section.enabled or not self.section.show_gizmo):
            return False
        context.MoveTo(int(x), int(y), view, True)
        return (context.HasDetected() and context.DetectedInteractive() == self.manipulator
                and self.manipulator.HasActiveMode()
                and self.manipulator.ActiveMode() in (AIS_MM_Translation, AIS_MM_Rotation))
