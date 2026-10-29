from copy import deepcopy

import pytest


def engineering_inputs():
    """Fictitious arithmetic fixture; these values are not material recommendations."""
    return {
        "geometry": {"length_mm": 20.0, "width_mm": 10.0, "thickness_mm": 2.0,
                     "geometry_confirmed": True, "allowable_deflection_mm": 0.5,
                     "required_displacement_mm": 0.5},
        "material": {"family": "ABS", "grade": "FICTITIOUS-TEST-ONLY",
                     "elastic_modulus_mpa": 2000.0, "allowable_stress_mpa": 10.0,
                     "allowable_strain": 0.02, "reference_temperature_c": 23.0,
                     "moisture_state": "dry", "fiber_fraction_pct": 0.0,
                     "direction_basis": "isotropic assumed for arithmetic fixture",
                     "source": "Independent fictitious verification example, docs/04 §6.1",
                     "version": "test-1", "allowable_basis": "Fictitious limits for unit testing only"},
        "conditions": {"temperature_c": 23.0, "duration_h": 0.1, "moisture_state": "dry",
                       "chemical": "", "fiber_direction": "not_applicable"},
        "load": {"body_id": "part-1", "face_ids": [2], "kind": "force", "magnitude": 1.0,
                 "direction": [0.0, 0.0, 1.0], "distribution": "single"},
        "support": {"body_id": "part-1", "face_ids": [1], "kind": "fixed"},
        "body_id": "part-1", "face_count": 6,
    }


def snap_inputs():
    inputs = engineering_inputs()
    inputs["load"].update(kind="displacement", magnitude=0.5)
    return inputs


def test_material_family_references_are_only_manufacturing_guidance():
    from ima.materials.catalog import FAMILY_REFERENCES
    assert set(FAMILY_REFERENCES) == {"ABS", "POM", "PA", "PC", "PP"}
    expected = {"ABS": (1.14, 3.56), "POM": (0.76, 3.05), "PA": (0.76, 2.92),
                "PC": (1.02, 3.81), "PP": (0.64, 3.81)}
    for family, reference in FAMILY_REFERENCES.items():
        assert (reference["wall_min_mm"], reference["wall_max_mm"]) == expected[family]
        assert "protolabs.com" in reference["source"]
        assert not {"elastic_modulus_mpa", "allowable_stress_mpa", "allowable_strain"} & reference.keys()


def test_complete_material_state_has_no_validation_errors():
    from ima.materials.catalog import validate_material
    inputs = engineering_inputs()
    assert validate_material(inputs["material"], inputs["conditions"]) == []


def test_family_name_alone_does_not_supply_structural_properties():
    from ima.materials.catalog import validate_material
    errors = validate_material({"family": "ABS"}, {})
    assert errors
    assert "grade" in " ".join(errors)
    assert "temperature_c" in " ".join(errors)


@pytest.mark.parametrize("field", ["family", "grade", "source", "version", "allowable_basis",
                                   "reference_temperature_c", "moisture_state", "fiber_fraction_pct"])
def test_material_requires_traceable_identity_state_and_allowable_basis(field):
    from ima.materials.catalog import validate_material
    inputs = engineering_inputs()
    del inputs["material"][field]
    assert validate_material(inputs["material"], inputs["conditions"])


@pytest.mark.parametrize("field", ["temperature_c", "duration_h", "moisture_state", "chemical", "fiber_direction"])
def test_conditions_must_be_explicit_even_when_no_chemical_or_fiber_is_present(field):
    from ima.materials.catalog import validate_material
    inputs = engineering_inputs()
    del inputs["conditions"][field]
    assert validate_material(inputs["material"], inputs["conditions"])


@pytest.mark.parametrize("updates", [
    {"temperature_c": 60.0}, {"moisture_state": "conditioned"}, {"duration_h": 24.0},
    {"duration_h": -1.0}, {"chemical": "ethanol"}, {"temperature_c": float("nan")},
])
def test_material_conditions_cannot_be_extrapolated_or_arbitrarily_derated(updates):
    from ima.materials.catalog import validate_material
    inputs = engineering_inputs()
    inputs["conditions"].update(updates)
    assert validate_material(inputs["material"], inputs["conditions"])


