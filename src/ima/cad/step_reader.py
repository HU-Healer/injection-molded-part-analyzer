from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import time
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
from ima.cad.import_progress import Reporter


class ImportFailure(ValueError):
    pass


class UnknownUnits(ImportFailure):
    pass


def geometry_version():
    import OCP
    return f"cadquery-ocp:{OCP.__version__}/ima-cad:1.1"


@dataclass
class CadDocument:
    project: Project
    geometries: dict[str, BodyGeometry]
    xde: object = None
    timings: dict = field(default_factory=dict)
    draft_candidates: dict[str, list[dict]] = field(default_factory=dict)
    preview_only: bool = False
    # Session ownership only. Project remains the serialization boundary.
    _runtime_cache_owner: object = field(default=None, init=False, repr=False, compare=False)
    _runtime_measurement_process: object = field(default=None, init=False, repr=False, compare=False)
    _runtime_manifest_path: Path | None = field(default=None, init=False, repr=False, compare=False)
    _runtime_manifest_sha256: str | None = field(default=None, init=False, repr=False, compare=False)
    _measurement_manifest: tuple[Path, str] | None = field(default=None, init=False, repr=False, compare=False)


def _entry(label):
    text = TCollection_AsciiString()
    TDF_Tool.Entry_s(label, text)
    return text.ToCString()


def _name(label, fallback):
    attr = TDataStd_Name()
    if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
        return attr.Get().ToExtString() or fallback
    return fallback


