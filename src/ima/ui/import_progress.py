"""A scoped import card; percentages only come from real stage events."""
from pathlib import Path
from PySide6.QtCore import QElapsedTimer, QTimer, Qt, Signal
from PySide6.QtWidgets import QWidget, QFrame, QHBoxLayout, QVBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy


_RUNNING_NOTE = "百分比表示流程阶段；原生步骤期间数值保持，耗时持续更新。"

# The card owns these rules so application-wide progress-bar styles cannot
# flatten its track or change the appearance of unrelated workbench widgets.
_CARD_STYLE = """
QWidget#importProgress { background:transparent; border:0; }
QFrame#importProgressCard {
    background:#f0f5fb; border:1px solid #b8cde1; border-radius:8px;
}
QWidget#importProgress[state="failed"] QFrame#importProgressCard { background:#fff1f2; border-color:#dfacb3; }
QWidget#importProgress[state="cancelled"] QFrame#importProgressCard { background:#f3f5f7; border-color:#c7d0d8; }
QWidget#importProgress[state="succeeded"] QFrame#importProgressCard { background:#eff7f3; border-color:#b7d2c5; }
QWidget#importProgress QLabel { background:transparent; border:0; padding:0; }
QLabel#importProgressTitle { color:#174f7f; font-size:15px; font-weight:600; }
QLabel#importProgressStatus { color:#267cc2; font-size:14px; }
QLabel#importProgressFilename { color:#526f88; font-size:12px; }
QLabel#importProgressStage { color:#173c5c; font-size:13px; }
QLabel#importProgressElapsed, QLabel#importProgressNote { color:#627b90; font-size:12px; }
QWidget#importProgress[state="failed"] QLabel#importProgressTitle,
QWidget#importProgress[state="failed"] QLabel#importProgressStatus,
QWidget#importProgress[state="failed"] QLabel#importProgressStage { color:#a52b3a; }
QWidget#importProgress[state="cancelled"] QLabel#importProgressTitle,
QWidget#importProgress[state="cancelled"] QLabel#importProgressStatus { color:#566b7d; }
QWidget#importProgress[state="succeeded"] QLabel#importProgressTitle,
QWidget#importProgress[state="succeeded"] QLabel#importProgressStatus { color:#267352; }
QProgressBar#importProgressBar {
    min-height:20px; max-height:20px; padding:0; margin:0;
    background:#e0eaf5; border:1px solid #b4c8dc; border-radius:5px;
    color:#082236; font-size:12px; font-weight:600; text-align:center;
}
QProgressBar#importProgressBar::chunk { background:#3f8bd5; border-radius:4px; }
QWidget#importProgress[state="failed"] QProgressBar#importProgressBar {
    background:#f5dfe2; border-color:#dfacb3;
}
QWidget#importProgress[state="failed"] QProgressBar#importProgressBar::chunk { background:#dc727b; }
QWidget#importProgress[state="cancelled"] QProgressBar#importProgressBar {
    background:#e3e9ee; border-color:#bdcbd6;
}
QWidget#importProgress[state="cancelled"] QProgressBar#importProgressBar::chunk { background:#91a7b9; }
QPushButton#importCancelButton {
    background:#ffffff; border:1px solid #afc5da; border-radius:4px;
    color:#245b87; min-height:18px; padding:4px 10px;
}
QPushButton#importCancelButton:hover { background:#e5eff9; border-color:#6f9fc9; }
"""