@pytest.mark.parametrize("updates", [
    {"elastic_modulus_mpa": 0}, {"allowable_stress_mpa": -1}, {"allowable_strain": 2.0},
    {"elastic_modulus_mpa": float("inf")}, {"fiber_fraction_pct": 101.0},
    {"fiber_fraction_pct": -1.0}, {"allowable_stress_mpa": True},
])
def test_invalid_or_percentage_strain_material_values_are_rejected(updates):
    from ima.materials.catalog import validate_material
    inputs = engineering_inputs()
    inputs["material"].update(updates)
    assert validate_material(inputs["material"], inputs["conditions"])


def test_fiber_reinforced_material_requires_direction_and_directional_data():
    from ima.materials.catalog import validate_material
    inputs = engineering_inputs()
    inputs["material"].update(fiber_fraction_pct=30.0, direction_basis="")
    inputs["conditions"]["fiber_direction"] = "unknown"
    errors = validate_material(inputs["material"], inputs["conditions"])
    assert "direction_basis" in " ".join(errors)
    assert "fiber_direction" in " ".join(errors)
    inputs["material"]["direction_basis"] = "Directional values measured parallel to selected fiber direction"
    inputs["conditions"]["fiber_direction"] = "parallel to effective bending direction, manually confirmed"
    assert validate_material(inputs["material"], inputs["conditions"]) == []


@pytest.mark.parametrize("basis", [
    "Anisotropic directional measured values parallel to effective bending direction",
    "anisotropic directional test data, selected orientation and state",
    "对应弯曲方向的各向异性实测材料资料",
])
def test_legitimate_anisotropic_directional_basis_is_not_rejected_as_isotropic(basis):
    from ima.materials.catalog import validate_material
    inputs = engineering_inputs()
    inputs["material"].update(fiber_fraction_pct=30.0, direction_basis=basis)
    inputs["conditions"]["fiber_direction"] = "parallel to effective bending direction, manually confirmed"
    assert validate_material(inputs["material"], inputs["conditions"]) == []


@pytest.mark.parametrize("basis", [
    "isotropic", "ISOTROPIC assumed for all directions", "Assumed isotropic data without orientation",
    "各向同性", "材料按各向同性假设使用",
])
def test_isotropic_assumption_is_not_directional_material_evidence_for_fibers(basis):
    from ima.materials.catalog import validate_material
    inputs = engineering_inputs()
    inputs["material"].update(fiber_fraction_pct=30.0, direction_basis=basis)
    inputs["conditions"]["fiber_direction"] = "parallel to effective bending direction, manually confirmed"
    errors = validate_material(inputs["material"], inputs["conditions"])
    assert "direction_basis" in " ".join(errors)


def test_cantilever_matches_independent_reference_in_mm_n_and_mpa():
    from ima.calculations.engine import calculate
    result = calculate("cantilever", **engineering_inputs())
    assert result["status"] == "within_model"
    assert result["missing"] == []
    assert result["values"]["inertia_mm4"] == pytest.approx(6.6666667)
    assert result["values"]["stress_mpa"] == pytest.approx(3.0)
    assert result["values"]["deflection_mm"] == pytest.approx(0.2)
    assert result["values"]["min_thickness_stress_mm"] == pytest.approx(1.095445115)
    assert result["values"]["min_thickness_deflection_mm"] == pytest.approx(1.473612599)
    assert "MIT" in result["source"]
    assert "I" in result["formula"]
    assert "所选" in " ".join(result["assumptions"])


@pytest.mark.parametrize("location,key", [
    ("material", "elastic_modulus_mpa"), ("material", "allowable_stress_mpa"),
    ("geometry", "allowable_deflection_mm"), ("geometry", "geometry_confirmed"),
    ("support", "face_ids"), ("load", "direction"),
])
def test_missing_essential_cantilever_inputs_never_report_within_model(location, key):
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    del inputs[location][key]
    result = calculate("cantilever", **inputs)
    assert result["status"] == "incomplete"
    assert result["missing"]
    assert result["values"] == {}


@pytest.mark.parametrize("field,value", [
    ("length_mm", 0), ("width_mm", -1), ("thickness_mm", float("nan")),
    ("thickness_mm", True), ("geometry_confirmed", 1), ("allowable_deflection_mm", 0),
])
def test_invalid_geometry_does_not_generate_structural_results(field, value):
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    inputs["geometry"][field] = value
    result = calculate("cantilever", **inputs)
    assert result["status"] == "incomplete"
    assert result["values"] == {}

