"""Real process isolation, exact geometry, request cancellation and Qt heartbeat."""
from PySide6.QtCore import QEventLoop, QTimer

from ima.application.service import ApplicationService
from ima.cad.import_cache import prepare_display_cache
from ima.cad.selection import GeometryPick
from tests.cad_fixtures import plate, write_step
from tests.view_cad_fixtures import plane_face


def fixture(tmp_path):
    document = ApplicationService().import_step(write_step(plate(), tmp_path / 'synthetic.step'))
    manifest = prepare_display_cache(document, tmp_path / 'geometry')
    body = document.project.bodies[0]
    geometry = document.geometries[body.id]
    picks = [GeometryPick(body.id, 'face', plane_face(geometry, 2, z), (5., 5., z)) for z in (0., 2.)]
    return manifest, picks


def wait_signal(signal, start, *, timeout=15000):
    loop, values = QEventLoop(), []
    def receive(*args):
        values.append(args)
        loop.quit()
    signal.connect(receive)
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(timeout)
    try:
        start()
        if not values:
            loop.exec()
        assert values, 'Worker signal did not arrive before watchdog'
        return values[0]
    finally:
        timer.stop()
        signal.disconnect(receive)


def test_background_solver_keeps_qt_ticking_and_returns_original_references(qt_app, tmp_path):
    from ima.tasks.measurement_process import MeasurementProcess
    from ima.cad.measurement_protocol import decode_choices
    manifest, picks = fixture(tmp_path)
    worker = MeasurementProcess()
    ticks = []
    heartbeat = QTimer()
    heartbeat.setInterval(20)
    heartbeat.timeout.connect(lambda: ticks.append(1))
    heartbeat.start()
    try:
        worker.start(manifest)
        request, payload = wait_signal(worker.succeeded, lambda: worker.request('face_face', 'finite', picks))
        results = decode_choices(payload, expected_picks=picks)
        assert results[0].results[0].value == 2
        assert results[0].results[0].picks == tuple(picks)
        assert ticks and not worker.busy and request
    finally:
        heartbeat.stop()
        worker.stop()


def test_cancel_discards_pending_result_and_allows_clean_restart(qt_app, tmp_path):
    from ima.tasks.measurement_process import MeasurementProcess
    manifest, picks = fixture(tmp_path)
    worker = MeasurementProcess()
    received = []
    worker.succeeded.connect(lambda *value: received.append(value))
    try:
        worker.start(manifest)
        old = worker.request('face_face', 'finite', picks)
        worker.cancel()
        assert not worker.busy
        new, payload = wait_signal(worker.succeeded, lambda: worker.request('face_face', 'finite', picks))
        assert new != old and len(received) == 1 and payload
    finally:
        worker.stop()


def test_parent_exit_reaps_the_persistent_measurement_context(qt_app, tmp_path):
    import ctypes
    import json
    import os
    from pathlib import Path
    import subprocess
    import sys
    import time
    import pytest
    if os.name != 'nt':
        pytest.skip('Windows owned-process lifecycle')
    manifest, _ = fixture(tmp_path)
    marker = tmp_path / 'measurement-child.json'
    script = '''
import json,sys
from pathlib import Path
from PySide6.QtCore import QCoreApplication,QTimer
from ima.tasks.measurement_process import MeasurementProcess
app=QCoreApplication([])
worker=MeasurementProcess()
def ready(value):
    if value:
        process=worker.process
        pid=process.pid if hasattr(process,'pid') else process.processId()
        marker=Path(sys.argv[2])
        pending=marker.with_suffix('.tmp')
        pending.write_text(json.dumps({'pid':pid}))
        pending.replace(marker)
worker.ready_changed.connect(ready)
worker.start(sys.argv[1])
QTimer.singleShot(15000,app.quit)
app.exec()
worker.stop()
'''
    environment = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
    parent = subprocess.Popen([sys.executable, '-c', script, str(manifest), str(marker)],
                              env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    kernel.WaitForSingleObject.restype = ctypes.c_ulong
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = None
    try:
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(.01)
        assert marker.exists(), 'Measurement context never became ready'
        handle = kernel.OpenProcess(0x00100001, False, json.loads(marker.read_text())['pid'])
        assert handle
        parent.terminate()
        parent.wait(timeout=3)
        assert kernel.WaitForSingleObject(handle, 3000) == 0
    finally:
        if parent.poll() is None:
            parent.terminate()
            parent.wait(timeout=3)
        if handle:
            if kernel.WaitForSingleObject(handle, 0) != 0:
                kernel.TerminateProcess(handle, 1)
                kernel.WaitForSingleObject(handle, 3000)
            kernel.CloseHandle(handle)
