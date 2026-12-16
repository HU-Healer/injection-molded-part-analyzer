"""Preview/engineering presentation; never owns or edits project data."""
from PySide6.QtCore import QObject, QSignalBlocker, Signal
from PySide6.QtWidgets import QToolBar


class WorkspaceLayout(QObject):
    changed = Signal()

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.mode = 'preview'
        self.objects_visible = False
        self.parameters_visible = False
        self.issues_visible = False
        self.issue_count = 0
        self._apply()

    @staticmethod
    def _visible(widget, visible):
        parent = widget.parentWidget()
        if isinstance(parent, QToolBar):
            for action in parent.actions():
                if parent.widgetForAction(action) is widget:
                    action.setVisible(visible)
                    break
        widget.setVisible(visible)

    def _apply(self):
        window = self.window
        engineering = self.mode == 'engineering'
        window.step_bar.setVisible(engineering)
        window.object_tree_host.setVisible(self.objects_visible)
        window.panels.setVisible(engineering and self.parameters_visible and not window.review.mode)
        window.issue_container.setVisible(engineering and self.issue_count > 0 and self.issues_visible)
        self._visible(window.report_button, engineering)
        self._visible(window.analyze_button, engineering)
        for widget, checked in ((window.objects_button, self.objects_visible),
                                (window.issues_button, engineering and self.issue_count > 0 and self.issues_visible)):
            blocker = QSignalBlocker(widget)
            widget.setChecked(checked)
            del blocker
        window.issues_button.setEnabled(self.issue_count > 0)
        blocker = QSignalBlocker(window.workspace_combo)
        window.workspace_combo.setCurrentIndex(window.workspace_combo.findData(self.mode))
        del blocker
        self.changed.emit()

    def set_mode(self, mode):
        if mode not in {'preview', 'engineering'}:
            raise ValueError('工作区必须是preview或engineering')
        if self.mode != mode:
            self.mode = mode
            engineering = mode == 'engineering'
            self.objects_visible = engineering and self.window.width() >= 1000
            self.parameters_visible = engineering
            self.issues_visible = engineering and self.issue_count > 0
        self._apply()

    def set_objects_visible(self, visible):
        self.objects_visible = bool(visible)
        if visible and self.window.width() < 1000:
            self.parameters_visible = False
        self._apply()

    def set_parameters_visible(self, visible):
        if visible:
            self.set_mode('engineering')
            if self.window.width() < 1000:
                self.objects_visible = False
        self.parameters_visible = bool(visible)
        self._apply()

    def set_issue_count(self, count, *, reveal=False):
        if type(count) is not int or count < 0:
            raise ValueError('问题数量必须是非负整数')
        self.issue_count = count
        if count == 0:
            self.issues_visible = False
        elif reveal:
            self.set_mode('engineering')
            self.issues_visible = True
        self._apply()

    def set_issues_visible(self, visible):
        if visible and self.issue_count:
            self.set_mode('engineering')
        self.issues_visible = bool(visible) and self.issue_count > 0
        self._apply()

    def show_engineering_step(self, index):
        self.set_mode('engineering')
        self.set_parameters_visible(True)
        if index == 5 and self.issue_count:
            self.issues_visible = True
        self._apply()
