"""Exact B-rep + prepared triangulation transport across the import process.

This private, per-job cache does not sew, merge or reinterpret source shapes.
The manifest is committed last; every binary is hash checked before decoding.
"""
import hashlib
import json
from pathlib import Path
import time

from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRep import BRep_Tool
from OCP.BinTools import BinTools
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape
from ima.cad.step_reader import CadDocument
from ima.cad.topology import BodyGeometry, faces
from ima.cad.selection import closed_solid_status
from ima.cad.cache_identity import expected_face_identities, validate_face_identities, CacheIdentityError
from ima.cad.import_progress import Reporter, ImportProgress
from ima.domain.models import Project
from ima.domain.errors import TaskCancelled
from ima.features.draft import recommend


def prepare_display_cache(document, directory, *, cancel=lambda: False, progress=None):
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    reporter = Reporter(progress, cancel)
    total_faces = sum(b.face_count for b in document.project.bodies) or 1
    done = triangles = 0
    mesh_seconds = direction_seconds = 0.0
    count = len(document.project.bodies)
    for index, body in enumerate(document.project.bodies):
        reporter.emit("mesh", 65 + int(17 * done / total_faces), f"显示准备：网格化 {body.name}", done, total_faces)
        geometry = document.geometries[body.id]
        start = time.perf_counter()
        mesh = BRepMesh_IncrementalMesh(geometry.shape, 0.08, False, 0.25, True)
        if not mesh.IsDone():
            raise ValueError(f"{body.name} 显示网格准备失败，原项目保持不变")
        mesh_seconds += time.perf_counter() - start
        for face in geometry.faces:
            triangulation = BRep_Tool.Triangulation_s(face, TopLoc_Location())
            if triangulation is not None:
                triangles += triangulation.NbTriangles()
        reporter.emit("directions", 65 + int(17 * done / total_faces), f"显示准备：计算 {body.name} 的出模轴候选", index, count)
        start = time.perf_counter()
        candidates = recommend(body, geometry, remesh=False)
        for candidate in candidates:
            candidate.update(mesh_linear_deflection_mm=0.08, mesh_angular_deflection_rad=0.25)
            candidate["reason"] += " 使用显示预网格（线性偏差0.08 mm、角偏差0.25 rad）近似投影；不是精确轮廓面积。"
        document.draft_candidates[body.id] = candidates
        direction_seconds += time.perf_counter() - start
        done += body.face_count
    document.timings.update(mesh_s=mesh_seconds, draft_candidates_s=direction_seconds, triangles=triangles)
    items = []
    start = time.perf_counter()
    for index, body in enumerate(document.project.bodies):
        reporter.emit("cache", 82 + int(6 * index / max(1, count)), "显示准备：封装精确几何与网格", index, count)
        name = f"body-{index:05}.bin"
        target = root / name
        if not BinTools.Write_s(document.geometries[body.id].shape, str(target)):
            raise ValueError("写入显示缓存失败")
        geometry = document.geometries[body.id]
        identities = expected_face_identities(geometry, body.bbox, target, source_valid=body.valid)
        # Worker CAD values are independent of editable Project scalar fields.
        # Old format-3 manifests may omit this optional acceleration metadata.
        exact_volume = geometry.exact_volume() if closed_solid_status(body, geometry)[0] else None
        statistics = {"area_mm2": geometry.exact_area(),
                      "volume_mm3": exact_volume if exact_volume is not None and exact_volume > 0 else None}
        items.append({"body_id": body.id, "file": name, "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                      "face_identities": identities, "exact_properties": statistics})
    document.timings["cache_write_s"] = time.perf_counter() - start
    data = {"format": "ima-display-cache-3", "project": document.project.to_dict(), "items": items, "timings": document.timings, "draft_candidates": document.draft_candidates}
    temporary = root / "manifest.tmp"
    temporary.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    target = root / "manifest.json"
    temporary.replace(target)
    reporter.emit("cache", 88, "显示网格与精确几何已就绪", count, count)
    return target


def load_display_cache(path, *, cancel=lambda: False, progress=None):
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != "ima-display-cache-3":
        raise ValueError("显示缓存版本错误")
    project = Project.from_dict(data["project"])
    geometries = {}
    items = data["items"]
    if len(items) != len(project.bodies):
        raise ValueError("显示缓存对象数量不匹配")
    start = time.perf_counter()
    maximum = 0.0
    for index, (item, body) in enumerate(zip(items, project.bodies)):
        if cancel():
            raise TaskCancelled("导入已取消")
        if item["body_id"] != body.id or item["file"] != f"body-{index:05}.bin":
            raise ValueError("显示缓存引用或路径无效")
        source = path.parent / item["file"]
        if hashlib.sha256(source.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("显示缓存校验失败")
        native_start = time.perf_counter()
        shape = TopoDS_Shape()
        if not BinTools.Read_s(shape, str(source)) or shape.IsNull():
            raise ValueError("读取显示缓存失败")
        part_faces = faces(shape)
        maximum = max(maximum, time.perf_counter() - native_start)
        if len(part_faces) != body.face_count:
            raise ValueError("显示缓存面引用失效")
        geometry = BodyGeometry(shape, part_faces)
        try:
            validate_face_identities(geometry, item["face_identities"])
        except CacheIdentityError as error:
            raise ValueError(f"显示缓存对象 {index + 1} / {error}") from error
        if "exact_properties" in item:
            statistics = item["exact_properties"]
            if not isinstance(statistics, dict) or set(statistics) != {"area_mm2", "volume_mm3"}:
                raise ValueError("显示缓存原始 CAD 属性统计字段无效")
            # Never seed before strict native identity validation. The method
            # also checks numeric type, finite range and positive volume.
            geometry.seed_exact_properties(**statistics)
        geometries[body.id] = geometry
        if progress:
            progress(ImportProgress("load_cache", 88 + int(3 * (index + 1) / len(items)), "显示准备：载入网格与面引用", index + 1, len(items)))
    timings = data["timings"]
    timings.update(cache_read_s=time.perf_counter() - start, max_body_cache_read_s=maximum)
    return CadDocument(project, geometries, None, timings, data["draft_candidates"])
