from copy import deepcopy
from hashlib import sha256
import json
import zipfile

import pytest

from ima.domain.models import Body, BodySettings, Feature, Finding, Project


@pytest.fixture
def saved_project(tmp_path):
    source = tmp_path / "带 空格的源.step"
    source.write_bytes(b"ISO-10303-21;\nORIGINAL-GEOMETRY\nEND-ISO-10303-21;")
    body = Body(
        "instance-1", "主壳", "solid", definition_id="shared-definition",
        instance_path="assembly/1", face_count=6, bbox=[0, 0, 0, 20, 10, 2],
        volume_mm3=400, area_mm2=520, visible=False, included=True,
        settings=BodySettings(
            material={"family": "ABS", "grade": "test-only", "source": "manual", "version": "1"},
            conditions={"temperature_c": 23, "duration_h": 1},
            load={"body_id": "instance-1", "face_ids": [2], "kind": "force", "magnitude": 1},
            support={"body_id": "instance-1", "face_ids": [1], "kind": "fixed"},
            calculation={"template": "cantilever", "geometry": {"length_mm": 20}},
            nominal_thickness_mm=2.2, nominal_confirmed=True,
            draft_axis=[0, 0, 1], draft_confirmed=True, rib_height_branch="3T",
        ),
        features=[Feature("rib-1", "instance-1", "rib", [3, 4],
                          {"root_mm": 1.2}, {"root_mm": 1.0},
                          "人工复核证据", "confirmed", "manual")],
        thickness={"status": "sampled", "coverage": 0.8,
                   "samples": [{"face_id": 3, "thickness_mm": 2}], "unexamined_faces": 1},
        findings=[Finding("rule-1", "instance-1", "筋根", "reference", "1.2 mm",
                          "候选建议", "tr / T", "https://example.com/rule", "candidate v1", "rib-1", [3])],
        calculation_result={"status": "incomplete", "values": {"stress_mpa": 3},
                            "missing": ["E"], "formula": "sigma = M / W",
                            "source": "Independent test", "assumptions": ["等截面"]},
        stale=True,
    )
    other = Body("instance-2", "相同零件第二实例", "solid", definition_id="shared-definition",
                 instance_path="assembly/2", face_count=6, visible=True, included=False,
                 settings=BodySettings(material={"family": "PP"}, nominal_thickness_mm=3.0))
    return Project(source.name, str(source), sha256(source.read_bytes()).hexdigest(),
                   ["mm"], "mm", [body, other], ["原始单位经人工确认"])


def write_archive(path, manifest, source=b"geometry", extra_entries=()):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as package:
        package.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        package.writestr("source.step", source)
        for name, data in extra_entries:
            package.writestr(name, data)
    return path


@pytest.mark.parametrize("direction", [None, "bad", [0, 1]])
def test_malformed_load_direction_is_rejected_on_restore(saved_project, tmp_path, direction):
    from pathlib import Path
    from ima.storage.project import load_project
    data = saved_project.to_dict()
    data["bodies"][0]["settings"]["load"]["direction"] = direction
    archive = write_archive(tmp_path / "bad-direction.ima-project", data, Path(saved_project.source_path).read_bytes())
    with pytest.raises(ValueError, match="方向|direction"):
        load_project(archive, tmp_path / "cache")


def test_versioned_filename_preserves_previous_project(saved_project, tmp_path):
    from ima.storage.project import save_project
    prior = tmp_path / '外壳_v1.ima-project'
    prior.write_bytes(b'previous')
    assert save_project(saved_project, tmp_path/'外壳_v1.2').name == '外壳_v1.2.ima-project'
    assert prior.read_bytes() == b'previous'
    assert save_project(saved_project, tmp_path/'外壳.IMA-PROJECT').name == '外壳.IMA-PROJECT'