def read_step(path, unit_override: str | None = None, *, cancel=lambda: False, progress=None, preview=False) -> CadDocument:
    reporter = Reporter(progress, cancel)
    reporter.emit("read", 0, "检查文件并读取源数据")
    started = time.perf_counter()
    timings = {"properties_s": 0.0, "fingerprints_s": 0.0, "enumeration_s": 0.0}
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        raise ImportFailure("STEP 文件不存在或为空")
    if path.stat().st_size > 512 * 1024 * 1024:
        raise ImportFailure("首版限制单文件 512 MB；请拆分后导入")
    hasher = hashlib.sha256()
    total_bytes = path.stat().st_size
    done_bytes = 0
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            hasher.update(block)
            done_bytes += len(block)
            reporter.emit("read", int(5 * done_bytes / total_bytes), "读取源文件与校验", done_bytes, total_bytes)
    digest = hasher.hexdigest()
    timings["source_read_s"] = time.perf_counter() - started
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(True)
    reporter.emit("read", 8, "读取 STEP / 校验单位（原生阶段）")
    native_start = time.perf_counter()
    read_status = reader.ReadFile(str(path))
    timings["read_file_s"] = time.perf_counter() - native_start
    if read_status != IFSelect_RetDone:
        raise ImportFailure("无法解析 STEP：请检查文件格式、完整性或重新从 CAD 导出")
    lengths, angles, solids = (TColStd_SequenceOfAsciiString() for _ in range(3))
    reader.Reader().FileUnits(lengths, angles, solids)
    units = [lengths.Value(i).ToCString().strip() for i in range(1, lengths.Length() + 1)]
    if not units or any(not unit or unit.lower() not in LENGTH_FACTORS for unit in units):
        raise UnknownUnits("源 STEP 缺少或包含不支持的长度单位。首版拒绝推断；请在 CAD 中明确单位并重新导出。人工覆盖仅支持已有明确源单位的修正。")
    # OCCT reads each representation's source unit and normalizes to millimetres.
    reader.Reader().SetSystemLengthUnit(1.0)
    doc = TDocStd_Document(TCollection_ExtendedString("BinXCAF"))
    reporter.emit("transfer", 20, "STEP 几何转换（原生阶段）")
    native_start = time.perf_counter()
    transferred = reader.Transfer(doc)
    timings["transfer_s"] = time.perf_counter() - native_start
    if not transferred:
        raise ImportFailure("STEP 形状转换失败：未得到有效几何")
    shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    color_tool = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    roots = TDF_LabelSequence()
    shape_tool.GetFreeShapes(roots)
    project = Project(source_name=path.name, source_path=str(path.resolve()), source_sha256=digest, source_units=units or [f"人工指定：{unit_override}"], unit_override=unit_override)
    project.geometry_version = geometry_version()
    unit_scale = 1.0
    if unit_override:
        if len(units) > 1:
            raise ImportFailure("混合源单位 STEP 不允许全局单位覆盖，请从 CAD 重新导出明确单位")
        original_factor = length_mm(1, units[0]) if units else 1.0
        unit_scale = length_mm(1, unit_override) / original_factor
        project.diagnostics.append(f"人工单位修正：{units or ['未声明']} → {unit_override}；对归一化几何实际缩放 ×{unit_scale:g}")
    geometries = {}
    reporter.emit("properties", 45, "识别装配、实体/曲面并准备属性")

    def visit(label, parent_location, instance_path, names):
        enumerate_start = time.perf_counter()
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
            timings["enumeration_s"] += time.perf_counter() - enumerate_start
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
        timings["enumeration_s"] += time.perf_counter() - enumerate_start
        for index, (part, kind) in enumerate(parts, 1):
            reporter.emit("properties", 45, f"准备对象属性：{name}；已完成 {len(project.bodies)} 个对象", len(project.bodies))
            property_start = time.perf_counter()
            if abs(unit_scale - 1.0) > 1e-12:
                from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
                from OCP.gp import gp_Trsf, gp_Pnt
                scaling = gp_Trsf()
                scaling.SetScale(gp_Pnt(0, 0, 0), unit_scale)
                part = BRepBuilderAPI_Transform(part, scaling, True).Shape()
            body_id = "/".join(path_parts) + f"/{kind}:{index}"
            part_faces = faces(part)
            valid = BRepCheck_Analyzer(part).IsValid()
            if not preview:
                # Meshing and property queries can change OCCT serialization flags.
                from ima.cad.measurement_source import root_digest
                original_digest = root_digest(part)
            source_area = None if preview else area(part)
            source_volume = volume(part) if not preview and kind == "solid" and valid else None
            bounds_start = time.perf_counter()
            source_bounds = [] if preview else bounds(part)
            bounds_seconds = time.perf_counter() - bounds_start
            timings["source_bounds_s"] = timings.get("source_bounds_s", 0.0) + bounds_seconds
            body = Body(id=body_id, name=name if len(parts) == 1 else f"{name} · {index}", kind=kind, definition_id=_entry(definition) + f"/{kind}:{index}", instance_path=" / ".join(name_parts), color=rgb[:], included=kind == "solid", valid=valid, bbox=source_bounds, area_mm2=source_area, volume_mm3=source_volume, face_count=len(part_faces))
            geometries[body_id] = BodyGeometry(part, part_faces)
            if not preview:
                geometries[body_id]._step_digest = original_digest
            if preview:
                project.bodies.append(body)
                timings["properties_s"] += time.perf_counter() - property_start
                continue
            geometries[body_id].seed_exact_bounds(source_bounds)
            geometries[body_id]._values_for(part)["source_bounds_s"] = bounds_seconds
            geometries[body_id].seed_exact_properties(area_mm2=source_area,
                volume_mm3=source_volume if source_volume is not None and source_volume > 0 else None)
            fingerprint_start = time.perf_counter()
            body.face_fingerprints = face_fingerprints(geometries[body_id])
            timings["fingerprints_s"] += time.perf_counter() - fingerprint_start
            project.bodies.append(body)
            timings["properties_s"] += time.perf_counter() - property_start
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
    reporter.emit("properties", 65, f"属性完成：{len(project.bodies)} 个对象，{sum(b.face_count for b in project.bodies)} 张面", len(project.bodies), len(project.bodies))
    timings["reader_total_s"] = time.perf_counter() - started
    return CadDocument(project, geometries, doc, timings, preview_only=preview)
