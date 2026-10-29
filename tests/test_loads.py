from copy import deepcopy

import pytest


def load_inputs():
    return (
        {"body_id": "part-1", "face_ids": [2], "kind": "force", "magnitude": 1.0,
         "direction": [0.0, 0.0, 1.0], "distribution": "single"},
        {"body_id": "part-1", "face_ids": [1], "kind": "fixed"},
    )


def test_valid_single_face_force_and_fixed_support():
    from ima.loads.validation import validate_loads
    load, support = load_inputs()
    assert validate_loads("part-1", 6, load, support) == []


@pytest.mark.parametrize("target", ["load", "support"])
def test_loads_do_not_cross_body_or_assembly_instance(target):
    from ima.loads.validation import validate_loads
    load, support = load_inputs()
    (load if target == "load" else support)["body_id"] = "part-2"
    errors = validate_loads("part-1", 6, load, support)
    assert errors
    assert "body_id" in " ".join(errors)


@pytest.mark.parametrize("faces", [[], [0], [-1], [7], [1.5], [True], ["2"], [2, 2], None])
def test_face_indices_are_unique_one_based_and_in_the_selected_body(faces):
    from ima.loads.validation import validate_loads
    load, support = load_inputs()
    load["face_ids"] = faces
    assert validate_loads("part-1", 6, load, support)


@pytest.mark.parametrize("magnitude", [0, -1, float("nan"), float("inf"), True, "1", None])
def test_magnitude_requires_a_finite_positive_number(magnitude):
    from ima.loads.validation import validate_loads
    load, support = load_inputs()
    load["magnitude"] = magnitude
    assert validate_loads("part-1", 6, load, support)


@pytest.mark.parametrize("direction", [[0, 0, 0], [0, 1], [0, float("nan"), 1], [True, 0, 1], "0,0,1", None])
def test_direction_requires_three_finite_components_and_nonzero_length(direction):
    from ima.loads.validation import validate_loads
    load, support = load_inputs()
    load["direction"] = direction
    assert validate_loads("part-1", 6, load, support)


def test_multi_face_load_requires_explicit_total_or_per_target_distribution():
    from ima.loads.validation import validate_loads
    load, support = load_inputs()
    load["face_ids"] = [2, 3]
    assert validate_loads("part-1", 6, load, support)
    for distribution in ("total", "per_target"):
        load["distribution"] = distribution
        assert validate_loads("part-1", 6, load, support) == []
    del load["distribution"]
    assert validate_loads("part-1", 6, load, support)


@pytest.mark.parametrize("kind", ["force", "pressure", "torque", "displacement"])
def test_validation_recognizes_load_kinds_without_implying_a_calculation_template(kind):
    from ima.loads.validation import validate_loads
    load, support = load_inputs()
    load["kind"] = kind
    assert validate_loads("part-1", 6, load, support) == []


def test_support_is_required_and_load_cannot_act_on_a_fixed_face():
    from ima.loads.validation import validate_loads
    load, support = load_inputs()
    assert validate_loads("part-1", 6, load, {})
    support["face_ids"] = [2]
    assert validate_loads("part-1", 6, load, support)


@pytest.mark.parametrize("kind", ["pinned", "", None])
def test_only_explicit_fixed_support_is_supported(kind):
    from ima.loads.validation import validate_loads
    load, support = load_inputs()
    support["kind"] = kind
    assert validate_loads("part-1", 6, load, support)


@pytest.mark.parametrize("body_id,face_count", [("", 6), ("part-1", 0), ("part-1", 1.5), ("part-1", True)])
def test_invalid_selected_body_or_topology_is_rejected(body_id, face_count):
    from ima.loads.validation import validate_loads
    load, support = load_inputs()
    assert validate_loads(body_id, face_count, load, support)


def test_validation_does_not_modify_user_inputs():
    from ima.loads.validation import validate_loads
    load, support = load_inputs()
    before = deepcopy((load, support))
    validate_loads("part-1", 6, load, support)
    assert (load, support) == before
