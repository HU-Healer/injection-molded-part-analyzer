"""One owned, no-window native bounds child; file-only private job IPC.

Windows 10+ assigns the child to its kill-on-close job during creation via
PROC_THREAD_ATTRIBUTE_JOB_LIST. Unsupported/restricted creation falls back to
sequential CAD work; an uncontained child is never allowed to run.
"""
import ctypes
from ctypes import wintypes
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

from ima.domain.errors import TaskCancelled


class _BasicLimits(ctypes.Structure):
    _fields_ = [("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
                ("flags", wintypes.DWORD), ("minimum_ws", ctypes.c_size_t),
                ("maximum_ws", ctypes.c_size_t), ("active", wintypes.DWORD),
                ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD)]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [("basic", _BasicLimits), ("io", ctypes.c_ulonglong * 6),
                ("memory", ctypes.c_size_t * 4)]


class _StartupInfo(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("reserved", wintypes.LPWSTR),
                ("desktop", wintypes.LPWSTR), ("title", wintypes.LPWSTR),
                *[(name, wintypes.DWORD) for name in ("x", "y", "xsize", "ysize", "xchars", "ychars", "fill", "flags")],
                ("show", wintypes.WORD), ("reserved_size", wintypes.WORD),
                ("reserved_bytes", ctypes.c_void_p), ("stdin", wintypes.HANDLE),
                ("stdout", wintypes.HANDLE), ("stderr", wintypes.HANDLE)]


class _StartupInfoEx(ctypes.Structure):
    _fields_ = [("startup", _StartupInfo), ("attributes", ctypes.c_void_p)]


class _ProcessInfo(ctypes.Structure):
    _fields_ = [("process", wintypes.HANDLE), ("thread", wintypes.HANDLE),
                ("pid", wintypes.DWORD), ("tid", wintypes.DWORD)]


