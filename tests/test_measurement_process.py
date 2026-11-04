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
