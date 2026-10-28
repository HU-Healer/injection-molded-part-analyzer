import math

LENGTH_FACTORS = {"mm": 1.0, "millimetre": 1.0, "millimeter": 1.0, "cm": 10.0, "m": 1000.0, "metre": 1000.0, "inch": 25.4, "in": 25.4}


def length_mm(value: float, unit: str) -> float:
    if unit.lower() not in LENGTH_FACTORS:
        raise ValueError(f"未知长度单位：{unit}，请确认源单位")
    if not math.isfinite(value):
        raise ValueError("尺寸必须为有限数")
    return value * LENGTH_FACTORS[unit.lower()]


def positive(value: float, name: str) -> float:
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name}必须是有限正数")
    return value
