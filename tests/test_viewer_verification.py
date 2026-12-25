"""The redistributable viewer QA uses synthetic STEP, never test fixtures."""
from importlib import import_module, util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from ima import __version__
from PySide6.QtCore import QEventLoop, QObject, QTimer, Signal


def api():
    assert util.find_spec('ima.viewer_verification') is not None, 'redistributable viewer verification is missing'
    return import_module('ima.viewer_verification')


def test_cli_viewer_entry_point_is_available():
    assert callable(getattr(api(), 'start_viewer_verification', None)), 'CLI viewer QA entry point is missing'


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows hidden-startup native visibility')
def test_viewer_qa_shows_its_own_hidden_native_window_for_desktop_routing(qt_app, tmp_path):
    import ctypes
    from PySide6.QtTest import QTest
    from ima.ui.main_window import MainWindow
    window = MainWindow(automated=True)
    window.show()
    QTest.qWait(100)
    try:
        handle = int(window.winId())
        ctypes.windll.user32.ShowWindow(handle, 0)
        assert window.isVisible() and not ctypes.windll.user32.IsWindowVisible(handle)
        api().prepare_verification_window(window)
        assert ctypes.windll.user32.IsWindowVisible(handle)
        button = window.start_page.open_step
        assert qt_app.widgetAt(button.mapToGlobal(button.rect().center())) is button
        from tests.cad_fixtures import plate, write_step
        window.set_document(window.service.import_step(write_step(plate(), tmp_path / 'view.step')))
        QTest.qWait(100)
        viewport = window.viewport
        assert qt_app.widgetAt(viewport.mapToGlobal(viewport.rect().center())) is viewport
    finally:
        window.dirty = False
        window.close()


class ImportSignals(QObject):
    failed = Signal(str)

    busy = False


class ImportFailureWindow(QObject):
    import_finished = Signal(object)
    task_busy_changed = Signal(bool)

    def __init__(self, app):
        super().__init__()
        self.importer = ImportSignals(self)
        self.runner = SimpleNamespace(busy=False)
        self.viewport = SimpleNamespace(view=object())
        self.windowIcon = app.windowIcon
        self.dirty = True
        self.paths = []

    def load_path(self, path):
        self.paths.append(Path(path))
        raise OSError('intentional import launch failure')


def test_cli_entry_defers_import_and_reports_the_real_launch_failure(qt_app, tmp_path):
    from ima.ui.app_identity import configure_application
    configure_application(qt_app)
    window = ImportFailureWindow(qt_app)
    loop, exits = QEventLoop(), []
    def exited(code):
        exits.append(code)
        loop.quit()
    module = api()
    start = getattr(module, 'start_viewer_verification', None)
    assert callable(start), 'CLI viewer QA entry point is missing'
    verifier = start(window, SimpleNamespace(exit=exited), tmp_path)
    assert window.paths == [], 'Worker import must begin after control returns to Qt'
    watchdog = QTimer()
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(loop.quit)
    watchdog.start(15000)
    loop.exec()
    watchdog.stop()
    assert exits == [1]
    assert window.paths == [tmp_path / 'synthetic-viewer-assembly.step']
    result = json.loads((tmp_path / 'viewer-verification.json').read_text(encoding='utf-8'))
    assert result['status'] == 'failed' and result['version'] == __version__
    assert result['error'] == 'intentional import launch failure'
    assert result['workers_released_before_exit'] is True
    assert verifier.state == result


def test_generated_viewer_inputs_have_analytic_geometry_and_explicit_provenance(tmp_path):
    from ima.application.service import ApplicationService
    from ima.cad.measurements import measure
    from ima.cad.selection import GeometryPick
    module = api()
    inputs = module.create_synthetic_inputs(tmp_path)
    assert set(inputs) == {'assembly', 'single', 'manifest'}
    manifest = json.loads(inputs['manifest'].read_text(encoding='utf-8'))
    assert manifest['synthetic'] is True and manifest['units'] == 'mm'
    document = ApplicationService().import_step(inputs['assembly'])
    assert len(document.project.bodies) == 3
    box = next(body for body in document.project.bodies if 'BOX' in body.name)
    cylinder = next(body for body in document.project.bodies if 'CYLINDER' in body.name)
    surface = next(body for body in document.project.bodies if 'OPEN' in body.name)
    assert measure(document, 'volume', [GeometryPick(box.id, 'body')])[0].value == pytest.approx(4800)
    assert measure(document, 'volume', [GeometryPick(cylinder.id, 'body')])[0].value == pytest.approx(math.pi * 36 * 18)
    assert measure(document, 'area', [GeometryPick(surface.id, 'body')])[0].value == pytest.approx(600)
    with pytest.raises(ValueError, match='封闭|实体|不适用'):
        measure(document, 'volume', [GeometryPick(surface.id, 'body')])
    single = ApplicationService().import_step(inputs['single'])
    assert len(single.project.bodies) == 1 and single.project.bodies[0].face_count == 6
    assert all(path.parent == tmp_path for path in inputs.values())


class BusyWindow(QObject):
    task_busy_changed = Signal(bool)

    def __init__(self):
        super().__init__()
        self.importer = SimpleNamespace(busy=True)
        self.runner = SimpleNamespace(busy=False)
        self.cancelled = 0
        self.dirty = True

    def cancel_active_task(self):
        self.cancelled += 1


