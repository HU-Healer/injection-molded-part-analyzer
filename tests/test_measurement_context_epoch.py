from types import SimpleNamespace

from ima.ui.view_tools.measurement_controller import MeasurementToolController
from ima.ui.view_tools.measurement_workflow import MeasurementWorkflow
from tests.test_measurement_workflow import document


def controller_for(document):
    signal = SimpleNamespace(connect=lambda *_: None)
    stopped = []
    context = SimpleNamespace(setParent=lambda *_: None, stop=lambda: stopped.append(1),
                              succeeded=signal, failed=signal)
    document._runtime_measurement_process = context
    controller = SimpleNamespace(owner=SimpleNamespace(document=document), compute=None,
        _compute_geometries=None, _compute_roots={}, _compute_epochs={},
        _compute_cache_owner=None, _connected_contexts=set(), workflow=MeasurementWorkflow(document))
    MeasurementToolController._bind_compute(controller)
    return controller, stopped


def test_all_confirmed_catalog_operations_can_use_the_isolated_context(document):
    controller, stopped = controller_for(document)
    for tool, kind in (('face_face', 'face'), ('perimeter', 'face'), ('length', 'edge'),
                       ('thickness', 'point'), ('area', 'face'), ('point_distance', 'point')):
        controller.workflow.start(tool, kind, require_confirmation=True)
        assert MeasurementToolController._use_background_solver(controller), tool


def test_native_cache_invalidation_disables_context_even_when_root_identity_stays_equal(document):
    controller, stopped = controller_for(document)
    controller.workflow.start('face_face', 'face', require_confirmation=True)
    next(iter(document.geometries.values())).invalidate_exact_properties()
    assert not MeasurementToolController._use_background_solver(controller)
    MeasurementToolController._bind_compute(controller)
    assert controller.compute is None and stopped == [1]
