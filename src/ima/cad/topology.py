from dataclasses import dataclass, field
from typing import Any
import hashlib
import io
import math
from threading import RLock
from functools import wraps

from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Cone
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.GCPnts import GCPnts_AbscissaPoint


def explore(shape, kind):
    exp = TopExp_Explorer(shape, kind)
    result = []
    while exp.More():
        result.append(exp.Current())
        exp.Next()
    return result


def faces(shape):
    return [TopoDS.Face_s(s) for s in explore(shape, TopAbs_FACE)]


def bounds(shape) -> list[float]:
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    return list(box.Get())


def area(shape):
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, props)
    return props.Mass()


def volume(shape):
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return props.Mass()


def center(shape):
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, props)
    return props.CentreOfMass()


class EdgeKey:
    """Topology identity ignores orientation, but includes instance location."""
    __slots__ = ('edge',)

    def __init__(self, edge):
        self.edge = edge

    def __hash__(self):
        return hash(self.edge)

    def __eq__(self, other):
        return isinstance(other, EdgeKey) and self.edge.IsSame(other.edge)


def _locked(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return guarded


@dataclass
class BodyGeometry:
    shape: Any
    faces: list
    _step_digest: str | None = field(default=None, init=False, repr=False, compare=False)
    _exact_root: Any = field(default=None, init=False, repr=False, compare=False)
    _exact_cache: list = field(default_factory=list, init=False, repr=False, compare=False)
    _lock: Any = field(default_factory=RLock, init=False, repr=False, compare=False)

    def detached(self):
        """Copy geometry before dispatch, preserving the document's face IDs."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
        operation = BRepBuilderAPI_Copy(self.shape, True, True)
        copied = [TopoDS.Face_s(operation.ModifiedShape(face).Oriented(face.Orientation()))
                  for face in self.faces]
        result = BodyGeometry(operation.Shape(), copied)
        result._step_digest = self._step_digest
        return result

    @_locked
    def invalidate_exact_properties(self):
        """Call after an in-place edit to shared native topology/geometry.

        Normal imports treat the B-rep as immutable; display triangulation may
        change freely. Replacing/moving/reversing the root invalidates itself.
        These runtime fields never enter Project serialization or face hashes.
        """
        self._step_digest = None
        self._exact_root = None
        self._exact_cache.clear()

    @_locked
    def _values_for(self, shape):
        if self._exact_root is None or not self._exact_root.IsEqual(self.shape):
            self._exact_root = self.shape.Located(self.shape.Location())
            self._exact_cache.clear()
        for key, values in self._exact_cache:
            # IsEqual includes native TShape, Location and Orientation. A
            # separate shallow wrapper also catches in-place root Move/Reverse.
            if key.IsEqual(shape):
                return values
        values = {}
        self._exact_cache.append((shape.Located(shape.Location()), values))
        return values

    @_locked
    def seed_exact_properties(self, *, area_mm2, volume_mm3=None):
        """Seed only from source CAD integration or a validated worker cache.

        Never infer these numbers from editable Project/Body JSON fields.
        Material-domain validity is deliberately not cached with the numbers.
        """
        def checked(value, label, positive=False):
            if type(value) not in (int, float):
                raise ValueError(f"原始 CAD 属性统计{label}必须为有限数值")
            try:
                value = float(value)
            except OverflowError:
                raise ValueError(f"原始 CAD 属性统计{label}超出有限数值范围") from None
            if not math.isfinite(value) or (value <= 0 if positive else value < 0):
                raise ValueError(f"原始 CAD 属性统计{label}不在有效范围")
            return value
        exact_area = checked(area_mm2, "面积")
        exact_volume = checked(volume_mm3, "体积", True) if volume_mm3 is not None else None
        values = self._values_for(self.shape)
        values["area"] = exact_area
        if exact_volume is not None:
            values["volume"] = exact_volume

    @_locked
    def seed_exact_bounds(self, values):
        """Seed native decoded bounds only after strict transport validation.

        Project/Body bbox fields are editable and are not a trusted source.
        A copied tuple shares the same root epoch as the exact integrals.
        """
        if not isinstance(values, (list, tuple)) or len(values) != 6:
            raise ValueError("原始 CAD 包围盒必须包含六个有限数值")
        if any(type(value) not in (int, float) for value in values):
            raise ValueError("原始 CAD 包围盒必须为有限数值")
        try:
            checked = tuple(float(value) for value in values)
        except OverflowError:
            raise ValueError("原始 CAD 包围盒超出有限数值范围") from None
        if (not all(math.isfinite(value) for value in checked)
                or any(checked[index] > checked[index + 3] for index in range(3))):
            raise ValueError("原始 CAD 包围盒不是有效的有限有序范围")
        self._values_for(self.shape)["bounds"] = checked

    @_locked
    def exact_bounds(self):
        values = self._values_for(self.shape)
        if "bounds" not in values:
            self.seed_exact_bounds(bounds(self.shape))
        return values["bounds"]

    @_locked
    def exact_area(self, shape=None):
        shape = self.shape if shape is None else shape
        values = self._values_for(shape)
        if "area" not in values:
            value = area(shape)
            if not math.isfinite(value) or value < 0:
                raise ValueError("原始 CAD 面积不是有效有限数值")
            values["area"] = value
        return values["area"]

    @_locked
    def exact_volume(self):
        values = self._values_for(self.shape)
        if "volume" not in values:
            # Signed native volume; the material-domain gate must reject an
            # inside-out solid rather than concealing it with abs().
            value = volume(self.shape)
            if not math.isfinite(value):
                raise ValueError("原始 CAD 体积不是有限数值")
            values["volume"] = value
        return values["volume"]

    @_locked
    def exact_length(self, edge):
        values = self._values_for(edge)
        if "length" not in values:
            value = (0.0 if BRep_Tool.Degenerated_s(edge) else
                     GCPnts_AbscissaPoint.Length_s(BRepAdaptor_Curve(edge), 1e-8))
            if not math.isfinite(value) or value < 0:
                raise ValueError("原始 CAD 边长不是有效有限数值")
            values["length"] = value
        return values["length"]

    def face(self, face_id: int):
        if not isinstance(face_id, int) or not 1 <= face_id <= len(self.faces):
            raise ValueError("面引用已失效，请重新选择")
        return self.faces[face_id - 1]


def face_info(geometry: BodyGeometry, face_id: int) -> dict:
    face = geometry.face(face_id)
    surf = BRepAdaptor_Surface(face, True)
    info = {"id": face_id, "area_mm2": geometry.exact_area(face), "bbox": bounds(face), "type": "自由曲面"}
    if surf.GetType() == GeomAbs_Plane:
        info["type"] = "平面 Plane"
        info["normal"] = list(surf.Plane().Axis().Direction().Coord())
    elif surf.GetType() == GeomAbs_Cylinder:
        cyl = surf.Cylinder()
        info.update(type="圆柱面 Cylinder", diameter_mm=2 * cyl.Radius(), axis=list(cyl.Axis().Direction().Coord()), axis_origin=list(cyl.Location().Coord()))
    elif surf.GetType() == GeomAbs_Cone:
        info["type"] = "圆锥面 Cone"
        info["semi_angle_rad"] = surf.Cone().SemiAngle()
    return info


def face_fingerprints(geometry: BodyGeometry, *, start=0, stop=None) -> list[str]:
    """Hash ordered exact faces without display triangulation, for validation.

    Requires the same source hash and parser version; no automatic remapping.
    Geometry, trimming edges, locations and orientation enter the B-rep stream.
    """
    from OCP.BRepTools import BRepTools
    from OCP.TopTools import TopTools_FormatVersion_VERSION_3
    result = []
    for face in geometry.faces[start:stop]:
        stream = io.BytesIO()
        BRepTools.Write_s(face, stream, False, False, TopTools_FormatVersion_VERSION_3)
        result.append(hashlib.sha256(stream.getvalue()).hexdigest())
    return result


def face_distance(geometry: BodyGeometry, first: int, second: int) -> dict:
    tool = BRepExtrema_DistShapeShape(geometry.face(first), geometry.face(second))
    tool.Perform()
    if not tool.IsDone() or not tool.NbSolution():
        raise ValueError("无法计算所选面的最短距离")
    return {"distance_mm": tool.Value(), "start": list(tool.PointOnShape1(1).Coord()), "end": list(tool.PointOnShape2(1).Coord()), "definition": "两张 CAD 面的最短距离；不是自动壁厚"}
