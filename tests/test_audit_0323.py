"""Focused regressions for the post-0.3.22 review."""
from dataclasses import replace
from pathlib import Path
from threading import Event, get_ident
from types import SimpleNamespace as NS
from unittest.mock import Mock
import os
import shutil
import time

import numpy as np
import pytest
from PySide6.QtCore import QObject, Qt, QSettings
from PySide6.QtWidgets import QLabel
from tests.test_assembly_snaps import pair, inspect_snaps
from ima.cad import snap_meter
from ima.cad.snap_section import local_solids, profiles
from ima.cad.snap_frame import latch_axes
from ima.cad.topology import EdgeKey
from ima.ui.snap_dimensions import detached_pair, endpoints


def test_inset_detaches_only_the_two_solids():
    parts = pair()
    snap, = inspect_snaps(parts)
    copies = detached_pair(dict(parts, extra=None), snap)
    assert set(copies) == set(parts)
    for key, copy in copies.items():
        assert not copy.shape.IsPartner(parts[key].shape)
        assert not copy.faces[0].IsPartner(parts[key].faces[0])
    assert all(profiles(copies, snap))


def test_cancelled_section_drains_on_owner_thread(qt_app, monkeypatch):
    from ima.ui.view_tools import section_edges as mod
    parts = pair()
    v = QObject()
    v.document = NS(geometries=parts)
    v.scene = NS(clip_plane=NS(ToPlane=lambda: object()))
    edges = mod.SectionEdges(v)
    edges.key = (id(v.document), (), ['a'])
    started, done = Event(), Event()
    owner = get_ident()
    observed = []

    def build(shape, plane):
        observed.append((get_ident() != owner, not shape.IsPartner(parts['a'].shape)))
        started.set()
        time.sleep(.05)
        done.set()

    monkeypatch.setattr(mod, 'contours', build)
    edges._start()
    assert started.wait(3)
    assert edges.results[edges.token].thread() == qt_app.thread()
    edges.shutdown()
    qt_app.processEvents()
    assert done.is_set() and observed == [(True, True)]
    assert not edges.results and not edges.actors
    assert edges.pool.maxThreadCount() == 1 and edges.pool.activeThreadCount() == 0


def test_shutdown_sequence():
    from ima.ui.main_window import MainWindow
    calls = []
    w = NS(review=NS(reset=lambda: calls.append('reset')))
    for name in ('runner', 'view_tools', 'importer', 'viewport'):
        setattr(w, name, NS(shutdown=lambda n=name: calls.append(n)))
    MainWindow.shutdown(w)
    MainWindow.shutdown(w)
    assert calls == ['runner', 'reset', 'view_tools', 'importer', 'viewport']


def test_server_stops_when_monitor_signals_exit(tmp_path, monkeypatch):
    from ima.measurement_worker import _serve
    from ima.cad import import_cache
    import json
    init = tmp_path/'init.json'
    init.write_text(json.dumps(dict(job_id='a'*32, manifest_path='manifest.json')))
    monkeypatch.setattr(import_cache, 'load_display_cache', lambda *a, **kw: object())
    polls = iter([True, False])
    assert _serve(init, lambda: next(polls)) == 0
    assert 'ready' in (tmp_path/'events.ndjson').read_text()


@pytest.mark.skipif(os.name != 'nt', reason='Windows Job Object')
def test_import_job_shutdown_kills_worker(qt_app, tmp_path):
    import _winapi
    from ima.tasks.import_controller import ImportController
    controller = ImportController(cache_root=tmp_path)
    controller.busy = True
    controller.process.setArguments(['-c', 'import time; time.sleep(30)'])
    controller._launch()
    controller._starting.result(timeout=10)
    controller._check_exit()
    handle = _winapi.OpenProcess(0x100000, False, controller._owned.pid)
    try:
        controller.shutdown()
        assert _winapi.WaitForSingleObject(handle, 3000) == 0
        assert not controller._watch.isActive()
    finally:
        _winapi.CloseHandle(handle)


def test_edge_identity_and_meter_no_solution(monkeypatch):
    parts = pair()
    snap, = inspect_snaps(parts)
    result = local_solids(parts, snap, 3)
    edges = list(snap_meter.contours(result, snap.anchor))
    assert len(edges) == len({EdgeKey(item[0]) for item in edges})
    first, other = [item for item in edges if item[-1] == 0][:2]
    monkeypatch.setattr(snap_meter, 'explore', lambda *args: [first[0], first[0].Reversed()])
    assert len(list(snap_meter.contours(result, snap.anchor))) == 1
    monkeypatch.setattr(snap_meter, 'BRep_Tool', NS(Degenerated_s=lambda e: True))
    assert not list(snap_meter.contours(result, snap.anchor))
    monkeypatch.setattr(snap_meter, 'BRepExtrema_DistShapeShape',
                        lambda *args: NS(IsDone=lambda: True, NbSolution=lambda: 0))
    with pytest.raises(ValueError, match='分离'):
        snap_meter.measure('厚度', first, other)


def test_parallel_directions_and_tiny_boxes():
    parts = pair()
    snap, = inspect_snaps(parts)
    for axis in (snap.normal, (0, 0, 0), (np.nan, 0, 1)):
        bad = replace(snap, depth_axis=axis)
        for fn in (latch_axes, endpoints, lambda p: profiles(parts, p)):
            with pytest.raises(ValueError):
                fn(bad)
    for scale in (0, -1, 1e-15, np.inf):
        with pytest.raises(ValueError):
            local_solids(parts, snap, scale)
    with pytest.raises(ValueError):
        local_solids(parts, replace(snap, width=0))


