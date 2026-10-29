"""Synthetic transport identity, including legitimate and unsafe locations."""
import hashlib
import json
import pytest

from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BinTools import BinTools
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape, TopoDS_Compound
from OCP.gp import gp_Vec

from ima.cad.import_cache import prepare_display_cache, load_display_cache
from ima.cad.step_reader import CadDocument
from ima.cad.topology import BodyGeometry, faces, bounds, area, volume, explore, face_fingerprints
from ima.domain.models import Body, Project


def document_for(shape):
    geometry = BodyGeometry(shape, faces(shape))
    solid = bool(explore(shape, TopAbs_SOLID))
    body = Body(id="synthetic", name="合成缓存验证样件", kind="solid" if solid else "surface", bbox=bounds(shape), area_mm2=area(shape), volume_mm3=volume(shape) if solid else None, face_count=len(geometry.faces), face_fingerprints=face_fingerprints(geometry))
    body.settings.load = {"body_id": body.id, "face_ids": [1]}
    return CadDocument(Project(source_name="synthetic-only", bodies=[body]), {body.id: geometry})


def located_surface():
    from scripts.diagnose_cache_roundtrip import synthetic_shapes
    return next(shape for name, shape in synthetic_shapes() if name == "located-surface")


def rewrite_shape(manifest, operation):
    data = json.loads(manifest.read_text(encoding="utf-8"))
    item = data["items"][0]
    path = manifest.parent / item["file"]
    shape = TopoDS_Shape()
    assert BinTools.Read_s(shape, str(path))
    changed = operation(shape)
    assert BinTools.Write_s(changed, str(path))
    # A file hash alone is insufficient to prove semantic face identity.
    item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_located_bspline_roundtrip_preserves_face_ids_and_original_project(tmp_path):
    document = document_for(located_surface())
    before = document.project.to_dict()
    manifest = prepare_display_cache(document, tmp_path)
    restored = load_display_cache(manifest)
    assert restored.project.to_dict() == before
    body = restored.project.bodies[0]
    assert body.settings.load["face_ids"] == [1]
    assert body.face_fingerprints == before["bodies"][0]["face_fingerprints"]
    assert len(restored.geometries[body.id].faces) == 1
    assert area(restored.geometries[body.id].shape) == pytest.approx(body.area_mm2, rel=1e-13)


@pytest.mark.parametrize("name", ["sphere-seam", "torus-seams", "cone-degenerate", "shared-edges-hole", "nurbs-solid", "bspline-free", "bspline-trim", "located-box", "located-cylinder", "compound-location", "powered-location", "transformed-nurbs", "reversed-nurbs", "analytic-axis-rounding"])
def test_complex_exact_cache_roundtrips_without_renumbering(tmp_path, name):
    from scripts.diagnose_cache_roundtrip import synthetic_shapes
    shape = next(shape for kind, shape in synthetic_shapes() if kind == name)
    document = document_for(shape)
    original = document.project.to_dict()
    restored = load_display_cache(prepare_display_cache(document, tmp_path))
    assert restored.project.to_dict() == original
    assert len(restored.geometries["synthetic"].faces) == document.project.bodies[0].face_count


def test_analytic_axis_reconstruction_reproduces_old_raw_sha_failure_but_keeps_refs(tmp_path):
    from scripts.diagnose_cache_roundtrip import synthetic_shapes
    shape = next(shape for kind, shape in synthetic_shapes() if kind == "analytic-axis-rounding")
    document = document_for(shape)
    manifest = prepare_display_cache(document, tmp_path)
    decoded = TopoDS_Shape()
    assert BinTools.Read_s(decoded, str(tmp_path / "body-00000.bin"))
    # The 0.3.1 rule rejects the same face because a native analytic axis is
    # rebuilt. This regression uses no customer geometry or relaxed hash.
    assert face_fingerprints(document.geometries["synthetic"]) != face_fingerprints(BodyGeometry(decoded, faces(decoded)))
    restored = load_display_cache(manifest)
    assert restored.project.to_dict() == document.project.to_dict()
    assert restored.project.bodies[0].settings.load["face_ids"] == [1]


@pytest.mark.parametrize("change", ["order", "tolerance", "location", "orientation"])
def test_semantic_cache_changes_are_rejected_even_if_file_hash_is_updated(tmp_path, change):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    document = document_for(BRepPrimAPI_MakeBox(32, 22, 8).Shape() if change != "location" else located_surface())
    manifest = prepare_display_cache(document, tmp_path)
    def mutate(shape):
        if change == "order":
            result, builder = TopoDS_Compound(), BRep_Builder()
            builder.MakeCompound(result)
            for face in reversed(faces(shape)):
                builder.Add(result, face)
            return result
        if change == "tolerance":
            BRep_Builder().UpdateFace(faces(shape)[0], 1e-3)
            return shape
        if change == "orientation":
            return shape.Reversed()
        transform = shape.Location().Transformation()
        shift = transform.TranslationPart()
        transform.SetTranslationPart(gp_Vec(shift.X()+1e-4, shift.Y(), shift.Z()))
        return shape.Located(TopLoc_Location(transform))
    rewrite_shape(manifest, mutate)
    with pytest.raises(ValueError, match="面|位姿|校验"):
        load_display_cache(manifest)


def test_unexpected_single_ulp_location_change_is_rejected(tmp_path):
    import math
    document = document_for(located_surface())
    manifest = prepare_display_cache(document, tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    matrix = data["items"][0]["face_identities"][0]["locations"][0]["matrix"]
    matrix[1] = math.nextafter(matrix[1], math.inf)
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="位置解码校验"):
        load_display_cache(manifest)


@pytest.mark.parametrize("hidden_decomposition", [False, True])
def test_unsafe_location_drift_is_rejected_despite_exact_decode_prediction(tmp_path, hidden_decomposition):
    from OCP.Geom import Geom_BezierSurface
    from OCP.TColgp import TColgp_Array2OfPnt
    from OCP.TopoDS import TopoDS_Face, TopoDS
    from OCP.gp import gp_Pnt, gp_Trsf, gp_Ax1, gp_Dir
    from ima.cad.cache_identity import expected_face_identities, validate_face_identities
    points = TColgp_Array2OfPnt(1, 2, 1, 2)
    point = gp_Pnt(1e14, 2e14, -3e14)
    for i in (1, 2):
        for j in (1, 2):
            points.SetValue(i, j, gp_Pnt(point.X()+32*(i-1), point.Y()+22*(j-1), point.Z()))
    rotation = gp_Trsf()
    if hidden_decomposition:
        rotation.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(.7160594486272742, -.8950391231113886, .508363982317569)), 1.0675697346625794)
    else:
        rotation.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(1, 2, 3)), .371)
    q = point.Transformed(rotation)
    translation = gp_Trsf()
    translation.SetTranslation(gp_Vec(-q.X(), -q.Y(), -q.Z()))
    face = TopoDS_Face()
    if hidden_decomposition:
        BRep_Builder().MakeFace(face, Geom_BezierSurface(points), TopLoc_Location(), 1e-7)
        face = TopoDS.Face_s(face.Moved(TopLoc_Location(rotation)))
    else:
        BRep_Builder().MakeFace(face, Geom_BezierSurface(points), TopLoc_Location(rotation), 1e-7)
        face = TopoDS.Face_s(face.Moved(TopLoc_Location(translation)))
    geometry = BodyGeometry(face, [face])
    path = tmp_path / "synthetic-large-local-frame.bin"
    assert BinTools.Write_s(face, str(path))
    with pytest.raises(ValueError, match="位置传输偏差"):
        expected_face_identities(geometry, bounds(face), path)
