"""Dispatch detached CAD only. Bind Qt measurement processes on the UI thread."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory


def start_analysis(window, ids, *, review=False):
    doc = window.document
    service = window.service
    jobs_root = window.importer.cache_root
    needs_solver = getattr(doc, '_runtime_measurement_process', None) is not None
    try:
        # Preview analysis already reads fresh roots from the original STEP.
        source = doc if doc.preview_only else replace(
            doc, geometries={key: doc.geometries[key].detached() for key in ids}, xde=None)
    except Exception as exc:
        window.show_error(f'无法准备独立的分析几何：{exc}')
        return

    def run(cancel, progress):
        if review:
            result = service.recognize_only(source, ids[0], cancel, progress)
        elif source.preview_only:
            result = service.analyze_preview(source, ids, cancel, progress)
        else:
            result = service.analyze(source, ids, cancel, progress)
        if not source.preview_only:
            # The result contains face IDs, not references to copied native objects.
            result.geometries, result.xde = doc.geometries, doc.xde
        elif needs_solver:
            from ima.cad.measurement_source import write_source
            progress('[99] 准备精确测量')
            from ima.storage.cache_policy import mark_job
            owner = None
            try:
                jobs_root.mkdir(parents=True, exist_ok=True)
                owner = TemporaryDirectory(prefix='job-exact-', dir=jobs_root, ignore_cleanup_errors=True)
                mark_job(Path(owner.name))
                path = Path(owner.name) / 'geometry' / 'source.json'
                result._measurement_manifest = (path, write_source(result, path))
                result._runtime_cache_owner = owner
            except (OSError, ValueError, RuntimeError) as exc:
                if owner is not None:
                    owner.cleanup()
                result.project.diagnostics.append(f'后台测量缓存未生成，改用本地计算：{exc}')
        if result.project is not doc.project:
            from ima.storage.cache_policy import pin_source
            pin_source(result.project, jobs_root.parent / 'sources')
        return ('review', ids[0], result) if review else result

    window.runner.start(run)


def bind_measurements(document):
    manifest = getattr(document, '_measurement_manifest', None)
    if manifest is not None:
        from ima.tasks.measurement_process import MeasurementProcess
        process = MeasurementProcess()
        process.manifest, process.source_digest = manifest
        document._runtime_measurement_process = process
        document._measurement_manifest = None
