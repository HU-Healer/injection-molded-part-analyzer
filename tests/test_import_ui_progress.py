import time
from PySide6.QtCore import QEventLoop, QTimer, Qt, QPoint
from PySide6.QtTest import QTest
from tests.cad_fixtures import plate, compound, write_step
from ima.application.service import ApplicationService
from ima.ui.main_window import MainWindow


def wait_import(window, start):
    loop = QEventLoop()
    window.import_finished.connect(lambda doc: loop.quit())
    window.importer.failed.connect(lambda message: loop.quit())
    window.importer.cancelled.connect(loop.quit)
    QTimer.singleShot(15000, loop.quit)
    start()
    if window.importer.busy:
        loop.exec()
    assert not window.importer.busy


def test_visible_real_progress_finishes_only_after_scene_and_controls_work(qt_app, tmp_path):
    window = MainWindow(automated=True, import_cache_root=tmp_path / "jobs")
    window.show()
    QTest.qWait(100)
    source = write_step(plate(), tmp_path / "synthetic-import.step")
    events, ticks, last, staged_picks = [], [], [time.perf_counter()], []
    timer = QTimer()
    def beat():
        now = time.perf_counter()
        ticks.append(now - last[0])
        last[0] = now
    timer.setInterval(20)
    timer.timeout.connect(beat)
    window.importer.progress.connect(events.append)
    def inspect_hidden_selection(event):
        if event.stage == "selection":
            from OCP.gp import gp_Ax1, gp_Pnt, gp_Dir
            selector = window.viewport.context.MainSelector()
            selector.Pick(gp_Ax1(gp_Pnt(10, 5, 20), gp_Dir(0, 0, -1)), window.viewport.view)
            staged_picks.append(selector.NbPicked())
    window.importer.progress.connect(inspect_hidden_selection)
    def start():
        timer.start()
        window.load_path(source)
        assert window.import_progress.isVisible()
        assert window.import_progress.bar.value() == 0
        assert window.document is None
    try:
        wait_import(window, start)
        timer.stop()
        assert events[-1].percent == 100
        assert [e.percent for e in events] == sorted(e.percent for e in events)
        assert window.document is window.viewport.document
        compute = window.document._runtime_measurement_process
        assert compute.process is None and compute.manifest.is_file()
        assert not window.dirty and window.start_page.isHidden()
        assert window.import_button.isEnabled() and window.object_tree.isEnabled()
        assert len(ticks) >= 3
        assert max(ticks) < 0.25
        assert staged_picks == [0]  # Hidden staging must not intercept the old scene.
        body = window.document.project.bodies[0]
        assert window.document.preview_only and not window.document.draft_candidates
        assert not body.face_fingerprints and not body.thickness and not body.features
        assert window.viewport.context.IsDisplayed(window.viewport.actors[body.id])
        assert body.id in window.object_tree.body_items
        window.workspace_combo.setCurrentIndex(1)
        assert window.document.preview_only and not window.importer.busy
        window.workspace_combo.setCurrentIndex(0)
        body.settings.material = {"family": "PP"}
        loop = QEventLoop()
        window.importer.busy_changed.connect(lambda busy: None if busy else loop.quit())
        QTimer.singleShot(15000, loop.quit)
        window.begin_pick("load")
        assert window.importer.busy
        loop.exec()
        assert not window.document.preview_only and window.current_body.face_fingerprints
        assert window.current_body.settings.material == {"family": "PP"}
        x, y = window.viewport.view.Convert(10.0, 5.0, 2.0)
        ratio = window.viewport.devicePixelRatioF()
        QTest.mouseClick(window.viewport, Qt.LeftButton, pos=QPoint(round(x / ratio), round(y / ratio)))
        assert window.picked_faces  # Actual selection-manager registration.
    finally:
        window.dirty = False
        window.close()


