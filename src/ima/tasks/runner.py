from threading import Event
import traceback
from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot

from ima.geometry.thickness import AnalysisCancelled


class Worker(QObject):
    succeeded = Signal(object)
    failed = Signal(str)
    progress = Signal(object)
    cancelled = Signal()
    finished = Signal()

    def __init__(self, operation, stop):
        super().__init__()
        self.operation = operation
        self.stop = stop

    @Slot()
    def run(self):
        try:
            result = self.operation(self.stop.is_set, self.progress.emit)
            if self.stop.is_set():
                self.cancelled.emit()
            else:
                self.succeeded.emit(result)
        except AnalysisCancelled:
            self.cancelled.emit()
        except Exception as error:
            self.failed.emit(f"{type(error).__name__}：{error}")
        finally:
            self.finished.emit()


class TaskRunner(QObject):
    busy_changed = Signal(bool)
    progress = Signal(object)
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.thread = None
        self.worker = None
        self.stop = Event()

    @property
    def busy(self):
        return self.thread is not None

    def start(self, operation):
        if self.busy:
            raise RuntimeError("已有任务正在执行")
        self.stop.clear()
        self.thread = QThread(self)
        self.worker = Worker(operation, self.stop)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.succeeded.connect(self.succeeded)
        self.worker.failed.connect(self.failed)
        self.worker.cancelled.connect(self.cancelled)
        self.worker.progress.connect(self.progress)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self._finished)
        self.busy_changed.emit(True)
        self.thread.start()

    def cancel(self):
        self.stop.set()

    @Slot()
    def _finished(self):
        thread = self.thread
        # QThread.finished precedes thread-local cleanup in the CAD worker.
        # Keep its owner alive until the native thread has actually returned.
        if not thread.wait(0):
            QTimer.singleShot(5, self._finished)
            return
        self.thread = None
        self.worker = None
        thread.deleteLater()
        self.busy_changed.emit(False)
