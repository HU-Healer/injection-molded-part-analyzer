"""Independent original STEP roots for expensive single-solid checks."""
import hashlib
import logging
import math
import io
import multiprocessing
import os
from pathlib import Path
import time
from tempfile import TemporaryDirectory

from OCP.BinTools import BinTools, BinTools_FormatVersion_CURRENT
from ima.cad.step_reader import read_step, CadDocument
from ima.cad.topology import BodyGeometry, faces
from ima.cad.topology import area, volume, bounds, face_fingerprints
from ima.domain.errors import TaskCancelled
from ima.features.draft import recommend
from ima.features.recognizer import structure_candidates, boss_candidates, build_features
from ima.geometry.thickness import analyze_thickness, merge_ranges


def eligible(doc, ids):
    if not doc.preview_only or len(doc.project.bodies) != 1 or (os.cpu_count() or 1) < 8:
        return False
    b = doc.project.bodies[0]
    if not (b.valid and b.kind == 'solid' and b.included and b.id in ids
            and 300 <= b.face_count <= 5000):
        return False
    try:
        return Path(doc.project.source_path).stat().st_size <= 64*1024**2
    except OSError as exc:
        raise ValueError('无法读取原始 STEP 文件，文件可能已移动或删除，请重新打开模型。') from exc


def _identity(doc):
    body, = doc.project.bodies
    stream = io.BytesIO()
    BinTools.Write_s(doc.geometries[body.id].shape, stream, False, False, BinTools_FormatVersion_CURRENT)
    return (doc.project.source_sha256, body.id, body.definition_id, body.face_count,
            body.valid, hashlib.sha256(stream.getbuffer()).digest())


