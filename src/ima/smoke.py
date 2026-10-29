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

    def begin():
        try:
            from ima.examples import create_demo
            source = create_demo(directory / "synthetic-teaching.step")
            document = window.service.import_step(source)
            for body in document.project.bodies[1:]:
                body.visible = False
            window.set_document(document)
            window.runner.succeeded.connect(analyzed)
            window.analyze()
        except Exception as error:
            fail(error)

    window.runner.failed.connect(fail)
    window.viewport.error.connect(fail)
    QTimer.singleShot(100, begin)
    QTimer.singleShot(60000, lambda: fail("冒烟验证超时") if state["status"] == "running" else None)
