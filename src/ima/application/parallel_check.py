"""Independent original STEP roots for expensive single-solid checks."""
import hashlib
import io
import multiprocessing
import os
from pathlib import Path
import time

from OCP.BinTools import BinTools, BinTools_FormatVersion_CURRENT
from ima.cad.step_reader import read_step
from ima.cad.topology import area, volume, bounds, face_fingerprints
from ima.domain.errors import TaskCancelled
from ima.features.draft import recommend
from ima.features.recognizer import recognize
from ima.geometry.thickness import analyze_thickness, merge_ranges


def eligible(doc, ids):
    if not doc.preview_only or len(doc.project.bodies) != 1 or (os.cpu_count() or 1) < 8:
        return False
    b = doc.project.bodies[0]
    return (b.valid and b.kind == 'solid' and b.included and b.id in ids
            and 300 <= b.face_count <= 5000 and Path(doc.project.source_path).stat().st_size <= 64*1024**2)


def _identity(doc):
    body, = doc.project.bodies
    stream = io.BytesIO()
    BinTools.Write_s(doc.geometries[body.id].shape, stream, False, False, BinTools_FormatVersion_CURRENT)
    return (doc.project.source_sha256, body.id, body.definition_id, body.face_count,
            body.valid, hashlib.sha256(stream.getbuffer()).digest())


def _worker(pipe, source, units, job, settings):
    # Wait for parent ownership before opening any CAD data.
    if pipe.recv() != 'start':
        return
    start = time.perf_counter()
    doc = read_step(source, units, preview=True)
    body, = doc.project.bodies
    geometry = doc.geometries[body.id]
    identity = _identity(doc)
    loaded = time.perf_counter()
    compute = time.perf_counter()
    if job == 'bounds':
        value = bounds(geometry.shape)
    elif job == 'faces':
        value = face_fingerprints(geometry)
    else:
        body.settings = settings
        # Preserve the serial triangulation. Only the parent uses projected areas.
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        BRepMesh_IncrementalMesh(geometry.shape, 0.05, False, 0.1, False)
        if job == 'features':
            compute = time.perf_counter()
            value = recognize(body, geometry)
        else:
            geometry.seed_exact_bounds(pipe.recv())
            compute = time.perf_counter()
            value = analyze_thickness(geometry, face_range=job)
    pipe.send((identity, value, loaded-start, time.perf_counter()-loaded, time.perf_counter()-compute))
    pipe.close()


def prepare_parallel(preview, cancel, progress):
    from ima.application.service import ApplicationService
    ctx = multiprocessing.get_context('spawn')
    source = preview.project.source_path
    units = preview.project.unit_override
    old, = preview.project.bodies
    count = old.face_count
    ranges = [(1+i*count//3, 1+(i+1)*count//3) for i in range(3)]
    jobs = ['bounds', 'faces', 'features', *ranges]
    pending = {}
    results = {}
    started = time.perf_counter()
    progress('[2] 读取原始模型')
    owner = group = None
    try:
        if os.name == 'nt':
            from ima.cad.bounds_process import _Win32
            owner = _Win32()
            group = owner.create_job()
        for job in jobs:
            if cancel():
                raise TaskCancelled('检查已取消')
            pipe, child = ctx.Pipe()
            process = ctx.Process(target=_worker, args=(child, source, units, job, old.settings), daemon=True)
            try:
                process.start()
            except BaseException:
                pipe.close()
                raise
            finally:
                child.close()
            pending[job] = pipe, process
            if group:
                owner.assign_worker(group, process.sentinel)
            pipe.send('start')
        # Fresh STEP roots only. Defer expensive properties until all workers agree.
        def report_read(event):
            if event.stage == 'transfer':
                progress('[9] 转换原始 STEP 几何')
            elif event.stage == 'properties' and event.percent == 45:
                progress('[17] 核对实体和表面')
        doc = read_step(source, units, preview=True, cancel=cancel, progress=report_read)
        identity = _identity(doc)
        body, = doc.project.bodies
        if identity[0] != preview.project.source_sha256 or not body.valid or body.kind != 'solid':
            raise ValueError('源文件已变化，请重新打开 STEP')
        geometry = doc.geometries[body.id]
        geometry._step_digest = identity[-1].hex()
        progress('[22] 核对表面、测量尺寸和识别结构')
        tick = time.perf_counter()
        body.area_mm2 = area(geometry.shape)
        body.volume_mm3 = volume(geometry.shape)
        geometry.seed_exact_properties(area_mm2=body.area_mm2, volume_mm3=body.volume_mm3)
        doc.timings['integrals_s'] = time.perf_counter()-tick
        if cancel():
            raise TaskCancelled('检查已取消')
        # Dispatch bounds as soon as available. Avoid blocking the wall workers
        # on the parent computing projected areas before polling their pipes.
        while len(results) < len(jobs):
            if cancel():
                raise TaskCancelled('检查已取消')
            if time.perf_counter()-started > 180:
                raise RuntimeError('并行任务超时')
            for job, (pipe, process) in pending.items():
                if job in results:
                    continue
                if not pipe.poll():
                    if not process.is_alive():
                        raise RuntimeError('检查进程异常退出')
                    continue
                try:
                    key, value, read, elapsed, compute = pipe.recv()
                except (TypeError, ValueError) as exc:
                    raise RuntimeError('并行检查结果格式异常') from exc
                if key != identity:
                    raise RuntimeError('原始几何不一致')
                results[job] = value
                name = job if isinstance(job, str) else f'wall_{job[0]}'
                doc.timings[name+'_s'] = compute
                doc.timings[name+'_total_s'] = elapsed
                doc.timings[name+'_read_s'] = read
                if job == 'bounds':
                    for interval in ranges:
                        pending[interval][0].send(value)
                    tick = time.perf_counter()
                    doc.draft_candidates[body.id] = recommend(body, geometry)
                    doc.timings['draft_s'] = time.perf_counter()-tick
                done = sum(end-first for first, end in ranges if (first,end) in results)
                progress(f'[{28+11*len(results)}] 壁厚已检查 {done}/{count} 面 · 已完成 {len(results)}/6 项')
            time.sleep(.02)
        if cancel():
            raise TaskCancelled('检查已取消')
        if len(results['faces']) != count or any(not isinstance(results[r], tuple) for r in ranges):
            raise RuntimeError('并行结果不完整')
        body.bbox = results['bounds']
        geometry.seed_exact_bounds(body.bbox)
        body.face_fingerprints = results['faces']
        body.features = results['features']
        body.thickness = merge_ranges([results[r] for r in ranges], count)
        doc.preview_only = False
        ApplicationService.carry_preview_settings(preview, doc)
        doc.timings['thickness_s'] = max(doc.timings[f'wall_{first}_s'] for first, _ in ranges)
        doc.timings['parallel_s'] = time.perf_counter()-started
        return doc
    finally:
        if group:
            owner.close(group)
        for pipe, process in pending.values():
            pipe.close()
            if not group and process.is_alive():
                process.terminate()
            process.join(timeout=2)
            if process.is_alive():
                process.kill()
                process.join(timeout=2)
            if not process.is_alive():
                process.close()
