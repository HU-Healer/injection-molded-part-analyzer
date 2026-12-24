"""Version-one project package: a manifest and the exact original STEP bytes.

No path inside a package is extracted. The cached STEP filename is derived only
from a verified SHA256 digest, so restoring never reads the old absolute path.
"""
from __future__ import annotations

from dataclasses import fields
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile
import zipfile
import zlib

from ima.domain.models import Body, BodySettings, Feature, Finding, Project


MAX_MANIFEST_BYTES = 32 * 1024 * 1024
MAX_SOURCE_BYTES = 512 * 1024 * 1024
MAX_TOTAL_BYTES = 544 * 1024 * 1024
_ENTRIES = {"manifest.json", "source.step"}


def _invalid(message: str) -> None:
    raise ValueError(f"项目数据格式错误：{message}")


def _record(value, model, label: str) -> dict:
    if not isinstance(value, dict):
        _invalid(f"{label}必须是对象")
    extra = set(value) - {f.name for f in fields(model)}
    if extra:
        _invalid(f"{label}含不支持的字段：{', '.join(sorted(extra))}")
    return value


def _string(value, label: str, *, required=False) -> None:
    if not isinstance(value, str) or (required and not value.strip()):
        _invalid(f"{label}必须是{'非空' if required else ''}文本")


