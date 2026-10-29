from PySide6.QtCore import QEventLoop, QTimer
from tests.cad_fixtures import plate, write_step


def run_job(controller, start, on_ready=None):
    loop = QEventLoop()
    errors, documents, cancelled, events = [], [], [], []
    controller.progress.connect(events.append)
    controller.failed.connect(errors.append)
    controller.cancelled.connect(lambda: cancelled.append(True))
    def ready(doc):
        documents.append(doc)
        assert not any(e.percent == 100 for e in events)
        if on_ready:
            on_ready(doc)
        controller.complete()
    controller.document_ready.connect(ready)
    controller.busy_changed.connect(lambda busy: loop.quit() if not busy else None)
    QTimer.singleShot(15000, loop.quit)
    start()
    if controller.busy:
        loop.exec()
    assert not controller.busy
    return documents, errors, cancelled, events


def test_process_import_does_not_complete_before_gui_acceptance(qt_app, tmp_path):
    from ima.tasks.import_controller import ImportController
    controller = ImportController(cache_root=tmp_path / "jobs")
    path = write_step(plate(), tmp_path / "process.step")
    docs, errors, cancelled, events = run_job(controller, lambda: controller.start(path))
    assert docs and not errors and not cancelled
    assert events[-1].percent == 100
    assert [e.percent for e in events] == sorted(e.percent for e in events)


def test_process_cancel_and_error_never_publish_partial_document(qt_app, tmp_path):
    from ima.tasks.import_controller import ImportController
    controller = ImportController(cache_root=tmp_path / "jobs")
    path = write_step(plate(), tmp_path / "cancel.step")
    def start():
        controller.start(path)
        controller.cancel()
    docs, errors, cancelled, events = run_job(controller, start)
    assert cancelled and not docs and not errors
    assert not any(e.percent == 100 for e in events)
    broken = tmp_path / "bad.step"
    broken.write_text("bad")
    other = ImportController(cache_root=tmp_path / "other-jobs")
    docs, errors, cancelled, events = run_job(other, lambda: other.start(broken))
    assert errors and not docs and not cancelled
    assert not any(e.percent == 100 for e in events)


def test_job_setup_failure_reports_error_and_releases_busy_state(qt_app, tmp_path, monkeypatch):
    import ima.tasks.import_controller as module
    controller = module.ImportController(cache_root=tmp_path / "jobs")
    errors = []
    controller.failed.connect(errors.append)
    def unavailable(**kwargs):
        raise OSError("synthetic disk failure")
    monkeypatch.setattr(module.tempfile, "TemporaryDirectory", unavailable)
    controller.start(tmp_path / "unused.step")
    assert not controller.busy and errors


def test_broken_progress_protocol_reports_error_without_publishing(qt_app, tmp_path):
    from ima.tasks.import_controller import ImportController
    controller = ImportController(cache_root=tmp_path / "jobs")
    errors, docs = [], []
    controller.failed.connect(errors.append)
    controller.document_ready.connect(docs.append)
    controller.start(tmp_path / "unused.step")
    (controller.directory / "progress.ndjson").write_text("broken-record\n")
    controller._poll_progress()
    assert not controller.busy and errors and not docs
