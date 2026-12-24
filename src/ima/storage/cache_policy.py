"""Only app-owned scratch directories and digest-named project sources."""
from contextlib import suppress
import os
from pathlib import Path
import re
import shutil
import stat
import time
import weakref
from uuid import uuid4

MAX_SOURCES = 1024 ** 3
MAX_IDLE = 24 * 3600
_SOURCE = re.compile(r'[a-f0-9]{64}\.step')
_JOB = re.compile(r'(job|compute)-[A-Za-z0-9_-]+')


def _plain(path, directory=True):
    mode = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    return kind(mode.st_mode) and not getattr(mode, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def _alive(pid):
    if not 0 < pid <= 0xffffffff:
        return True
    try:
        if os.name == 'nt':
            import _winapi
            handle = _winapi.OpenProcess(0x100000, False, pid)
            try:
                return _winapi.WaitForSingleObject(handle, 0) != 0
            finally:
                _winapi.CloseHandle(handle)
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError as error:
        return getattr(error, 'winerror', None) != 87  # UNKNOWN is protected


def mark_job(directory):
    (directory/'.owner').write_text(str(os.getpid()), encoding='ascii')


def _busy(directory):
    marker = directory/'.owner'
    if not marker.exists():
        return False  # pre-0.3.26, subject to the same idle cutoff
    if not _plain(marker, False) or marker.stat().st_size > 12:
        return True
    try:
        return _alive(int(marker.read_text('ascii')))
    except ValueError:
        return True


def _release(marker):
    with suppress(OSError):
        marker.unlink()


def pin_source(project, folder):
    """Protect a live project across windows without serializing a lock."""
    path = Path(project.source_path)
    if path.parent != folder or not _SOURCE.fullmatch(path.name):
        return
    marker = folder / f'.pin-{path.stem}-{os.getpid()}-{uuid4().hex}'
    marker.touch(exist_ok=False)
    weakref.finalize(project, _release, marker)
    # Explicit LRU clock, including systems with last-access updates disabled.
    with suppress(OSError):
        if _plain(path, False):
            os.utime(path, None)


def trim_sources(folder, budget=MAX_SOURCES):
    if not folder.exists() or not _plain(folder):
        return
    entries = []
    for path in folder.iterdir():
        if _SOURCE.fullmatch(path.name):
            with suppress(OSError):
                if _plain(path, False):
                    info = path.stat()
                    entries.append((max(info.st_mtime_ns, info.st_atime_ns), path, info.st_size))
    total = sum(row[2] for row in entries)
    protected = set()
    for marker in folder.glob('.pin-*'):
        match = re.fullmatch(r'\.pin-([a-f0-9]{64})-([0-9]{1,10})-[a-f0-9]{32}', marker.name)
        if match:
            if _alive(int(match[2])):
                protected.add(match[1])
            else:
                _release(marker)
    # The import worker may finish before the GUI has accepted the project.
    jobs = folder.parent/'import-jobs'
    if jobs.exists() and _plain(jobs):
        for job in jobs.glob('job-*'):
            with suppress(OSError, UnicodeError):
                ref = job/'.source'
                if _plain(job) and _busy(job) and _plain(ref, False) and ref.stat().st_size == 64:
                    protected.add(ref.read_text('ascii'))
    for _, path, size in sorted(entries):
        if total <= budget:
            break
        if path.stem in protected:
            continue
        with suppress(OSError):
            if (_plain(path, False) and path.stat().st_size == size
                    and not any(path.parent.glob(f'.pin-{path.stem}-*'))):
                path.unlink()
                total -= size


def maintain_cache(root):
    """Run off the UI thread. Never follow links out of the cache."""
    cutoff = time.time() - MAX_IDLE
    with suppress(OSError):
        if not _plain(root):
            return
        jobs = root/'import-jobs'
        if _plain(jobs):
            for path in jobs.iterdir():
                if not _JOB.fullmatch(path.name):
                    continue
                with suppress(OSError):
                    if not _plain(path) or path.stat().st_mtime >= cutoff or _busy(path):
                        continue
                    if any(p.lstat().st_mtime >= cutoff for p in path.iterdir()):
                        continue
                    if any(_busy(p) for p in path.glob('compute-*') if _plain(p)):
                        continue
                    shutil.rmtree(path)
    with suppress(OSError):
        trim_sources(root/'sources')
