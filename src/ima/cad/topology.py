from dataclasses import dataclass
from typing import Any
import hashlib
import io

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


@dataclass
class BodyGeometry:
    shape: Any
    faces: list

    def face(self, face_id: int):
        if not isinstance(face_id, int) or not 1 <= face_id <= len(self.faces):
            raise ValueError("面引用已失效，请重新选择")
        return self.faces[face_id - 1]


def face_info(geometry: BodyGeometry, face_id: int) -> dict:
    face = geometry.face(face_id)
    surf = BRepAdaptor_Surface(face, True)
    info = {"id": face_id, "area_mm2": area(face), "bbox": bounds(face), "type": "自由曲面"}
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


def face_fingerprints(geometry: BodyGeometry) -> list[str]:
    """Hash ordered exact faces without display triangulation, for validation.

    Requires the same source hash and parser version; no automatic remapping.
    Geometry, trimming edges, locations and orientation enter the B-rep stream.
    """
    from OCP.BRepTools import BRepTools
    from OCP.TopTools import TopTools_FormatVersion_VERSION_3
    result = []
    for face in geometry.faces:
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
