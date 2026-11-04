"""Owned bounds subprocess precision, failure and lifetime boundaries."""
import copy
import ctypes
import hashlib
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import time

import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BinTools import BinTools
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape
from OCP.gp import gp_Trsf, gp_Vec

from ima.cad import cache_identity
from ima.cad.topology import BodyGeometry, faces
from ima.domain.errors import TaskCancelled


def process_module():
    assert importlib.util.find_spec("ima.cad.bounds_process") is not None, "owned bounds process is missing"
    from ima.cad import bounds_process
    return bounds_process


def worker_module():
    assert importlib.util.find_spec("ima.bounds_worker") is not None, "decoded bounds worker is missing"
    from ima import bounds_worker
    return bounds_worker


def binary_request(tmp_path):
    source = tmp_path / "body-00000.bin"
    offset = gp_Trsf()
    offset.SetTranslation(gp_Vec(3.123456789012345, -7.23456789012345, 11.3456789012345))
    shape = BRepPrimAPI_MakeBox(8, 6, 2).Shape().Moved(TopLoc_Location(offset))
    assert BinTools.Write_s(shape, str(source))
    request = {"format": "ima-bounds-request-1", "job_id": "a" * 32,
               "source": str(source.resolve()), "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
    return source, request


def test_decoded_root_digest_covers_data_and_complete_native_state(tmp_path):
    source, _ = binary_request(tmp_path)
    decoded = TopoDS_Shape()
    assert BinTools.Read_s(decoded, str(source))
    snapshot = cache_identity._shape_snapshot(decoded)
    digest = cache_identity.decoded_root_digest(snapshot)
    assert len(digest) == 64
    for field in ("matrix", "form", "scale", "hvector", "translation", "data"):
        changed = list(snapshot)
        changed[3] = copy.deepcopy(snapshot[3])
        assert changed[3]
        if field == "data":
            changed[0] = snapshot[0] + b" "
        elif field == "matrix":
            changed[3][0][field][0] = math.nextafter(changed[3][0][field][0], math.inf)
        elif field == "form":
            changed[3][0]["state"][field] += ":changed"
        elif field == "scale":
            changed[3][0]["state"][field] = math.nextafter(changed[3][0]["state"][field], math.inf)
        else:
            values = changed[3][0]["state"][field]
            values[0] = math.nextafter(values[0], math.inf)
        assert cache_identity.decoded_root_digest(changed) != digest


def test_worker_bounds_and_root_snapshot_match_parent_decode_bit_for_bit(tmp_path):
    source, request = binary_request(tmp_path)
    result = worker_module().compute_request(request)
    decoded = TopoDS_Shape()
    assert BinTools.Read_s(decoded, str(source))
    geometry = BodyGeometry(decoded, faces(decoded))
    assert result["sha256"] == request["sha256"]
    assert result["job_id"] == request["job_id"]
    assert result["snapshot_digest"] == cache_identity.decoded_root_digest(cache_identity._shape_snapshot(decoded))
    assert struct.pack("<6d", *result["bounds_mm"]) == struct.pack("<6d", *geometry.exact_bounds())
    assert result["timings"]["bounds_s"] >= 0


@pytest.mark.parametrize("change", ["sha", "job", "fields"])
def test_worker_rejects_invalid_request_before_native_decode(tmp_path, change):
    _, request = binary_request(tmp_path)
    if change == "sha":
        request["sha256"] = "0" * 64
    elif change == "job":
        request["job_id"] = "invalid"
    else:
        request["extra"] = 1
    with pytest.raises(ValueError):
        worker_module().compute_request(request)


class FakeAPI:
    def __init__(self, fail=False):
        self.fail, self.events = fail, []

    def create_job(self):
        self.events.append("kill_on_close_job")
        return 11

    def create_process(self, command, cwd, job):
        self.events.append(("create_in_job", job))
        if self.fail:
            raise OSError("job assignment failed")
        return 22, 33

    def close(self, handle):
        self.events.append(("close", handle))

    def wait(self, process, timeout_ms):
        self.events.append(("wait", process))

    def poll(self, process):
        return None


def test_assignment_failure_closes_own_job_and_never_returns_a_child():
    api = FakeAPI(fail=True)
    with pytest.raises(OSError):
        process_module()._OwnedProcess([sys.executable, "-c", "pass"], api=api)
    assert api.events == ["kill_on_close_job", ("create_in_job", 11), ("close", 11)]


def test_close_kills_owned_job_before_reaping_process_and_is_idempotent():
    api = FakeAPI()
    child = process_module()._OwnedProcess([sys.executable, "-c", "pass"], api=api)
    child.close()
    child.close()
    assert api.events == ["kill_on_close_job", ("create_in_job", 11),
                          ("close", 11), ("wait", 22), ("close", 22)]


@pytest.mark.skipif(os.name != "nt", reason="Windows JobObject lifecycle")
def test_real_owned_child_is_reaped_without_killing_unrelated_child():
    module = process_module()
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"],
                                 creationflags=subprocess.CREATE_NO_WINDOW)
    child = module._OwnedProcess([sys.executable, "-c", "import time; time.sleep(20)"])
    try:
        assert child.poll() is None
        child.close()
        assert unrelated.poll() is None
    finally:
        child.close()
        unrelated.terminate()
        unrelated.wait(timeout=3)


@pytest.mark.skipif(os.name != "nt", reason="Windows JobObject parent-death cleanup")
def test_parent_termination_reaps_its_owned_child(tmp_path):
    process_module()
    marker = tmp_path / "child.json"
    root = Path(__file__).resolve().parents[1]
    code = ("import json,sys,time; from pathlib import Path; "
            "from ima.cad.bounds_process import _OwnedProcess; "
            "c=_OwnedProcess([sys.executable,'-c','import time; time.sleep(20)']); "
            "Path(sys.argv[1]).write_text(json.dumps({'pid':c.pid})); time.sleep(20)")
    environment = dict(os.environ, PYTHONPATH=str(root / "src"))
    parent = subprocess.Popen([sys.executable, "-c", code, str(marker)], env=environment,
                              creationflags=subprocess.CREATE_NO_WINDOW)
    handle = None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    kernel.WaitForSingleObject.restype = ctypes.c_ulong
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    try:
        deadline = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(.01)
        assert marker.exists()
        pid = json.loads(marker.read_text())["pid"]
        handle = kernel.OpenProcess(0x00100000, False, pid)
        assert handle
        parent.terminate()
        parent.wait(timeout=3)
        assert kernel.WaitForSingleObject(handle, 3000) == 0
    finally:
        if parent.poll() is None:
            parent.terminate()
            parent.wait(timeout=3)
        if handle:
            kernel.CloseHandle(handle)
