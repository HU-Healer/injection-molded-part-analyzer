"""Viewport-only visibility commands. Preserve Tab traversal in forms."""
from PySide6.QtCore import QObject, QEvent, Qt
from PySide6.QtGui import QCursor, QKeySequence
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLabel,
                               QKeySequenceEdit)

DEFAULTS = ('Tab', 'Shift+Tab')


def sequence(event):
    key = event.key()
    if key == Qt.Key_Backtab:
        key = Qt.Key_Tab
    return QKeySequence(event.modifiers().value | key)


class VisibilityKeys(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.w = window
        self.history = []
        from .app_identity import app_settings
        self.settings = app_settings()
        self.keys = [QKeySequence(self.settings.value(name, default))
                     for name, default in zip(('hideKey', 'showKey'), DEFAULTS)]
        window.viewport.setFocusPolicy(Qt.StrongFocus)
        window.viewport.installEventFilter(self)


    def configure(self):
        dialog = QDialog(self.w)
        dialog.setWindowTitle('实体显隐快捷键')
        layout = QFormLayout(dialog)
        layout.addRow(QLabel('在三维视口内使用，按顺序恢复最近隐藏的实体。'))
        fields = []
        for title, key in zip(('隐藏实体', '恢复实体'), self.keys):
            field = QKeySequenceEdit(key)
            field.setMaximumSequenceLength(1)
            field.setFinishingKeyCombinations([])
            layout.addRow(title, field)
            fields.append(field)
        error = QLabel()
        error.setStyleSheet('color:#b63425')
        layout.addRow(error)
        buttons = QDialogButtonBox()
        buttons.addButton('恢复默认', QDialogButtonBox.ResetRole).clicked.connect(
            lambda: [field.setKeySequence(QKeySequence(key)) for field,key in zip(fields, DEFAULTS)])
        buttons.addButton('取消', QDialogButtonBox.RejectRole).clicked.connect(dialog.reject)
        def save():
            keys = [field.keySequence().toString().replace('Backtab','Tab') for field in fields]
            if keys[0] == keys[1] or any(k in ('', 'Esc', 'Ctrl+O', 'Del') for k in keys):
                error.setText('快捷键不能为空、重复或占用 Esc、Ctrl+O、Delete')
                return
            self.keys = [QKeySequence(k) for k in keys]
            for name, key in zip(('hideKey','showKey'), keys):
                self.settings.setValue(name, key)
            self.settings.sync()
            dialog.accept()
        buttons.addButton('保存', QDialogButtonBox.AcceptRole).clicked.connect(save)
        layout.addRow(buttons)
        dialog.exec()

    def eventFilter(self, view, event):
        if event.type() == QEvent.MouseButtonPress:
            view.setFocus(Qt.MouseFocusReason)
        if event.type() not in (QEvent.ShortcutOverride, QEvent.KeyPress):
            return False
        w = self.w
        key = sequence(event)
        if key not in self.keys or not w.document or w.runner.busy or w.importer.busy:
            return False
        event.accept()
        if event.type() == QEvent.KeyPress and not event.isAutoRepeat():
            self.toggle(key == self.keys[1])
        return True

    def toggle(self, show):
        w = self.w
        v = w.viewport
        if w.review.mode == 'snaps' and w.review.snaps.detail:
            w.statusBar().showMessage('请先退出局部剖面，再调整装配体显隐', 3000)
            return
        bodies = {b.id: b for b in w.document.project.bodies}
        self.history = [k for k in self.history if k in bodies and not bodies[k].visible]
        if show:
            target = self.history.pop() if self.history else next((k for k,b in bodies.items() if not b.visible), None)
        else:
            target = w.current_body_id
            pos = v.mapFromGlobal(QCursor.pos())
            if v.rect().contains(pos) and v.context:
                pt = pos * v.devicePixelRatioF()
                v.context.MoveTo(pt.x(), pt.y(), v.view, False)
                if v.context.HasDetected():
                    actor = v.context.DetectedInteractive()
                    target = next((k for k,a in v.actors.items() if a == actor), None)
                v.context.ClearDetected(False)
        if target in bodies and bodies[target].visible != show:
            if not show:
                self.history.append(target)
            w.object_tree.body_items[target].setCheckState(1, Qt.Checked if show else Qt.Unchecked)
            w.statusBar().showMessage(('已显示 ' if show else '已隐藏 ') + bodies[target].name, 2500)