@pytest.mark.parametrize("location,updates", [
    ("support", {"body_id": "part-2"}), ("load", {"body_id": "part-2"}),
    ("conditions", {"temperature_c": 60}), ("conditions", {"duration_h": 8}),
    ("conditions", {"chemical": "oil"}),
    ("material", {"fiber_fraction_pct": 30, "direction_basis": ""}),
])
def test_wrong_instance_or_material_conditions_never_pass(location, updates):
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    inputs[location].update(updates)
    result = calculate("cantilever", **inputs)
    assert result["status"] == "incomplete"
    assert result["missing"]


def test_cantilever_compares_both_stress_and_deflection_limits():
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    inputs["material"]["allowable_stress_mpa"] = 2.0
    inputs["geometry"]["allowable_deflection_mm"] = 0.1
    result = calculate("cantilever", **inputs)
    assert result["status"] == "exceeds"
    assert result["values"]["stress_utilization"] == pytest.approx(1.5)
    assert result["values"]["deflection_utilization"] == pytest.approx(2.0)


@pytest.mark.parametrize("kind", ["pressure", "torque", "displacement"])
def test_cantilever_does_not_treat_pressure_torque_or_displacement_as_force(kind):
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    inputs["load"]["kind"] = kind
    assert calculate("cantilever", **inputs)["status"] == "not_applicable"


@pytest.mark.parametrize("location,updates", [
    ("load", {"face_ids": [2, 3], "distribution": "total"}),
    ("load", {"face_ids": [2, 3], "distribution": "per_target"}),
    ("support", {"face_ids": [1, 3]}),
    ("geometry", {"length_mm": 19.9}),
])
def test_beam_model_rejects_multiple_targets_and_non_slender_geometry(location, updates):
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    inputs[location].update(updates)
    assert calculate("cantilever", **inputs)["status"] == "not_applicable"


def test_large_deflection_is_outside_linear_model_with_an_explicit_editable_guard():
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    inputs["load"]["magnitude"] = 10.0
    result = calculate("cantilever", **inputs)
    assert result["status"] == "not_applicable"
    assert result["values"]["deflection_mm"] == pytest.approx(2.0)
    assert "small_deflection_limit_ratio" in " ".join(result["assumptions"])
    inputs["geometry"]["small_deflection_limit_ratio"] = 0.1
    assert calculate("cantilever", **inputs)["status"] == "not_applicable"


def test_loose_small_deflection_guard_cannot_allow_quarter_length_displacement():
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    inputs["load"]["magnitude"] = 25.0
    inputs["material"]["allowable_stress_mpa"] = 100.0
    inputs["geometry"].update(allowable_deflection_mm=10.0, small_deflection_limit_ratio=0.5)
    result = calculate("cantilever", **inputs)
    assert result["status"] == "not_applicable"
    assert result["values"] == {}
    assert "small_deflection_limit_ratio" in " ".join(result["missing"])


@pytest.mark.parametrize("template", ["cantilever", "snap"])
@pytest.mark.parametrize("ratio", [0.050001, 0.1, 0.5, 1.0])
def test_small_deflection_guard_cannot_be_relaxed_above_engineering_model_limit(template, ratio):
    from ima.calculations.engine import calculate
    inputs = engineering_inputs() if template == "cantilever" else snap_inputs()
    inputs["geometry"]["small_deflection_limit_ratio"] = ratio
    assert calculate(template, **inputs)["status"] == "not_applicable"


def test_small_deflection_guard_can_be_tightened_and_accepts_its_exact_boundary():
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    inputs["geometry"]["small_deflection_limit_ratio"] = 0.01
    assert calculate("cantilever", **inputs)["status"] == "within_model"
    inputs["geometry"]["small_deflection_limit_ratio"] = 0.005
    result = calculate("cantilever", **inputs)
    assert result["status"] == "not_applicable"
    assert result["values"]["deflection_mm"] == pytest.approx(0.2)


def test_snap_allowable_displacement_and_elastic_assembly_force_are_distinct():
    from ima.calculations.engine import calculate
    result = calculate("snap", **snap_inputs())
    assert result["status"] == "within_model"
    assert result["values"]["allowable_displacement_mm"] == pytest.approx(2.68)
    assert result["values"]["required_displacement_mm"] == pytest.approx(0.5)
    assert result["values"]["max_thickness_mm"] == pytest.approx(10.72)
    assert result["values"]["assembly_force_n"] == pytest.approx(2.5)
    assert "0.67" in result["formula"]
    assert "Covestro" in result["source"]


