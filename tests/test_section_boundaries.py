"""Regression cases for section geometry, scheduling and cache transport."""
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire, BRepBuilderAPI_MakeFace
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.GeomAbs import GeomAbs_BSplineCurve
from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt, gp_Dir, gp_Pln
from PySide6.QtCore import QObject

from ima.cad import section_validation as val
from ima.cad.section_cap import closed_cap
from ima.cad.section_measure import contours
from ima.cad.topology import area, bounds, explore, faces, BodyGeometry
from tests.cad_fixtures import compound
from tests.test_section_validation import PLANE, profile, spline


def test_high_tolerance_vertex_near_dense_interior():
    points = [(i / 32., 0.) for i in range(321)]
    maker = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(spline(points)).Edge())
    outline = [points[-1], (10., 6.), (5., .08), (0., 6.), points[0]]
    for a, b in zip(outline, outline[1:]):
        maker.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(*a, 0.), gp_Pnt(*b, 0.)).Edge())
    wire = maker.Wire()
    tip = next(TopoDS.Vertex_s(v) for v in explore(wire, TopAbs_VERTEX)
               if BRep_Tool.Pnt_s(TopoDS.Vertex_s(v)).Y() == .08)
    BRep_Builder().UpdateVertex(tip, .1)
    face = BRepBuilderAPI_MakeFace(PLANE, wire, True).Face()
    edges = [TopoDS.Edge_s(e) for e in explore(wire, TopAbs_EDGE)]
    assert max(BRep_Tool.Tolerance_s(e) for e in edges) < .01
    candidate = val._candidates(edges, face)
    pieces = [BRepAdaptor_Curve(TopoDS.Edge_s(e)) for e in explore(candidate, TopAbs_EDGE)]
    assert any(c.GetType() == GeomAbs_BSplineCurve and c.FirstParameter() <= 161 <= c.LastParameter()
               for c in pieces)
    assert val.valid_face(face) == BRepCheck_Analyzer(face).IsValid()


def rectangle(x, y, dx, dy):
    solid = BRepPrimAPI_MakeBox(gp_Pnt(x, y, -1), dx, dy, 2).Shape()
    return contours(solid, PLANE)


@pytest.mark.parametrize('reverse', [True, False])
def test_intersecting_bores_preserve_separate_wall(reverse):
    parts = [rectangle(0, 0, 4, 5), rectangle(10, 0, 12, 10),
             rectangle(12, 2, 6, 3), rectangle(16, 1, 2.5, 7)]
    result = closed_cap(compound(parts[::-1] if reverse else parts), PLANE)
    assert result is not None and len(faces(result)) == 1
    assert area(result) == pytest.approx(20)
    assert bounds(result)[3] == pytest.approx(4)


def test_touching_outlines_do_not_remove_distant_wall():
    shapes = [rectangle(10, 0, 5, 5), rectangle(15, 5, 4, 4), rectangle(0, 0, 4, 5)]
    cap = closed_cap(compound(shapes), PLANE)
    assert cap is not None and area(cap) == pytest.approx(20)


def view(qt_app):
    from ima.ui.view_tools.section_edges import SectionEdges
    v = QObject()
    solid = BRepPrimAPI_MakeBox(4, 5, 6).Shape()
    v.document = NS(project=NS(bodies=[
        NS(id='bad', kind='solid', valid=False, visible=True),
        NS(id='good', kind='solid', valid=True, visible=True)]),
        geometries={k: BodyGeometry(solid, faces(solid)) for k in ('bad', 'good')})
    v.scene = NS(clip_plane=NS(ToPlane=lambda: PLANE), dragging_section=False,
                 explosion_percent=0, offset=lambda _: (0, 0, 0))
    v.view, v.context, v._edge_preview, v.measurement_hint = Mock(), Mock(), Mock(), Mock()
    v.smart_distance, v.selection_mode = False, 'auto'
    return v, SectionEdges(v)


