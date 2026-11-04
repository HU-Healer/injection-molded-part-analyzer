"""CAD properties for picks, objects and all original assembly instances."""
from __future__ import annotations

import math

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Line, GeomAbs_Circle, GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Sphere, GeomAbs_Cone
from OCP.TopAbs import TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS

from ima.cad.selection import GeometryPick, resolve_pick, point_for_pick, closed_solid_status, _body_geometry, _unique_shapes
from ima.cad.topology import bounds


def _topology(shape):
    return {name: len(_unique_shapes(shape, kind)) for name, kind in
            (("vertices", TopAbs_VERTEX), ("edges", TopAbs_EDGE), ("faces", TopAbs_FACE))}


def _mesh(shape):
    result = {"nodes": 0, "triangles": 0, "faces_with_mesh": 0, "unmeshed_faces": 0}
    for shape_face in _unique_shapes(shape, TopAbs_FACE):
        mesh = BRep_Tool.Triangulation_s(TopoDS.Face_s(shape_face), TopLoc_Location())
        if mesh is None:
            result["unmeshed_faces"] += 1
        else:
            result["nodes"] += mesh.NbNodes()
            result["triangles"] += mesh.NbTriangles()
            result["faces_with_mesh"] += 1
    return result


def _volume(body, geometry):
    valid, reason = closed_solid_status(body, geometry)
    if not valid:
        return None, reason
    value = geometry.exact_volume()
    if not math.isfinite(value) or value <= 1e-15:
        return None, "封闭实体体积退化或不是有限值"
    return value, "有效封闭 CAD 实体材料体积，扣除内部空腔"


def _mass(body, volume_mm3):
    if volume_mm3 is None:
        return None, "没有有效封闭实体体积，无法计算质量"
    material = body.settings.material
    density = material.get("density_g_cm3")
    if type(density) not in (int, float):
        return None, "材料缺少明确、有限且大于零的 density_g_cm3 密度"
    try:
        density = float(density)
    except OverflowError:
        return None, "材料 density_g_cm3 密度超出有限数值范围"
    if not math.isfinite(density) or density <= 0:
        return None, "材料缺少明确、有限且大于零的 density_g_cm3 密度"
    source = material.get("density_source")
    if not isinstance(source, str) or not source.strip():
        return None, "材料密度缺少非空 density_source 来源"
    value = volume_mm3 * density / 1000
    if not math.isfinite(value):
        return None, "密度与体积计算得到非有限质量"
    return value, f"质量 = 体积(mm³) × 密度(g/cm³) ÷ 1000；密度来源：{source.strip()}"


def _pick_details(document, pick, shape):
    _, geometry = _body_geometry(document, pick.body_id)
    details = {"body_id": pick.body_id, "kind": pick.kind, "index": pick.index}
    if pick.point is not None or pick.kind == "vertex":
        details["point_mm"] = list(point_for_pick(document, pick))
    if pick.kind == "edge":
        edge = TopoDS.Edge_s(shape)
        details["length_mm"] = geometry.exact_length(edge)
        if BRep_Tool.Degenerated_s(edge):
            details.update(curve_type="退化边", length_reason="此 CAD 拓扑边在三维中退化为点，长度为 0；普通边长与方向测量不适用")
            return details
        curve = BRepAdaptor_Curve(edge)
        details["curve_type"] = "直线" if curve.GetType() == GeomAbs_Line else "圆弧" if curve.GetType() == GeomAbs_Circle else "其他 CAD 曲线"
        if curve.GetType() == GeomAbs_Line:
            details["direction"] = list(curve.Line().Direction().Coord())
        elif curve.GetType() == GeomAbs_Circle:
            details.update(radius_mm=curve.Circle().Radius(), diameter_mm=2 * curve.Circle().Radius(),
                           center_mm=list(curve.Circle().Location().Coord()))
    if pick.kind == "face":
        surface = BRepAdaptor_Surface(TopoDS.Face_s(shape), True)
        kind = surface.GetType()
        details["surface_type"] = "其他 CAD 曲面"
        details["area_mm2"] = geometry.exact_area(shape)
        if kind == GeomAbs_Plane:
            details.update(surface_type="平面", normal=list(surface.Plane().Axis().Direction().Coord()))
        elif kind == GeomAbs_Cylinder:
            cylinder = surface.Cylinder()
            details.update(surface_type="圆柱面", radius_mm=cylinder.Radius(), diameter_mm=2 * cylinder.Radius(),
                           axis=list(cylinder.Axis().Direction().Coord()), axis_origin_mm=list(cylinder.Location().Coord()))
        elif kind == GeomAbs_Sphere:
            sphere = surface.Sphere()
            details.update(surface_type="球面", radius_mm=sphere.Radius(), diameter_mm=2 * sphere.Radius(),
                           center_mm=list(sphere.Location().Coord()))
        elif kind == GeomAbs_Cone:
            details.update(surface_type="圆锥面", semi_angle_deg=math.degrees(surface.Cone().SemiAngle()))
    return details


