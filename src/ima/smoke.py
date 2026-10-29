"""Repeatable native GUI / project / report smoke test for source and EXE."""
import json
import platform
import time
from pathlib import Path
from PySide6.QtCore import QTimer

from ima import __version__


def start_smoke(window, app, directory):
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    state = {"status": "running", "version": __version__, "platform": platform.platform()}
    heartbeat = QTimer(window)
    heartbeat.setInterval(20)
    last, gaps = [time.perf_counter()], []
    def beat():
        now = time.perf_counter()
        gaps.append((now - last[0]) * 1000)
        last[0] = now
    heartbeat.timeout.connect(beat)

    def fail(message):
        state.update(status="failed", error=str(message))
        (directory / "smoke.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        print("SMOKE FAILED:", message, flush=True)
        window.dirty = False
        app.exit(1)

    def finish():
        try:
            from ima.storage.project import save_project
            from ima.reports.html_report import export_html, export_json
            screenshot = directory / "model.png"
            if not window.viewport.dump(screenshot):
                raise RuntimeError("原生 OCCT 渲染截图失败")
            project_path = save_project(window.document.project, directory / "synthetic.ima-project")
            restored = window.service.open_project(project_path, directory / "cache")
            if restored.project.to_dict() | {"source_path": ""} != window.document.project.to_dict() | {"source_path": ""}:
                raise RuntimeError("项目恢复后的设置或结果不同")
            export_html(restored.project, directory / "report.html", screenshot)
            export_json(restored.project, directory / "result.json")
            state.update(status="passed", elapsed_s=round(time.perf_counter() - started, 3), objects=len(restored.project.bodies), faces=sum(b.face_count for b in restored.project.bodies), bodies=[{"name": b.name, "kind": b.kind, "dimensions_mm": b.dimensions, "features": len(b.features), "thickness_status": b.thickness.get("status"), "calculation_status": b.calculation_result.get("status")} for b in restored.project.bodies], project=str(project_path), report=str(directory / "report.html"), model_image=str(screenshot))
            (directory / "smoke.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(state, ensure_ascii=False), flush=True)
            window.dirty = False
            app.exit(0)
        except Exception as error:
            fail(error)

    def analyzed(document):
        window.runner.succeeded.disconnect(analyzed)
        if any(b.stale or any(f.status == "error" for f in b.findings) for b in document.project.bodies if b.included):
            fail("某实体分析失败：" + str([f.suggestion for b in document.project.bodies for f in b.findings if f.status == "error"]))
            return
        window.set_step(5)
        QTimer.singleShot(200, finish)

    def imported(document):
        heartbeat.stop()
        window.import_finished.disconnect(imported)
        if window.import_progress.bar.value() != 100:
            fail("导入完成时阶段进度未到100%")
            return
        if not window.import_button.isEnabled() or not window.object_tree.isEnabled() or any(b.id not in window.object_tree.body_items or not window.viewport.context.IsDisplayed(window.viewport.actors[b.id]) for b in document.project.bodies if b.visible):
            fail("导入完成前模型/对象树/控件未就绪")
            return
        state.update(import_timings_s=window.import_metrics, import_heartbeat_ms={"ticks": len(gaps), "max": round(max(gaps), 3), "p95": round(sorted(gaps)[min(len(gaps)-1, int(len(gaps)*.95))], 3)})
        for body in document.project.bodies[1:]:
            window._visible(body.id, False)
        window.object_tree.set_document(document)
        window.runner.succeeded.connect(analyzed)
        window.analyze()

    def begin():
        try:
            from ima.examples import create_demo
            source = create_demo(directory / "synthetic-teaching.step")
            window.import_finished.connect(imported)
            last[0] = time.perf_counter()
            heartbeat.start()
            window.load_path(source)
        except Exception as error:
            fail(error)

    window.runner.failed.connect(fail)
    window.importer.failed.connect(fail)
    window.viewport.error.connect(fail)
    QTimer.singleShot(100, begin)
    QTimer.singleShot(60000, lambda: fail("冒烟验证超时") if state["status"] == "running" else None)
