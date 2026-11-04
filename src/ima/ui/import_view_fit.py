"""Fit the newly available canvas once, without overriding user navigation."""
from PySide6.QtCore import QObject, QTimer


class ImportViewFit(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.pending = None
        self.generation = 0
        window.import_progress.presentation_changed.connect(self._presentation_changed)

    def cancel(self):
        self.generation += 1
        self.pending = None

    def arm(self, document):
        self.generation += 1
        self.pending = (document, self.window.viewport.navigation_epoch, self.generation)

    def _presentation_changed(self):
        panel = self.window.import_progress
        if self.pending is not None and panel.property('state') == 'succeeded' and not panel.details_expanded:
            token, self.pending = self.pending, None
            QTimer.singleShot(0, lambda: self._fit(token))

    def _fit(self, token):
        document, epoch, generation = token
        window = self.window
        if (self.generation == generation and window.document is document and window.viewport.navigation_epoch == epoch
                and not window.importer.busy):
            window.viewport.fit()
