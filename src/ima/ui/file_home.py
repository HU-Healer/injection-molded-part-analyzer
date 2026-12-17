"""File selection remains usable before loading the native CAD modules."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import QMainWindow, QWidget, QFileDialog, QMessageBox
from ima.ui.preview_start import PreviewStart, dropped_model
from ima.ui.theme import STYLE
from ima import __version__


class FileHome(QMainWindow):
    def __init__(self, verification=None):
        super().__init__()
        self.setWindowTitle(f'注塑零件分析工具 {__version__} 预览版')
        self.setStyleSheet(STYLE)
        self.setMinimumSize(600, 300)
        area = self.screen().availableGeometry()
        self.resize(min(1480, area.width()-16), min(940, area.height()-48))
        self.viewport = QWidget()
        self.setCentralWidget(self.viewport)
        self.start_page = PreviewStart(self)
        self.setAcceptDrops(True)
        self.shortcut = QShortcut(QKeySequence.Open, self)
        self.shortcut.activated.connect(self.import_dialog)
        self.workbench = None
        self.verification = verification

    def import_dialog(self):
        self.load_path(QFileDialog.getOpenFileName(self, '打开 STEP', '', 'STEP 模型 (*.step *.stp)')[0])

    def open_dialog(self):
        self.load_path(QFileDialog.getOpenFileName(self, '打开项目', '', '分析项目 (*.ima-project)')[0])

    def dragEnterEvent(self, event):
        if dropped_model(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def dropEvent(self, event):
        path = dropped_model(event.mimeData())
        if path:
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self.load_path(path)

    def show_error(self, message):
        QMessageBox.warning(self, '打开失败', message)

    def load_path(self, path):
        if path and self.isEnabled():
            self.setEnabled(False)
            self.statusBar().showMessage('正在准备三维工作台…')
            self.setCursor(Qt.WaitCursor)
            QTimer.singleShot(0, lambda: self.open_workbench(path))

    def open_workbench(self, path):
        if not self.isVisible():
            return
        try:
            from ima.ui.main_window import MainWindow
            self.workbench = MainWindow(automated=bool(self.verification))
            self.workbench.restoreGeometry(self.saveGeometry())
            self.workbench.show()
            if self.verification:
                self.verification(self.workbench)
            else:
                self.workbench.load_path(path)
            self.hide()
        except Exception as error:
            self.setEnabled(True)
            self.unsetCursor()
            self.statusBar().clearMessage()
            self.show_error(str(error))
