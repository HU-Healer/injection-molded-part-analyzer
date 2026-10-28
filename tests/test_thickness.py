import pytest
from tests.cad_fixtures import plate, tube
from ima.cad.topology import BodyGeometry, faces


def test_plate_thickness_is_material_segment_not_nearby_air_gap():
    from ima.geometry.thickness import analyze_thickness
    shape = plate()
    result = analyze_thickness(BodyGeometry(shape, faces(shape)))
    assert result["status"] == "sampled"
    assert result["nominal_mm"] == pytest.approx(2, abs=0.001)
    assert result["coverage"] > 0.99
    assert min(s["thickness_mm"] for s in result["samples"]) == pytest.approx(2)


def test_cylinder_wall_uses_first_material_exit():
    from ima.geometry.thickness import analyze_thickness
    shape = tube()
    result = analyze_thickness(BodyGeometry(shape, faces(shape)))
    cylinder_samples = [s["thickness_mm"] for s in result["samples"] if s["surface"] == "cylinder"]
    assert cylinder_samples
    assert cylinder_samples == pytest.approx([2] * len(cylinder_samples), abs=0.001)


def test_open_face_has_no_physical_thickness():
    from ima.geometry.thickness import analyze_thickness
    face = faces(plate())[0]
    result = analyze_thickness(BodyGeometry(face, [face]))
    assert result["status"] == "not_applicable"
    assert not result["samples"]


def test_cancellation_never_returns_success():
    from ima.geometry.thickness import analyze_thickness, AnalysisCancelled
    shape = plate()
    with pytest.raises(AnalysisCancelled):
        analyze_thickness(BodyGeometry(shape, faces(shape)), cancel=lambda: True)


def test_same_solid_cavity_is_not_accumulated_as_material():
    from ima.geometry.thickness import analyze_thickness
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.gp import gp_Pnt
    outer = BRepPrimAPI_MakeBox(20, 10, 12).Shape()
    cutout = BRepPrimAPI_MakeBox(gp_Pnt(2, 2, 2), 16, 6, 11).Shape()
    shape = BRepAlgoAPI_Cut(outer, cutout).Shape()
    result = analyze_thickness(BodyGeometry(shape, faces(shape)))
    assert result["nominal_mm"] == pytest.approx(2, abs=0.001)
    # Select lateral wall normals that face the cavity, excluding the top rim
    # and solid corner strips (their normal chord can legitimately be longer).
    across_cavity = [s for s in result["samples"] if (abs(s["start"][0]) < 1e-6 or abs(s["start"][0] - 20) < 1e-6) and 2 < s["start"][1] < 8 and 3 < s["start"][2] < 11 and abs(s["end"][2] - s["start"][2]) < 1e-6]
    assert across_cavity
    assert [s["thickness_mm"] for s in across_cavity] == pytest.approx([2] * len(across_cavity), abs=0.001)
