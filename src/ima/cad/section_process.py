"""Interruptible native section computation outside the GUI interpreter.

OCCT intersection and wire checks can hold Python's GIL for seconds. Keep the
original curves, isolate the blocking calls and reap superseded requests.
"""
from pathlib import Path
import json
import os
import sys
import tempfile
import time

from OCP.BinTools import BinTools
from OCP.TopoDS import TopoDS_Shape
from OCP.gp import gp_Pln, gp_Dir, gp_Pnt, gp_Ax3, gp_Trsf, gp_Vec
from OCP.TopLoc import TopLoc_Location

from ima.storage.cache_policy import mark_job
from .bounds_process import _OwnedProcess
from .section_measure import contours
from .section_cap import closed_cap


def _read(path):
    shape = TopoDS_Shape()
    if not BinTools.Read_s(shape, str(path)) or shape.IsNull():
        raise ValueError('截面缓存读取失败')
    return shape


def _write(shape, path):
    if not BinTools.Write_s(shape, str(path)):
        raise ValueError('截面缓存写入失败')


def run_worker(root, pid):
    request = json.loads((root / 'request.json').read_bytes())
    if request['pid'] != pid or pid != int((root / '.owner').read_text('ascii')):
        return 2
    origin, normal, xdir = request['plane']
    plane = gp_Pln(gp_Ax3(gp_Pnt(*origin), gp_Dir(*normal), gp_Dir(*xdir)))
    cached = None
    if request['source']:
        from .import_cache import load_section_shapes
        path, digest = request['source']
        cached = load_section_shapes(path, digest, request['ids'])
    for i, cap in enumerate(request['caps']):
        key = request['ids'][i]
        shape = cached[key] if cached is not None else _read(root / f'in-{i}.bin')
        offset = request['offsets'][i]
        if any(offset):
            transform = gp_Trsf()
            transform.SetTranslation(gp_Vec(*offset))
            shape = shape.Moved(TopLoc_Location(transform))
        section = contours(shape, plane)
        result = closed_cap(section, plane) if cap else section
        if result is not None:
            if cap:
                from OCP.StdPrs import StdPrs_ToolTriangulatedShape
                from OCP.Prs3d import Prs3d_Drawer
                StdPrs_ToolTriangulatedShape.Tessellate_s(result, Prs3d_Drawer())
            _write(result, root / f'out-{i}.bin')
    return 0


def compute(parts, plane, caps, stop, cache_dir, source=None, *, offsets=None):
    """Only detached shapes enter this function. Never wait on the UI thread."""
    with tempfile.TemporaryDirectory(prefix='compute-section-', dir=cache_dir,
                                     ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        mark_job(root)
        for i, shape in enumerate(parts.values()):
            if stop.is_set():
                return {}
            if source is None:
                _write(shape, root / f'in-{i}.bin')
        if stop.is_set():
            return {}
        axes = plane.Position()
        offsets = offsets or {}
        data = dict(pid=os.getpid(), source=source, ids=list(parts),
                    offsets=[offsets.get(key, (0., 0., 0.)) for key in parts],
                    plane=[axes.Location().Coord(), axes.Direction().Coord(), axes.XDirection().Coord()],
                    caps=[key in caps for key in parts])
        (root / 'request.json').write_text(json.dumps(data, allow_nan=False), encoding='ascii')
        frozen = getattr(sys, 'frozen', False)
        command = [sys.executable] if frozen else [sys.executable, '-m', 'ima']
        command.extend(['--section-worker', str(root), '--parent-pid', str(os.getpid())])
        cwd = None if frozen else str(Path(__file__).resolve().parents[2])
        try:
            process = _OwnedProcess(command, cwd=cwd)
        except OSError:
            # The child also watches the GUI process independently.
            from ima.tasks.measurement_process import _UnownedProcess
            process = _UnownedProcess(command, cwd)
        try:
            deadline = time.monotonic() + 300
            while process.poll() is None:
                if stop.wait(.015):
                    return {}
                if time.monotonic() > deadline:
                    raise TimeoutError('截面计算超时')
            if process.poll() != 0:
                raise RuntimeError('截面计算失败')
            shapes = {}
            for i, key in enumerate(parts):
                if stop.is_set():
                    return {}
                path = root / f'out-{i}.bin'
                shapes[key] = _read(path) if path.exists() else None
            return shapes
        finally:
            process.close()