def test_cached_empty_cap_survives_measurement_changes(qt_app):
    v, state = view(qt_app)
    try:
        state.sync()
        state.timer.stop()
        state._display(state.token, {'bad': None})
        state.pool = Mock()
        v.smart_distance = True
        state.sync()
        assert state.timer.isActive()
        state.timer.stop()
        state._start()
        task = state.pool.start.call_args.args[0]
        assert set(task.parts) == {'good'} and not task.caps
        v.smart_distance = False
        state.sync()
        assert not state.timer.isActive()
        v.scene.clip_plane = NS(ToPlane=lambda: gp_Pln(gp_Pnt(0, 0, 1), gp_Dir(0, 0, 1)))
        state.sync()
        assert state.timer.isActive()
    finally:
        state.shutdown()


@pytest.mark.parametrize('preview', [True, False])
def test_requested_roots_only_and_worker_offsets(tmp_path, preview):
    from ima.cad.import_cache import load_section_shapes, prepare_display_cache
    from ima.cad.section_process import run_worker, _read
    from ima.cad.step_reader import CadDocument
    from ima.domain.models import Body, Project
    from ima.storage.cache_policy import mark_job

    project = Project(source_name='section-cache')
    roots = {}
    for i, x in enumerate((0, 20)):
        shape = BRepPrimAPI_MakeBox(gp_Pnt(x, 0., 0.), 4, 5, 6).Shape()
        body = Body(id=f'p{i}', name='box', kind='solid', face_count=6, bbox=bounds(shape))
        project.bodies.append(body)
        roots[body.id] = BodyGeometry(shape, faces(shape))
    doc = CadDocument(project, roots, preview_only=preview)
    source = prepare_display_cache(doc, tmp_path / 'geometry')
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    # An absent unrelated body must not even be opened.
    (source.parent / 'body-00000.bin').unlink()
    mark_job(tmp_path)
    request = dict(pid=os.getpid(), ids=['p1'], source=[str(source), digest], caps=[True],
                   offsets=[[3, 0, 10]], plane=[[0, 0, 12], [0, 0, 1], [1, 0, 0]])
    (tmp_path / 'request.json').write_text(json.dumps(request), encoding='ascii')
    assert run_worker(tmp_path, os.getpid()) == 0
    cap = _read(tmp_path / 'out-0.bin')
    assert bounds(cap) == pytest.approx([23, 0, 12, 27, 5, 12], abs=1e-6)
    assert area(cap) == pytest.approx(20)
    with pytest.raises(ValueError):
        load_section_shapes(source, '0'*64, ['p1'])
    with pytest.raises(ValueError):
        load_section_shapes(source, digest, ['missing'])
    previous = {}
    one = load_section_shapes(source, digest, ['p1'], previous=previous)
    assert run_worker(tmp_path, os.getpid(), previous) == 0
    assert bounds(_read(tmp_path / 'out-0.bin')) == pytest.approx(bounds(cap))
    again = load_section_shapes(source, digest, ['p1'], previous=previous)
    assert one['p1'] is again['p1']
    assert bounds(again['p1']) == pytest.approx([20, 0, 0, 24, 5, 6], abs=1e-6)
    (source.parent / 'body-00001.bin').write_bytes(b'broken')
    with pytest.raises(ValueError, match='校验失败'):
        load_section_shapes(source, digest, ['p1'], previous=previous)
    with pytest.raises(ValueError, match='校验失败'):
        load_section_shapes(source, digest, ['p1'])


def test_memory_copy_has_no_shared_topology_or_mesh(qt_app, tmp_path):
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopLoc import TopLoc_Location
    v, state = view(qt_app)
    state.cache_root = tmp_path
    try:
        original = v.document.geometries['bad'].shape
        BRepMesh_IncrementalMesh(original, .1)
        state.pool = Mock()
        state.sync()
        state.timer.stop()
        state._start()
        task = state.pool.start.call_args.args[0]
        shape = task.parts['bad']
        assert not shape.IsPartner(original)
        assert task.cache == tmp_path and task.source is None
        assert BRep_Tool.Triangulation_s(faces(original)[0], TopLoc_Location()) is not None
        assert all(BRep_Tool.Triangulation_s(f, TopLoc_Location()) is None for f in faces(shape))
    finally:
        state.shutdown()


def test_empty_qt_cache_uses_system_temp(qt_app, monkeypatch):
    import tempfile
    from ima.ui.view_tools import section_edges
    _, state = view(qt_app)
    monkeypatch.setattr(section_edges.QStandardPaths, 'writableLocation', lambda *_: '')
    try:
        assert state._job_directory() == Path(tempfile.gettempdir()) / 'Healer-InjectionPartAnalyzer' / 'import-jobs'
    finally:
        state.shutdown()


