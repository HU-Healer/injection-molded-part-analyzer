import math

import pytest

from ima.domain.models import Body, Feature


def body_with_rib(thickness=1, height=5, state="confirmed"):
    body = Body("body", "主体", "solid")
    body.settings.material = {"family": "ABS", "fiber_fraction_pct": 0}
    body.settings.nominal_thickness_mm = 2
    body.settings.nominal_confirmed = True
    body.features = [Feature("body/rib:1", body.id, "rib", [1, 2],
                             {"thickness_mm": thickness, "height_mm": height, "length_mm": 14}, state=state)]
    return body


def evaluate(body):
    from ima.rules.engine import evaluate as run
    return run(body)


def rule(body, suffix):
    return next(f for f in evaluate(body) if f.id.endswith("/" + suffix))


@pytest.mark.parametrize("thickness", [0.8, 1.2])
def test_rib_thickness_reference_includes_exact_boundaries(thickness):
    finding = rule(body_with_rib(thickness), "R-02")
    assert finding.status == "reference"
    assert "0.8" in finding.suggestion and "1.2" in finding.suggestion
    assert "0.4" in finding.formula and "0.6" in finding.formula


@pytest.mark.parametrize("thickness", [0.79, 1.21])
def test_rib_thickness_excess_is_only_source_reference(thickness):
    finding = rule(body_with_rib(thickness), "R-02")
    assert finding.status == "exceeds_reference"
    assert "强度" in finding.conditions


def test_height_branches_keep_different_denominators():
    body = body_with_rib(1, 5)
    body.settings.rib_height_branch = "3tr"
    first = rule(body, "R-03")
    assert first.status == "exceeds_reference" and "3" in first.suggestion
    assert "t_r" in first.formula and "26" in first.source
    body.settings.rib_height_branch = "3T"
    second = rule(body, "R-03")
    assert second.status == "reference" and "6" in second.suggestion
    assert "3 × T" in second.formula and "6" in second.source


def test_unknown_height_branch_is_incomplete():
    body = body_with_rib()
    body.settings.rib_height_branch = "average"
    assert rule(body, "R-03").status == "incomplete"


@pytest.mark.parametrize("nominal,confirmed,status", [(None, False, "incomplete"), (2, False, "needs_confirmation"), (0, True, "incomplete"), (math.nan, True, "incomplete")])
def test_rib_missing_or_unconfirmed_nominal_never_reports_reference(nominal, confirmed, status):
    body = body_with_rib()
    body.settings.nominal_thickness_mm = nominal
    body.settings.nominal_confirmed = confirmed
    assert rule(body, "R-02").status == status


@pytest.mark.parametrize("family,low,high", [("ABS", 1.143, 3.556), ("POM", 0.762, 3.048), ("PA", 0.762, 2.921), ("PC", 1.016, 3.81), ("PP", 0.635, 3.81)])
def test_material_wall_ranges_preserve_original_inch_conversion(family, low, high):
    body = body_with_rib()
    body.features = []
    body.settings.material["family"] = family
    body.settings.nominal_thickness_mm = low
    assert rule(body, "R-01").status == "reference"
    body.settings.nominal_thickness_mm = high
    assert rule(body, "R-01").status == "reference"
    body.settings.nominal_thickness_mm = low - 0.001
    assert rule(body, "R-01").status == "exceeds_reference"
    assert "英寸" in rule(body, "R-01").conditions


@pytest.mark.parametrize("material", [{"family": "PA", "fiber_fraction_pct": 30}, {"family": "PA", "gf_percent": 30}, {"family": "PC", "fiber_fraction_pct": 20}, {"family": "PA6-GF30"}, {"family": "PBT"}])
def test_unmatched_or_reinforced_material_does_not_use_generic_wall_range(material):
    body = body_with_rib()
    body.settings.material = material
    assert rule(body, "R-01").status == "incomplete"


def test_unconfirmed_feature_keeps_measurement_and_range_but_requires_confirmation():
    finding = rule(body_with_rib(1.3, state="candidate"), "R-02")
    assert finding.status == "needs_confirmation"
    assert "1.3" in finding.measured
    assert "0.8" in finding.suggestion and "1.2" in finding.suggestion