class _Win32:
    def __init__(self):
        if os.name != "nt":
            raise OSError("Owned bounds children require Windows")
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        signatures = {
            "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
            "AssignProcessToJobObject": ([wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
            "SetInformationJobObject": ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD], wintypes.BOOL),
            "InitializeProcThreadAttributeList": ([ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)], wintypes.BOOL),
            "UpdateProcThreadAttribute": ([ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p], wintypes.BOOL),
            "DeleteProcThreadAttributeList": ([ctypes.c_void_p], None),
            "CreateProcessW": ([wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
                wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
                ctypes.POINTER(_StartupInfoEx), ctypes.POINTER(_ProcessInfo)], wintypes.BOOL),
            "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
            "WaitForSingleObject": ([wintypes.HANDLE, wintypes.DWORD], wintypes.DWORD),
            "GetExitCodeProcess": ([wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
        }
        for name, (arguments, result) in signatures.items():
            function = getattr(self.kernel, name)
            function.argtypes, function.restype = arguments, result

    def create_job(self):
        job = self.kernel.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = _ExtendedLimits()
        limits.basic.flags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close(job)
            raise error
        return job

    def assign_worker(self, job, process_handle):
        if not self.kernel.AssignProcessToJobObject(job, process_handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def create_process(self, command, cwd, job):
        size = ctypes.c_size_t()
        self.kernel.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        if not size.value:
            raise ctypes.WinError(ctypes.get_last_error())
        storage = ctypes.create_string_buffer(size.value)
        attributes = ctypes.cast(storage, ctypes.c_void_p)
        if not self.kernel.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        jobs = (wintypes.HANDLE * 1)(job)
        try:
            # Job assignment is part of CreateProcess, not a later race-prone
            # AssignProcessToJobObject call. Handles are never inherited.
            if not self.kernel.UpdateProcThreadAttribute(attributes, 0, 0x0002000D,
                    ctypes.cast(jobs, ctypes.c_void_p), ctypes.sizeof(jobs), None, None):
                raise ctypes.WinError(ctypes.get_last_error())
            startup = _StartupInfoEx()
            startup.startup.cb = ctypes.sizeof(startup)
            startup.attributes = attributes
            information = _ProcessInfo()
            command_line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
            flags = 0x00080000 | 0x08000000  # EXTENDED_STARTUPINFO_PRESENT | CREATE_NO_WINDOW
            if not self.kernel.CreateProcessW(command[0], command_line, None, None, False,
                    flags, None, cwd, ctypes.byref(startup), ctypes.byref(information)):
                raise ctypes.WinError(ctypes.get_last_error())
            self.close(information.thread)
            return information.process, information.pid
        finally:
            self.kernel.DeleteProcThreadAttributeList(attributes)

    def close(self, handle):
        self.kernel.CloseHandle(handle)

    def wait(self, process, timeout_ms):
        return self.kernel.WaitForSingleObject(process, timeout_ms)

    def poll(self, process):
        status = self.wait(process, 0)
        if status == 0x00000102:  # WAIT_TIMEOUT
            return None
        if status != 0:
            raise ctypes.WinError(ctypes.get_last_error())
        code = wintypes.DWORD()
        if not self.kernel.GetExitCodeProcess(process, ctypes.byref(code)):
            raise ctypes.WinError(ctypes.get_last_error())
        return code.value


class _OwnedProcess:
    def __init__(self, command, *, cwd=None, api=None):
        self.api = api or _Win32()
        self.job = self.process = None
        self.pid = None
        try:
            self.job = self.api.create_job()
            self.process, self.pid = self.api.create_process(command, cwd, self.job)
        except BaseException:
            self.close()
            raise

    def poll(self):
        return self.api.poll(self.process) if self.process is not None else 0

    def wait(self, timeout_ms):
        return self.api.wait(self.process, timeout_ms) if self.process is not None else 0

    def close(self):
        job, self.job = self.job, None
        process, self.process = self.process, None
        try:
            if job is not None:
                self.api.close(job)
        finally:
            if process is not None:
                try:
                    self.api.wait(process, 1000)
                finally:
                    self.api.close(process)


def result_binding(result):
    """Private-job corruption binding, not attacker authentication."""
    payload = {key: result[key] for key in ("job_id", "sha256", "snapshot_digest", "bounds_mm")}
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


class BoundsProcess:
    def __init__(self, source, digest, directory, *, process_factory=None):
        self.process = self._scratch = None
        self.job_id, self.digest = uuid.uuid4().hex, digest
        self.timings = {"cache_parallel_bounds_started": 0, "cache_parallel_bounds_results": 0,
                        "cache_parallel_bounds_fallbacks": 0, "cache_parallel_bounds_wait_s": 0.0}
        root = Path(directory).resolve()
        self._scratch = tempfile.TemporaryDirectory(prefix="bounds-", dir=root, ignore_cleanup_errors=True)
        self.directory = Path(self._scratch.name).resolve()
        if self.directory.parent != root:
            raise OSError("并行包围盒任务目录无效")
        try:
            init = self.directory / "init.json"
            request = {"format": "ima-bounds-request-1", "job_id": self.job_id,
                       "source": str(Path(source).resolve()), "sha256": digest}
            init.write_text(json.dumps(request, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            frozen = getattr(sys, "frozen", False)
            arguments = (["--bounds-worker", str(init)] if frozen else
                         ["-m", "ima", "--bounds-worker", str(init)])
            # Source mode finds the package without modifying the parent's
            # environment; frozen mode uses the bundled command route.
            cwd = None if frozen else str(Path(__file__).resolve().parents[2])
            self.process = (process_factory or _OwnedProcess)([sys.executable, *arguments], cwd=cwd)
            self.timings["cache_parallel_bounds_started"] = 1
        except BaseException:
            self.close()
            raise

    def take(self, snapshot_digest, *, cancel=lambda: False, timeout_s=120.0):
        started = time.perf_counter()
        try:
            deadline = time.monotonic() + timeout_s
            while True:
                if cancel():
                    raise TaskCancelled("导入已取消")
                status = self.process.poll()
                if status is not None:
                    break
                if time.monotonic() >= deadline:
                    self.timings["cache_parallel_bounds_fallbacks"] = 1
                    return None
                self.process.wait(25)
            if status != 0:
                self.timings["cache_parallel_bounds_fallbacks"] = 1
                return None
            try:
                result = json.loads((self.directory / "result.json").read_text(encoding="utf-8"))
            except OSError:
                self.timings["cache_parallel_bounds_fallbacks"] = 1
                return None
            fields = {"format", "status", "job_id", "sha256", "snapshot_digest", "bounds_mm", "timings", "binding_sha256"}
            if (not isinstance(result, dict) or set(result) != fields
                    or result["format"] != "ima-bounds-result-1" or result["status"] != "ok"
                    or result["job_id"] != self.job_id or result["sha256"] != self.digest
                    or result["snapshot_digest"] != snapshot_digest):
                raise ValueError("并行包围盒原生身份绑定校验失败")
            try:
                binding = result_binding(result)
                values = result["bounds_mm"]
                if (not isinstance(values, list) or len(values) != 6
                        or any(type(value) not in (int, float) for value in values)):
                    raise ValueError
                values = tuple(float(value) for value in values)
                if (not all(math.isfinite(value) for value in values)
                        or any(values[index] > values[index + 3] for index in range(3))):
                    raise ValueError
            except (ValueError, TypeError, OverflowError):
                raise ValueError("并行包围盒数值无效") from None
            if binding != result["binding_sha256"]:
                raise ValueError("并行包围盒结果绑定校验失败")
            child_timings = result["timings"]
            if (not isinstance(child_timings, dict)
                    or set(child_timings) != {"hash_s", "native_decode_s", "snapshot_s", "bounds_s", "worker_s"}
                    or any(type(value) not in (int, float) or not math.isfinite(value) or value < 0
                           for value in child_timings.values())):
                raise ValueError("并行包围盒计时字段无效")
            if cancel():
                raise TaskCancelled("导入已取消")
            # Child elapsed times overlap parent validation; they are not
            # additional terms of the parent's cache_write_s wall duration.
            for name, value in child_timings.items():
                self.timings["cache_parallel_bounds_child_" + name] = value
            self.timings["cache_parallel_bounds_results"] = 1
            return values
        finally:
            self.timings["cache_parallel_bounds_wait_s"] += time.perf_counter() - started
            self.close()

    def close(self):
        process, self.process = self.process, None
        scratch, self._scratch = self._scratch, None
        try:
            if process is not None:
                process.close()
        finally:
            if scratch is not None:
                try:
                    scratch.cleanup()
                except OSError:
                    pass


def start_bounds_process(source, digest, directory):
    try:
        return BoundsProcess(source, digest, directory)
    except OSError:
        return None