def test_explosion_drag_defers_and_uses_full_cache(qt_app, tmp_path):
    pytest.importorskip('OCP.WNT')
    from PySide6.QtTest import QTest
    from ima.ui.main_window import MainWindow
    from tests.test_scene_tools import document
    from ima.cad.import_cache import prepare_display_cache, load_display_cache
    w = MainWindow(automated=True, import_cache_root=tmp_path)
    try:
        w.show()
        QTest.qWait(120)
        path = prepare_display_cache(document((0,0,0), (20,0,0)), tmp_path/'geometry')
        doc = load_display_cache(path)
        assert not doc.preview_only
        doc.project.bodies[0].valid = False
        w.set_document(doc)
        w.view_tools.open_tool('section')
        state = w.viewport.section_edges
        assert state._job_directory() == w.importer.cache_root == tmp_path/'import-jobs'
        slider = w.view_tools.overlay.explode_slider
        state.pool = Mock()
        slider.setSliderDown(True)
        for percent in (10, 32, 50):
            slider.setValue(percent)
            QTest.qWait(120)
            assert not state.timer.isActive()
        state.pool.start.assert_not_called()
        slider.setSliderDown(False)
        QTest.qWait(200)
        state.pool.start.assert_called_once()
        task = state.pool.start.call_args.args[0]
        assert task.cache == w.importer.cache_root
        assert task.parts == {'body-0': None}
        assert task.source == (str(path.resolve()), doc._runtime_manifest_sha256)
        assert task.caps['body-0'] == w.viewport.scene.offset('body-0')
        assert any(task.caps['body-0'])
    finally:
        w.shutdown()
        w.close()


def test_failed_minimum_stops_before_context(monkeypatch):
    check = Mock()
    check.Status.return_value = [object()]
    monkeypatch.setattr(val, 'BRepCheck_Edge', lambda _: check)
    assert not val._check_dense_face(profile())
    check.Minimum.assert_called_once()
    check.InContext.assert_not_called()


@pytest.mark.parametrize('failure', ['IntersectWires', 'OrientationOfWires'])
def test_full_face_checks_are_required(monkeypatch, failure):
    analyzer = Mock()
    result = analyzer.Result.return_value
    result.IntersectWires.return_value = val.BRepCheck_NoError
    result.OrientationOfWires.return_value = val.BRepCheck_NoError
    getattr(result, failure).return_value = object()
    monkeypatch.setattr(val, 'BRepCheck_Analyzer', lambda *args, **kw: analyzer)
    assert not val._check_dense_face(profile())
    getattr(result, failure).assert_called_once()


def test_uncertain_chain_removes_only_its_region(monkeypatch):
    from ima.cad import section_cap as cap
    from OCP.TopAbs import TopAbs_IN, TopAbs_OUT
    # The third ring claims two incompatible direct parents.
    walls = compound([rectangle(x, 0, 2, 2) for x in (0, 4, 8, 12)])
    rings, uncertain = cap._closed_parts(walls, lambda: False)
    def classify(face, point, tol):
        inside = 8 <= point.X() <= 10 and bounds(face)[0] < 6
        return NS(State=lambda: TopAbs_IN if inside else TopAbs_OUT)
    monkeypatch.setattr(cap, 'BRepClass_FaceClassifier', classify)
    result = cap._assemble(PLANE, rings, uncertain, lambda: False, combined=False)
    assert len(faces(result)) == 1 and bounds(result)[0] == pytest.approx(12)
    assert len(uncertain) == 3


def test_memory_worker_applies_world_offset_once(tmp_path):
    from threading import Event
    from ima.cad.section_process import compute
    shape = BRepPrimAPI_MakeBox(4, 5, 6).Shape()
    plane = gp_Pln(gp_Pnt(0, 0, 12), gp_Dir(0, 0, 1))
    result = compute({'part': shape}, plane, {'part'}, Event(), tmp_path,
                     offsets={'part': (7, 0, 10)})
    assert bounds(result['part']) == pytest.approx([7, 0, 12, 11, 5, 12], abs=1e-6)
    assert bounds(shape) == pytest.approx([0, 0, 0, 4, 5, 6], abs=1e-6)
    assert not list(tmp_path.iterdir())
