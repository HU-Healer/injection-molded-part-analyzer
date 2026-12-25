"""Targeted regressions for the post-0.3.27 review."""
import os
from pathlib import Path
import time
from types import SimpleNamespace as NS
from unittest.mock import Mock, call

import pytest

from ima.storage import cache_policy
from ima.ui.analysis_jobs import start_analysis


@pytest.mark.parametrize('failure', [None, 'owner', 'write'])
def test_exact_cache_follows_import_lifetime(tmp_path, monkeypatch, failure):
    from ima.cad import measurement_source
    jobs = tmp_path / 'import-jobs'
    project = NS(diagnostics=[])
    doc = NS(project=project, preview_only=True, _runtime_measurement_process=object())
    result = NS(project=project, _runtime_cache_owner=None, _measurement_manifest=None)
    w = NS(document=doc, importer=NS(cache_root=jobs), runner=Mock(),
           service=NS(analyze_preview=lambda *_: result))

    def write_source(_, path):
        folder = path.parent.parent
        assert folder.parent == jobs and folder.name.startswith('job-exact-')
        assert (folder / '.owner').read_text('ascii') == str(os.getpid())
        if failure == 'write':
            raise OSError('write failed')
        return 'digest'

    monkeypatch.setattr(measurement_source, 'write_source', write_source)
    if failure == 'owner':
        monkeypatch.setattr(cache_policy, 'mark_job', Mock(side_effect=OSError('owner failed')))
    start_analysis(w, ['part'])
    run, = w.runner.start.call_args.args
    assert run(lambda: False, lambda _: None) is result
    if failure:
        assert result._runtime_cache_owner is None and result._measurement_manifest is None
        assert project.diagnostics and not list(jobs.iterdir())
        return
    folder = Path(result._runtime_cache_owner.name)
    old = time.time() - cache_policy.MAX_IDLE - 3600
    for path in (folder / '.owner', folder):
        os.utime(path, (old, old))
    cache_policy.maintain_cache(tmp_path)
    assert folder.exists()
    monkeypatch.setattr(cache_policy, '_alive', lambda _: False)
    cache_policy.maintain_cache(tmp_path)
    assert not folder.exists()
    result._runtime_cache_owner.cleanup()


def test_migration_flag_synced(monkeypatch):
    from ima.ui import app_identity
    settings = Mock()
    settings.contains.return_value = False
    settings.status.return_value = app_identity.QSettings.NoError
    factory = Mock(return_value=settings, NoError=app_identity.QSettings.NoError)
    monkeypatch.setattr(app_identity, 'QSettings', factory)
    app_identity.app_settings()
    assert settings.method_calls[-2:] == [call.setValue('migration/legacySettings1', True), call.sync()]


def test_warning_caps_control_and_pick_titles(qt_app, tmp_path):
    from ima.ui.main_window import MainWindow
    from tests.test_scene_tools import document
    w = MainWindow(automated=True, import_cache_root=tmp_path)
    try:
        doc = document((0, 0, 0))
        w.set_document(doc)
        for mode, label in [('load', '受力面'), ('support', '固定面')]:
            w.begin_pick(mode)
            assert w.pick_mode == mode
            assert label in w.pick_label.text() and mode not in w.pick_label.text()
            w.end_pick()
        toggle = w.view_tools.overlay.warning_caps
        w.viewport.scene.configure_section(enabled=True)
        assert toggle.isHidden()
        doc.project.bodies[0].valid = False
        w.viewport.scene.configure_section(enabled=True)
        assert not toggle.isHidden() and toggle.isChecked()
        toggle.click()
        assert not w.viewport.section_edges.preview_warning_caps
        w.view_tools.overlay.section_reset.click()
        assert toggle.isChecked() and w.viewport.section_edges.preview_warning_caps
        assert not doc.project.bodies[0].valid
    finally:
        w.close()


def test_empty_vtk_directory_cleanup_follows_hash_checks(tmp_path):
    from scripts.runtime_files import write_rules
    site = tmp_path / 'site'
    folder = site / 'vtkmodules'
    folder.mkdir(parents=True)
    (folder / 'obsolete.pyd').write_bytes(b'old')
    output = tmp_path / 'runtime-files.iss'
    write_rules(tmp_path / 'pkg', site, output)
    delete = output.read_text('utf-8-sig').split('[Code]')[0]
    rule = r'Type: dirifempty; Name: "{app}\workbench\_internal\vtkmodules"; Check: IsExistingWorkbench'
    assert delete.index('OldLibrary(') < delete.index(rule)
    assert 'filesandordirs' not in delete