def test_round_trip_embeds_original_and_keeps_all_per_instance_data(saved_project, tmp_path):
    from ima.storage.project import load_project, save_project
    before = saved_project.to_dict()
    target = save_project(saved_project, tmp_path / "项目文件")
    assert target == tmp_path / "项目文件.ima-project"
    with zipfile.ZipFile(target) as package:
        assert set(package.namelist()) == {"manifest.json", "source.step"}
        assert package.read("source.step") == (tmp_path / "带 空格的源.step").read_bytes()
        assert json.loads(package.read("manifest.json")) == before
    # Restore must work after the original input has gone, without using manifest paths.
    (tmp_path / "带 空格的源.step").unlink()
    restored = load_project(target, tmp_path / "cache")
    after = restored.to_dict()
    cache_path = tmp_path / "cache" / f"{saved_project.source_sha256}.step"
    assert restored.source_path == str(cache_path)
    assert cache_path.read_bytes().startswith(b"ISO-10303-21;")
    after["source_path"] = before["source_path"]
    assert after == before
    assert saved_project.to_dict() == before
    restored.bodies[0].settings.material["family"] = "PC"
    assert restored.bodies[1].settings.material["family"] == "PP"


def test_source_change_is_rejected_without_replacing_existing_project(saved_project, tmp_path):
    from ima.storage.project import save_project
    target = tmp_path / "existing.ima-project"
    target.write_bytes(b"previous project")
    (tmp_path / "带 空格的源.step").write_bytes(b"different topology")
    with pytest.raises(ValueError, match="源.*(变化|改变|哈希|SHA)"):
        save_project(saved_project, target)
    assert target.read_bytes() == b"previous project"


def test_atomic_replace_failure_keeps_previous_file_and_removes_temporary(saved_project, tmp_path, monkeypatch):
    from ima.storage import project as storage
    target = tmp_path / "existing.ima-project"
    target.write_bytes(b"previous project")
    original_names = set(tmp_path.iterdir())

    def fail_replace(*args):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(storage.os, "replace", fail_replace)
    with pytest.raises(ValueError, match="保存"):
        storage.save_project(saved_project, target)
    assert target.read_bytes() == b"previous project"
    assert set(tmp_path.iterdir()) == original_names


def test_source_cannot_be_the_project_target(saved_project, tmp_path):
    from ima.storage.project import save_project
    source = tmp_path / "input.ima-project"
    source.write_bytes(b"geometry")
    saved_project.source_path = str(source)
    saved_project.source_sha256 = sha256(source.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="(相同|源文件)"):
        save_project(saved_project, source)
    assert source.read_bytes() == b"geometry"


def test_source_path_is_never_used_when_loading(saved_project, tmp_path):
    from ima.storage.project import load_project
    data = saved_project.to_dict()
    data["source_path"] = "C:/must-not-read/secret.step"
    path = write_archive(tmp_path / "relocated.ima-project", data,
                         (tmp_path / "带 空格的源.step").read_bytes())
    restored = load_project(path, tmp_path / "cache")
    assert "must-not-read" not in restored.source_path


@pytest.mark.parametrize("name", ["../escape.step", "/absolute.step", "C:/absolute.step",
                                  "folder/../manifest.json", "extra.txt", "folder\\source.step"])
def test_unknown_or_malicious_entries_are_rejected(saved_project, tmp_path, name):
    from ima.storage.project import load_project
    path = write_archive(tmp_path / "bad.ima-project", saved_project.to_dict(),
                         (tmp_path / "带 空格的源.step").read_bytes(), [(name, b"payload")])
    with pytest.raises(ValueError, match="(条目|格式|路径)"):
        load_project(path, tmp_path / "cache")
    assert not (tmp_path / "escape.step").exists()
    assert not (tmp_path / "cache").exists()


def test_duplicate_entries_are_rejected(saved_project, tmp_path):
    from ima.storage.project import load_project
    with pytest.warns(UserWarning, match="Duplicate"):
        path = write_archive(tmp_path / "duplicate.ima-project", saved_project.to_dict(),
                             extra_entries=[("manifest.json", b"{}")])
    with pytest.raises(ValueError, match="(重复|条目)"):
        load_project(path, tmp_path / "cache")


@pytest.mark.parametrize("entry", ["manifest.json", "source.step"])
def test_missing_required_entry_is_rejected(tmp_path, entry):
    from ima.storage.project import load_project
    path = tmp_path / "missing.ima-project"
    with zipfile.ZipFile(path, "w") as package:
        package.writestr(entry, b"{}")
    with pytest.raises(ValueError, match="(条目|格式)"):
        load_project(path, tmp_path / "cache")


