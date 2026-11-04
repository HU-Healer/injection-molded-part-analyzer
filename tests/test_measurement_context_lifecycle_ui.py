from dataclasses import replace
import gc
from pathlib import Path
import tempfile
import weakref
import pytest

from ima.application.service import ApplicationService
from ima.cad.import_cache import prepare_display_cache, load_display_cache
from ima.tasks.measurement_process import MeasurementProcess
from ima.ui.main_window import MainWindow
from tests.cad_fixtures import plate, write_step


def accepted_document(tmp_path, name, x=0):
    source = write_step(plate(x=x), tmp_path / (name + '.step'))
    original = ApplicationService().import_step(source)
    owner = tempfile.TemporaryDirectory(dir=tmp_path)
    manifest = prepare_display_cache(original, Path(owner.name) / 'geometry')
    document = load_display_cache(manifest)
    document._runtime_cache_owner = owner
    document._runtime_measurement_process = MeasurementProcess()
    document._runtime_measurement_process.manifest = manifest
    return document


@pytest.mark.parametrize('completed_mixed_batch', [False, True])
def test_stop_during_background_compute_restores_start_and_selectors(qt_app, tmp_path, completed_mixed_batch):
    window = MainWindow(automated=True)
    try:
        document = accepted_document(tmp_path, 'stop')
        window.set_document(document)
        measurement = window.view_tools.measurement
        measurement.start('point_face', 'point', reference='support', require_confirmation=True)
        if completed_mixed_batch:
            from ima.cad.selection import GeometryPick
            from tests.view_cad_fixtures import plane_face
            body_id, geometry = next(iter(document.geometries.items()))
            measurement.workflow.add(GeometryPick(body_id, 'point', plane_face(geometry, 2, 2), (5., 5., 2.)), compute=False)
            measurement.workflow.add(GeometryPick(body_id, 'face', plane_face(geometry, 2, 0)), compute=False)
        measurement.computing = True
        measurement.update_mode()
        panel = measurement.panel
        assert not panel.measure_button.isEnabled() and not panel.selection_kind_combo.isEnabled()
        assert not panel.reference_combo.isEnabled()
        panel.cancel_measure_button.click()
        assert not measurement.computing and measurement.workflow.tool is None
        assert panel.measure_button.isEnabled() and panel.selection_kind_combo.isEnabled()
        assert panel.reference_combo.isEnabled() and window.viewport.selection_enabled
        assert window.viewport.selection_mode == window.selection_combo.currentData()
        assert {panel.selection_kind_combo.itemData(index) for index in range(panel.selection_kind_combo.count())} == {'point', 'vertex'}
        panel.measure_button.click()
        assert measurement.workflow.tool == 'point_face' and not measurement.workflow.pending
        assert measurement.workflow.kind in {'point', 'vertex'} and measurement.workflow.reference == 'support'
    finally:
        window.close()
        window.deleteLater()


def test_superseded_context_releases_geometry_but_derived_rollback_document_keeps_cache(qt_app, tmp_path):
    window = MainWindow(automated=True)
    try:
        old = accepted_document(tmp_path, 'old')
        context = old._runtime_measurement_process
        owner = old._runtime_cache_owner
        manifest = old._runtime_manifest_path
        geometry = next(iter(old.geometries.values()))
        context_ref, owner_ref, geometry_ref = weakref.ref(context), weakref.ref(owner), weakref.ref(geometry)
        window.set_document(old)
        # Analysis returns a new CadDocument sharing the same exact geometry.
        derived = replace(old)
        window.set_document(derived)
        assert derived._runtime_measurement_process is context
        assert derived._runtime_cache_owner is owner
        assert derived._runtime_manifest_path == manifest
        assert derived._runtime_manifest_sha256 == old._runtime_manifest_sha256
        new = accepted_document(tmp_path, 'new', x=30)
        window.set_document(new)
        assert context.parent() is None
        assert manifest.exists(), 'the rollback document still owns its restart cache'
        window.set_document(derived)
        assert window.view_tools.measurement.compute is context
        assert context.parent() is window.view_tools.measurement
        window.set_document(new)
        del old, derived, context, owner, geometry
        gc.collect()
        qt_app.processEvents()
        gc.collect()
        # Check before closing MainWindow, which would otherwise hide a leak
        # by deleting all retained QObject children at once.
        assert context_ref() is None and geometry_ref() is None and owner_ref() is None
        assert not manifest.exists()
    finally:
        window.close()
        window.deleteLater()