def _number(value, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        _invalid(f"{label}必须是有限数值")


def _sequence(value, label: str) -> list:
    if not isinstance(value, list):
        _invalid(f"{label}必须是列表")
    return value


def _boolean(value, label: str) -> None:
    if type(value) is not bool:
        _invalid(f"{label}必须是布尔值")


def _finite_json(value) -> None:
    """Reject non-string keys and non-finite values before JSON can coerce them."""
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                _invalid("JSON 字段名必须是文本")
            _finite_json(item)
    elif isinstance(value, list):
        for item in value:
            _finite_json(item)
    elif isinstance(value, float):
        if not math.isfinite(value):
            _invalid("JSON 含非有限数值")
    elif value is not None and not isinstance(value, (str, int, bool)):
        _invalid("JSON 含不支持的数据类型")


def _face_ids(value, face_count: int, label: str) -> None:
    ids = _sequence(value, label)
    if any(type(face_id) is not int or face_id < 1 or face_id > face_count for face_id in ids):
        _invalid(f"{label}超出所属实体的面 ID 范围")
    if len(set(ids)) != len(ids):
        _invalid(f"{label}含重复面 ID")


def _references(value, body_id: str, face_count: int, label: str) -> None:
    """Validate known reference keys even inside nested results/inputs."""
    if isinstance(value, dict):
        if "body_id" in value and value["body_id"] != body_id:
            _invalid(f"{label}的实体归属不匹配")
        if "face_ids" in value:
            _face_ids(value["face_ids"], face_count, label)
        if "face_id" in value:
            _face_ids([value["face_id"]], face_count, label)
        for key, item in value.items():
            if key.endswith("_face_ids"):
                _face_ids(item, face_count, label)
            _references(item, body_id, face_count, label)
    elif isinstance(value, list):
        for item in value:
            _references(item, body_id, face_count, label)


def _validate_manifest(data) -> None:
    _record(data, Project, "项目")
    _finite_json(data)
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError("不支持此项目版本；当前仅支持 schema_version=1")
    for name in ("source_name", "source_path", "source_sha256"):
        _string(data.get(name), name)
    if not re.fullmatch(r"[0-9a-fA-F]{64}", data["source_sha256"]):
        _invalid("源文件 SHA256 哈希无效")
    for name in ("source_units", "diagnostics"):
        for item in _sequence(data.get(name, []), name):
            _string(item, name)
    if data.get("unit_override") is not None:
        _string(data["unit_override"], "unit_override")
    if "geometry_version" in data:
        _string(data["geometry_version"], "geometry_version")
    body_ids = set()
    for body in _sequence(data.get("bodies"), "实体列表"):
        _record(body, Body, "实体")
        for name in ("id", "name", "kind"):
            _string(body.get(name), f"实体 {name}", required=name == "id")
        body_id = body["id"]
        if body_id in body_ids:
            _invalid("实体实例 ID 重复")
        body_ids.add(body_id)
        for name in ("definition_id", "instance_path"):
            if name in body:
                _string(body[name], f"实体 {name}")
        for name in ("visible", "included", "valid", "stale"):
            if name in body:
                _boolean(body[name], name)
        face_count = body.get("face_count", 0)
        if type(face_count) is not int or face_count < 0:
            _invalid("实体面数必须是非负整数")
        signatures = _sequence(body.get("face_fingerprints", []), "面引用指纹")
        if signatures and (len(signatures) != face_count or any(not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v) for v in signatures)):
            _invalid("面引用指纹必须逐面包含 SHA256")
        bbox = _sequence(body.get("bbox", []), "包围盒")
        if len(bbox) not in (0, 6):
            _invalid("包围盒须为空或包含六个坐标")
        for item in bbox:
            _number(item, "包围盒")
        if bbox and any(bbox[index] > bbox[index + 3] for index in range(3)):
            _invalid("包围盒最小坐标大于最大坐标")
        color = _sequence(body.get("color", [0.58, 0.68, 0.75]), "实体颜色")
        if len(color) != 3:
            _invalid("实体颜色须含三个分量")
        for item in color:
            _number(item, "实体颜色")
        for name in ("area_mm2", "volume_mm3"):
            if body.get(name) is not None:
                _number(body[name], name)
        settings = _record(body.get("settings", {}), BodySettings, "实例设置")
        for name in ("material", "conditions", "load", "support", "calculation"):
            if not isinstance(settings.get(name, {}), dict):
                _invalid(f"{name}必须是对象")
        load = settings.get("load", {})
        if "direction" in load:
            direction = _sequence(load["direction"], "载荷方向 direction")
            if len(direction) != 3:
                _invalid("载荷方向 direction 须含三个分量")
            for component in direction:
                _number(component, "载荷方向 direction")
        for name in ("nominal_confirmed", "draft_confirmed"):
            if name in settings:
                _boolean(settings[name], name)
        if settings.get("nominal_thickness_mm") is not None:
            _number(settings["nominal_thickness_mm"], "名义壁厚")
        if settings.get("draft_axis") is not None:
            axis = _sequence(settings["draft_axis"], "出模轴")
            if len(axis) != 3:
                _invalid("出模轴须含三个分量")
            for item in axis:
                _number(item, "出模轴")
        if "rib_height_branch" in settings:
            _string(settings["rib_height_branch"], "筋高分支")
        _references(settings, body_id, face_count, "实例设置")
        feature_ids = set()
        for feature in _sequence(body.get("features", []), "特征列表"):
            _record(feature, Feature, "特征")
            for name in ("id", "body_id", "kind"):
                _string(feature.get(name), f"特征 {name}", required=True)
            if feature["id"] in feature_ids:
                _invalid("同一实体中特征 ID 重复")
            feature_ids.add(feature["id"])
            if feature["body_id"] != body_id:
                _invalid("特征的实体归属不匹配")
            _face_ids(feature.get("face_ids", []), face_count, "特征面引用")
            for name in ("dimensions", "original_dimensions"):
                if not isinstance(feature.get(name, {}), dict):
                    _invalid(f"特征 {name}必须是对象")
            for name in ("evidence", "state", "origin"):
                if name in feature:
                    _string(feature[name], f"特征 {name}")
        finding_ids = set()
        for finding in _sequence(body.get("findings", []), "问题列表"):
            _record(finding, Finding, "问题")
            for name in ("id", "body_id", "title", "status"):
                _string(finding.get(name), f"问题 {name}", required=name in ("id", "body_id"))
            if finding["id"] in finding_ids:
                _invalid("同一实体中问题 ID 重复")
            finding_ids.add(finding["id"])
            if finding["body_id"] != body_id:
                _invalid("问题的实体归属不匹配")
            _face_ids(finding.get("face_ids", []), face_count, "问题面引用")
            for name in ("measured", "suggestion", "formula", "source", "conditions", "feature_id"):
                if name in finding:
                    _string(finding[name], f"问题 {name}")
            if finding.get("feature_id") and finding["feature_id"] not in feature_ids and not body.get("stale", False):
                _invalid("问题引用了不存在的特征")
        for name in ("thickness", "calculation_result"):
            if not isinstance(body.get(name, {}), dict):
                _invalid(f"{name}必须是对象")
            _references(body.get(name, {}), body_id, face_count, name)


def _bounded_read(stream, limit: int, label: str) -> bytes:
    """Bound the actual decompressed bytes as well as central-directory sizes."""
    parts = []
    total = 0
    while True:
        block = stream.read(min(1024 * 1024, limit - total + 1))
        if not block:
            break
        total += len(block)
        if total > limit:
            raise ValueError(f"{label}大小超过上限")
        parts.append(block)
    return b"".join(parts)


