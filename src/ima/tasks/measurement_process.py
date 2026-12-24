"""One cancellable, persistent exact-CAD process per imported document.

The file channel also works with a windowed frozen EXE whose stdio is None.
Only a private cache manifest and validated request/result data cross it.
"""
from dataclasses import asdict
import json
import logging
import subprocess
import os
from pathlib import Path
import sys
import tempfile
import uuid

from PySide6.QtCore import QObject, QTimer, Signal
from ima.cad.bounds_process import _OwnedProcess


class _UnownedProcess:
    """No Job available. Reap on explicit stop; the worker watches GUI exit."""
    def __init__(self, command, cwd):
        self.child = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.pid = self.child.pid

    def poll(self):
        return self.child.poll()

    def close(self):
        if self.child.poll() is None:
            self.child.kill()
        self.child.wait()


class MeasurementProcess(QObject):
    succeeded = Signal(str, object)
    failed = Signal(str, str)
    ready_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = None
        self.poll = QTimer(self)
        self.poll.setInterval(25)
        self.poll.timeout.connect(self._read_events)
        self._ima_parent_epochs: tuple | None = None
        self._ima_parent_source: tuple | None = None
        self.manifest = None
        self.preview_digest = None
        self.source_digest = None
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
        from ima.storage.cache_policy import mark_job
        mark_job(self.directory)
        (self.directory / 'requests').mkdir()
        self.job_id = uuid.uuid4().hex
        self._offset, self._buffer = 0, b''
        init = self.directory / 'init.json'
        init.write_text(json.dumps({'job_id': self.job_id, 'manifest_path': str(self.manifest),
                                    'preview_digest': self.preview_digest,
                                    'source_digest': self.source_digest},
                                   ensure_ascii=False), encoding='utf-8')
        if getattr(sys, 'frozen', False):
            arguments = ['--measurement-server', str(init)]
            cwd = None
        else:
            cwd = str(Path(__file__).resolve().parents[2])
            arguments = ['-m', 'ima', '--measurement-server', str(init)]
        arguments.extend(["--parent-pid", str(os.getpid())])
        try:
            # Creation-time JobObject ownership also reaps a warm idle server
            # if the GUI crashes; the child never inherits the job handle.
            self.process = _OwnedProcess([sys.executable, *arguments], cwd=cwd)
        except OSError as error:
            logging.getLogger(__name__).warning('测量进程无法绑定 Job，改用普通子进程：%s', error)
            try:
                self.process = _UnownedProcess([sys.executable, *arguments], cwd)
            except OSError as fallback_error:
                self.stop()
                self.last_error = '无法启动精确计算进程：' + str(fallback_error)
                return False
        self.poll.start()
        return True

    def request(self, tool, reference, picks):
        if self.busy:
            raise RuntimeError('请先取消或等待当前精确计算')
        if self.manifest is None:
            raise RuntimeError('精确计算缺少已校验的几何上下文')
        if self.process is None or self.process.poll() is not None:
            if not self.start(self.manifest):
                raise RuntimeError(self.last_error)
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
            if path.exists():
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
            if self.process is not None:
                code = self.process.poll()
                if code is not None:
                    self._finished(code)
                elif self.is_ready and not self.busy:
                    # A new request restarts polling and checks for worker exit.
                    self.poll.stop()
        except (OSError, ValueError, TypeError, KeyError) as error:
            self._fail_pending('后台精确计算协议错误：' + str(error))
            self.stop()

    def _fail_pending(self, error):
        self.last_error = error
        pending, self._pending = self._pending, None
        if pending is not None:
            self.failed.emit(pending['request_id'], error)

    def _finished(self, code):
        if self._stopping:
            return
        self.is_ready = False
        self.ready_changed.emit(False)
        self.poll.stop()
        self._fail_pending(self.last_error or f'后台精确计算进程结束（{code}），请重试')
        process, self.process = self.process, None
        if process is not None:
            process.close()

    def cancel(self):
        if self.busy:
            self.stop()

    def stop(self):
        self._pending = None
        self.poll.stop()
        self._stopping = True
        try:
            process, self.process = self.process, None
            if process is not None:
                process.close()
            self.is_ready = False
            if self._folder is not None:
                self._folder.cleanup()
                self._folder = None
        finally:
            self._stopping = False
