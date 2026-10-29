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
