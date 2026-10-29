from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path

from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString, TCollection_AsciiString
from OCP.TColStd import TColStd_SequenceOfAsciiString
from OCP.TDF import TDF_LabelSequence, TDF_Label, TDF_Tool
from OCP.TDataStd import TDataStd_Name
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ColorGen, XCAFDoc_ColorSurf
from OCP.TopLoc import TopLoc_Location
from OCP.TopAbs import TopAbs_SOLID, TopAbs_SHELL, TopAbs_FACE
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.Quantity import Quantity_Color

from ima.domain.models import Project, Body
from ima.cad.topology import BodyGeometry, explore, faces, bounds, area, volume, face_fingerprints
from ima.domain.units import length_mm, LENGTH_FACTORS


class ImportFailure(ValueError):
    pass


class UnknownUnits(ImportFailure):
    pass


@dataclass
class CadDocument:
    project: Project
    geometries: dict[str, BodyGeometry]
    xde: object = None


def _entry(label):
    text = TCollection_AsciiString()
    TDF_Tool.Entry_s(label, text)
    return text.ToCString()


def _name(label, fallback):
    attr = TDataStd_Name()
    if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
        return attr.Get().ToExtString() or fallback
    return fallback


def read_step(path, unit_override: str | None = None) -> CadDocument:
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        raise ImportFailure("STEP 文件不存在或为空")
    if path.stat().st_size > 512 * 1024 * 1024:
        raise ImportFailure("首版限制单文件 512 MB；请拆分后导入")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(True)
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise ImportFailure("无法解析 STEP：请检查文件格式、完整性或重新从 CAD 导出")
    lengths, angles, solids = (TColStd_SequenceOfAsciiString() for _ in range(3))
    reader.Reader().FileUnits(lengths, angles, solids)
    units = [lengths.Value(i).ToCString().strip() for i in range(1, lengths.Length() + 1)]
    if not units or any(not unit or unit.lower() not in LENGTH_FACTORS for unit in units):
        raise UnknownUnits("源 STEP 缺少或包含不支持的长度单位。首版拒绝推断；请在 CAD 中明确单位并重新导出。人工覆盖仅支持已有明确源单位的修正。")
    # OCCT reads each representation's source unit and normalizes to millimetres.
    reader.Reader().SetSystemLengthUnit(1.0)
    doc = TDocStd_Document(TCollection_ExtendedString("BinXCAF"))
    if not reader.Transfer(doc):
        raise ImportFailure("STEP 形状转换失败：未得到有效几何")
    shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    color_tool = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    roots = TDF_LabelSequence()
    shape_tool.GetFreeShapes(roots)
    project = Project(source_name=path.name, source_path=str(path.resolve()), source_sha256=digest, source_units=units or [f"人工指定：{unit_override}"], unit_override=unit_override)
    import OCP
    project.geometry_version = f"cadquery-ocp:{OCP.__version__}/ima-cad:1.1"
    unit_scale = 1.0
    if unit_override:
        if len(units) > 1:
            raise ImportFailure("混合源单位 STEP 不允许全局单位覆盖，请从 CAD 重新导出明确单位")
        original_factor = length_mm(1, units[0]) if units else 1.0
        unit_scale = length_mm(1, unit_override) / original_factor
        project.diagnostics.append(f"人工单位修正：{units or ['未声明']} → {unit_override}；对归一化几何实际缩放 ×{unit_scale:g}")
    geometries = {}

    def visit(label, parent_location, instance_path, names):
        key = _entry(label)
        location = parent_location.Multiplied(shape_tool.GetLocation_s(label))
        definition = label
        if shape_tool.IsReference_s(label):
            definition = TDF_Label()
            shape_tool.GetReferredShape_s(label, definition)
        definition_name = _name(definition, f"对象 {len(project.bodies) + 1}")
        instance_name = _name(label, definition_name)
        # STEP assembly usage identifiers are often just 1, 2, ...; prefer the
        # product name in that case while retaining the unique instance path ID.
        name = definition_name if instance_name.isdigit() else instance_name
        path_parts = instance_path + [key]
        name_parts = names + [name]
        if shape_tool.IsAssembly_s(definition):
            children = TDF_LabelSequence()
            shape_tool.GetComponents_s(definition, children)
            for i in range(1, children.Length() + 1):
                visit(children.Value(i), location, path_parts, name_parts)
            return
        shape = shape_tool.GetShape_s(definition)
        if shape.IsNull():
            project.diagnostics.append(f"{name} 无有效形状")
            return
        shape = shape.Located(location)
        solids_found = explore(shape, TopAbs_SOLID)
        parts = [(s, "solid") for s in solids_found]
        # Only shells/faces outside solids are separate reference geometry.
        parts += [(s, "surface") for s in _outside(shape, TopAbs_SHELL, TopAbs_SOLID)]
        parts += [(s, "surface") for s in _outside(shape, TopAbs_FACE, TopAbs_SHELL)]
        color = Quantity_Color()
        rgb = [0.58, 0.68, 0.75]
        for color_label in (label, definition):
            if color_tool.GetColor_s(color_label, XCAFDoc_ColorGen, color) or color_tool.GetColor_s(color_label, XCAFDoc_ColorSurf, color):
                rgb = [color.Red(), color.Green(), color.Blue()]
                break
        for index, (part, kind) in enumerate(parts, 1):
            if abs(unit_scale - 1.0) > 1e-12:
                from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
                from OCP.gp import gp_Trsf, gp_Pnt
                scaling = gp_Trsf()
                scaling.SetScale(gp_Pnt(0, 0, 0), unit_scale)
                part = BRepBuilderAPI_Transform(part, scaling, True).Shape()
            body_id = "/".join(path_parts) + f"/{kind}:{index}"
            part_faces = faces(part)
            valid = BRepCheck_Analyzer(part).IsValid()
            body = Body(id=body_id, name=name if len(parts) == 1 else f"{name} · {index}", kind=kind, definition_id=_entry(definition) + f"/{kind}:{index}", instance_path=" / ".join(name_parts), color=rgb[:], included=kind == "solid", valid=valid, bbox=bounds(part), area_mm2=area(part), volume_mm3=volume(part) if kind == "solid" and valid else None, face_count=len(part_faces))
            geometries[body_id] = BodyGeometry(part, part_faces)
            body.face_fingerprints = face_fingerprints(geometries[body_id])
            project.bodies.append(body)
            if not valid:
                project.diagnostics.append(f"{body.name} 的 B-rep 无效；禁止物理壁厚和工程通过结论")

    def _outside(shape, kind, avoid):
        from OCP.TopExp import TopExp_Explorer
        exp = TopExp_Explorer(shape, kind, avoid)
        result = []
        while exp.More():
            result.append(exp.Current())
            exp.Next()
        return result

    for i in range(1, roots.Length() + 1):
        visit(roots.Value(i), TopLoc_Location(), [], [])
    if not project.bodies:
        raise ImportFailure("STEP 不包含可显示的实体或曲面")
    if any(b.kind != "solid" for b in project.bodies):
        project.diagnostics.append("开放壳/曲面只显示和测距，不自动具有物理壁厚")
    project.diagnostics.append("尺寸基准：世界坐标 AABB；内部单位 mm / N / MPa。名称来自 STEP/XDE，缺失时自动编号。")
    return CadDocument(project, geometries, doc)