def test_parallel_tail_and_restricted_job(caplog):
    from ima.application.parallel_check import _same_bounds, _assign
    a = [1.] * 6
    assert _same_bounds(a, [np.nextafter(1., 2.)] * 6)
    for value in (1.00002, np.nan, np.inf):
        assert not _same_bounds(a, [value]*6)
    owner = Mock()
    owner.assign_worker.side_effect = PermissionError('restricted')
    _assign(owner, 5, NS(sentinel=123))
    assert 'restricted' in caplog.text


def test_plain_labels_and_hints(qt_app):
    from ima.ui.widgets import safe_hint
    from ima.ui.main_window import MainWindow
    assert safe_hint('A&B') == '<qt>A&amp;B</qt>'
    assert safe_hint('<b>&') == '<qt>&lt;b&gt;&amp;</qt>'
    w = MainWindow(automated=True)
    try:
        for widget in (w.review.hint, w.review.info, w.review.details):
            assert widget.textFormat() == Qt.PlainText
        assert w.viewport.snap_pivot == (0., 0., 0.)
    finally:
        w.close()


def test_parallel_camera_up_is_safe():
    from ima.ui.viewport import CadViewport
    from OCP.gp import gp_Dir
    cam = Mock()
    cam.Up.return_value = cam.Direction.return_value = gp_Dir(0, 0, 1)
    view = NS(Camera=lambda: cam, ZFitAll=lambda: None)
    v = NS(view=view, devicePixelRatioF=lambda: 1, snap_pivot=(0,0,0), _last=(0,0))
    CadViewport._orbit_snap(v, 0, 16)
    cam.Transform.assert_not_called()


@pytest.mark.parametrize('value', ['{', 'null', '[1]', '[{"grade":42}]', 17])
def test_corrupt_grades(qt_app, tmp_path, value):
    from ima.ui.panels.material_panel import MaterialLibrary
    settings = QSettings(str(tmp_path/'bad.ini'), QSettings.IniFormat)
    settings.setValue('grades', value)
    dialog = MaterialLibrary(None, {}, settings)
    assert dialog.saved == [] and settings.value('grades') == value
    assert any('损坏' in label.text() for label in dialog.findChildren(QLabel))
    dialog.close()


def test_version_mismatch_in_secondary_location(tmp_path):
    from scripts.check_versions import check
    root = Path(__file__).resolve().parents[1]
    version = check(root)
    for name in ('pyproject.toml', 'src/ima/__init__.py', 'scripts/build.ps1',
                 'scripts/windows.iss', 'scripts/FileWindow.cs', 'scripts/run.ps1',
                 'scripts/verify-package.ps1'):
        dest = tmp_path/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root/name, dest)
    assert check(tmp_path) == version
    dest = tmp_path/'scripts/build.ps1'
    dest.write_text(dest.read_text().replace(version, '9.9.9-preview', 1))
    with pytest.raises(ValueError, match='build.ps1'):
        check(tmp_path)



@pytest.mark.skipif(os.name != "nt" or os.environ.get("IMA_NATIVE_GUI_TESTS") != "1",
                    reason="Native Windows viewport")
def test_close_with_live_inset(qt_app, tmp_path, monkeypatch):
    from ima.cad import snap_section
    from ima.cad.step_reader import read_step
    from ima.ui.main_window import MainWindow
    from tests.cad_fixtures import compound, write_step
    from PySide6.QtTest import QTest
    step = write_step(compound([p.shape for p in pair().values()]), tmp_path/'snap.step')
    doc = read_step(step, preview=True)
    running, finished = Event(), Event()
    check = []

    def in_worker(parts, candidate):
        check.append(all(not parts[k].shape.IsPartner(doc.geometries[k].shape) for k in parts))
        running.set()
        time.sleep(.20)
        finished.set()
        return []

    monkeypatch.setattr(snap_section, 'profiles', in_worker)
    w = MainWindow(automated=True)
    try:
        w.show()
        QTest.qWait(150)
        w.set_document(doc)
        w.snap_button.click()
        for _ in range(200):
            QTest.qWait(20)
            if not w.runner.busy:
                break
        w.review.snaps.activate(0)
        assert running.wait(2)
        w.close()
        assert finished.is_set() and check and all(check)
        assert not w.viewport.snap_leaders
        assert w.viewport.snap_workers is None
        assert not w.review.snaps.dimensions
    finally:
        w.close()


def test_periodic_and_failed_spline_trim(monkeypatch):
    from ima.cad import snap_width
    parts = pair()
    snap, = inspect_snaps(parts)
    original = snap_width.BRepAdaptor_Curve
    for periodic in (True, False):
        spline = Mock()
        spline.IsPeriodic.return_value = periodic
        spline.Segment.side_effect = RuntimeError('invalid range')

        def as_spline(edge):
            curve = Mock(wraps=original(edge))
            curve.GetType.return_value = snap_width.GeomAbs_BSplineCurve
            curve.BSpline = lambda: NS(Copy=lambda: spline)
            return curve

        monkeypatch.setattr(snap_width, 'BRepAdaptor_Curve', as_spline)
        assert snap_width.width_section(parts, snap) is None
        assert spline.Segment.called != periodic


def test_cancel_before_delayed_launch(qt_app, tmp_path):
    from ima.tasks.import_controller import ImportController
    controller = ImportController(cache_root=tmp_path)
    controller.start(tmp_path/'unused.step')
    assert controller._launch_timer.isActive()
    controller.cancel()
    assert not controller._launch_timer.isActive()
    assert not controller.busy and not controller._running()


def test_window_edge_hash_collision(monkeypatch):
    from ima.cad import topology
    parts = pair()
    expected = inspect_snaps(parts)
    monkeypatch.setattr(topology, 'hash', lambda edge: 42, raising=False)
    assert expected and inspect_snaps(parts) == expected
