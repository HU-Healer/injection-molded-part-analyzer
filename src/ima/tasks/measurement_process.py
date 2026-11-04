"""One cancellable, persistent exact-CAD process per imported document.

The file channel also works with a windowed frozen EXE whose stdio is None.
Only a private cache manifest and validated request/result data cross it.
"""
from dataclasses import asdict
import json
from pathlib import Path
import sys
import tempfile
import uuid

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal


class MeasurementProcess(QObject):
    succeeded = Signal(str, object)
    failed = Signal(str, str)
    ready_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        self.process.readyReadStandardOutput.connect(lambda: self.process.readAllStandardOutput())
        self.process.readyReadStandardError.connect(lambda: self.process.readAllStandardError())
        self.poll = QTimer(self)
        self.poll.setInterval(25)
        self.poll.timeout.connect(self._read_events)
        self.manifest = None
        self._folder = None
        self._pending = None
        self._sent = False
        self.is_ready = False
        self._stopping = False
        self._offset = 0
        self._buffer = b''
        self.last_error = None

    @property
    def busy(self):
        return self._pending is not None

    def start(self, manifest):
        self.stop()
        self.manifest = Path(manifest).resolve()
        self.last_error = None
        self._folder = tempfile.TemporaryDirectory(prefix='compute-', dir=self.manifest.parent.parent,
                                                   ignore_cleanup_errors=True)
        self.directory = Path(self._folder.name)
        (self.directory / 'requests').mkdir()
        self.job_id = uuid.uuid4().hex
        self._offset, self._buffer = 0, b''
        init = self.directory / 'init.json'
        init.write_text(json.dumps({'job_id': self.job_id, 'manifest_path': str(self.manifest)},
                                   ensure_ascii=False), encoding='utf-8')
        environment = QProcessEnvironment.systemEnvironment()
        if getattr(sys, 'frozen', False):
            arguments = ['--measurement-server', str(init)]
        else:
            root = str(Path(__file__).resolve().parents[2])
            environment.insert('PYTHONPATH', root)
            arguments = ['-m', 'ima', '--measurement-server', str(init)]
        self.process.setProcessEnvironment(environment)
        self.process.setProgram(sys.executable)
        self.process.setArguments(arguments)
        self.process.start()
        self.poll.start()

    def request(self, tool, reference, picks):
        if self.busy:
            raise RuntimeError('请先取消或等待当前精确计算')
        if self.manifest is None:
            raise RuntimeError('精确计算缺少已校验的几何上下文')
        if self.process.state() == QProcess.NotRunning:
            self.start(self.manifest)
        request_id = uuid.uuid4().hex
        self._pending = {'job_id': self.job_id, 'request_id': request_id, 'tool': tool,
                         'reference': reference, 'picks': [asdict(pick) for pick in picks]}
        self._sent = False
        if self.is_ready:
            self._send()
        self.poll.start()
        return request_id

    def _send(self):
        if self._pending is None or self._sent:
            return
        request_id = self._pending['request_id']
        temporary = self.directory / 'requests' / (request_id + '.tmp')
        temporary.write_text(json.dumps(self._pending, ensure_ascii=False, allow_nan=False), encoding='utf-8')
        temporary.replace(temporary.with_suffix('.json'))
        self._sent = True

    def _read_events(self):
        if self._folder is None:
            return
        path = self.directory / 'events.ndjson'
        try:
            if not path.exists():
                return
            with path.open('rb') as stream:
                stream.seek(self._offset)
                block = stream.read(4 * 1024 * 1024)
                self._offset += len(block)
            self._buffer += block
            while b'\n' in self._buffer:
                line, self._buffer = self._buffer.split(b'\n', 1)
                event = json.loads(line)
                if event.get('job_id') != self.job_id:
                    raise ValueError('后台精确计算作业引用不一致')
                if event['type'] == 'ready':
                    self.is_ready = True
                    self.ready_changed.emit(True)
                    self._send()
                elif event['type'] in {'result', 'error'}:
                    request_id = event.get('request_id')
                    if self._pending is None or request_id != self._pending['request_id']:
                        if event['type'] == 'error' and not request_id:
                            self.last_error = event.get('message', event.get('error', '精确计算上下文准备失败'))
                        continue
                    self._pending = None
                    if event['type'] == 'result':
                        self.succeeded.emit(request_id, event['choices'])
                    else:
                        self.failed.emit(request_id, event.get('message', event.get('error', '精确计算失败')))
        except (OSError, ValueError, TypeError, KeyError) as error:
            self._fail_pending('后台精确计算协议错误：' + str(error))
            self.stop()

    def _fail_pending(self, error):
        self.last_error = error
        pending, self._pending = self._pending, None
        if pending is not None:
            self.failed.emit(pending['request_id'], error)

    def _finished(self, code, status):
        if self._stopping:
            return
        self._read_events()
        self.is_ready = False
        self.ready_changed.emit(False)
        self.poll.stop()
        self._fail_pending(self.last_error or f'后台精确计算进程结束（{code}），请重试')

    def _process_error(self, error):
        if not self._stopping:
            self._fail_pending('无法启动后台精确计算：' + self.process.errorString())

    def cancel(self):
        if self.busy:
            self.stop()

    def stop(self):
        self._pending = None
        self.poll.stop()
        self._stopping = True
        try:
            if self.process.state() != QProcess.NotRunning:
                self.process.kill()
                self.process.waitForFinished(1000)
            self.is_ready = False
            if self._folder is not None:
                self._folder.cleanup()
                self._folder = None
        finally:
            self._stopping = False
