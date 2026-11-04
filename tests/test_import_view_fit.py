from types import SimpleNamespace

from PySide6.QtCore import QObject

from ima.ui.import_progress import ImportProgressPanel
from ima.ui.import_view_fit import ImportViewFit


def test_collapse_refits_only_same_document_before_any_user_navigation(qt_app):
    parent = QObject()
    parent.document = object()
    parent.importer = SimpleNamespace(busy=False)
    fits = []
    parent.viewport = SimpleNamespace(navigation_epoch=0, fit=lambda: fits.append(True))
    parent.import_progress = ImportProgressPanel(collapse_delay_ms=10000)
    guard = ImportViewFit(parent)
    panel = parent.import_progress
    panel.start('synthetic.step')
    panel.finish()
    guard.arm(parent.document)
    panel.set_details_expanded(False)
    qt_app.processEvents()
    assert fits == [True]
    panel.set_details_expanded(True)
    panel.set_details_expanded(False)
    qt_app.processEvents()
    assert fits == [True]
    for change in ('navigation', 'document', 'busy', 'cancel'):
        panel.set_details_expanded(True)
        guard.arm(parent.document)
        if change == 'navigation':
            parent.viewport.navigation_epoch += 1
        elif change == 'document':
            parent.document = object()
        elif change == 'busy':
            parent.importer.busy = True
        else:
            guard.cancel()
        panel.set_details_expanded(False)
        qt_app.processEvents()
        parent.importer.busy = False
        assert fits == [True]
    panel.close()
