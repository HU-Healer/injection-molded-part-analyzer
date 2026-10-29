import pytest


def test_settings_are_independent_and_visibility_does_not_change_scope():
    from ima.domain.models import Body, Project
    a = Body(id="a", name="A", kind="solid")
    b = Body(id="b", name="B", kind="solid")
    a.visible = False
    a.settings.material["family"] = "PP"
    assert a.included
    assert b.settings.material == {}
    project = Project(source_name="sample.step", bodies=[a, b])
    assert Project.from_dict(project.to_dict()).bodies[0].visible is False


def test_units_reject_unknown_and_convert_inch():
    from ima.domain.units import length_mm
    assert length_mm(1, "inch") == 25.4
    with pytest.raises(ValueError, match="单位"):
        length_mm(1, "mystery")
