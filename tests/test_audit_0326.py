"""Focused regressions for tool isolation, lifetime and packaging."""
import os
import time
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt, QSettings

from ima.storage import cache_policy as cache


def test_idle_job_ownership_and_unrelated_files(tmp_path):
    jobs = tmp_path / 'import-jobs'
    old = time.time() - cache.MAX_IDLE - 3600
    for name in ('job-old', 'job-open', 'compute-old', 'compute-live', 'job-recent', 'other'):
        path = jobs / name
        path.mkdir(parents=True)
        if name in ('job-open', 'compute-live'):
            cache.mark_job(path)
            os.utime(path / '.owner', (old, old))
        if name == 'job-recent':
            (path / 'progress.ndjson').touch()
        os.utime(path, (old, old))
    cache.maintain_cache(tmp_path)
    assert {p.name for p in jobs.iterdir()} == {'job-open', 'compute-live', 'job-recent', 'other'}


def test_source_lru_protects_active_and_foreign_files(tmp_path):
    class Project:
        pass
    folder = tmp_path / 'sources'
    folder.mkdir()
    a, b, c, other = [folder / (x * 64 + '.step') for x in 'abcg']
    project = Project()
    project.source_path = str(a)
    cache.pin_source(project, folder)
    for i, path in enumerate((a, b, c, other)):
        path.write_bytes(b'1234')
        os.utime(path, (100 + i, 100 + i))
    cache.trim_sources(folder, budget=8)
    assert a.exists() and c.exists() and other.exists() and not b.exists()
    del project
    cache.trim_sources(folder, budget=4)
    assert not a.exists() and c.exists() and other.exists()


def test_settings_move_once_without_overwriting(tmp_path, monkeypatch):
    from ima.ui import app_identity as identity

    def factory(org, app):
        return QSettings(str(tmp_path / f'{org}-{app}.ini'), QSettings.IniFormat)

    factory.NoError = QSettings.NoError
    monkeypatch.setattr(identity, 'QSettings', factory)
    factory(identity.ORGANIZATION, identity.APPLICATION).setValue('hideKey', 'H')
    old = factory('HU-Healer', identity.APPLICATION)
    old.setValue('hideKey', 'Tab')
    old.setValue('showKey', 'Shift+Tab')
    factory(identity.APPLICATION, 'MaterialLibrary').setValue('grades', '[]')
    current = identity.app_settings()
    assert current.value('hideKey') == 'H'
    assert current.value('showKey') == 'Shift+Tab'
    assert current.value('grades') == '[]'
    current.remove('showKey')
    assert not identity.app_settings().contains('showKey') and old.contains('showKey')


def test_snap_mouse_bypasses_global_handles_and_restores_style():
    from ima.ui.viewport import CadViewport
    from ima.ui.snap_focus import SnapFocus
    v = NS(snap_detail=True, view=Mock(), selection_enabled=True, scene=Mock(),
           cube=NS(handle_press=lambda *args: False), _edge_preview=Mock(),
           _xy=lambda event: (1, 2), appearance=Mock(), camera_moved=Mock())
    CadViewport.mousePressEvent(v, NS(button=lambda: Qt.LeftButton, modifiers=lambda: Qt.NoModifier))
    v.scene.handle_press.assert_not_called()
    SnapFocus.restore(NS(v=v, ghosts=[], camera=object()))
    assert not v.snap_detail
    v.appearance.apply_all.assert_called_once()


def test_modal_suppresses_leaders(qt_app):
    from PySide6.QtWidgets import QWidget, QDialog
    from PySide6.QtTest import QTest
    from ima.ui.snap_callout import Leaders
    window = QWidget()
    window.show()
    window.activateWindow()
    layer = Leaders(window)
    dlg = QDialog(window)
    try:
        QTest.qWait(60)
        assert layer.isVisible()
        dlg.setModal(True)
        dlg.show()
        QTest.qWait(40)
        assert not layer.isVisible()
        dlg.close()
        window.activateWindow()
        QTest.qWait(60)
        assert layer.isVisible()
    finally:
        dlg.close()
        window.close()
        window.deleteLater()


def test_guard_requires_gui_only(monkeypatch):
    api = pytest.importorskip('_winapi')
    from ima.tasks import parent_guard as guard
    monkeypatch.setattr(guard, 'Thread', Mock())
    monkeypatch.setattr(os, 'getppid', lambda: 41)
    monkeypatch.setattr(api, 'OpenProcess', Mock(side_effect=[7, PermissionError(), PermissionError()]))
    monkeypatch.setattr(api, 'WaitForSingleObject', lambda *_: api.WAIT_TIMEOUT)
    assert guard.watch_parent(42)
    assert guard.Thread.call_args.kwargs['args'] == ((7,),)
    assert not guard.watch_parent(42)


def test_sparse_pair_filter_and_detached_digest():
    from tests.test_assembly_snaps import pair, prism
    from ima.features.assembly_snaps import nearby_parts, inspect_snaps
    parts = pair()
    parts['c'] = prism([(1, 0), (1, 1), (2, 1), (2, 0)], 100, 4)
    assert nearby_parts(parts, lambda: False) == {'a': ['b'], 'b': ['a'], 'c': []}
    assert len(inspect_snaps(parts)) == 1
    parts['a']._step_digest = 'a'*64
    assert parts['a'].detached()._step_digest == 'a'*64


def test_overflow_and_moved_source(tmp_path, monkeypatch):
    from ima.loads.validation import validate_loads
    from ima.application import service, parallel_check
    errors = validate_loads('x', 1, {'direction': [1.7e308]*3}, {})
    assert any('模长' in e for e in errors)
    body = NS(id='a', kind='solid', included=True, valid=True, face_count=400)
    doc = NS(preview_only=True, project=NS(source_path=tmp_path/'missing.step', bodies=[body]))
    monkeypatch.setattr(os, 'cpu_count', lambda: 8)
    with pytest.raises(ValueError, match='移动或删除'):
        parallel_check.eligible(doc, ['a'])
    with pytest.raises(ValueError, match='移动或删除'):
        service.ApplicationService().prepare_original(doc, lambda: False, lambda _: None)


def test_runtime_rules_are_scoped_to_known_files(tmp_path):
    from scripts.runtime_files import write_rules
    site = tmp_path / 'site'
    package = tmp_path / 'pkg'
    old = site / 'vtk.libs'
    new = package / 'workbench' / '_internal' / 'vtk.libs'
    old.mkdir(parents=True)
    new.mkdir(parents=True)
    (old / 'obsolete.dll').write_bytes(b'old')
    (old / 'required.dll').touch()
    (new / 'required.dll').write_bytes(bytes(40000))
    output = tmp_path / 'rules.iss'
    write_rules(package, site, output)
    delete, compress = output.read_text(encoding='utf-8-sig').split('[Code]')
    assert 'OldLibrary' in delete and 'obsolete.dll' in delete and 'required.dll' not in delete
    assert 'required.dll' in compress and 'obsolete.dll' not in compress
