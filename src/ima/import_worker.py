"""Isolated native CAD work. Progress is flushed NDJSON, including windowed EXE.

No GUI, OpenGL context or source-file mutation occurs in this process.
"""
import json
from pathlib import Path
import re
import time


def run_request(request_path):
    request_path = Path(request_path)
    request = json.loads(request_path.read_text(encoding="utf-8"))
    job = request["job_id"]
    if not re.fullmatch(r"[0-9a-f]{32}", job):
        return 2
    started = time.perf_counter()
    channel = request_path.parent / "progress.ndjson"
    with channel.open("w", encoding="utf-8", buffering=1) as stream:
        def send(kind, **data):
            stream.write(json.dumps({"job_id": job, "type": kind, **data}, ensure_ascii=True, allow_nan=False) + "\n")
            stream.flush()
        def report(event):
            send("progress", event=event.to_dict())
        try:
            from ima.application.service import ApplicationService
            from ima.cad.import_cache import prepare_display_cache
            from ima.cad.session_import_cache import reuse_step_cache, stamp_step_cache
            service = ApplicationService()
            if request["kind"] == "project":
                document = service.open_project(request["source"], request["source_cache"], progress=report)
                (request_path.parent/'.source').write_text(document.project.source_sha256.lower(), encoding='ascii')
            elif request["kind"] == "step":
                preview = request.get('preview') is True
                if reuse_step_cache(request['source'], request.get('reuse_cache'),
                                    request_path.parent / 'geometry', progress=report, preview=preview):
                    send('ready', worker_s=time.perf_counter() - started)
                    return 0
                from ima.cad.step_reader import read_step
                document = read_step(request["source"], progress=report, preview=preview)
            else:
                raise ValueError("未知导入类型")
            manifest = prepare_display_cache(document, request_path.parent / "geometry", progress=report,
                                             enable_parallel_bounds=True)
            if request['kind'] == 'step':
                stamp_step_cache(manifest)
            send("ready", worker_s=time.perf_counter() - started)
            return 0
        except Exception as error:
            send("error", message=f"{type(error).__name__}：{error}")
            return 1


if __name__ == "__main__":
    import sys
    raise SystemExit(run_request(sys.argv[1]))
