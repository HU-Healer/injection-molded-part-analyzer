"""Keep the native CAD surface initialized underneath the empty state."""
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QStandardPaths
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout, QHBoxLayout

from ima.ui.view_tools.icons import tool_icon


def dropped_model(mime):
    urls = mime.urls()
    if len(urls) != 1 or not urls[0].isLocalFile():
        return None
    path = Path(urls[0].toLocalFile())
    if path.suffix.lower() in {'.step', '.stp', '.ima-project'} and path.is_file():
        return path
    return None


class PreviewStart(QFrame):
    def __init__(self, window):
        super().__init__(window.viewport)
        self.host = window
        self.setAttribute(Qt.WA_NativeWindow)
        self.setObjectName('previewStart')
        self.setStyleSheet("""
            QFrame#previewStart { background:#f4f7fa; }
            QLabel#startTitle { font-size:22px; font-weight:600; }
            QPushButton { padding:8px 18px; }
            QPushButton#sample { border:0; color:#0067c0; background:transparent; }
            QPushButton#sample:hover { text-decoration:underline; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addStretch()
        self.symbol = QLabel()
        self.symbol.setPixmap(tool_icon('iso').pixmap(48, 48))
        layout.addWidget(self.symbol, 0, Qt.AlignCenter)
        title = QLabel("将 STEP 文件拖到这里")
        title.setObjectName('startTitle')
        layout.addWidget(title, 0, Qt.AlignCenter)
        row = QHBoxLayout()
        row.addStretch()
        self.open_step = QPushButton('打开 STEP')
        self.open_step.setObjectName('primary')
        self.open_step.clicked.connect(window.import_dialog)
        self.open_project = QPushButton('打开项目')
        self.open_project.clicked.connect(window.open_dialog)
        row.addWidget(self.open_step)
        row.addWidget(self.open_project)
        row.addStretch()
        layout.addLayout(row)
        self.example = QPushButton('查看示例壳体')
        self.example.setObjectName('sample')
        self.example.setToolTip('合成教学样件，含两条加强筋和四个螺丝柱')
        self.example.clicked.connect(self.open_example)
        layout.addWidget(self.example, 0, Qt.AlignCenter)
        layout.addStretch()
        window.viewport.installEventFilter(self)
        self.setGeometry(window.viewport.rect())

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            self.setGeometry(obj.rect())
            self.symbol.setVisible(obj.height() >= 240)
        return False

    def open_example(self):
        from ima.examples import create_demo
        cache = Path(QStandardPaths.writableLocation(QStandardPaths.CacheLocation))
        try:
            path = create_demo(cache / 'sources' / 'sample-shell.step', shell_only=True)
        except Exception as error:
            self.host.show_error(f'无法生成示例壳体：{error}')
            return
        self.host.load_path(path)
