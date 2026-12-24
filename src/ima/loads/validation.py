"""Validate one body's face references without distributing loads implicitly."""

from math import hypot, isfinite


def _finite_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return isfinite(value)
    except OverflowError:
        return False


def _face_ids(record: dict, label: str, face_count: int, errors: list[str]) -> list[int]:
    faces = record.get("face_ids")
    if not isinstance(faces, (list, tuple)) or not faces:
        errors.append(f"{label}.face_ids 必须包含所选实体的面（编号从 1 开始）。")
        return []
    if any(isinstance(face, bool) or not isinstance(face, int) or not 1 <= face <= face_count for face in faces):
        errors.append(f"{label}.face_ids 必须是所选实体内 1–{face_count} 的整数面编号。")
        return []
    if len(set(faces)) != len(faces):
        errors.append(f"{label}.face_ids 存在重复面，禁止重复累计载荷。")
        return []
    return list(faces)


def validate_loads(body_id: str, face_count: int, load: dict, support: dict) -> list[str]:
    """Return actionable validation messages; never mutate or split a load.

    Units are N for force, MPa for pressure, N·mm for torque, and mm for
    displacement. Magnitude is positive; sign is expressed by direction.
    ``total`` and ``per_target`` are distinct explicit descriptions for multiple
    faces. Their presence does not make them applicable to a one-end-load beam
    template; that restriction belongs to the calculation engine.
    """
    errors: list[str] = []
    if not isinstance(body_id, str) or not body_id.strip():
        errors.append("缺少所选实体 body_id。")
    if isinstance(face_count, bool) or not isinstance(face_count, int) or face_count <= 0:
        errors.append("所选实体 face_count 必须是正整数；开放或失效引用不能用于此载荷设置。")
        return errors
    if not isinstance(load, dict):
        errors.append("载荷 load 必须是数据对象。")
        load = {}
    if not isinstance(support, dict):
        errors.append("支承 support 必须是数据对象。")
        support = {}
    for record, label in ((load, "load"), (support, "support")):
        if record.get("body_id") != body_id:
            errors.append(f"{label}.body_id 未绑定到当前实体/装配实例；禁止跨实体引用。")
    load_faces = _face_ids(load, "load", face_count, errors)
    support_faces = _face_ids(support, "support", face_count, errors)
    if load_faces and support_faces and set(load_faces) & set(support_faces):
        errors.append("载荷面与固定支承面重叠，无法表示端部加载的独立支承。")

    if load.get("kind") not in ("force", "pressure", "torque", "displacement"):
        errors.append("load.kind 必须明确为 force / pressure / torque / displacement。")
    magnitude = load.get("magnitude")
    if not _finite_number(magnitude) or magnitude <= 0:
        errors.append("载荷 load.magnitude 必须是有限正数；方向正负由 direction 表示。")
    direction = load.get("direction")
    if not isinstance(direction, (list, tuple)) or len(direction) != 3 or not all(_finite_number(v) for v in direction):
        errors.append("载荷 load.direction 必须包含 3 个有限数值分量。")
    elif not isfinite(hypot(*direction)):
        errors.append("载荷 load.direction 模长超出范围，请缩小方向分量。")
    elif hypot(*direction) == 0:
        errors.append("载荷 load.direction 不能是零向量。")

    distribution = load.get("distribution")
    if distribution not in ("single", "total", "per_target"):
        errors.append("必须显式指定 load.distribution 为 single / total / per_target。")
    elif len(load_faces) > 1 and distribution == "single":
        errors.append("多个受载面必须区分总量 total 与每目标 per_target，禁止隐式均分。")
    if support.get("kind") != "fixed":
        errors.append("支承 support.kind 必须明确为 fixed；未建立固定位置不能计算结构通过。")
    return errors
