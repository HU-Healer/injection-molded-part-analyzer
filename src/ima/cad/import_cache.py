"""Exact B-rep + prepared triangulation transport across the import process.

This private, per-job cache does not sew, merge or reinterpret source shapes.
The manifest is committed last; every binary is hash checked before decoding.
"""
import hashlib
import json
import math
from pathlib import Path
import time

from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRep import BRep_Tool
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.TopAbs import TopAbs_SOLID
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
from ima.cad.bounds_process import start_bounds_process

PREVIEW_FORMAT = "ima-step-preview-1"
FULL_FORMAT = "ima-display-cache-3"


def _bbox_binding(item, bounds_mm):
    # Detect damaged or mismatched optional job metadata at the same trust
    # level as the binary's SHA. This is not attacker authentication.
    payload = {"body_id": item["body_id"], "binary_sha256": item["sha256"],
               "face_identities": item["face_identities"], "bounds_mm": bounds_mm}
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def prepare_display_cache(document, directory, *, cancel=lambda: False, progress=None,
                          enable_parallel_bounds=False):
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
        box = Bnd_Box()
        complete_mesh = True
        for face in geometry.faces:
            location = TopLoc_Location()
            triangulation = BRep_Tool.Triangulation_s(face, location)
            if triangulation is not None:
                triangles += triangulation.NbTriangles()
                if document.preview_only and not triangulation.MinMax(box, location.Transformation(), True):
                    complete_mesh = False
            else:
                complete_mesh = False
        if document.preview_only:
            # Fit/rotate using mesh extents. Never seed the exact CAD bounds cache.
            if not complete_mesh or box.IsVoid():
                BRepBndLib.AddOptimal_s(geometry.shape, box, True, False)
            body.bbox = list(box.Get())
            done += body.face_count
            continue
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
    # Children describe the existing inclusive cache_write_s total; callers
    # must not add the prediction children to that total a second time.
    cache_timings = {"cache_write_native_encode_s": 0.0, "cache_write_prediction_s": 0.0,
                     "cache_write_exact_properties_s": 0.0, "cache_write_hash_s": 0.0,
                     "cache_write_bbox_binding_s": 0.0, "cache_write_parallel_bounds_launch_s": 0.0,
                     "cache_parallel_bounds_started": 0, "cache_parallel_bounds_results": 0,
                     "cache_parallel_bounds_fallbacks": 0, "cache_parallel_bounds_wait_s": 0.0}
    start = time.perf_counter()
    for index, body in enumerate(document.project.bodies):
        reporter.emit("cache", 82 + int(6 * index / max(1, count)), "显示准备：封装精确几何与网格", index, count)
        name = f"body-{index:05}.bin"
        target = root / name
        phase_started = time.perf_counter()
        if not BinTools.Write_s(document.geometries[body.id].shape, str(target)):
            raise ValueError("写入显示缓存失败")
        cache_timings["cache_write_native_encode_s"] += time.perf_counter() - phase_started
        geometry = document.geometries[body.id]
        phase_started = time.perf_counter()
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        cache_timings["cache_write_hash_s"] += time.perf_counter() - phase_started
        if document.preview_only:
            items.append({"body_id": body.id, "file": name, "sha256": digest})
            continue
        child = None
        source_bounds_s = geometry._values_for(geometry.shape).get("source_bounds_s", 0.0)
        if (enable_parallel_bounds and type(source_bounds_s) in (int, float)
                and math.isfinite(source_bounds_s) and source_bounds_s > .15):
            if cancel():
                raise TaskCancelled("导入已取消")
            phase_started = time.perf_counter()
            child = start_bounds_process(target, digest, root)
            cache_timings["cache_write_parallel_bounds_launch_s"] += time.perf_counter() - phase_started
            if child is None:
                cache_timings["cache_parallel_bounds_fallbacks"] += 1
        decoded_statistics = {}
        phase_started = time.perf_counter()
        try:
            provider = (lambda snapshot, child=child: child.take(snapshot, cancel=cancel)) if child is not None else None
            identities = expected_face_identities(geometry, body.bbox, target, source_valid=body.valid,
                timings=cache_timings, statistics=decoded_statistics, bounds_provider=provider)
        finally:
            if child is not None:
                child.close()
                for key, value in child.timings.items():
                    cache_timings[key] = cache_timings.get(key, 0) + value
        cache_timings["cache_write_prediction_s"] += time.perf_counter() - phase_started
        # Worker CAD values are independent of editable Project scalar fields.
        # Old format-3 manifests may omit this optional acceleration metadata.
        phase_started = time.perf_counter()
        exact_volume = geometry.exact_volume() if closed_solid_status(body, geometry)[0] else None
        statistics = {"area_mm2": geometry.exact_area(),
                      "volume_mm3": exact_volume if exact_volume is not None and exact_volume > 0 else None}
        cache_timings["cache_write_exact_properties_s"] += time.perf_counter() - phase_started
        item = {"body_id": body.id, "file": name, "sha256": digest,
                "face_identities": identities, "exact_properties": statistics}
        phase_started = time.perf_counter()
        bbox = decoded_statistics["bounds_mm"]
        item["exact_bbox"] = {"bounds_mm": bbox, "binding_sha256": _bbox_binding(item, bbox)}
        cache_timings["cache_write_bbox_binding_s"] += time.perf_counter() - phase_started
        items.append(item)
    document.timings.update(cache_timings, cache_write_s=time.perf_counter() - start)
    data = {"format": PREVIEW_FORMAT if document.preview_only else FULL_FORMAT, "project": document.project.to_dict(), "items": items, "timings": document.timings, "draft_candidates": document.draft_candidates}
    temporary = root / "manifest.tmp"
    temporary.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    target = root / "manifest.json"
    temporary.replace(target)
    reporter.emit("cache", 88, "显示网格与精确几何已就绪", count, count)
    return target


