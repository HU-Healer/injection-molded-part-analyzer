import pytest
from ima.application.service import ApplicationService
from ima.cad.import_cache import prepare_display_cache, load_display_cache
from ima.cad.step_reader import read_step
from ima.cad.session_import_cache import cache_hint, reuse_step_cache, stamp_step_cache
from tests.cad_fixtures import plate, write_step


def test_preview_isolated_from_exact_geometry(tmp_path, monkeypatch):
    source = write_step(plate(), tmp_path / "preview.step")
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected engineering computation")
    for name in ("bounds", "face_fingerprints", "area", "volume"):
        monkeypatch.setattr("ima.cad.step_reader." + name, forbidden)
    for name in ("expected_face_identities", "validate_face_identities", "recommend"):
        monkeypatch.setattr("ima.cad.import_cache." + name, forbidden)
    path = prepare_display_cache(read_step(source, preview=True), tmp_path / "preview")
    stamp_step_cache(path)
    with pytest.raises(ValueError, match="版本"):
        load_display_cache(path)
    with pytest.raises(ValueError, match="变化"):
        load_display_cache(path, preview=True, expected_digest="0" * 64)
    doc = load_display_cache(path, preview=True)
    body = doc.project.bodies[0]
    assert doc.preview_only and body.dimensions == pytest.approx([20, 10, 2])
    assert body.area_mm2 is body.volume_mm3 is None
    with pytest.raises(ValueError, match="校验"):
        ApplicationService().analyze(doc, [body.id])
    assert not reuse_step_cache(source, cache_hint(doc), tmp_path / "strict")
    assert reuse_step_cache(source, cache_hint(doc), tmp_path / "second", preview=True)
    binary = path.parent / "body-00000.bin"
    binary.write_bytes(binary.read_bytes()[:-1])
    with pytest.raises(ValueError, match="校验"):
        load_display_cache(path, preview=True)


def test_changed_step_cannot_receive_preview_settings(tmp_path):
    source = write_step(plate(), tmp_path / "preview.step")
    doc = read_step(source, preview=True)
    exact = read_step(write_step(plate(x=40), tmp_path / "other.step"))
    with pytest.raises(ValueError, match="变化"):
        ApplicationService.carry_preview_settings(doc, exact)
