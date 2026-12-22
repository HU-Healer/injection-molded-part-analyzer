"""Baseline real CAD stages and Qt heartbeat for a synthetic curved assembly."""
import argparse
import cProfile
import json
from pathlib import Path
import pstats
import statistics
import tempfile
import time
from collections import defaultdict

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.BinTools import BinTools
from OCP.TopoDS import TopoDS_Shape
from ima.cad.step_reader import read_step
from ima.tasks.runner import TaskRunner
from ima.ui.viewport import CadViewport
from benchmark_models import make_stress_step


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--output", type=Path, default=Path("artifacts/import-baseline.json"))
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    source = args.output.parent / f"synthetic-stress-{args.count}.step"
    if not source.exists():
        make_stress_step(source, args.count)
    app = QApplication([])
    viewport = CadViewport()
    viewport.resize(900, 650)
    viewport.setWindowTitle("合成导入压力测试 / Baseline")
    viewport.show()
    runner = TaskRunner()
    result = {"kind": "synthetic fixture, not a user part", "mode": "0.3.0 baseline QThread", "source_bytes": source.stat().st_size, "timings_s": {}}
    phase = ["idle"]
    last = [time.perf_counter()]
    gaps = defaultdict(list)
    data = {}

    def heartbeat():
        now = time.perf_counter()
        gaps[phase[0]].append((now - last[0]) * 1000)
        last[0] = now

    timer = QTimer()
    timer.setInterval(20)
    timer.timeout.connect(heartbeat)
    timer.start()

    def measured(label, operation):
        phase[0] = label
        start = time.perf_counter()
        profile = cProfile.Profile()
        value = profile.runcall(operation)
        result["timings_s"][label] = round(time.perf_counter() - start, 6)
        rows = []
        for (filename, line, name), (cc, nc, tt, ct, _) in pstats.Stats(profile).stats.items():
            if any(word in name for word in ("ReadFile", "Transfer", "face_fingerprints", "Display", "Activate", "FitAll", "SetDisplayMode", "set_selection_mode")):
                rows.append({"function": name, "calls": nc, "self_s": round(tt, 6), "cumulative_s": round(ct, 6)})
        result[label + "_calls"] = sorted(rows, key=lambda row: -row["cumulative_s"])
        return value

    def import_operation(cancel, progress):
        return measured("import_thread", lambda: read_step(source))

    def received(document):
        data["document"] = document

    def busy_changed(busy):
        if not busy:
            if phase[0] == "import_thread":
                QTimer.singleShot(40, display_raw)
            elif phase[0] == "mesh_thread":
                QTimer.singleShot(40, display_meshed)

    def display_raw():
        doc = data["document"]
        result.update(objects=len(doc.project.bodies), faces=sum(b.face_count for b in doc.project.bodies))
        measured("display_raw_gui", lambda: viewport.set_document(doc))
        QTimer.singleShot(60, prepare_mesh)

    def prepare_mesh():
        viewport.context.RemoveAll(False)
        for geometry in data["document"].geometries.values():
            BRepTools.Clean_s(geometry.shape)
        def mesh_operation(cancel, progress):
            def mesh_all():
                for geometry in data["document"].geometries.values():
                    BRepMesh_IncrementalMesh(geometry.shape, 0.08, False, 0.25, True)
                return data["document"]
            return measured("mesh_thread", mesh_all)
        runner.start(mesh_operation)

    def display_meshed():
        measured("display_premeshed_gui", lambda: viewport.set_document(data["document"]))
        QTimer.singleShot(60, cache_probe)

    def cache_probe():
        phase[0] = "cache_read_probe"
        intervals = []
        with tempfile.TemporaryDirectory(dir=args.output.parent) as folder:
            for index, geometry in enumerate(data["document"].geometries.values()):
                path = Path(folder) / f"body-{index}.bin"
                BinTools.Write_s(geometry.shape, str(path))
                start = time.perf_counter()
                shape = TopoDS_Shape()
                assert BinTools.Read_s(shape, str(path))
                intervals.append(time.perf_counter() - start)
        result["cache_read_s"] = {"total": sum(intervals), "max_body": max(intervals)}
        QTimer.singleShot(80, finish)

    def finish():
        timer.stop()
        result["heartbeat_ms"] = {name: {"ticks": len(values), "max": round(max(values), 3), "p95": round(sorted(values)[min(len(values)-1, int(len(values)*0.95))], 3)} for name, values in gaps.items()}
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False), flush=True)
        viewport.shutdown()
        app.quit()

    runner.succeeded.connect(received)
    runner.failed.connect(lambda error: (print(error, flush=True), app.exit(1)))
    runner.busy_changed.connect(busy_changed)
    QTimer.singleShot(200, lambda: runner.start(import_operation))
    QTimer.singleShot(120000, lambda: app.exit(2))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
