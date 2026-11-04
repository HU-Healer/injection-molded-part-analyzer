from PySide6.QtTest import QTest
from PySide6.QtCore import QEventLoop, QTimer

from ima.ui.import_progress import ImportProgressPanel


def test_success_collapses_and_details_can_be_reopened(qt_app):
    panel = ImportProgressPanel(collapse_delay_ms=20)
    panel.start('synthetic.step')
    loop = QEventLoop()
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    panel.presentation_changed.connect(loop.quit)
    deadline.start(1000)
    panel.finish()
    loop.exec()
    deadline.stop()
    assert not panel.details_expanded and panel.card.isHidden()
    assert not panel.summary.isHidden() and panel.property('state') == 'succeeded'
    assert panel.bar.value() == 100
    panel.set_details_expanded(True)
    assert panel.details_expanded and not panel.card.isHidden()
    panel.close()


def test_old_success_cannot_collapse_next_running_or_failed_import(qt_app):
    panel = ImportProgressPanel(collapse_delay_ms=30)
    panel.start('first.step')
    panel.finish()
    panel.start('second.step')
    QTest.qWait(50)
    assert panel.details_expanded and not panel.card.isHidden()
    panel.fail('synthetic failure')
    QTest.qWait(50)
    assert panel.details_expanded and panel.property('state') == 'failed'
    assert 'synthetic failure' in panel.stage.text()
    panel.close()
