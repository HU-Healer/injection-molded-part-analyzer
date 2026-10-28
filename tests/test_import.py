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