def _read_manifest(path, expected_digest):
    manifest_bytes = path.read_bytes()
    manifest_digest = hashlib.sha256(manifest_bytes).hexdigest()
    if expected_digest is not None and manifest_digest != expected_digest:
        raise ValueError("预览缓存已变化，请重新导入")
    data = json.loads(manifest_bytes.decode('utf-8'))
    return data, manifest_digest


def load_section_shapes(path, digest, ids, *, previous=None):
    """Use the manifest pinned by a successful preview or full import.

    Sectioning needs native roots only, not an incomplete CadDocument. Bind
    each requested ID to its original slot and only load that file after checking its digest.
    """
    path = Path(path)
    if not digest or not ids or len(set(ids)) != len(ids):
        raise ValueError("剖切缓存请求无效")
    data, _ = _read_manifest(path, digest)
    bodies, items = data["project"]["bodies"], data["items"]
    if data.get("format") not in (PREVIEW_FORMAT, FULL_FORMAT) or len(items) != len(bodies):
        raise ValueError("剖切缓存格式或对象数量不匹配")
    index = {}
    for i, (body, item) in enumerate(zip(bodies, items)):
        key = item["body_id"]
        if key in index or body["id"] != key or item["file"] != f"body-{i:05}.bin":
            raise ValueError("剖切缓存引用无效")
        index[key] = (body, item)
    if not set(ids).issubset(index):
        raise ValueError("剖切缓存缺少请求的对象")
    result = {}
    for key in ids:
        body, item = index[key]
        source = path.parent / item["file"]
        if source.is_symlink() or hashlib.sha256(source.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("剖切显示缓存校验失败")
        # One worker-local generation only. Recheck the actual file even on hits.
        slot = (path, digest, key)
        if previous is not None and slot in previous:
            result[key] = previous[slot]
            continue
        shape = TopoDS_Shape()
        if (not BinTools.Read_s(shape, str(source)) or shape.IsNull() or shape.ShapeType() != TopAbs_SOLID
                or body["kind"] != "solid" or len(faces(shape)) != body["face_count"]):
            raise ValueError("剖切缓存实体或面数不匹配")
        result[key] = shape
    if previous is not None:
        previous.clear()
        previous.update({(path, digest, k): v for k, v in result.items()})
    return result


def load_display_cache(path, *, cancel=lambda: False, progress=None, preview=False, expected_digest=None):
    path = Path(path)
    phase_started = time.perf_counter()
    data, manifest_digest = _read_manifest(path, expected_digest)
    read_timings = {"cache_read_manifest_s": time.perf_counter() - phase_started,
                    "cache_read_hash_s": 0.0, "cache_read_native_decode_s": 0.0,
                    "cache_read_face_enumeration_s": 0.0, "cache_read_face_identity_s": 0.0,
                    "cache_read_exact_properties_s": 0.0, "cache_read_exact_bounds_s": 0.0}
    if data.get("format") != (PREVIEW_FORMAT if preview else FULL_FORMAT):
        raise ValueError("显示缓存版本错误")
    phase_started = time.perf_counter()
    project = Project.from_dict(data["project"])
    read_timings["cache_read_project_s"] = time.perf_counter() - phase_started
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
        phase_started = time.perf_counter()
        if hashlib.sha256(source.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("显示缓存校验失败")
        read_timings["cache_read_hash_s"] += time.perf_counter() - phase_started
        native_start = time.perf_counter()
        shape = TopoDS_Shape()
        if not BinTools.Read_s(shape, str(source)) or shape.IsNull():
            raise ValueError("读取显示缓存失败")
        read_timings["cache_read_native_decode_s"] += time.perf_counter() - native_start
        phase_started = time.perf_counter()
        part_faces = faces(shape)
        read_timings["cache_read_face_enumeration_s"] += time.perf_counter() - phase_started
        maximum = max(maximum, time.perf_counter() - native_start)
        if len(part_faces) != body.face_count:
            raise ValueError("显示缓存面引用失效")
        geometry = BodyGeometry(shape, part_faces)
        if preview:
            if (shape.ShapeType() == TopAbs_SOLID) != (body.kind == 'solid') or body.id in geometries:
                raise ValueError("预览缓存对象类型或标识错误")
            if len(body.bbox) != 6 or not all(math.isfinite(v) for v in body.bbox):
                raise ValueError("预览范围无效")
            # The first pick needs only a conservative ray reach, not an
            # expensive optimal box. Keep it separate from exact properties.
            from OCP.Bnd import Bnd_Box
            from OCP.BRepBndLib import BRepBndLib
            box = Bnd_Box()
            BRepBndLib.Add_s(shape, box, False)
            if not box.IsVoid() and not box.IsOpen():
                geometry._values_for(shape)['pick_envelope'] = box.Get()
            geometries[body.id] = geometry
            continue
        phase_started = time.perf_counter()
        try:
            validate_face_identities(geometry, item["face_identities"])
        except CacheIdentityError as error:
            raise ValueError(f"显示缓存对象 {index + 1} / {error}") from error
        read_timings["cache_read_face_identity_s"] += time.perf_counter() - phase_started
        phase_started = time.perf_counter()
        if "exact_properties" in item:
            statistics = item["exact_properties"]
            if not isinstance(statistics, dict) or set(statistics) != {"area_mm2", "volume_mm3"}:
                raise ValueError("显示缓存原始 CAD 属性统计字段无效")
            # Never seed before strict native identity validation. The method
            # also checks numeric type, finite range and positive volume.
            geometry.seed_exact_properties(**statistics)
        read_timings["cache_read_exact_properties_s"] += time.perf_counter() - phase_started
        phase_started = time.perf_counter()
        if "exact_bbox" in item:
            metadata = item["exact_bbox"]
            if not isinstance(metadata, dict) or set(metadata) != {"bounds_mm", "binding_sha256"}:
                raise ValueError("显示缓存原始 CAD 包围盒元数据字段无效")
            try:
                binding = _bbox_binding(item, metadata["bounds_mm"])
            except (ValueError, TypeError, OverflowError):
                raise ValueError("显示缓存原始 CAD 包围盒不是有效的有限数值") from None
            if metadata["binding_sha256"] != binding:
                raise ValueError("显示缓存原始 CAD 包围盒绑定校验失败")
            geometry.seed_exact_bounds(metadata["bounds_mm"])
        read_timings["cache_read_exact_bounds_s"] += time.perf_counter() - phase_started
        geometries[body.id] = geometry
        if progress:
            progress(ImportProgress("load_cache", 88 + int(3 * (index + 1) / len(items)), "显示准备：载入网格与面引用", index + 1, len(items)))
    timings = data["timings"]
    # Manifest/Project timings precede the legacy cache_read_s boundary.
    timings.update(read_timings, cache_read_s=time.perf_counter() - start, max_body_cache_read_s=maximum)
    document = CadDocument(project, geometries, None, timings, data["draft_candidates"], preview_only=preview)
    document._runtime_manifest_path = path.resolve()
    document._runtime_manifest_sha256 = manifest_digest
    return document
