"""QProcess native import + short cache decoder + GUI acceptance boundary."""
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import time
import uuid
from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QStandardPaths, QTimer, Signal
from ima.cad.import_progress import ImportProgress
from ima.cad.import_cache import load_display_cache
from ima.tasks.runner import TaskRunner


class ImportController(QObject):
    progress = Signal(object)
    document_ready = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    busy_changed = Signal(bool)

    def __init__(self, parent=None, cache_root=None, prepare_measurements=False):
        super().__init__(parent)
        location = cache_root or QStandardPaths.writableLocation(QStandardPaths.CacheLocation)
        if not location:
            location = Path(tempfile.gettempdir()) / "Healer-InjectionPartAnalyzer"
        self.cache_root = Path(location) / "import-jobs"
        self.cache_root.mkdir(parents=True, exist_ok=True)
        from threading import Thread
        from ima.storage.cache_policy import maintain_cache
        Thread(target=maintain_cache, args=(self.cache_root.parent,),
               name='ima-cache-maintenance', daemon=True).start()
        self._owned = None
        self._starting = None
        self._launcher = ThreadPoolExecutor(max_workers=1, thread_name_prefix='ima-import-launch')
        self._launch_timer = QTimer(self, singleShot=True, interval=20)
        self._launch_timer.timeout.connect(self._launch)
        self._watch = QTimer(self, interval=30)
        self._watch.timeout.connect(self._check_exit)
        self.process = QProcess(self)
        self.process.finished.connect(self._process_finished)
        self.process.errorOccurred.connect(self._process_error)
        self.process.readyReadStandardOutput.connect(lambda: self.process.readAllStandardOutput())
        self.process.readyReadStandardError.connect(lambda: self.process.readAllStandardError())
        self.loader = TaskRunner(self)
        self.loader.progress.connect(self._emit_progress)
        self.loader.succeeded.connect(self._cache_loaded)
        self.loader.failed.connect(self._cache_failed)
        self.loader.cancelled.connect(lambda: None)
        self.loader.busy_changed.connect(self._loader_busy)
        self.poll = QTimer(self)
        self.poll.setInterval(40)
        self.poll.timeout.connect(self._poll_progress)
        self.busy = False
        self._scratch = None
        self._cancel = False
        self._error = None
        self._ready = False
        self._document = None
        self.events = []
        self.started = 0.0
        self.cleanup_warning = None
        self.prepare_measurements = prepare_measurements
        self._pending_measurements = None

    def start(self, source, *, reuse_cache=None, preview=False):
        if self.busy or self.loader.busy or self._running():
            raise RuntimeError("上一次导入尚未结束")
        self.busy = True
        self._cancel = False
        self._error = None
        self._ready = False
        self._document = None
        self.events = []
        self.started = time.perf_counter()
        self.cleanup_warning = None
        self.busy_changed.emit(True)
        try:
            self._reuse_cache = reuse_cache
            self._preview = preview and Path(source).suffix.lower() in (".step", ".stp")
            self._prepare_request(source)
        except (OSError, ValueError) as error:
            self.fail(f"无法准备导入任务：{error}")

    def _prepare_request(self, source):
        self._scratch = tempfile.TemporaryDirectory(prefix="job-", dir=self.cache_root, ignore_cleanup_errors=True)
        self.directory = Path(self._scratch.name)
        from ima.storage.cache_policy import mark_job
        mark_job(self.directory)
        self.job_id = uuid.uuid4().hex
        self._offset = 0
        self._pending = b""
        request = {"job_id": self.job_id, "kind": "project" if str(source).lower().endswith(".ima-project") else "step", "source": str(Path(source).resolve()), "source_cache": str(self.cache_root.parent / "sources")}
        request['preview'] = self._preview
        if request['kind'] == 'step' and self._reuse_cache is not None:
            request['reuse_cache'] = self._reuse_cache
        path = self.directory / "request.json"
        path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        self._emit_progress(ImportProgress("read", 0, "开始导入：检查文件与启动解析"))
        if getattr(sys, "frozen", False):
            arguments = ["--import-worker", str(path)]
        else:
            arguments = ["-m", "ima", "--import-worker", str(path)]
            environment = QProcessEnvironment.systemEnvironment()
            source_root = str(Path(__file__).resolve().parents[2])
            environment.insert("PYTHONPATH", source_root + os.pathsep + environment.value("PYTHONPATH"))
            self.process.setProcessEnvironment(environment)
        if os.name == 'nt':
            arguments.extend(['--parent-pid', str(os.getpid())])
        self.process.setProgram(sys.executable)
        self.process.setArguments(arguments)
        self.poll.start()
        # Return to Qt so the progress panel can paint before process startup.
        self._launch_timer.start()

    def _launch(self):
        if self._cancel:
            self._finish_cancelled()
        elif self.busy:
            if os.name != 'nt':
                self.process.start()
                return
            from ima.cad.bounds_process import _OwnedProcess
            cwd = None if getattr(sys, 'frozen', False) else str(Path(__file__).resolve().parents[2])
            # Windows may spend seconds in CreateProcess. Only immutable input
            # crosses threads. QProcess and all timers stay on their Qt owner.
            command = [sys.executable, *self.process.arguments()]
            self._starting = self._launcher.submit(_OwnedProcess, command, cwd=cwd)
            self._watch.start()

    def _collect_launch(self):
        future, self._starting = self._starting, None
        try:
            self._owned = future.result()
        except Exception as exc:
            self._watch.stop()
            if self._cancel or self._error:
                self._process_finished(1, None)
            elif isinstance(exc, OSError):
                logging.getLogger(__name__).warning('导入进程无法绑定 Job，改用 QProcess：%s', exc)
                self.process.start()
            else:
                self.fail(f'无法创建导入进程：{exc}')
            return
        if self._cancel or self._error:
            self._finish_owned(1)

    def _running(self):
        return self._starting is not None or self._owned is not None or self.process.state() != QProcess.NotRunning

    def _check_exit(self):
        if self._starting is not None:
            if self._starting.done():
                self._collect_launch()
            return
        if self._owned is None:
            return
        try:
            code = self._owned.poll()
        except OSError as exc:
            self._error = f'无法读取导入进程状态：{exc}'
            code = 1
        if code is not None:
            self._finish_owned(code)

    def _finish_owned(self, code):
        self._watch.stop()
        child, self._owned = self._owned, None
        child.close()
        self._process_finished(code, None)

    def _kill(self):
        if self._starting is not None:
            # Defer cleanup until we can close the newly returned job.
            self._starting.cancel()
        elif self._owned is not None:
            self._finish_owned(1)
        else:
            self.process.kill()

    def shutdown(self):
        self._launch_timer.stop()
        self._cancel = True
        self.loader.shutdown()
        self.poll.stop()
        self._watch.stop()
        self._launcher.shutdown(wait=True, cancel_futures=True)
        if self._starting is not None:
            future, self._starting = self._starting, None
            if not future.cancelled() and future.exception() is None:
                future.result().close()
        if self._owned is not None:
            self._owned.close()
            self._owned = None
        if self.process.state() != QProcess.NotRunning:
            self.process.kill()
            self.process.waitForFinished(3000)

    def _emit_progress(self, event):
        if not self.busy or self._cancel:
            return
        if not 0 <= event.percent <= 99 or self.events and event.percent < self.events[-1].percent:
            return
        self.events.append(event)
        self.progress.emit(event)

    def report_display(self, event):
        self._emit_progress(event)

    def _poll_progress(self):
        if not self.busy or self._cancel or self._error:
            return
        try:
            self._read_progress()
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            self._error = f"导入进度读取失败：{error}"
            self.poll.stop()
            if self._running():
                self._kill()
            else:
                self.fail(self._error)

    def _read_progress(self):
        path = self.directory / "progress.ndjson"
        if not path.exists():
            return
        with path.open("rb") as stream:
            stream.seek(self._offset)
            block = stream.read(1024 * 1024)
            self._offset += len(block)
        self._pending += block
        while b"\n" in self._pending:
            line, self._pending = self._pending.split(b"\n", 1)
            if self._cancel:
                return
            record = json.loads(line)
            if record.get("job_id") != self.job_id:
                continue
            if record["type"] == "progress":
                self._emit_progress(ImportProgress(**record["event"]))
            elif record["type"] == "ready":
                self._ready = True
            elif record["type"] == "error":
                self._error = record["message"]

    def _process_finished(self, code, status):
        self._poll_progress()
        if self._cancel:
            self._finish_cancelled()
        elif self._error or code != 0 or not self._ready:
            self.fail(self._error or f"导入进程未完成（退出码 {code}）")
        else:
            self.poll.stop()
            if self.prepare_measurements:
                from ima.tasks.measurement_process import MeasurementProcess
                self._pending_measurements = MeasurementProcess(self)
                # The first exact measurement starts its worker via request().
                # Browsing a STEP file only needs the display cache.
                self._pending_measurements.manifest = self.directory / 'geometry' / 'manifest.json'
            self.loader.start(lambda cancel, progress: load_display_cache(self.directory / "geometry" / "manifest.json", cancel=cancel, progress=progress, preview=self._preview))

    def _process_error(self, error):
        if error == QProcess.FailedToStart:
            self.fail("无法启动独立导入进程：" + self.process.errorString())

    def _cache_loaded(self, document):
        from ima.storage.cache_policy import pin_source
        try:
            pin_source(document.project, self.cache_root.parent/'sources')
        except OSError as exc:
            self._cache_failed(f'无法保护当前项目源文件：{exc}')
            return
        if self.prepare_measurements:
            if document.preview_only:
                self._pending_measurements.preview_digest = document._runtime_manifest_sha256
            document._runtime_cache_owner, self._scratch = self._scratch, None
            document._runtime_measurement_process, self._pending_measurements = self._pending_measurements, None
        self._document = document

    def _cache_failed(self, message):
        self._error = message

    def _loader_busy(self, busy):
        if busy or not self.busy:
            return
        if self._cancel:
            self._finish_cancelled()
        elif self._error:
            self.fail(self._error)
        else:
            self.document_ready.emit(self._document)

    def cancel(self):
        if not self.busy:
            return
        self._cancel = True
        self.loader.cancel()
        if self._running():
            self._kill()
        elif not self.loader.busy:
            self._finish_cancelled()

    def complete(self):
        if not self.busy or self._cancel:
            return
        event = ImportProgress("ready", 100, "模型已显示，对象树与交互已就绪")
        self._release(accepted=True)
        self.events.append(event)
        self.progress.emit(event)

    def fail(self, message):
        if not self.busy:
            return
        self._release()
        self.failed.emit(message)

    def _finish_cancelled(self):
        if not self.busy:
            return
        self._release()
        self.cancelled.emit()

    def _release(self, accepted=False):
        self._launch_timer.stop()
        self.poll.stop()
        self.busy = False
        document, self._document = self._document, None
        if self._pending_measurements is not None:
            self._pending_measurements.stop()
            self._pending_measurements.deleteLater()
            self._pending_measurements = None
        if not accepted and document is not None:
            context = getattr(document, '_runtime_measurement_process', None)
            if context is not None:
                context.stop()
        if self._scratch:
            try:
                self._scratch.cleanup()
            except OSError as error:
                # A temporary-file cleanup problem must not undo an already
                # usable model or leave the controls permanently busy.
                self.cleanup_warning = str(error)
            self._scratch = None
        self.busy_changed.emit(False)
