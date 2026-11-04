"""Parallel bbox results stay bound to a fully validated decoded root."""
import hashlib
import json
from pathlib import Path
import struct

import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BinTools import BinTools
from OCP.TopoDS import TopoDS_Shape

from ima import bounds_worker
from ima.cad import bounds_process as bp, cache_identity as ci, import_cache as ic
from ima.domain.errors import TaskCancelled
from tests.test_bounds_process import binary_request
from tests.test_cache_transport import document_for


class ReadyProcess:
    def __init__(self, command, **kwargs):
        self.closed = False
        self.pid = 123
        init = Path(command[-1])
        request = json.loads(init.read_text(encoding="utf-8"))
        result = bounds_worker.compute_request(request)
        (init.parent / "result.json").write_text(json.dumps(result), encoding="utf-8")

    def poll(self):
        return 0

    def wait(self, timeout_ms):
        pass

    def close(self):
        self.closed = True


def expected_digest(source):
    decoded = TopoDS_Shape()
    assert BinTools.Read_s(decoded, str(source))
    return ci.decoded_root_digest(ci._shape_snapshot(decoded))


def test_parallel_result_matches_exact_decoded_root_and_is_reaped(tmp_path):
    source, request = binary_request(tmp_path)
    child = bp.BoundsProcess(source, request["sha256"], tmp_path, process_factory=ReadyProcess)
    values = child.take(expected_digest(source))
    sequential = bounds_worker.compute_request(request)["bounds_mm"]
    assert struct.pack("<6d", *values) == struct.pack("<6d", *sequential)
    assert child.timings["cache_parallel_bounds_results"] == 1
    assert not child.directory.exists()


def test_native_file_decode_survives_stream_adapter_surface_failure(tmp_path, monkeypatch):
    source, request = binary_request(tmp_path)
    native = BinTools.Read_s

    def read(shape, source, *args):
        if not isinstance(source, str):
            raise RuntimeError('synthetic native stream surface decoder failure')
        return native(shape, source, *args)

    monkeypatch.setattr(BinTools, 'Read_s', read)
    result = bounds_worker.compute_request(request)
    assert result['status'] == 'ok'
    assert result['snapshot_digest'] == expected_digest(source)


@pytest.mark.parametrize("change", ["sha256", "snapshot_digest", "job_id", "bounds_mm", "binding_sha256", "fields"])
def test_damaged_parallel_result_is_not_accepted(tmp_path, change):
    source, request = binary_request(tmp_path)
    child = bp.BoundsProcess(source, request["sha256"], tmp_path, process_factory=ReadyProcess)
    output = child.directory / "result.json"
    data = json.loads(output.read_text(encoding="utf-8"))
    if change == "bounds_mm":
        data[change][0] += 1
    elif change == "fields":
        data["extra"] = 1
    else:
        data[change] = "0" * (32 if change == "job_id" else 64)
    output.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="包围盒"):
        child.take(expected_digest(source))
    assert not child.directory.exists()


def test_cancelling_wait_reaps_only_the_owned_process(tmp_path):
    source, request = binary_request(tmp_path)
    processes = []

    class WaitingProcess(ReadyProcess):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            processes.append(self)

        def poll(self):
            return None

    child = bp.BoundsProcess(source, request["sha256"], tmp_path, process_factory=WaitingProcess)
    with pytest.raises(TaskCancelled):
        child.take(expected_digest(source), cancel=lambda: True)
    assert processes[0].closed and not child.directory.exists()


def test_job_creation_failure_falls_back_without_an_unowned_child(tmp_path, monkeypatch):
    source, request = binary_request(tmp_path)

    def fail(*args, **kwargs):
        raise OSError("job assignment unavailable")

    monkeypatch.setattr(bp, "_OwnedProcess", fail)
    assert bp.start_bounds_process(source, request["sha256"], tmp_path) is None
    assert not list(tmp_path.glob("bounds-*"))


def test_child_error_discards_even_a_present_result_and_requests_native_fallback(tmp_path):
    source, request = binary_request(tmp_path)

    class FailedProcess(ReadyProcess):
        def poll(self):
            return 1

    child = bp.BoundsProcess(source, request["sha256"], tmp_path, process_factory=FailedProcess)
    assert child.take(expected_digest(source)) is None
    assert child.timings["cache_parallel_bounds_fallbacks"] == 1
    assert child.timings["cache_parallel_bounds_results"] == 0
    assert not child.directory.exists()


def test_parent_compares_the_actual_root_digest_even_with_a_rebound_child_packet(tmp_path):
    source, request = binary_request(tmp_path)
    child = bp.BoundsProcess(source, request["sha256"], tmp_path, process_factory=ReadyProcess)
    output = child.directory / "result.json"
    data = json.loads(output.read_text(encoding="utf-8"))
    data["snapshot_digest"] = "0" * 64
    data["binding_sha256"] = bp.result_binding(data)
    output.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="身份绑定"):
        child.take(expected_digest(source))


def test_frozen_worker_uses_the_hidden_cli_route(tmp_path, monkeypatch):
    source, request = binary_request(tmp_path)
    captured = []

    def process(command, **kwargs):
        captured.append((command, kwargs))
        return ReadyProcess(command, **kwargs)

    monkeypatch.setattr(bp.sys, "frozen", True, raising=False)
    child = bp.BoundsProcess(source, request["sha256"], tmp_path, process_factory=process)
    try:
        command, options = captured[0]
        assert command[1] == "--bounds-worker" and len(command) == 3
        assert options["cwd"] is None
    finally:
        child.close()