class ImportProgressPanel(QWidget):
    cancel_requested = Signal()
    presentation_changed = Signal()

    def __init__(self, collapse_delay_ms=800):
        super().__init__()
        self.setObjectName("importProgress")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.setStyleSheet(_CARD_STYLE)
        self.setProperty("state", "idle")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 8)
        outer.setSpacing(0)
        self.card = QFrame()
        self.card.setObjectName("importProgressCard")
        outer.addWidget(self.card)
        self.summary = QWidget()
        self.summary.setStyleSheet('QPushButton { padding:1px 5px; min-height:16px; }')
        summary_layout = QHBoxLayout(self.summary)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        self.summary_text = QLabel()
        summary_layout.addWidget(self.summary_text)
        self.details_button = QPushButton('详情')
        self.details_button.clicked.connect(lambda: self.set_details_expanded(not self.details_expanded))
        summary_layout.addWidget(self.details_button)
        outer.addWidget(self.summary)
        self.summary.hide()
        self.structure = False
        self.details_expanded = True
        self._summary_external = False
        self._collapse_delay_ms = collapse_delay_ms
        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.timeout.connect(self._collapse_success)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(14, 10, 14, 12)
        layout.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.status = QLabel("●")
        self.status.setObjectName("importProgressStatus")
        row.addWidget(self.status)
        self.title = QLabel("正在导入")
        self.title.setObjectName("importProgressTitle")
        row.addWidget(self.title)
        row.addStretch(1)
        self.elapsed = QLabel("0.0 s")
        self.elapsed.setObjectName("importProgressElapsed")
        row.addWidget(self.elapsed)
        self.cancel_button = QPushButton("取消导入")
        self.cancel_button.setObjectName("importCancelButton")
        self.cancel_button.clicked.connect(self.cancel_requested)
        row.addWidget(self.cancel_button)
        layout.addLayout(row)
        self.filename = QLabel()
        self.filename.setObjectName("importProgressFilename")
        self.filename.setTextFormat(Qt.PlainText)
        self.filename.setWordWrap(True)
        layout.addWidget(self.filename)
        self.stage = QLabel()
        self.stage.setObjectName("importProgressStage")
        self.stage.setTextFormat(Qt.PlainText)
        self.stage.setWordWrap(True)
        layout.addWidget(self.stage)
        self.bar = QProgressBar()
        self.bar.setObjectName("importProgressBar")
        self.bar.setRange(0, 100)
        self.bar.setFixedHeight(22)
        self.bar.setFormat("总体阶段 %p%")
        layout.addWidget(self.bar)
        self.note = QLabel(_RUNNING_NOTE)
        self.note.setObjectName("importProgressNote")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._tick)
        self.hide()

    def start(self, source, preparing=False):
        self.structure = False
        self.cancel_button.setText('取消导入')
        self.filename.show()
        self._preparing = preparing
        self._collapse_timer.stop()
        self.summary.hide()
        self.details_expanded = True
        self.card.show()
        self._set_state("running", "正在校验工程几何" if preparing else "正在导入")
        self.filename.setText("文件：" + Path(source).name)
        self.filename.setToolTip(str(source))
        self.bar.setValue(0)
        self.bar.setFormat("总体阶段 %p%")
        self.stage.setText("开始导入：检查文件与启动解析")
        self.note.setText(_RUNNING_NOTE)
        self.cancel_button.show()
        self.cancel_button.setEnabled(True)
        self.clock.start()
        self.timer.start()
        self._tick()
        self.show()

    def start_structure(self):
        self.start('')
        self.structure = True
        self.title.setText('正在检查结构')
        self.filename.hide()
        self.stage.setText('准备零件')
        self.note.setText('核对模型    →    测量壁厚    →    查找筋位和柱位    →    生成建议')
        self.cancel_button.setText('取消检查')
        self.bar.setFormat('结构检查  %p%')

    def update_structure(self, text):
        if not self.structure or self.property('state') != 'running':
            return False
        prefix, _, message = text.partition('] ')
        if prefix.startswith('[') and prefix[1:].isdigit():
            self.bar.setValue(max(self.bar.value(), min(99, int(prefix[1:]))))
            text = message
        self.stage.setText(text)
        return True

    def update_progress(self, event):
        if self.property("state") != "running":
            return
        self.bar.setValue(event.percent)
        suffix = f"（{event.current}/{event.total}）" if event.total else ""
        self.stage.setText(event.message + suffix)
        if event.percent == 100:
            self.finish()

    def finish(self, message=None):
        if self.property("state") != "running":
            return
        self._stop_clock()
        title = "工程几何已就绪" if self._preparing else "导入完成"
        if self.structure:
            title = '结构检查完成'
        self._set_state("succeeded", title)
        self.bar.setValue(100)
        self.bar.setFormat("已完成 · %p%")
        self.note.setText("点击检查建议中的定位，查看对应结构。" if self.structure else "全部导入阶段完成，可继续检查与分析模型。")
        if message:
            self.stage.setText(message)
        self.summary_text.setText(title + ' · ' + self.elapsed.text())
        self._collapse_timer.start(self._collapse_delay_ms)

    def fail(self, message):
        if self.property("state") != "running":
            return
        self._collapse_timer.stop()
        self.set_details_expanded(True)
        self._stop_clock()
        self._set_state("failed", "检查失败" if self.structure else "导入失败")
        self.bar.setFormat("中止于 %p%")
        self.stage.setText("失败原因：" + str(message or "未提供具体原因，请检查文件后重试。"))
        self.note.setText("已停止计时；百分比记录中止阶段，可重新尝试。")

    def cancel(self, message=None):
        if self.property("state") != "running":
            return
        self._collapse_timer.stop()
        self._stop_clock()
        self._set_state("cancelled", "检查已取消" if self.structure else "导入已取消")
        self.bar.setFormat("取消于 %p%")
        self.stage.setText(message or "导入已取消，保留原项目与保存位置")
        self.note.setText("已停止计时；百分比记录取消阶段，可重新尝试。")

    def _stop_clock(self):
        self._tick()
        self.timer.stop()
        self.clock.invalidate()
        self.cancel_button.setEnabled(False)
        self.cancel_button.hide()

    def mount_status_summary(self, status_bar):
        status_bar.addPermanentWidget(self.summary)
        self._summary_external = True
        self.summary.hide()

    def _collapse_success(self):
        if self.property('state') == 'succeeded':
            self.set_details_expanded(False)

    def set_details_expanded(self, expanded):
        self.details_expanded = bool(expanded)
        self.card.setVisible(self.details_expanded)
        terminal = self.property('state') == 'succeeded'
        self.summary.setVisible(terminal)
        self.details_button.setText('收起详情' if expanded else '详情')
        if self._summary_external:
            self.setVisible(self.details_expanded)
        else:
            self.layout().setContentsMargins(0, 8 if expanded else 2, 0, 8 if expanded else 2)
        self.presentation_changed.emit()

    def _set_state(self, state, title):
        self.setProperty("state", state)
        self.title.setText(title)
        for widget in (self, *self.findChildren(QWidget)):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
            widget.update()

    def _tick(self):
        if self.clock.isValid():
            self.elapsed.setText(f"耗时 {self.clock.elapsed() / 1000:.1f} s")
