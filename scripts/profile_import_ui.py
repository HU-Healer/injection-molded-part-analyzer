"""Measure the real import UI with a synthetic fixture and a Qt heartbeat."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from benchmark_models import make_stress_step, make_single_body_step
from ima.ui.main_window import MainWindow


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--single-body", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("artifacts/import-ui-100.json"))
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    source = args.source or args.output.parent / ("synthetic-single-body.step" if args.single_body else f"synthetic-stress-{args.count}.step")
    if not source.exists():
        make_single_body_step(source) if args.single_body else make_stress_step(source, args.count)
    app = QApplication([])
    window = MainWindow(automated=True, import_cache_root=args.output.parent / "profile-cache")
    window.show()
    started, last = [0.0], [0.0]
    stage, gaps, events, replies = ["startup"], defaultdict(list), [], []
    screenshot = [False]
    timer = QTimer()
    timer.setInterval(20)

    def heartbeat():
        now = time.perf_counter()
        gaps[stage[0]].append((now - last[0]) * 1000)
        last[0] = now
        # A queued UI action, scheduled during the actual native operation.
        queued = time.perf_counter()
        QTimer.singleShot(0, lambda: replies.append((time.perf_counter() - queued) * 1000))

    def progress(event):
        stage[0] = event.stage
        events.append(dict(elapsed_s=round(time.perf_counter() - started[0], 6), **event.to_dict()))
        if event.stage == "transfer" and not screenshot[0]:
            screenshot[0] = True
            window.import_progress.grab().save(str(args.output.with_name(args.output.stem + "-progress.png")))

    def fail(message):
        print(str(message), flush=True)
        window.cancel_active_task()
        app.exit(1)

    def finish(document):
        # Let the final redraw and any pending timer callbacks run once.
        stage[0] = "ready"
        QTimer.singleShot(80, lambda: save(document))

    def save(document):
        timer.stop()
        assert window.import_progress.bar.value() == 100
        assert window.import_button.isEnabled() and window.object_tree.isEnabled()
        assert window.document is window.viewport.document
        assert all(b.id in window.object_tree.body_items for b in document.project.bodies)
        assert all(window.viewport.context.IsDisplayed(window.viewport.actors[b.id]) for b in document.project.bodies if b.visible)
        assert window.viewport.dump(args.output.with_suffix(".png"))
        def stats(values):
            return {"ticks": len(values), "max": round(max(values), 3), "p95": round(sorted(values)[min(len(values) - 1, int(len(values) * .95))], 3)}
        result = {
            "kind": "synthetic fixture, not a user part", "mode": "0.3.1 QProcess + prepared mesh + staged AIS",
            "source_bytes": source.stat().st_size, "objects": len(document.project.bodies),
            "faces": sum(b.face_count for b in document.project.bodies), "timings_s": window.import_metrics,
            "heartbeat_interval_ms": 20, "heartbeat_ms": {key: stats(values) for key, values in gaps.items()},
            "heartbeat_overall_ms": stats([value for values in gaps.values() for value in values]),
            "queued_ui_callback_ms": stats(replies), "events": events,
        }
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({key: value for key, value in result.items() if key != "events"}, ensure_ascii=False), flush=True)
        window.dirty = False
        app.quit()

    def begin():
        started[0] = last[0] = time.perf_counter()
        timer.start()
        window.load_path(source)
        assert window.import_progress.isVisible() and window.import_progress.bar.value() == 0

    timer.timeout.connect(heartbeat)
    window.importer.progress.connect(progress)
    window.import_finished.connect(finish)
    window.importer.failed.connect(fail)
    QTimer.singleShot(200, begin)
    QTimer.singleShot(60000, lambda: fail("Synthetic import benchmark timed out"))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