def test_cancel_during_staged_display_keeps_old_scene_settings_and_save_path(qt_app, tmp_path):
    service = ApplicationService()
    original = service.import_step(write_step(plate(), tmp_path / "A.step"))
    original.project.bodies[0].settings.material = {"family": "PP"}
    window = MainWindow(automated=True, import_cache_root=tmp_path / "jobs")
    window.set_document(original)
    window.project_path = str(tmp_path / "A.ima-project")
    window.dirty = False
    window.show()
    QTest.qWait(100)
    source = write_step(compound([plate(x=i*30) for i in range(8)]), tmp_path / "B.step")
    events = []
    def progress(event):
        events.append(event)
        if event.percent < 100:
            assert window.document is original
        if event.stage == "display":
            window.cancel_active_task()
    window.importer.progress.connect(progress)
    try:
        wait_import(window, lambda: window.load_path(source))
        assert not any(e.percent == 100 for e in events)
        assert window.document is original and window.viewport.document is original
        assert window.project_path == str(tmp_path / "A.ima-project")
        assert not window.dirty
        assert window.current_body.settings.material == {"family": "PP"}
        assert window.viewport.context.IsDisplayed(window.viewport.actors[window.current_body_id])
    finally:
        window.dirty = False
        window.close()


def test_failed_import_preserves_old_project_and_progress_timer_never_fakes_percent(qt_app, tmp_path):
    from ima.ui.import_progress import ImportProgressPanel
    from ima.cad.import_progress import ImportProgress
    panel = ImportProgressPanel()
    panel.start("synthetic.step")
    panel.update_progress(ImportProgress("transfer", 20, "STEP几何转换"))
    QTest.qWait(120)
    assert panel.bar.value() == 20
    assert panel.clock.elapsed() >= 100
    panel.finish()
    service = ApplicationService()
    old = service.import_step(write_step(plate(), tmp_path / "old.step"))
    window = MainWindow(automated=True, import_cache_root=tmp_path / "jobs")
    window.set_document(old)
    window.project_path = "original.ima-project"
    window.dirty = False
    broken = tmp_path / "broken.step"
    broken.write_text("bad STEP")
    try:
        wait_import(window, lambda: window.load_path(broken))
        assert window.document is old
        assert window.project_path == "original.ima-project"
        assert not window.dirty
        assert window.import_progress.bar.value() < 100
    finally:
        window.dirty = False
        window.close()


def test_cache_failure_stops_at_real_percent_preserves_project_and_allows_retry(qt_app, tmp_path, monkeypatch):
    import ima.tasks.import_controller as controller_module
    old = ApplicationService().import_step(write_step(plate(), tmp_path / "synthetic-old.step"))
    old.project.bodies[0].settings.material = {"family": "PP"}
    window = MainWindow(automated=True, import_cache_root=tmp_path / "jobs")
    window.set_document(old)
    window.project_path = str(tmp_path / "synthetic-old.ima-project")
    window.dirty = False
    window.show()
    QTest.qWait(100)
    source = write_step(plate(x=40), tmp_path / "synthetic-retry.step")
    original_loader = controller_module.load_display_cache
    def damaged_cache(*args, **kwargs):
        raise ValueError("合成缓存面身份校验失败")
    monkeypatch.setattr(controller_module, "load_display_cache", damaged_cache)
    try:
        wait_import(window, lambda: window.load_path(source))
        panel = window.import_progress
        assert panel.property("state") == "failed"
        assert panel.title.text() == "导入失败"
        assert panel.bar.value() == 88 and "中止于" in panel.bar.format()
        assert not panel.timer.isActive() and not panel.clock.isValid()
        assert window.document is old and window.viewport.document is old
        assert window.project_path == str(tmp_path / "synthetic-old.ima-project")
        assert window.current_body.settings.material == {"family": "PP"}
        assert not window.dirty and window.import_button.isEnabled()
        monkeypatch.setattr(controller_module, "load_display_cache", original_loader)
        wait_import(window, lambda: window.load_path(source))
        assert panel.property("state") == "succeeded" and panel.bar.value() == 100
        assert window.document is not old and window.project_path is None
        assert window.viewport.document is window.document
    finally:
        window.dirty = False
        window.close()
