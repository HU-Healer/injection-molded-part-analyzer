"""Traceable material inputs for the restricted, short duration calculation models.

The family table is a candidate manufacturing reference from docs/02 R-01. It
deliberately contains no modulus, strength, strain, or temperature defaults.
Numeric engineering properties belong to a user supplied grade and material state.
"""

from math import isclose, isfinite
import re


_WALL_SOURCE = (
    "Protolabs, Injection Molding Wall Thickness Guidelines, Plastic Wall Thickness Chart; "
    "https://www.protolabs.com/resources/design-tips/improving-part-design-with-uniform-wall-thickness/"
)
FAMILY_REFERENCES = {
    family: {
        "wall_min_mm": limits[0], "wall_max_mm": limits[1], "source": _WALL_SOURCE,
        "version": "R-01-candidate-2026-10-28", "status": "candidate",
        "purpose": "初步注塑成型参考；不能据此推断结构强度或整个零件合格。",
    }
    for family, limits in {
        "ABS": (1.14, 3.56), "POM": (0.76, 3.05), "PA": (0.76, 2.92),
        "PC": (1.02, 3.81), "PP": (0.64, 3.81),
    }.items()
}

_UNKNOWN = {"unknown", "未知", "未确认", "待确认", "待填写", "未提供", "未填写",
            "none", "null", "n/a", "不适用", "?"}
_NO_DIRECTION = _UNKNOWN | {"", "not_applicable", "not applicable", "无", "无方向", "未指定"}
_ISOTROPIC_WORD = re.compile(r"\bisotropic\b", re.IGNORECASE)


def _finite_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return isfinite(value)
    except OverflowError:
        return False


def _known_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value.strip().casefold() not in _UNKNOWN


def validate_material(material: dict, conditions: dict) -> list[str]:
    """Return missing/unsupported material conditions without inventing properties.

    E, allowable stress, and allowable strain are validated when supplied; the
    selected template decides which are mandatory. Strain is a fraction (0.02 is
    2%). An explicit empty chemical string means no chemical exposure. For an
    unfilled material, fiber_direction may be an explicit empty string or an
    explanatory value. Reinforced materials require both a known direction and
    a recorded basis for engineering values in that direction.

    This first implementation supports matching temperature/moisture, duration
    of at most one hour, and no chemical exposure. A source reference alone does
    not extend these models to creep, fatigue, or chemical resistance.
    """
    errors: list[str] = []
    if not isinstance(material, dict):
        return ["材料 material 必须是牌号与状态数据对象。"]
    if not isinstance(conditions, dict):
        return ["工况 conditions 必须是温度、时间、湿度、化学介质与方向数据对象。"]

    for field, label in (
        ("family", "材料族"), ("grade", "明确牌号"), ("source", "材料数据来源"),
        ("version", "材料数据版本"), ("allowable_basis", "许用值、设计准则与安全系数依据"),
        ("moisture_state", "材料数据对应湿度状态"),
    ):
        if not _known_text(material.get(field)):
            errors.append(f"缺少{label} material.{field}。")

    reference_temp = material.get("reference_temperature_c")
    temperature = conditions.get("temperature_c")
    if not _finite_number(reference_temp) or reference_temp < -273.15:
        errors.append("材料参考温度 material.reference_temperature_c 必须是有效摄氏温度。")
    if not _finite_number(temperature) or temperature < -273.15:
        errors.append("工况温度 conditions.temperature_c 必须是有效摄氏温度。")
    elif _finite_number(reference_temp) and not isclose(temperature, reference_temp, rel_tol=0.0, abs_tol=1e-6):
        errors.append("工况 temperature_c 与材料 reference_temperature_c 不匹配；缺少对应温度数据，禁止外推。")

    moisture = conditions.get("moisture_state")
    if not _known_text(moisture):
        errors.append("缺少工况湿度状态 conditions.moisture_state。")
    elif _known_text(material.get("moisture_state")):
        if moisture.strip().casefold() != material["moisture_state"].strip().casefold():
            errors.append("工况 moisture_state 与材料数据湿度状态不匹配；缺少对应状态数据。")

    duration = conditions.get("duration_h")
    if not _finite_number(duration) or duration < 0:
        errors.append("持续时间 conditions.duration_h 必须是非负有限小时数。")
    elif duration > 1.0:
        errors.append("duration_h > 1 h：缺少长期、蠕变与松弛模型；本版短时模板不作任意折减。")

    chemical = conditions.get("chemical")
    if not isinstance(chemical, str):
        errors.append("必须显式填写 conditions.chemical；空字符串表示无化学介质。")
    elif chemical.strip():
        errors.append("存在化学介质 conditions.chemical；缺少适用的介质与材料相互作用模型。")

    fiber_fraction = material.get("fiber_fraction_pct")
    if not _finite_number(fiber_fraction) or not 0 <= fiber_fraction <= 100:
        errors.append("材料纤维含量 material.fiber_fraction_pct 必须明确为 0–100 的有限百分数。")
    direction = conditions.get("fiber_direction")
    if not isinstance(direction, str):
        errors.append("必须显式记录 conditions.fiber_direction；未填充材料可填写不适用。")
    if _finite_number(fiber_fraction) and fiber_fraction > 0:
        basis = material.get("direction_basis")
        if (not _known_text(basis) or basis.strip().casefold() in _NO_DIRECTION
                or _ISOTROPIC_WORD.search(basis) is not None or "各向同性" in basis):
            errors.append("增强材料缺少所选方向的 material.direction_basis 与对应方向性材料数据依据。")
        if not isinstance(direction, str) or direction.strip().casefold() in _NO_DIRECTION:
            errors.append("增强材料的 conditions.fiber_direction 未知；STEP 几何不能证明纤维方向。")

    for field, label in (("elastic_modulus_mpa", "弹性模量 MPa"), ("allowable_stress_mpa", "许用应力 MPa")):
        value = material.get(field)
        if value is not None and (not _finite_number(value) or value <= 0):
            errors.append(f"material.{field}（{label}）必须是有限正数，材料族不提供默认值。")
    strain = material.get("allowable_strain")
    if strain is not None and (not _finite_number(strain) or not 0 < strain < 1):
        errors.append("material.allowable_strain 必须是 0 到 1 之间的应变小数；2% 应填写 0.02。")
    return errors
