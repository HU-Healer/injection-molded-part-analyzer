"""Validate assumptions before evaluating the two supported analytical templates."""

from math import isclose, isfinite

from ima.loads.validation import validate_loads
from ima.materials.catalog import validate_material

from . import beam, snap
from .arithmetic import divide


DEFAULT_SMALL_DEFLECTION_LIMIT_RATIO = 0.05


def _finite_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return isfinite(value)
    except OverflowError:
        return False


def _require_positive(record: dict, field: str, label: str, missing: list[str]) -> None:
    value = record.get(field)
    if not _finite_number(value) or value <= 0:
        missing.append(f"{label}.{field} 必须是明确的有限正数。")


def calculate(template: str, geometry: dict, material: dict, conditions: dict,
              load: dict, support: dict, body_id: str, face_count: int) -> dict:
    """Return only a conclusion within a selected, manually confirmed model.

    ``geometry_confirmed is True`` records human confirmation of effective
    rectangular section, length, bending direction, one end target, ideal fixed
    support, and applicability of the linear elastic equivalent model. A STEP
    bounding box or face selection alone cannot supply this confirmation.

    The editable ``geometry.small_deflection_limit_ratio`` defaults to 0.05 and
    may only be tightened within (0, 0.05]. It is an explicit first-version
    engineering modeling guard, not a standard or a safety factor. All numbers
    use mm, N, MPa, hours, and strain as a fraction.
    """
    assumptions = [
        "仅评价所选等效模型、已确认几何与输入工况，不表示整个零件或连接系统合格。",
        "单位：长度/位移 mm，力 N，模量/应力 MPa，时间 h，应变为小数；力矩 N·mm。",
        "geometry_confirmed=True 表示人工确认等截面矩形、有效臂长、弯曲方向、端部作用位置及理想固定支承。",
        "线弹性短时模型；未模拟基座柔度、局部应力集中、接触、摩擦、蠕变、疲劳或真实纤维取向分布。",
        "许用值须来自对应牌号、温湿度、方向及设计准则；材料族制造参考不提供工程性能。",
        "反解厚度只对应所列公式，修改厚度后需重新检查模型条件、制造与连接约束。",
    ]
    models = {"cantilever": beam, "snap": snap}
    result = {"status": "incomplete", "missing": [], "values": {},
              "formula": "", "source": "", "assumptions": assumptions}
    if not isinstance(template, str) or template not in models:
        result.update(status="not_applicable", missing=["未支持的 template；请选择 cantilever 或 snap。"])
        return result
    model = models[template]
    result.update(formula=model.FORMULA, source=model.SOURCE)
    missing = result["missing"]

    for value, name in ((geometry, "geometry"), (material, "material"), (conditions, "conditions"),
                        (load, "load"), (support, "support")):
        if not isinstance(value, dict):
            missing.append(f"{name} 必须是数据对象。")
    if missing:
        return result
    missing.extend(validate_material(material, conditions))
    missing.extend(validate_loads(body_id, face_count, load, support))
    for dimension in ("length_mm", "width_mm", "thickness_mm"):
        _require_positive(geometry, dimension, "geometry", missing)
    if geometry.get("geometry_confirmed") is not True:
        missing.append("必须人工确认 geometry.geometry_confirmed=True：等效几何、载荷/支承与弯曲方向尚未确认。")
    limit_ratio = geometry.get("small_deflection_limit_ratio", DEFAULT_SMALL_DEFLECTION_LIMIT_RATIO)
    if not _finite_number(limit_ratio) or limit_ratio <= 0:
        missing.append("geometry.small_deflection_limit_ratio 必须是 (0, 0.05] 内的明确建模筛查比例。")
    elif limit_ratio <= DEFAULT_SMALL_DEFLECTION_LIMIT_RATIO:
        assumptions.append(
            f"细长梁 L/t ≥ 10；小变形筛查位移/L ≤ {limit_ratio:g} "
            "（geometry.small_deflection_limit_ratio 只可调紧至 (0, 0.05]；"
            "0.05 为工程筛查默认值，此为建模边界而非标准）。"
        )

    if template == "cantilever":
        for field in ("elastic_modulus_mpa", "allowable_stress_mpa"):
            _require_positive(material, field, "material", missing)
        _require_positive(geometry, "allowable_deflection_mm", "geometry", missing)
        assumptions.append("悬臂只接受一个受力面/孔的端部横向合力与一个固定面；不对多个面作隐式均分。")
    else:
        _require_positive(material, "allowable_strain", "material", missing)
        _require_positive(geometry, "required_displacement_mm", "geometry", missing)
        assumptions.append("卡扣只检查矩形等截面悬臂的装配位移/许用应变；梁弹力不等于含摩擦、扣钩角度的装配推力。")
        if material.get("elastic_modulus_mpa") is None:
            assumptions.append("未提供适用弹性模量，仅检查装配位移/许用应变，不输出弹力或保持力。")
    if missing:
        result["missing"] = list(dict.fromkeys(missing))
        return result

    outside = []
    if limit_ratio > DEFAULT_SMALL_DEFLECTION_LIMIT_RATIO:
        outside.append("geometry.small_deflection_limit_ratio > 0.05 超出本版小变形工程筛查范围；仅允许调紧，不能放宽模型。")
    expected_kind = "force" if template == "cantilever" else "displacement"
    if load["kind"] != expected_kind:
        outside.append(f"{template} 模板仅接受 {expected_kind}；当前 {load['kind']} 载荷没有对应解析模型。")
    if len(load["face_ids"]) != 1:
        outside.append("本模板只接受一个受力面/孔；多个目标需要明确的独立受力模型，不能均分代入。")
    if len(support["face_ids"]) != 1:
        outside.append("本模板仅接受一个理想固定面；多个支承需另建模型。")
    length = float(geometry["length_mm"])
    width = float(geometry["width_mm"])
    thickness = float(geometry["thickness_mm"])
    try:
        slenderness = divide(length, thickness)
    except ArithmeticError:
        missing.append("尺寸数量级超出有效浮点运算范围，请核对单位。")
        return result
    if slenderness < 10.0:
        outside.append("L/t < 10，不满足本版细长梁模型范围。")
    if outside:
        result.update(status="not_applicable", missing=outside)
        return result
    if template == "snap" and not isclose(load["magnitude"], geometry["required_displacement_mm"], rel_tol=1e-9, abs_tol=1e-9):
        missing.append("位移载荷 load.magnitude (mm) 必须与 geometry.required_displacement_mm 一致。")
        return result

    try:
        if template == "cantilever":
            values = beam.evaluate(length, width, thickness, float(material["elastic_modulus_mpa"]),
                                   float(load["magnitude"]), float(material["allowable_stress_mpa"]),
                                   float(geometry["allowable_deflection_mm"]))
            displacement = values["deflection_mm"]
            exceeds = values["stress_utilization"] > 1.0 or values["deflection_utilization"] > 1.0
        else:
            modulus = material.get("elastic_modulus_mpa")
            values = snap.evaluate(length, width, thickness, float(material["allowable_strain"]),
                                   float(geometry["required_displacement_mm"]),
                                   float(modulus) if modulus is not None else None)
            displacement = values["required_displacement_mm"]
            exceeds = values["displacement_utilization"] > 1.0
        if not all(_finite_number(value) for value in values.values()):
            raise ArithmeticError("non-finite derived value")
        displacement_ratio = divide(displacement, length)
        if not _finite_number(displacement_ratio):
            raise ArithmeticError("non-finite displacement ratio")
    except (ArithmeticError, ValueError):
        missing.append("输入数量级导致计算溢出、下溢或无效派生值；请核对单位与数量级。")
        return result

    values["displacement_length_ratio"] = displacement_ratio
    values["small_deflection_limit_ratio"] = float(limit_ratio)
    result["values"] = values
    if displacement_ratio > limit_ratio and not isclose(displacement_ratio, limit_ratio, rel_tol=1e-12, abs_tol=0.0):
        result.update(status="not_applicable", missing=["位移/L 超出已选小变形筛查范围，需更合适的非线性/结构模型。"])
    else:
        result["status"] = "exceeds" if exceeds else "within_model"
    return result