def test_bounds_are_collected_only_after_all_strict_identity_work(tmp_path, monkeypatch):
    source, _ = binary_request(tmp_path)
    decoded = TopoDS_Shape()
    assert BinTools.Read_s(decoded, str(source))
    from ima.cad.topology import BodyGeometry, faces, bounds
    geometry = BodyGeometry(decoded, faces(decoded))
    seen = []
    native = ci._fingerprint

    def fingerprint(face):
        seen.append(1)
        return native(face)

    monkeypatch.setattr(ci, "_fingerprint", fingerprint)
    statistics = {}

    def receive(root_digest):
        assert len(seen) == len(geometry.faces)
        assert root_digest == expected_digest(source)
        return geometry.exact_bounds()

    ci.expected_face_identities(geometry, bounds(decoded), source, statistics=statistics,
                                bounds_provider=receive)
    assert statistics["bounds_mm"] == list(geometry.exact_bounds())


def document_with_expensive_root():
    document = document_for(BRepPrimAPI_MakeBox(8, 6, 2).Shape())
    geometry = document.geometries["synthetic"]
    geometry._values_for(geometry.shape)["source_bounds_s"] = .2
    return document


@pytest.mark.parametrize("enabled,seconds,expected", [(False, .2, 0), (True, .15, 0),
    (True, .151, 1), (True, True, 0), (True, float("nan"), 0), (True, float("inf"), 0)])
def test_only_explicit_enable_and_native_runtime_cost_trigger_a_child(tmp_path, monkeypatch, enabled, seconds, expected):
    document = document_with_expensive_root()
    geometry = document.geometries["synthetic"]
    geometry._values_for(geometry.shape)["source_bounds_s"] = seconds
    started = []

    def launch(*args):
        started.append(1)
        return bp.BoundsProcess(*args, process_factory=ReadyProcess)

    monkeypatch.setattr(ic, "start_bounds_process", launch)
    manifest = ic.prepare_display_cache(document, tmp_path / "cache", enable_parallel_bounds=enabled)
    restored = ic.load_display_cache(manifest)
    assert restored.geometries["synthetic"].exact_bounds() == pytest.approx((0, 0, 0, 8, 6, 2))
    assert len(started) == expected


def test_strict_failure_closes_parallel_child_without_publishing(tmp_path, monkeypatch):
    document = document_with_expensive_root()
    started = []

    def launch(*args):
        child = bp.BoundsProcess(*args, process_factory=ReadyProcess)
        started.append(child)
        return child

    def fail(*args, **kwargs):
        raise ValueError("strict geometry failure")

    monkeypatch.setattr(ic, "start_bounds_process", launch)
    monkeypatch.setattr(ic, "expected_face_identities", fail)
    with pytest.raises(ValueError, match="strict"):
        ic.prepare_display_cache(document, tmp_path / "cache", enable_parallel_bounds=True)
    assert started and not started[0].directory.exists()
    assert not (tmp_path / "cache" / "manifest.json").exists()


def test_a_body_cannot_start_until_the_previous_owned_child_is_closed(tmp_path, monkeypatch):
    document = document_with_expensive_root()
    second = document_with_expensive_root()
    second.project.bodies[0].id = "second"
    document.project.bodies.append(second.project.bodies[0])
    document.geometries["second"] = second.geometries["synthetic"]
    active, peak = [0], [0]

    class TrackedProcess(ReadyProcess):
        def __init__(self, *args, **kwargs):
            assert active[0] == 0
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            super().__init__(*args, **kwargs)

        def close(self):
            if not self.closed:
                active[0] -= 1
            super().close()

    monkeypatch.setattr(ic, "start_bounds_process", lambda *args:
                        bp.BoundsProcess(*args, process_factory=TrackedProcess))
    manifest = ic.prepare_display_cache(document, tmp_path / "cache", enable_parallel_bounds=True)
    assert manifest.exists() and peak[0] == 1 and active[0] == 0


def test_editable_body_data_cannot_enable_parallel_bounds(tmp_path, monkeypatch):
    document = document_for(BRepPrimAPI_MakeBox(8, 6, 2).Shape())
    document.project.bodies[0].source_bounds_s = 20.

    def forbidden(*args):
        pytest.fail("Project/Body scalar data must not enable a native child")

    monkeypatch.setattr(ic, "start_bounds_process", forbidden)
    assert ic.prepare_display_cache(document, tmp_path / "cache", enable_parallel_bounds=True).exists()


def test_actual_parallel_and_sequential_bbox_values_are_bit_identical(tmp_path):
    document = document_with_expensive_root()
    manifest = ic.prepare_display_cache(document, tmp_path / "parallel", enable_parallel_bounds=True)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    item = data["items"][0]
    request = {"format": "ima-bounds-request-1", "job_id": "b" * 32,
        "source": str((manifest.parent / item["file"]).resolve()), "sha256": item["sha256"]}
    sequential = bounds_worker.compute_request(request)["bounds_mm"]
    assert struct.pack("<6d", *item["exact_bbox"]["bounds_mm"]) == struct.pack("<6d", *sequential)
    assert data["timings"]["cache_parallel_bounds_started"] == 1
    assert data["timings"]["cache_parallel_bounds_results"] == 1
    assert data["timings"]["cache_parallel_bounds_fallbacks"] == 0