def _atomic_bytes(target: Path, content: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _same_file(first: Path, second: Path) -> bool:
    if first.resolve() == second.resolve():
        return True
    return first.exists() and second.exists() and os.path.samefile(first, second)


def project_target(path):
    requested = Path(path)
    return requested if requested.suffix.lower() == ".ima-project" else Path(str(requested) + ".ima-project")


def save_project(project: Project, path: str | os.PathLike) -> Path:
    """Save a portable package atomically; reject a source changed since import."""
    temporary = None
    try:
        requested = Path(path)
        target = project_target(requested)
        source = Path(project.source_path)
        if not project.source_path or not source.is_file():
            raise ValueError("源 STEP 文件不存在，无法保存项目")
        if _same_file(source, requested) or _same_file(source, target):
            raise ValueError("项目目标不能与源文件相同")
        data = project.to_dict()
        _validate_manifest(data)
        manifest = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
        if len(manifest) > MAX_MANIFEST_BYTES:
            raise ValueError("项目清单大小超过上限")
        with source.open("rb") as stream:
            source_bytes = _bounded_read(stream, MAX_SOURCE_BYTES, "源 STEP 文件")
        if sha256(source_bytes).hexdigest() != project.source_sha256.lower():
            raise ValueError("源 STEP 文件已变化，SHA256 哈希与导入模型不一致；请重新导入后保存")
        if len(manifest) + len(source_bytes) > MAX_TOTAL_BYTES:
            raise ValueError("项目总大小超过上限")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as package:
                package.writestr("manifest.json", manifest)
                package.writestr("source.step", source_bytes)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        return target
    except ValueError:
        raise
    except (OSError, TypeError, AttributeError, OverflowError, RecursionError, zipfile.BadZipFile) as error:
        raise ValueError(f"保存项目失败：{error}") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _json_constant(value: str):
    raise ValueError(f"项目 JSON 含非有限数值：{value}")


def _unique_object(pairs) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"项目 JSON 含重复字段：{key}")
        result[key] = value
    return result


def load_project(path: str | os.PathLike, cache_dir: str | os.PathLike) -> Project:
    """Validate a package before writing its verified original STEP to cache."""
    try:
        with zipfile.ZipFile(Path(path), "r") as package:
            entries = package.infolist()
            names = [entry.filename for entry in entries]
            if len(names) != len(set(names)):
                raise ValueError("项目包含重复 ZIP 条目")
            if (len(entries) != 2 or set(names) != _ENTRIES
                    or any(entry.orig_filename != entry.filename for entry in entries)):
                raise ValueError("项目包条目格式错误；仅允许 manifest.json 和 source.step")
            if sum(entry.file_size for entry in entries) > MAX_TOTAL_BYTES:
                raise ValueError("项目包总大小超过上限")
            for entry in entries:
                mode = entry.external_attr >> 16
                if entry.is_dir() or stat.S_ISLNK(mode) or entry.flag_bits & 1:
                    raise ValueError("项目包含不支持的目录、链接或加密条目")
                limit = MAX_MANIFEST_BYTES if entry.filename == "manifest.json" else MAX_SOURCE_BYTES
                if entry.file_size > limit or entry.file_size < 0:
                    raise ValueError(f"项目条目 {entry.filename} 大小超过上限")
            with package.open("manifest.json") as stream:
                manifest = _bounded_read(stream, MAX_MANIFEST_BYTES, "项目清单")
            data = json.loads(manifest.decode("utf-8"), parse_constant=_json_constant, object_pairs_hook=_unique_object)
            _validate_manifest(data)
            with package.open("source.step") as stream:
                source_bytes = _bounded_read(stream, MAX_SOURCE_BYTES, "源 STEP 文件")
            if len(manifest) + len(source_bytes) > MAX_TOTAL_BYTES:
                raise ValueError("项目包总大小超过上限")
        digest = sha256(source_bytes).hexdigest()
        if digest != data["source_sha256"].lower():
            raise ValueError("项目源 STEP 文件 SHA256 哈希校验失败")
        # Construct before touching cache, in case a future model has stricter fields.
        restored = Project.from_dict(data)
        cached_source = Path(cache_dir) / f"{digest}.step"
        if _same_file(cached_source, Path(path)):
            raise ValueError("源文件缓存目标与项目包相同，拒绝覆盖项目包")
        restored.source_path = str(cached_source)
        from .cache_policy import pin_source, trim_sources
        cached_source.parent.mkdir(parents=True, exist_ok=True)
        if cached_source.parent.name == 'sources':
            pin_source(restored, cached_source.parent)
        _atomic_bytes(cached_source, source_bytes)
        if cached_source.parent.name == 'sources':
            try:
                trim_sources(cached_source.parent)
            except OSError:
                pass  # a busy cache must not block opening the project
        return restored
    except ValueError as error:
        raise ValueError(f"无法打开项目，文件损坏或格式不支持：{error}") from error
    except (OSError, TypeError, AttributeError, KeyError, OverflowError, RecursionError,
            RuntimeError, NotImplementedError, zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error) as error:
        raise ValueError(f"无法打开项目，文件损坏或格式不支持：{error}") from error