def test_snap_can_check_allowable_strain_without_inventing_modulus_or_stress():
    from ima.calculations.engine import calculate
    inputs = snap_inputs()
    del inputs["material"]["elastic_modulus_mpa"]
    del inputs["material"]["allowable_stress_mpa"]
    result = calculate("snap", **inputs)
    assert result["status"] == "within_model"
    assert "assembly_force_n" not in result["values"]


@pytest.mark.parametrize("location,key", [("material", "allowable_strain"),
                                          ("geometry", "required_displacement_mm")])
def test_snap_requires_allowable_strain_and_required_assembly_displacement(location, key):
    from ima.calculations.engine import calculate
    inputs = snap_inputs()
    del inputs[location][key]
    assert calculate("snap", **inputs)["status"] == "incomplete"


def test_snap_reports_required_displacement_above_allowable_as_exceeds():
    from ima.calculations.engine import calculate
    inputs = snap_inputs()
    inputs["material"]["allowable_strain"] = 0.002
    assert calculate("snap", **inputs)["status"] == "exceeds"


def test_snap_displacement_load_and_geometry_cannot_disagree():
    from ima.calculations.engine import calculate
    inputs = snap_inputs()
    inputs["load"]["magnitude"] = 0.7
    result = calculate("snap", **inputs)
    assert result["status"] == "incomplete"
    assert "required_displacement_mm" in " ".join(result["missing"])


def test_snap_does_not_interpret_force_as_assembly_displacement():
    from ima.calculations.engine import calculate
    assert calculate("snap", **engineering_inputs())["status"] == "not_applicable"


def test_unknown_template_is_explicitly_not_applicable():
    from ima.calculations.engine import calculate
    result = calculate("boss_pullout", **engineering_inputs())
    assert result["status"] == "not_applicable"
    assert result["missing"]


def test_calculation_does_not_modify_user_inputs_or_material_catalog():
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    before = deepcopy(inputs)
    calculate("cantilever", **inputs)
    assert inputs == before


@pytest.mark.parametrize("direction", ["不适用", "未提供", "none", "N/A", "未知"])
def test_unknown_or_inapplicable_direction_does_not_count_as_fiber_evidence(direction):
    from ima.materials.catalog import validate_material
    inputs = engineering_inputs()
    inputs["material"].update(fiber_fraction_pct=30.0,
                              direction_basis="Directional measured values for the selected orientation")
    inputs["conditions"]["fiber_direction"] = direction
    assert validate_material(inputs["material"], inputs["conditions"])


@pytest.mark.parametrize("source", ["未提供", "N/A", "none"])
def test_placeholder_source_does_not_count_as_material_provenance(source):
    from ima.materials.catalog import validate_material
    inputs = engineering_inputs()
    inputs["material"]["source"] = source
    assert validate_material(inputs["material"], inputs["conditions"])


def test_exact_cantilever_limit_is_within_the_selected_model():
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    inputs["material"]["allowable_stress_mpa"] = 3.0
    inputs["geometry"]["allowable_deflection_mm"] = 0.2
    assert calculate("cantilever", **inputs)["status"] == "within_model"


@pytest.mark.parametrize("template", ["cantilever", "snap"])
def test_extreme_dimensions_never_return_infinite_or_nan_results(template):
    from ima.calculations.engine import calculate
    inputs = engineering_inputs() if template == "cantilever" else snap_inputs()
    inputs["geometry"].update(length_mm=1e250, thickness_mm=1e-100)
    result = calculate(template, **inputs)
    assert result["status"] == "incomplete"
    assert result["values"] == {}


@pytest.mark.parametrize("record", ["geometry", "material", "conditions", "load", "support"])
def test_malformed_record_is_reported_without_crashing(record):
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    inputs[record] = None
    assert calculate("cantilever", **inputs)["status"] == "incomplete"
def test_finite_inputs_cannot_hide_intermediate_overflow_as_zero_deflection():
    from ima.calculations.engine import calculate
    inputs = engineering_inputs()
    inputs["geometry"].update(length_mm=1000, width_mm=1e5, thickness_mm=1, allowable_deflection_mm=1e-13)
    inputs["material"].update(elastic_modulus_mpa=1e306, allowable_stress_mpa=1e300)
    inputs["load"]["magnitude"] = 1e290
    result = calculate("cantilever", **inputs)
    assert result["status"] == "incomplete"
    assert result["values"] == {}
