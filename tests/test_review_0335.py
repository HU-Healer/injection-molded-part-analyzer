"""Regression checks for the 0.3.35 project review."""
from pathlib import Path
from threading import Event
from unittest.mock import Mock
import os

import pytest

from ima.application.service import ApplicationService
from tests.cad_fixtures import plate, write_step


def test_additional_progress_messages_cannot_abort_analysis(tmp_path, monkeypatch):
    from ima.features import recognizer
    service = ApplicationService()
    doc = service.import_step(write_step(plate(), tmp_path/'part.step'))

    def extra(body, geometry, report):
        for i in range(9):
            report(f'阶段 {i}')
        return []

    monkeypatch.setattr(recognizer, 'recognize', extra)
    events = []
    result = service.analyze(doc, [doc.project.bodies[0].id], progress=events.append)
    body = result.project.bodies[0]
    assert not body.stale and body.thickness['nominal_mm'] == 2
    progress = [int(text[1:text.index(']')]) for text in events]
    assert progress == sorted(progress) and progress[-1] < 100


def test_failure_invalidates_previous_results(tmp_path, monkeypatch):
    from ima.features import recognizer
    service = ApplicationService()
    doc = service.import_step(write_step(plate(), tmp_path/'part.step'))
    body = doc.project.bodies[0]
    body.calculation_result = {'status': 'within_model'}
    monkeypatch.setattr(recognizer, 'recognize', Mock(side_effect=RuntimeError()))
    result = service.analyze(doc, [body.id]).project.bodies[0]
    assert result.stale and result.calculation_result == {}
    assert result.findings[0].suggestion == 'RuntimeError'


@pytest.mark.skipif(os.name != 'nt', reason='Windows import process')
@pytest.mark.parametrize('shutdown', [False, True])
def test_close_or_cancel_during_process_creation(qt_app, tmp_path, monkeypatch, shutdown):
    from ima.cad import bounds_process
    from ima.tasks.import_controller import ImportController
    entered, release = Event(), Event()
    child = Mock()

    def delayed(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return child

    monkeypatch.setattr(bounds_process, '_OwnedProcess', delayed)
    ctrl = ImportController(cache_root=tmp_path)
    ctrl.busy = True
    try:
        ctrl._launch()
        assert entered.wait(2) and ctrl._running()
        ctrl.cancel()
        assert ctrl.busy
        release.set()
        if shutdown:
            ctrl.shutdown()
        else:
            ctrl._starting.result(timeout=5)
            ctrl._check_exit()
            assert not ctrl.busy
        child.close.assert_called_once()
        assert not ctrl._running()
    finally:
        release.set()
        ctrl.shutdown()


def test_qt_cleanup_is_hash_guarded(tmp_path):
    from scripts.runtime_files import write_rules, omit_qt
    assert not omit_qt(Path('PySide6/translations/qtbase_zh_CN.qm'))
    assert not omit_qt(Path('PySide6/plugins/platforms/qwindows.dll'))
    site = tmp_path/'wheel'
    old = site/'PySide6/translations/qt_de.qm'
    old.parent.mkdir(parents=True)
    old.write_bytes(b'old qt')
    output = tmp_path/'runtime.iss'
    write_rules(tmp_path/'package', site, output)
    rule, = [s for s in output.read_text('utf-8-sig').splitlines() if 'qt_de.qm' in s]
    import hashlib
    assert 'OldLibrary(' in rule and hashlib.sha256(old.read_bytes()).hexdigest() in rule
