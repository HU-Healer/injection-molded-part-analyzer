import pytest
from tests.cad_fixtures import plate, write_step
from ima.cad.step_reader import read_step


def test_meshed_exact_cache_roundtrip_preserves_refs_geometry_and_color(tmp_path):
    from ima.cad.import_cache import prepare_display_cache, load_display_cache
    from ima.cad.topology import volume, face_fingerprints
    doc = read_step(write_step(plate(), tmp_path / "original.step"))
    events = []
    manifest = prepare_display_cache(doc, tmp_path / "cache", progress=events.append)
    restored = load_display_cache(manifest, progress=events.append)
    assert restored.project.to_dict() == doc.project.to_dict()
    body = restored.project.bodies[0]
    assert volume(restored.geometries[body.id].shape) == pytest.approx(400)
    # Meshing changes OCCT's Checked flag, not source geometry or face order.
    # Source fingerprints remain the pre-display project identity; transport
    # validates its own post-mesh exact face hashes on both sides.
    assert face_fingerprints(restored.geometries[body.id]) == face_fingerprints(doc.geometries[body.id])
    assert restored.timings["triangles"] > 0
    assert restored.draft_candidates == doc.draft_candidates
    assert restored.draft_candidates[body.id][0]["projected_area_mm2"] == pytest.approx(200)
    assert body.settings.draft_axis is None and not body.settings.draft_confirmed
    from ima.application.service import ApplicationService
    analyzed = ApplicationService().analyze(restored, [])
    assert analyzed.draft_candidates == restored.draft_candidates
    assert analyzed.timings == restored.timings
    assert max(e.percent for e in events) < 100


def test_corrupt_display_cache_is_rejected_before_publication(tmp_path):
    from ima.cad.import_cache import prepare_display_cache, load_display_cache
    doc = read_step(write_step(plate(), tmp_path / "original.step"))
    manifest = prepare_display_cache(doc, tmp_path / "cache")
    (manifest.parent / "body-00000.bin").write_bytes(b"bad")
    with pytest.raises(ValueError, match="校验|缓存"):
        load_display_cache(manifest)
