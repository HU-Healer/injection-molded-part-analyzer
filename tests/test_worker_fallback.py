"""Targeted 0.3.24 regressions for workbench shutdown and restricted workers."""
import os
from threading import Event
import time

import pytest

from ima.tasks.runner import TaskRunner


def restricted(*args, **kwargs):
    raise PermissionError('nested job denied')


windows = pytest.mark.skipif(os.name != 'nt', reason='Windows worker containment')


@windows
@pytest.mark.parametrize('project', [False, True])
def test_restricted_import(qt_app, tmp_path, monkeypatch, caplog, project):
    from ima.cad import bounds_process
    from ima.tasks.import_controller import ImportController
    from ima.application.service import ApplicationService
    from ima.storage.project import save_project
    from tests.cad_fixtures import plate, write_step
    from tests.test_import_controller import run_job

    source = write_step(plate(), tmp_path/'part.step')
    if project:
        doc = ApplicationService().import_step(source)
        source = save_project(doc.project, tmp_path/'part.ima-project')
    monkeypatch.setattr(bounds_process, '_OwnedProcess', restricted)
    controller = ImportController(cache_root=tmp_path/'jobs')
    try:
        docs, errors, cancelled, _ = run_job(controller, lambda: controller.start(source))
        assert not errors and not cancelled and docs[0].geometries
        assert 'nested job denied' in caplog.text
        assert controller.process.arguments()[-2:] == ['--parent-pid', str(os.getpid())]
        assert not controller._running()
    finally:
        controller.shutdown()


@windows
def test_restricted_measurement(qt_app, tmp_path, monkeypatch, caplog):
    from ima.tasks import measurement_process as mp
    from ima.cad.measurement_protocol import decode_choices
    from tests.test_measurement_process import fixture, wait_signal

    manifest, picks = fixture(tmp_path)
    monkeypatch.setattr(mp, '_OwnedProcess', restricted)
    worker = mp.MeasurementProcess()
    try:
        assert worker.start(manifest)
        child = worker.process.child
        assert 'nested job denied' in caplog.text
        _, payload = wait_signal(worker.succeeded, lambda: worker.request('face_face', 'finite', picks))
        assert decode_choices(payload, expected_picks=picks)[0].results[0].value == 2
    finally:
        worker.stop()
    assert child.poll() is not None


def test_both_measurement_launches_failed(qt_app, tmp_path, monkeypatch):
    from ima.tasks import measurement_process as mp
    monkeypatch.setattr(mp, '_OwnedProcess', restricted)
    monkeypatch.setattr(mp.subprocess, 'Popen', restricted)
    worker = mp.MeasurementProcess()
    assert not worker.start(tmp_path/'geometry'/'manifest.json')
    assert 'nested job denied' in worker.last_error
    assert worker.process is None and not worker.poll.isActive() and worker._folder is None


def test_shutdown_without_gui_event_pump(qt_app):
    runner = TaskRunner()
    entered, done = Event(), Event()

    def task(cancel, progress):
        entered.set()
        while not cancel():
            time.sleep(.002)
        done.set()

    runner.start(task)
    assert entered.wait(3)
    thread = runner.thread
    runner.shutdown()
    assert done.is_set() and thread.isFinished() and not runner.busy
    qt_app.processEvents()  # late finished signal must be harmless
    runner.shutdown()
    with pytest.raises(RuntimeError):
        runner.start(task)


def test_file_home_direct_exit(qt_app, monkeypatch):
    from ima import __main__ as entry
    from ima.ui import file_home
    from unittest.mock import Mock
    from PySide6.QtWidgets import QApplication

    home = Mock()
    monkeypatch.setattr(file_home, 'FileHome', lambda verify: home)
    monkeypatch.setattr(QApplication, 'exec', lambda self: 0)
    assert entry.main([]) == 0
    home.workbench.shutdown.assert_called_once_with()


@windows
def test_unowned_server_exits_with_gui(qt_app, tmp_path):
    import _winapi
    import subprocess
    import sys
    from pathlib import Path
    from tests.test_measurement_process import fixture

    manifest, _ = fixture(tmp_path)
    ready = tmp_path / 'ready'
    # Exit the real GUI-side interpreter (a venv launcher can have another PID).
    script = """
import os, sys, time
from pathlib import Path
from PySide6.QtCore import QCoreApplication, QTimer
from ima.tasks import measurement_process as mp
def deny(*a, **kw):
    raise PermissionError('restricted')
mp._OwnedProcess = deny
app = QCoreApplication([])
worker = mp.MeasurementProcess()
def started(ok):
    if ok:
        path = Path(sys.argv[2])
        path.with_suffix('.tmp').write_text(f'{os.getpid()} {worker.process.pid}')
        path.with_suffix('.tmp').replace(path)
        deadline = time.monotonic() + 6
        while not path.with_suffix('.exit').exists() and time.monotonic() < deadline:
            time.sleep(.001)
        os._exit(0)
worker.ready_changed.connect(started)
worker.start(sys.argv[1])
QTimer.singleShot(15000, app.quit)
app.exec()
worker.stop()
"""
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(
        [str(Path(__file__).resolve().parents[1]/'src'), str(Path(sys.prefix)/'Lib/site-packages')]))
    with subprocess.Popen([sys._base_executable, '-c', script, str(manifest), str(ready)],
                          creationflags=subprocess.CREATE_NO_WINDOW, env=env) as parent:
        deadline = time.monotonic() + 12
        while not ready.exists() and parent.poll() is None and time.monotonic() < deadline:
            time.sleep(.01)
        assert ready.exists()
        gui, child = [_winapi.OpenProcess(0x100000, False, int(pid))
                      for pid in ready.read_text().split()]
        try:
            ready.with_suffix('.exit').touch()
            assert _winapi.WaitForSingleObject(gui, 3000) == 0
            start = time.perf_counter()
            assert _winapi.WaitForSingleObject(child, 2000) == 0
            print(f'parent signal to worker exit: {(time.perf_counter()-start)*1000:.2f} ms')
        finally:
            _winapi.CloseHandle(gui)
            _winapi.CloseHandle(child)
