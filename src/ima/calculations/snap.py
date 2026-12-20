"""Constant rectangular cantilever snap: assembly displacement and strain only."""
from .arithmetic import product as mul, divide as div


FORMULA = (
    "y_allow = 0.67·ε_allow·L²/t; t ≤ 0.67·ε_allow·L²/y_required; "
    "ε_required = y_required·t/(0.67·L²); "
    "F_elastic = 3·E·I·y_required/L³, I = b·t³/12 (仅 E 适用时的梁弹力)"
)
SOURCE = (
    "Covestro, Snap-Fit Joints for Plastics, PDF page 9, table 1, constant rectangular section; "
    "https://solutions.covestro.com/-/media/covestro/solution-center/brands/downloads/imported/1556891135.pdf?rev=7b75ed4c2eba4ffd8072b82fbed0bc4d; "
    "docs/02 R-05, model version 1; elastic force uses MIT rectangular cantilever model"
)


def evaluate(length: float, width: float, thickness: float, allowable_strain: float,
             required_displacement: float, modulus: float | None = None) -> dict:
    """Evaluate validated inputs, without inventing modulus or assembly friction."""
    allowable_displacement = div(mul(0.67, allowable_strain, length, length), thickness)
    values = {
        "allowable_displacement_mm": allowable_displacement,
        "required_displacement_mm": required_displacement,
        "max_thickness_mm": div(mul(0.67, allowable_strain, length, length), required_displacement),
        "required_strain": div(mul(required_displacement, thickness), mul(0.67, length, length)),
        "displacement_utilization": div(required_displacement, allowable_displacement),
    }
    if modulus is not None:
        inertia = div(mul(width, thickness, thickness, thickness), 12.0)
        values["inertia_mm4"] = inertia
        values["assembly_force_n"] = div(mul(3.0, modulus, inertia, required_displacement), mul(length, length, length))
    return values


def sizing(length, thickness, travel, strain_percent):
    """Screen a uniform rectangular arm. Travel is an explicit assembly input."""
    from math import sqrt
    from .engine import DEFAULT_SMALL_DEFLECTION_LIMIT_RATIO as limit
    strain = div(strain_percent, 100.)
    if strain >= 1:
        raise ValueError('许用应变请按百分数填写，范围为 0 到 100 之间。')
    minimum = max(mul(10., thickness), div(travel, limit),
                  sqrt(div(mul(travel, thickness), mul(.67, strain))))
    result = {'length_min': minimum}
    if length is None:
        return result
    if div(length, thickness) < 10 or div(travel, length) > limit:
        return dict(result, outside=True)
    # Width cancels out of all strain and displacement formulas. No force estimate.
    values = evaluate(length, 1., thickness, strain, travel)
    return dict(result, required_percent=mul(values['required_strain'], 100.),
                travel_max=min(values['allowable_displacement_mm'], mul(limit, length)),
                thickness_max=min(values['max_thickness_mm'], div(length, 10.)),
                utilization=values['displacement_utilization'])