def _order(geometry):
    """Bind ordered faces to oriented edges, vertex coordinates and surface types."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX
    from OCP.TopoDS import TopoDS
    from ima.cad.topology import explore, EdgeKey
    edges = {}
    digest = hashlib.sha256()
    for face in geometry.faces:
        signature = (int(face.Orientation()), int(BRepAdaptor_Surface(face).GetType()),
                     [(edges.setdefault(EdgeKey(e), len(edges)), int(e.Orientation()))
                      for e in explore(face, TopAbs_EDGE)],
                     [BRep_Tool.Pnt_s(TopoDS.Vertex_s(v)).Coord() for v in explore(face, TopAbs_VERTEX)])
        digest.update(repr(signature).encode())
    return digest.digest()


def _restore(value, identity):
    from OCP.TopoDS import TopoDS_Shape
    from OCP.TopAbs import TopAbs_SOLID
    project, timings, draft, data, digest, order = value
    body, = project.bodies
    shape = TopoDS_Shape()
    if (project.source_sha256, body.id, body.definition_id, body.face_count, body.valid) != identity[:5]:
        raise ValueError('工程实体与检查对象不一致')
    if hashlib.sha256(data).digest() != digest:
        raise RuntimeError('工程模型传输失败')
    with TemporaryDirectory(prefix='ima-shape-') as folder:
        path = Path(folder)/'shape.bin'
        path.write_bytes(data)
        if not BinTools.Read_s(shape, str(path)):
            raise RuntimeError('工程实体读取失败')
    if shape.IsNull() or shape.ShapeType() != TopAbs_SOLID:
        raise RuntimeError('工程实体无效')
    geometry = BodyGeometry(shape, faces(shape))
    if len(geometry.faces) != body.face_count or _order(geometry) != order:
        raise RuntimeError('模型面序校验失败')
    # Only use decoded geometry for display here. All engineering results and
    # the exact measurement source identity come from independent STEP readers.
    geometry._step_digest = identity[-1].hex()
    geometry.seed_exact_properties(area_mm2=body.area_mm2, volume_mm3=body.volume_mm3)
    return CadDocument(project, {body.id: geometry}, timings=timings, draft_candidates={body.id: draft})


def _same_bounds(sent, solid):
    return len(sent) == len(solid) == 6 and all(
        math.isfinite(a) and math.isfinite(b) and abs(a-b) <= 1e-5
        for a, b in zip(sent, solid))


def _assign(owner, group, process):
    try:
        owner.assign_worker(group, process.sentinel)
    except OSError as exc:
        logging.getLogger(__name__).warning('无法绑定检查进程，将显式回收进程: %s', exc)


def _worker(pipe, source, units, job, settings, slot):
    # Wait for parent ownership before opening any CAD data.
    if pipe.recv() != 'start':
        return
    start = time.perf_counter()

    def report(event):
        if job == 'model' and event.stage == 'transfer':
            pipe.send('[9] 转换原始 STEP 几何')

    doc = read_step(source, units, preview=True, progress=report)
    body, = doc.project.bodies
    geometry = doc.geometries[body.id]
    identity = _identity(doc)
    loaded = time.perf_counter()
    compute = time.perf_counter()
    # Overlap wall sampling with the independent whole-solid bounds check.
    # Stride across faces to distribute expensive curved patches. Commit
    # samples only for bit-identical extents, otherwise retry with full bounds.
    if slot is not None:
        from OCP.BRep import BRep_Builder
        from OCP.TopoDS import TopoDS_Compound
        builder, group = BRep_Builder(), TopoDS_Compound()
        builder.MakeCompound(group)
        for face in geometry.faces[slot[0]::slot[1]]:
            builder.Add(group, face)
        pipe.send(('extent', identity, bounds(group)))
    if job == 'model':
        pipe.send('[17] 计算面积、体积和出模方向')
        body.area_mm2 = area(geometry.shape)
        body.volume_mm3 = volume(geometry.shape)
        doc.timings['integrals_s'] = time.perf_counter()-loaded
        tick = time.perf_counter()
        draft = recommend(body, geometry)
        doc.timings['draft_s'] = time.perf_counter()-tick
        with TemporaryDirectory(prefix='ima-shape-') as folder:
            path = Path(folder)/'shape.bin'
            if not BinTools.Write_s(geometry.shape, str(path)):
                raise RuntimeError('工程实体传输失败')
            data = path.read_bytes()
        packet = doc.project, doc.timings, draft, data, hashlib.sha256(data).digest(), _order(geometry)
        pipe.send((identity, packet, loaded-start, time.perf_counter()-loaded, time.perf_counter()-compute))
        compute = time.perf_counter()
        value = boss_candidates(geometry)
    elif job == 'bounds':
        box = bounds(geometry.shape)
        pipe.send((identity, box, loaded-start, time.perf_counter()-loaded, time.perf_counter()-compute))
        compute = time.perf_counter()
        value = face_fingerprints(geometry, start=3*body.face_count//4)
    elif job == 'faces':
        value = face_fingerprints(geometry, stop=3*body.face_count//4)
    else:
        body.settings = settings
        # Preserve the serial triangulation. Only the model worker uses projected areas.
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        BRepMesh_IncrementalMesh(geometry.shape, 0.05, False, 0.1, False)
        if job == 'features':
            compute = time.perf_counter()
            value = structure_candidates(body, geometry, include_bosses=False)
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
    # Split only contiguous ranges. Later partitions still reproduce the full
    # serial sampling budget and their leading faces have to be visited again.
    ranges = [(1+i*count//3, 1+(i+1)*count//3) for i in range(3)]
    jobs = ['bounds', *ranges, 'model', 'faces', 'features']
    partitions = [*ranges, 'features', 'faces']
    slots = {job: (i, len(partitions)) for i, job in enumerate(partitions)}
    follow_up = {'bounds': 'tail', 'model': 'bosses'}
    total = len(jobs) + len(follow_up)
    pending = {}
    results = {}
    started = time.perf_counter()
    progress('[2] 读取原始模型')
    owner = group = None
    try:
        if os.name == 'nt':
            from ima.cad.bounds_process import _Win32
            owner = _Win32()
            try:
                group = owner.create_job()
            except OSError as exc:
                logging.getLogger(__name__).warning('无法创建检查进程组: %s', exc)
        for job in jobs:
            if cancel():
                raise TaskCancelled('检查已取消')
            pipe, child = ctx.Pipe()
            process = ctx.Process(target=_worker, args=(child, source, units, job, old.settings, slots.get(job)), daemon=True)
            try:
                process.start()
            except BaseException:
                pipe.close()
                raise
            finally:
                child.close()
            pending[job] = pipe, process
            if group:
                _assign(owner, group, process)
            pipe.send('start')

        identity = None
        timings = {'dispatch_s': time.perf_counter()-started}
        extents = {}
        sent = None
        while len(results) < total:
            if cancel():
                raise TaskCancelled('检查已取消')
            if time.perf_counter()-started > 180:
                raise RuntimeError('并行任务超时')
            for job, (pipe, process) in pending.items():
                if job in results:
                    job = follow_up.get(job)
                    if job is None or job in results:
                        continue
                if not pipe.poll():
                    if not process.is_alive():
                        raise RuntimeError('检查进程异常退出')
                    continue
                try:
                    packet = pipe.recv()
                    if isinstance(packet, str) and job == 'model':
                        if not results:
                            progress(packet)
                        continue
                    if packet[0] == 'extent':
                        _, key, value = packet
                    else:
                        key, value, read, elapsed, compute = packet
                except (TypeError, ValueError) as exc:
                    raise RuntimeError('并行检查结果格式异常') from exc
                if identity is None:
                    if key[:5] != (preview.project.source_sha256, old.id, old.definition_id, count, True):
                        raise ValueError('源文件已变化，请重新打开 STEP')
                    identity = key
                if key != identity:
                    raise RuntimeError('原始几何不一致')
                if packet[0] == 'extent':
                    extents[job] = value
                    if sent is None and len(extents) == len(slots):
                        sent = [(min if i < 3 else max)(b[i] for b in extents.values()) for i in range(6)]
                        for interval in ranges:
                            pending[interval][0].send(sent)
                        timings['extent_ready_s'] = time.perf_counter()-started
                    continue
                if job == 'model':
                    tick = time.perf_counter()
                    doc = _restore(value, identity)
                    timings['decode_s'] = time.perf_counter()-tick
                    body, = doc.project.bodies
                    geometry = doc.geometries[body.id]
                    value = True
                results[job] = value
                name = job if isinstance(job, str) else f'wall_{job[0]}'
                timings[name+'_ready_s'] = time.perf_counter()-started
                timings[name+'_s'] = compute
                timings[name+'_total_s'] = elapsed
                timings[name+'_read_s'] = read
                if job == 'bounds' and sent is not None and not _same_bounds(sent, value):
                    raise RuntimeError('分区边界不一致，丢弃本次采样')
                if job == 'bounds' and sent is None:
                    sent = value
                    for interval in ranges:
                        pending[interval][0].send(value)
                done = sum(end-first for first, end in ranges if (first,end) in results)
                progress(f'[{17+77*len(results)//total}] 壁厚已检查 {done}/{count} 面 · 已完成 {len(results)}/{total} 项')
            time.sleep(.02)
        if cancel():
            raise TaskCancelled('检查已取消')
        results['faces'].extend(results['tail'])
        if len(results['faces']) != count or any(not isinstance(results[r], tuple) for r in ranges):
            raise RuntimeError('并行结果不完整')
        # Aggregate work, not elapsed time. Use parallel_s for wall clock.
        timings['ribs_s'] = timings['features_s']
        timings['features_s'] = timings['ribs_s'] + timings['bosses_s']
        timings['faces_head_s'] = timings['faces_s']
        timings['faces_s'] = timings['faces_head_s'] + timings['tail_s']
        doc.timings.update(timings)
        body.bbox = results['bounds']
        geometry.seed_exact_bounds(body.bbox)
        body.face_fingerprints = results['faces']
        body.features = build_features(body, results['bosses'] + results['features'])
        body.thickness = merge_ranges([results[r] for r in ranges], count)
        ApplicationService.carry_preview_settings(preview, doc)
        doc.timings['thickness_s'] = max(doc.timings[f'wall_{first}_s'] for first, _ in ranges)
        doc.timings['parallel_s'] = time.perf_counter()-started
        return doc
    finally:
        if group:
            owner.close(group)
        for pipe, process in pending.values():
            pipe.close()
            if process.is_alive():
                process.kill()
            process.join(timeout=2)
            if process.is_alive():
                process.kill()
                process.join(timeout=2)
            if not process.is_alive():
                process.close()
