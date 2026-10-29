"""Rectangular, uniform, linear elastic cantilever with one transverse end force."""

from math import cbrt, sqrt


FORMULA = (
    "I = b·t³/12; σ_max = 6·F·L/(b·t²); δ_tip = F·L³/(3·E·I); "
    "t_stress ≥ √[6·F·L/(b·σ_allow)]; t_deflection ≥ ∛[4·F·L³/(E·b·δ_allow)]"
)
SOURCE = (
    "MIT OpenCourseWare, Solid Mechanics, Chapter 10, beam deformation; "
    "https://ocw.mit.edu/courses/1-050-solid-mechanics-fall-2004/f9a4d5764b9b0f51ffaacbdf69f7aed8_emech10_04.pdf; "
    "docs/02 R-06, model version 1"
)


def evaluate(length: float, width: float, thickness: float, modulus: float,
             force: float, allowable_stress: float, allowable_deflection: float) -> dict:
    """Evaluate already validated, consistent mm/N/MPa inputs; no load splitting."""
    inertia = width * thickness ** 3 / 12.0
    stress = 6.0 * force * length / (width * thickness ** 2)
    deflection = force * length ** 3 / (3.0 * modulus * inertia)
    return {
        "inertia_mm4": inertia,
        "stress_mpa": stress,
        "deflection_mm": deflection,
        "min_thickness_stress_mm": sqrt(6.0 * force * length / (width * allowable_stress)),
        "min_thickness_deflection_mm": cbrt(4.0 * force * length ** 3 / (modulus * width * allowable_deflection)),
        "stress_utilization": stress / allowable_stress,
        "deflection_utilization": deflection / allowable_deflection,
    }