def test_rejected_feature_is_not_evaluated_and_existing_results_are_not_mutated():
    body = body_with_rib(state="rejected")
    body.findings = []
    result = evaluate(body)
    assert all(f.feature_id == "" for f in result)
    assert body.findings == []


def test_boss_formula_measures_ring_and_never_claims_pullout_strength():
    body = body_with_rib()
    body.features = [Feature("boss", body.id, "boss", [3, 4], {"outer_diameter_mm": 12, "inner_diameter_mm": 8, "wall_mm": 99, "height_mm": 10, "coaxial_same_section": True}, state="confirmed")]
    finding = rule(body, "R-04")
    assert finding.status == "reference"
    assert "t_b = 2" in finding.measured
    assert "同高度" in finding.conditions and "拉拔" in finding.conditions
    assert finding.face_ids == [3, 4]


def test_noncoaxial_boss_cannot_use_ring_wall_formula():
    body = body_with_rib()
    body.features = [Feature("boss", body.id, "boss", dimensions={"outer_diameter_mm": 12, "inner_diameter_mm": 8, "coaxial_same_section": False}, state="confirmed")]
    assert rule(body, "R-04").status == "incomplete"


def test_manual_boss_diameters_need_same_section_confirmation():
    body = body_with_rib()
    body.features = [Feature("boss", body.id, "boss", dimensions={"outer_diameter_mm": 12, "inner_diameter_mm": 8}, state="confirmed", origin="manual")]
    finding = rule(body, "R-04")
    assert finding.status == "needs_confirmation"
    assert "待确认" in finding.measured


def snap_body():
    body = body_with_rib()
    body.features = [Feature("snap", body.id, "snap", dimensions={"effective_length_mm": 20, "width_mm": 6, "thickness_mm": 2}, state="confirmed")]
    body.settings.calculation["geometry_confirmed"] = True
    return body


def test_snap_missing_mating_displacement_and_allowable_strain_is_incomplete():
    finding = rule(snap_body(), "R-05")
    assert finding.status == "incomplete"
    assert "扣合位移" in finding.suggestion and "许用应变" in finding.suggestion


def test_snap_reference_is_conditional_and_uses_material_allowable_strain():
    body = snap_body()
    body.settings.material["allowable_strain"] = 0.02
    body.settings.calculation["required_displacement_mm"] = 2
    finding = rule(body, "R-05")
    assert finding.status == "reference"
    assert "2.68" in finding.suggestion
    body.settings.calculation["required_displacement_mm"] = 3
    assert rule(body, "R-05").status == "exceeds_reference"


def test_snap_unconfirmed_equivalent_geometry_requires_confirmation():
    body = snap_body()
    body.settings.material["allowable_strain"] = 0.02
    body.settings.calculation.update(geometry_confirmed=False, required_displacement_mm=2)
    assert rule(body, "R-05").status == "needs_confirmation"


def test_snap_finite_inputs_with_overflowing_result_are_incomplete():
    body = snap_body()
    body.features[0].dimensions["effective_length_mm"] = 1e308
    body.settings.material["allowable_strain"] = 0.02
    body.settings.calculation["required_displacement_mm"] = 2
    finding = rule(body, "R-05")
    assert finding.status == "incomplete"
    assert "范围" in finding.suggestion


def test_height_finite_input_with_overflowing_limit_is_incomplete():
    body = body_with_rib()
    body.settings.rib_height_branch = "3T"
    body.settings.nominal_thickness_mm = 1e308
    assert rule(body, "R-03").status == "incomplete"


def test_all_rule_outputs_have_source_version_conditions_and_no_pass_status():
    findings = evaluate(body_with_rib())
    assert findings
    for finding in findings:
        assert finding.source and "https://" in finding.source
        assert "v0.1-candidate" in finding.source
        assert finding.conditions
        assert finding.status in {"reference", "exceeds_reference", "incomplete", "needs_confirmation"}
