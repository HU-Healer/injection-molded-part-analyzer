import time
from PySide6.QtCore import QEventLoop, QTimer
from ima.tasks.runner import TaskRunner


def test_cooperative_cancel_discards_pending_result_and_releases_thread(qt_app):
    runner = TaskRunner()
    success, cancelled = [], []
    runner.succeeded.connect(success.append)
    runner.cancelled.connect(lambda: cancelled.append(True))
    def operation(stop, progress):
        deadline = time.monotonic() + 1
        while not stop() and time.monotonic() < deadline:
            time.sleep(0.005)
        return "must not publish after cancellation"
    loop = QEventLoop()
    runner.busy_changed.connect(lambda busy: loop.quit() if not busy else None)
    runner.start(operation)
    QTimer.singleShot(10, runner.cancel)
    QTimer.singleShot(2000, loop.quit)
    loop.exec()
    assert not runner.busy
    assert cancelled == [True]
    assert success == []