def test_source_digest_mismatch_is_rejected_before_cache_write(saved_project, tmp_path):
    from ima.storage.project import load_project
    path = write_archive(tmp_path / "wrong.ima-project", saved_project.to_dict(), b"changed")
    with pytest.raises(ValueError, match="(哈希|SHA|校验)"):
        load_project(path, tmp_path / "cache")
    assert not (tmp_path / "cache").exists()


@pytest.mark.parametrize("field", ["MAX_MANIFEST_BYTES", "MAX_SOURCE_BYTES", "MAX_TOTAL_BYTES"])
def test_declared_uncompressed_size_limits_are_enforced(saved_project, tmp_path, monkeypatch, field):
    from ima.storage import project as storage
    path = write_archive(tmp_path / "oversized.ima-project", saved_project.to_dict(),
                         (tmp_path / "带 空格的源.step").read_bytes())
    monkeypatch.setattr(storage, field, 10)
    with pytest.raises(ValueError, match="(上限|过大|大小)"):
        storage.load_project(path, tmp_path / "cache")
    assert not (tmp_path / "cache").exists()


@pytest.mark.parametrize("change", [
    lambda d: d.update(schema_version=2),
    lambda d: d.update(schema_version=True),
    lambda d: d.update(bodies="bad"),
    lambda d: d["bodies"][0].update(face_count="6"),
    lambda d: d["bodies"][0].update(bbox=[0, 0, 0]),
    lambda d: d["bodies"][0].update(visible="false"),
    lambda d: d["bodies"][0]["features"][0].update(body_id="instance-2"),
    lambda d: d["bodies"][0]["features"][0].update(face_ids=[7]),
    lambda d: d["bodies"][0]["features"][0].update(face_ids=[True]),
    lambda d: d["bodies"][0]["features"][0].update(face_ids=[1, 1]),
    lambda d: d["bodies"][0]["findings"][0].update(face_ids=[0]),
    lambda d: d["bodies"][0]["findings"][0].update(body_id="instance-2"),
    lambda d: d["bodies"][0]["settings"]["load"].update(face_ids=[99]),
    lambda d: d["bodies"][0]["thickness"]["samples"][0].update(face_id=7),
    lambda d: d["bodies"][1].update(id="instance-1"),
    lambda d: d["bodies"][0].update(unknown_field="would otherwise be lost"),
])
def test_schema_and_topology_references_are_validated(saved_project, tmp_path, change):
    from ima.storage.project import load_project
    data = deepcopy(saved_project.to_dict())
    change(data)
    path = write_archive(tmp_path / "malformed.ima-project", data,
                         (tmp_path / "带 空格的源.step").read_bytes())
    with pytest.raises(ValueError, match="[\u4e00-\u9fff]"):
        load_project(path, tmp_path / "cache")


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_json_is_rejected_on_save_and_load(saved_project, tmp_path, value):
    from ima.storage.project import load_project, save_project
    saved_project.bodies[0].settings.conditions["temperature_c"] = value
    with pytest.raises(ValueError, match="(有限|数值|JSON|格式)"):
        save_project(saved_project, tmp_path / "not-written.ima-project")
    assert not (tmp_path / "not-written.ima-project").exists()
    path = write_archive(tmp_path / "nonfinite.ima-project", saved_project.to_dict(),
                         (tmp_path / "带 空格的源.step").read_bytes())
    with pytest.raises(ValueError, match="(有限|数值|JSON|格式)"):
        load_project(path, tmp_path / "cache")


@pytest.mark.parametrize("payload", [b"", b"not a project", b"PK\x03\x04broken"])
def test_corrupt_package_has_a_chinese_value_error(tmp_path, payload):
    from ima.storage.project import load_project
    path = tmp_path / "corrupt.ima-project"
    path.write_bytes(payload)
    with pytest.raises(ValueError, match="[\u4e00-\u9fff]"):
        load_project(path, tmp_path / "cache")


