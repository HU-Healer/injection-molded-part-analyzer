import pytest
from tests.cad_fixtures import plate, compound, write_step


def test_real_step_exact_plate_metrics(tmp_path):
    from ima.cad.step_reader import read_step
    doc = read_step(write_step(plate(), tmp_path / "中文板.step"))
    assert len(doc.project.bodies) == 1
    body = doc.project.bodies[0]
    assert body.dimensions == pytest.approx([20, 10, 2], abs=1e-5)
    assert body.volume_mm3 == pytest.approx(400)
    assert body.area_mm2 == pytest.approx(520)
    assert body.face_count == 6
    assert doc.project.source_units


def test_multiple_solids_are_not_merged(tmp_path):
    from ima.cad.step_reader import read_step
    doc = read_step(write_step(compound([plate(), plate(z=2.5)]), tmp_path / "two.step"))
    assert len(doc.project.bodies) == 2
    assert len({b.id for b in doc.project.bodies}) == 2
    assert all(b.volume_mm3 == pytest.approx(400) for b in doc.project.bodies)


def test_corrupt_and_empty_input_are_readable_errors(tmp_path):
    from ima.cad.step_reader import read_step, ImportFailure
    path = tmp_path / "bad.step"
    path.write_text("not STEP")
    with pytest.raises(ImportFailure):
        read_step(path)


def test_assembly_instances_have_separate_identity_and_world_locations(tmp_path):
    from ima.cad.step_reader import read_step
    from tests.cad_fixtures import write_assembly
    doc = read_step(write_assembly(tmp_path / "assembly.step"))
    a, b = doc.project.bodies
    assert a.id != b.id
    assert a.definition_id == b.definition_id
    assert sorted([a.bbox[2], b.bbox[2]]) == pytest.approx([0, 10])
    a.settings.load["magnitude"] = 4
    assert b.settings.load == {}


def test_open_surface_is_not_solid_and_not_included(tmp_path):
    from ima.cad.step_reader import read_step
    from ima.cad.topology import faces
    doc = read_step(write_step(faces(plate())[0], tmp_path / "surface.step"))
    assert len(doc.project.bodies) == 1
    assert doc.project.bodies[0].kind == "surface"
    assert doc.project.bodies[0].volume_mm3 is None
    assert not doc.project.bodies[0].included


def test_inch_export_normalizes_to_mm(tmp_path):
    from ima.cad.step_reader import read_step
    from OCP.Interface import Interface_Static
    from OCP.STEPControl import STEPControl_Writer
    STEPControl_Writer()  # Initialize STEP parameter registry.
    Interface_Static.SetCVal_s("write.step.unit", "INCH")
    try:
        # In this pinned binding the writer labels numerical geometry as INCH;
        # provide actual inch coordinates to make the independent known fixture.
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        inch_shape = BRepPrimAPI_MakeBox(20 / 25.4, 10 / 25.4, 2 / 25.4).Shape()
        doc = read_step(write_step(inch_shape, tmp_path / "inch.step"))
        assert "inch" in [unit.lower() for unit in doc.project.source_units]
        assert doc.project.bodies[0].dimensions == pytest.approx([20, 10, 2], abs=1e-5)
    finally:
        Interface_Static.SetCVal_s("write.step.unit", "MM")


def test_explicit_source_unit_override_rescales_geometry(tmp_path):
    from ima.cad.step_reader import read_step
    path = write_step(plate(), tmp_path / "mislabeled.step")
    doc = read_step(path, unit_override="inch")
    assert doc.project.bodies[0].dimensions == pytest.approx([508, 254, 50.8], abs=1e-5)
    assert any("人工单位修正" in d for d in doc.project.diagnostics)


@pytest.mark.parametrize("override", [None, "inch"])
def test_missing_length_unit_is_rejected_even_with_angles_present(tmp_path, override):
    import re
    from ima.cad.step_reader import read_step, ImportFailure
    path = write_step(plate(), tmp_path / "unitless.step")
    content = path.read_text()
    length_label = re.search(r"#(\d+)\s*=\s*\(\s*LENGTH_UNIT", content).group(1)
    context_pattern = r"GLOBAL_UNIT_ASSIGNED_CONTEXT\s*\(\s*\(([^)]*)\)\)"
    context = re.search(context_pattern, content)
    assert context is not None
    assert "#" + length_label in context.group(1)
    content, count = re.subn(context_pattern, lambda match: "GLOBAL_UNIT_ASSIGNED_CONTEXT((" + ",".join(v for v in match.group(1).split(",") if v.strip() != "#" + length_label) + "))", content)
    assert count >= 1
    assert "#" + length_label not in re.search(context_pattern, content).group(1)
    path.write_text(content)
    with pytest.raises(ImportFailure, match="单位"):
        read_step(path, unit_override=override)
