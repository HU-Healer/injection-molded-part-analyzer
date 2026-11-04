"""A single hash-checked decoded B-rep bounds job; no GUI or standard IO."""
import hashlib
import json
from pathlib import Path
import re
import time


def compute_request(request):
    started = time.perf_counter()
    if (not isinstance(request, dict)
            or set(request) != {"format", "job_id", "source", "sha256"}
            or request["format"] != "ima-bounds-request-1"
            or not isinstance(request["job_id"], str)
            or re.fullmatch("[0-9a-f]{32}", request["job_id"]) is None
            or not isinstance(request["sha256"], str)
            or re.fullmatch("[0-9a-f]{64}", request["sha256"]) is None
            or not isinstance(request["source"], str)):
        raise ValueError("并行包围盒请求字段无效")
    source = Path(request["source"])
    if not source.is_absolute() or source.suffix.lower() != ".bin" or source.is_symlink():
        raise ValueError("并行包围盒源缓存引用无效")
    binary = source.read_bytes()
    if hashlib.sha256(binary).hexdigest() != request["sha256"]:
        raise ValueError("并行包围盒源缓存校验失败")
    timings = {"hash_s": time.perf_counter() - started}
    from OCP.BinTools import BinTools
    from OCP.TopoDS import TopoDS_Shape
    from ima.cad.cache_identity import _shape_snapshot, decoded_root_digest
    from ima.cad.topology import BodyGeometry, faces
    phase = time.perf_counter()
    decoded = TopoDS_Shape()
    # Use the same native file overload as strict parent decoding. OCCT's
    # Python stream adapter can reject valid complex surface records.
    if not BinTools.Read_s(decoded, str(source)) or decoded.IsNull():
        raise ValueError("并行包围盒原生解码失败")
    geometry = BodyGeometry(decoded, faces(decoded))
    timings["native_decode_s"] = time.perf_counter() - phase
    phase = time.perf_counter()
    snapshot_digest = decoded_root_digest(_shape_snapshot(decoded))
    timings["snapshot_s"] = time.perf_counter() - phase
    phase = time.perf_counter()
    values = list(geometry.exact_bounds())
    timings["bounds_s"] = time.perf_counter() - phase
    timings["worker_s"] = time.perf_counter() - started
    result = {"format": "ima-bounds-result-1", "status": "ok", "job_id": request["job_id"],
            "sha256": request["sha256"], "snapshot_digest": snapshot_digest,
            "bounds_mm": values, "timings": timings}
    from ima.cad.bounds_process import result_binding
    result["binding_sha256"] = result_binding(result)
    return result


def run_request(init_path):
    path = Path(init_path)
    try:
        request = json.loads(path.read_text(encoding="utf-8"))
        result = compute_request(request)
        code = 0
    except Exception:
        # Native errors may contain source coordinates; never relay them.
        result, code = {"format": "ima-bounds-result-1", "status": "error"}, 1
    temporary = path.parent / "result.tmp"
    temporary.write_text(json.dumps(result, ensure_ascii=True, allow_nan=False), encoding="utf-8")
    temporary.replace(path.parent / "result.json")
    return code


if __name__ == "__main__":
    import sys
    raise SystemExit(run_request(sys.argv[1]))
