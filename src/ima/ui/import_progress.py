"""Visible real-stage progress; timer updates elapsed time only."""
from pathlib import Path
from PySide6.QtCore import QElapsedTimer, QTimer, Signal
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QLabel, QProgressBar, QPushButton


class ImportProgressPanel(QWidget):
    cancel_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("importProgress")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 10)
        row = QHBoxLayout()
        self.filename = QLabel()
        self.filename.setWordWrap(True)
        row.addWidget(self.filename, 1)
        self.elapsed = QLabel("0.0 s")
        row.addWidget(self.elapsed)
        self.cancel_button = QPushButton("取消导入")
        self.cancel_button.clicked.connect(self.cancel_requested)
        row.addWidget(self.cancel_button)
        layout.addLayout(row)
        self.stage = QLabel()
        self.stage.setWordWrap(True)
        layout.addWidget(self.stage)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setFormat("总体阶段 %p%")
        layout.addWidget(self.bar)
        note = QLabel("百分比表示流程阶段；原生步骤期间数值保持，耗时持续更新。")
        note.setObjectName("muted")
        layout.addWidget(note)
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._tick)
        self.hide()

    def start(self, source):
        self.filename.setText("正在导入：" + Path(source).name)
        self.filename.setToolTip(str(source))
        self.bar.setValue(0)
        self.stage.setText("开始导入：检查文件与启动解析")
        self.cancel_button.show()
        self.cancel_button.setEnabled(True)
        self.clock.start()
        self.timer.start()
        self._tick()
        self.show()

    def update_progress(self, event):
        self.bar.setValue(event.percent)
        suffix = f"（{event.current}/{event.total}）" if event.total else ""
        self.stage.setText(event.message + suffix)
        if event.percent == 100:
            self.finish()

    def finish(self, message=None):
        self._tick()
        self.timer.stop()
        self.cancel_button.hide()
        if message:
            self.stage.setText(message)

    def _tick(self):
        if self.clock.isValid():
            self.elapsed.setText(f"耗时 {self.clock.elapsed() / 1000:.1f} s")