def test_corrupt_existing_cache_is_repaired_only_from_validated_source(saved_project, tmp_path):
    from ima.storage.project import load_project, save_project
    path = save_project(saved_project, tmp_path / "valid.ima-project")
    cache = tmp_path / "cache"
    cache.mkdir()
    cached_source = cache / f"{saved_project.source_sha256}.step"
    cached_source.write_bytes(b"tampered cache")
    restored = load_project(path, cache)
    assert sha256(cached_source.read_bytes()).hexdigest() == saved_project.source_sha256
    assert restored.source_path == str(cached_source)


def test_nul_terminated_zip_name_does_not_bypass_fixed_entry_validation(saved_project, tmp_path):
    from ima.storage.project import load_project
    path = tmp_path / "nul-name.ima-project"
    with zipfile.ZipFile(path, "w") as package:
        package.writestr("manifest.json", json.dumps(saved_project.to_dict()))
        package.writestr("source.stepXevil", (tmp_path / "带 空格的源.step").read_bytes())
    # Python exposes filename before NUL while orig_filename retains the malicious suffix.
    path.write_bytes(path.read_bytes().replace(b"source.stepXevil", b"source.step\0evil"))
    with pytest.raises(ValueError, match="(条目|格式|路径)"):
        load_project(path, tmp_path / "cache")
    assert not (tmp_path / "cache").exists()


def test_broken_deflate_stream_has_a_chinese_value_error(saved_project, tmp_path):
    from ima.storage.project import load_project
    path = write_archive(tmp_path / "deflate.ima-project", saved_project.to_dict(),
                         (tmp_path / "带 空格的源.step").read_bytes())
    with zipfile.ZipFile(path) as package:
        header_offset = package.getinfo("manifest.json").header_offset
    data = bytearray(path.read_bytes())
    name_length = int.from_bytes(data[header_offset + 26:header_offset + 28], "little")
    extra_length = int.from_bytes(data[header_offset + 28:header_offset + 30], "little")
    data[header_offset + 30 + name_length + extra_length] = 0xFF
    path.write_bytes(data)
    with pytest.raises(ValueError, match="[\u4e00-\u9fff]"):
        load_project(path, tmp_path / "cache")


def test_json_integer_parser_failure_has_a_chinese_value_error(tmp_path):
    from ima.storage.project import load_project
    path = tmp_path / "huge-integer.ima-project"
    with zipfile.ZipFile(path, "w") as package:
        package.writestr("manifest.json", '{"schema_version":' + "9" * 5000 + "}")
        package.writestr("source.step", b"geometry")
    with pytest.raises(ValueError, match="[\u4e00-\u9fff]"):
        load_project(path, tmp_path / "cache")


def test_duplicate_json_keys_are_rejected(tmp_path):
    from ima.storage.project import load_project
    path = tmp_path / "duplicate-json.ima-project"
    with zipfile.ZipFile(path, "w") as package:
        package.writestr("manifest.json", '{"schema_version":1,"schema_version":2}')
        package.writestr("source.step", b"geometry")
    with pytest.raises(ValueError, match="重复"):
        load_project(path, tmp_path / "cache")


def test_project_archive_cannot_be_overwritten_by_cache_recovery(saved_project, tmp_path):
    from ima.storage.project import load_project, save_project
    path = save_project(saved_project, tmp_path / "project.ima-project")
    unusual_archive = tmp_path / f"{saved_project.source_sha256}.step"
    path.rename(unusual_archive)
    previous = unusual_archive.read_bytes()
    with pytest.raises(ValueError, match="(相同|覆盖|项目包)"):
        load_project(unusual_archive, tmp_path)
    assert unusual_archive.read_bytes() == previous


def test_stale_finding_is_preserved_after_manual_feature_removal(saved_project, tmp_path):
    from ima.storage.project import load_project, save_project
    body = saved_project.bodies[0]
    body.features.clear()
    body.stale = True
    path = save_project(saved_project, tmp_path / "history.ima-project")
    restored = load_project(path, tmp_path / "cache")
    assert restored.bodies[0].findings[0].feature_id == "rib-1"
    assert restored.bodies[0].stale is True