def test_failed_verification_cancels_before_exit_and_waits_for_worker_release(qt_app, tmp_path):
    module = api()
    exits = []
    window = BusyWindow()
    verifier = module.ViewerVerification(window, SimpleNamespace(exit=exits.append), tmp_path)
    verifier.fail('intentional cancellation probe')
    assert window.cancelled == 1 and exits == []
    assert not (tmp_path / 'viewer-verification.json').exists()
    # Repeated error signals cannot write a partial result or exit twice.
    verifier.fail('secondary error')
    assert window.cancelled == 1
    window.importer.busy = False
    window.task_busy_changed.emit(False)
    assert exits == [1] and not window.dirty
    result = json.loads((tmp_path / 'viewer-verification.json').read_text(encoding='utf-8'))
    assert result['status'] == 'failed'
    assert result['error'] == 'intentional cancellation probe'
    assert result['workers_released_before_exit'] is True


def test_verification_uses_available_qt_icon_sizes(qt_app):
    from ima.ui.app_identity import configure_application
    configure_application(qt_app)
    result = api().application_resources(SimpleNamespace(windowIcon=qt_app.windowIcon))
    assert result['qt_icon_sizes'] == [16, 24, 32, 48, 64, 128, 256]
    assert result['qt_icon_null'] is False
    if result['platform'] == 'win32':
        assert result['windows_app_user_model_id'] == 'HU-Healer.InjectionPartAnalyzer'


@pytest.mark.skipif(sys.platform != 'win32' or os.environ.get('IMA_VIEWER_VERIFICATION_TESTS') != '1',
                    reason='explicit native Windows viewer QA subprocess (IMA_VIEWER_VERIFICATION_TESTS=1)')
def test_source_viewer_verification_runs_real_import_worker_and_native_tools(tmp_path):
    root = Path(__file__).resolve().parents[1]
    environment = dict(os.environ, PYTHONPATH=str(root / 'src'))
    script = '''
import sys
from PySide6.QtWidgets import QApplication
from ima.ui.app_identity import configure_application
from ima.ui.main_window import MainWindow
from ima.viewer_verification import start_viewer_verification
app = QApplication([])
configure_application(app)
window = MainWindow(automated=True)
window.show()
verifier = start_viewer_verification(window, app, sys.argv[1])
code = app.exec()
window.dirty = False
window.close()
raise SystemExit(code)
'''
    completed = subprocess.run([sys.executable, '-c', script, str(tmp_path)], cwd=root, env=environment,
                               capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=180)
    receipt = tmp_path / 'viewer-verification.json'
    if completed.returncode and receipt.is_file():
        failed = json.loads(receipt.read_text(encoding='utf-8'))
        detail = failed.get('coverage', {}).get('existing_viewer', {})
        pytest.fail(f"Viewer failure at {failed.get('stage')} / {detail.get('failed_check')}: "
                    f"{failed.get('error')}\n{completed.stdout}\n{completed.stderr}")
    assert completed.returncode == 0, completed.stdout + '\n' + completed.stderr
    result = json.loads(receipt.read_text(encoding='utf-8'))
    assert result['status'] == 'passed' and result['workers_released_before_exit'] is True
    assert result['version'] == __version__ and result['synthetic'] is True
    assert len(result['screenshots']) >= 4
    assert all((tmp_path / name).stat().st_size > 1000 for name in result['screenshots'])
    assert (tmp_path / result['saved_project']).is_file()
    coverage = result['coverage']
    assert [item['kind'] for item in coverage['worker_imports']] == ['assembly', 'restore', 'single_object', 'extended_measurement']
    assert all(item['main_window_load_path'] and item['workers_released'] for item in coverage['worker_imports'])
    assert coverage['existing_viewer']['native_face_pick'] is True
    assert coverage['existing_viewer']['source_faces_unchanged'] is True
    assert coverage['existing_viewer']['navigation']['camera_up'] is True
    assert coverage['existing_viewer']['navigation']['fit_button'] is True
    assert coverage['existing_viewer']['explosion']['exploded_native_face_references']
    assert coverage['existing_viewer']['section']['manipulator']['model_pick_not_emitted'] is True
    assert set(coverage['measurements']['native_mouse_tools']) == {
        'point_distance', 'distance', 'length', 'angle', 'radius', 'diameter', 'quick', 'thickness', 'area', 'volume'}
    assert {'body', 'face', 'edge', 'point', 'vertex'} <= set(coverage['measurements']['native_pick_kinds'])
    assert coverage['single_object']['no_face_explosion'] is True
    assert coverage['measurements']['open_surface_volume']['status'] == 'not_applicable'
    assert coverage['measurements']['open_surface_volume']['value_mm3'] is None
    assert coverage['measurements']['stop_and_clear_buttons'] is True
    assert coverage['clipped_selection']['native_qt_mouse_click'] is True
    assert coverage['clipped_selection']['hidden_top_not_visible'] is True
    assert coverage['clipped_selection']['hidden_face_not_returned'] is True
    assert coverage['clipped_selection']['returned_points_visible'] is True
    assert coverage['clipped_selection']['reversed_section']['section']['fraction'] == pytest.approx(.1)
    assert coverage['clipped_selection']['outcome'] in {'no_pick', 'visible_deeper_face_only'}
    assert all(pick['index'] != coverage['clipped_selection']['hidden_top_reference']
               for pick in coverage['clipped_selection']['returned_picks'])
    assert coverage['restore']['project_equal'] is True
    assert coverage['restore']['source_faces_equal'] is True
    extended = coverage['extended_measurement']
    assert extended['status'] == 'passed' and extended['source_faces_unchanged']
    assert all(item['preview_then_confirm'] and item['continuous_ready'] for item in extended['operations'])
    assert extended['records']['list_and_viewport_delete_one']
    assert extended['smart_candidates']['explicit_choice'] == 'axis_axis'
    assert len(extended['appearance']['four_native_combinations']) == 4
    assert all(item['changed_pixels'] > 50 for item in extended['appearance']['pixel_differences'])