def properties(document, body_id=None, pick=None) -> dict:
    """Return original-space statistics, including hidden/excluded objects.

    Overall area and volume are per-instance sums, not Boolean union values.
    Incomplete/invalid volumes and absent sourced densities remain unknown.
    Mesh node counts sum face meshes, so shared boundary nodes can repeat.
    """
    if pick is not None:
        if not isinstance(pick, GeometryPick):
            raise ValueError("需要有效的 CAD 几何选择")
        if body_id is not None and body_id != pick.body_id:
            raise ValueError("对象与几何选择所属对象不一致")
        body_id = pick.body_id
    bodies = document.project.bodies if body_id is None else [_body_geometry(document, body_id)[0]]
    body_shapes = [(body, _body_geometry(document, body.id)[1]) for body in bodies]
    whole_object = pick is None or pick.kind == "body"
    selected_shape = resolve_pick(document, pick) if pick is not None else None
    shapes = [selected_shape] if selected_shape is not None else [geometry.shape for _, geometry in body_shapes]
    boxes = ([geometry.exact_bounds() for _, geometry in body_shapes]
             if whole_object else [bounds(shape) for shape in shapes])
    box = ([min(item[axis] for item in boxes) for axis in range(3)]
           + [max(item[axis] for item in boxes) for axis in range(3, 6)]) if boxes else None
    topology = {key: 0 for key in ("vertices", "edges", "faces")}
    mesh = {key: 0 for key in ("nodes", "triangles", "faces_with_mesh", "unmeshed_faces")}
    for shape in shapes:
        for key, value in _topology(shape).items():
            topology[key] += value
        for key, value in _mesh(shape).items():
            mesh[key] += value
    volumes = [_volume(body, geometry) for body, geometry in body_shapes] if whole_object else []
    masses = [_mass(body, value) for (body, _), (value, _) in zip(body_shapes, volumes)]
    known_volume = sum(value for value, _ in volumes if value is not None)
    complete_volume = bool(volumes) and all(value is not None for value, _ in volumes)
    complete_mass = complete_volume and all(value is not None for value, _ in masses)
    volume_mm3 = known_volume if complete_volume else None
    mass_g = sum(value for value, _ in masses) if complete_mass else None
    if not whole_object:
        volume_reason = "点、边或单张面不是封闭实体，体积不适用"
        mass_reason = "所选几何没有封闭体积，质量不适用"
    elif not volumes:
        volume_reason, mass_reason = "没有对象，完整体积未知", "没有对象，质量未知"
    else:
        volume_reason = ("全部对象的有效封闭材料体积逐对象求和；重叠对象仍分别计入，非布尔并集"
                         if complete_volume else "存在开放曲面或无效对象，整体完整体积未知：" + "；".join(reason for value, reason in volumes if value is None))
        mass_reason = ("各对象质量按明确且有来源的材料密度计算后求和"
                       if complete_mass and body_id is None else "；".join(reason for _, reason in masses))
    details = {
        "coordinates": "原装配坐标；不应用显示爆炸、隐藏或分析参与设置",
        "statistics": "统计全部所选范围对象；面积和体积按对象求和，非布尔并集",
        "topology_counting": "各对象内唯一拓扑计数；整体按装配对象实例求和",
        "mesh_counting": "逐面统计现有网格；共边节点可重复，不是焊接后的唯一顶点数；未生成网格的面不计节点/三角形",
        "known_valid_volume_mm3": known_volume,
        "known_volume_note": "仅是有效封闭对象的已知部分，不能代替混合对象的整体完整体积",
        "geometry_version": document.project.geometry_version,
    }
    if pick is not None:
        details.update(_pick_details(document, pick, selected_shape))
    if body_id is not None:
        body = bodies[0]
        details.update(name=body.name, instance_path=body.instance_path, body_kind=body.kind,
                       valid=body.valid, visible=body.visible, included=body.included,
                       material=dict(body.settings.material))
    title = "整体装配属性（全部对象）" if body_id is None else bodies[0].name
    if pick is not None and pick.kind != "body":
        title += f" · {pick.kind} {pick.index}"
    area_mm2 = (sum(geometry.exact_area() for _, geometry in body_shapes) if whole_object else
                body_shapes[0][1].exact_area(selected_shape) if pick.kind == "face" else None)
    return {
        "title": title,
        "scope": "all" if body_id is None else pick.kind if pick is not None else "body",
        "units": {"length": "mm", "area": "mm²", "volume": "mm³", "mass": "g", "angle": "deg"},
        "source_units": list(document.project.source_units),
        "bbox_mm": box,
        "dimensions_mm": [box[i + 3] - box[i] for i in range(3)] if box else None,
        "area_mm2": area_mm2,
        "volume_mm3": volume_mm3,
        "volume_reason": volume_reason,
        "mass_g": mass_g,
        "mass_reason": mass_reason,
        "objects": {"total": len(bodies), "solids": sum(body.kind == "solid" for body in bodies),
                    "surfaces": sum(body.kind != "solid" for body in bodies),
                    "valid": sum(body.valid for body in bodies), "invalid": sum(not body.valid for body in bodies),
                    "visible": sum(body.visible for body in bodies), "included": sum(body.included for body in bodies)},
        "topology": topology,
        "mesh": mesh,
        "details": details,
    }
