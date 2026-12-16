"""Real synthetic CAD and forwarding spies for exact selection reuse."""
from copy import deepcopy
import math

import pytest
from OCP.BRep import BRep_Builder
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakeVertex, BRepBuilderAPI_MakeWire,
)
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX, TopAbs_WIRE
from OCP.TopLoc import TopLoc_Location
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec

import ima.cad.measurements as measurements
import ima.cad.reference_measurements as references
import ima.cad.selection as selection
from ima.cad.measurement_choices import smart_choices
from ima.cad.selection import GeometryPick, pick_from_ray, point_for_pick, resolve_pick, subshapes
from ima.cad.step_reader import CadDocument
from ima.cad.topology import BodyGeometry, faces
from ima.domain.models import Body, Project
from tests.cad_fixtures import compound
from tests.view_cad_fixtures import plane_face


def document(shape):
    geometry = BodyGeometry(shape, faces(shape))
    body = Body('synthetic', '合成选择样件', 'surface', bbox=[900.] * 6)
    return CadDocument(Project(bodies=[body]), {body.id: geometry})


def patch(z=0, size=10, *, hole=False):
    maker = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, z), gp_Dir(0, 0, 1)),
                                  0, size, 0, size)
    if hole:
        edge = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(5, 5, z), gp_Dir(0, 0, 1)), 2)).Edge()
        maker.Add(TopoDS.Wire_s(BRepBuilderAPI_MakeWire(edge).Wire().Reversed()))
    return maker.Face()


def native_counts(monkeypatch):
    counts = {'bounds': 0, 'selection_extrema': 0, 'measurement_extrema': 0,
              'reference_extrema': 0, 'explicit_perform': 0, 'maps': 0}
    native_bounds = selection.bounds

    def count_bounds(*args, **kwargs):
        counts['bounds'] += 1
        return native_bounds(*args, **kwargs)

    monkeypatch.setattr(selection, 'bounds', count_bounds)
    native_map = selection.TopExp.MapShapes_s

    def count_map(*args, **kwargs):
        counts['maps'] += 1
        return native_map(*args, **kwargs)

    monkeypatch.setattr(selection.TopExp, 'MapShapes_s', count_map)
    for module, key in ((selection, 'selection_extrema'),
                        (measurements, 'measurement_extrema'),
                        (references, 'reference_extrema')):
        native = module.BRepExtrema_DistShapeShape

        class ForwardingExtrema:
            def __init__(self, *args, _native=native, _key=key, **kwargs):
                counts[_key] += 1
                self.native = _native(*args, **kwargs)

            def Perform(self, *args, **kwargs):
                counts['explicit_perform'] += 1
                return self.native.Perform(*args, **kwargs)

            def __getattr__(self, name):
                return getattr(self.native, name)

        monkeypatch.setattr(module, 'BRepExtrema_DistShapeShape', ForwardingExtrema)
    return counts


def test_repeated_successful_pick_reuses_exact_bounds_and_point_proof(monkeypatch):
    doc = document(patch())
    before = deepcopy(doc.project.to_dict())
    pick = GeometryPick('synthetic', 'face', 1, (2., 3., 0.))
    counts = native_counts(monkeypatch)
    for _ in range(3):
        assert resolve_pick(doc, pick).IsEqual(doc.geometries['synthetic'].faces[0])
        assert point_for_pick(doc, pick) == pytest.approx((2, 3, 0))
    assert counts['bounds'] == 1
    assert counts['selection_extrema'] == 1
    assert counts['explicit_perform'] == 0
    assert doc.project.to_dict() == before


def test_ray_and_smart_candidates_share_only_successful_native_point_proofs(monkeypatch):
    doc = document(BRepPrimAPI_MakeBox(10, 8, 2).Shape())
    geometry = doc.geometries['synthetic']
    bottom, top = plane_face(geometry, 2, 0), plane_face(geometry, 2, 2)
    counts = native_counts(monkeypatch)
    a = pick_from_ray(doc, 'synthetic', 'face', bottom, (2, 3, -2), (0, 0, 1))
    b = pick_from_ray(doc, 'synthetic', 'face', top, (2, 3, 5), (0, 0, -1))
    choices = smart_choices(doc, 'distance', [a, b])
    assert [(item.tool, item.reference) for item in choices] == [
        ('face_face', 'finite'), ('face_face', 'support'), ('maximum_distance', 'finite'), ('point_distance', 'finite')]
    assert [item.results[0].value for item in choices] == pytest.approx([2, 2, 168**.5, 2])
    assert counts['bounds'] == 1
    assert counts['selection_extrema'] == 2
    assert counts['reference_extrema'] == 1
    assert counts['explicit_perform'] == 0


@pytest.mark.parametrize('tool', ['distance', 'face_face'])
def test_distance_uses_the_constructor_computation_once(monkeypatch, tool):
    doc = document(BRepPrimAPI_MakeBox(10, 8, 2).Shape())
    geometry = doc.geometries['synthetic']
    picks = [GeometryPick('synthetic', 'face', plane_face(geometry, 2, z)) for z in (0, 2)]
    counts = native_counts(monkeypatch)
    result = measurements.measure(doc, tool, picks)[0]
    assert result.value == pytest.approx(2)
    assert sum(counts[key] for key in ('selection_extrema', 'measurement_extrema', 'reference_extrema')) == 1
    assert counts['explicit_perform'] == 0


@pytest.mark.parametrize('kind,native_kind', [('edge', TopAbs_EDGE), ('wire', TopAbs_WIRE),
                                            ('vertex', TopAbs_VERTEX)])
def test_unique_topology_is_built_once_and_keeps_native_order(monkeypatch, kind, native_kind):
    doc = document(BRepPrimAPI_MakeBox(10, 8, 2).Shape())
    geometry = doc.geometries['synthetic']
    expected = TopTools_IndexedMapOfShape()
    selection.TopExp.MapShapes_s(geometry.shape, native_kind, expected)
    counts = native_counts(monkeypatch)
    for _ in range(3):
        actual = subshapes(geometry, kind)
        assert len(actual) == expected.Extent()
        assert all(item.IsEqual(expected.FindKey(index)) for index, item in enumerate(actual, 1))
        assert resolve_pick(doc, GeometryPick('synthetic', kind, 1)).IsEqual(expected.FindKey(1))
    assert counts['maps'] == 1


@pytest.mark.parametrize('change', ['replacement', 'move', 'reverse', 'explicit'])
def test_root_dependency_changes_invalidate_successful_points(monkeypatch, change):
    doc = document(patch())
    geometry = doc.geometries['synthetic']
    pick = GeometryPick('synthetic', 'face', 1, (2., 3., 0.))
    counts = native_counts(monkeypatch)
    assert point_for_pick(doc, pick) == pytest.approx(pick.point)
    assert point_for_pick(doc, pick) == pytest.approx(pick.point)
    assert counts['selection_extrema'] == 1
    xyz = pick.point
    if change == 'replacement':
        geometry.shape = patch(size=8)
    elif change == 'move':
        shift = gp_Trsf()
        shift.SetTranslation(gp_Vec(0, 0, 4))
        geometry.shape.Move(TopLoc_Location(shift))
        xyz = (2., 3., 4.)
    elif change == 'reverse':
        geometry.shape.Reverse()
    else:
        geometry.invalidate_exact_properties()
    geometry.faces = faces(geometry.shape)
    assert point_for_pick(doc, GeometryPick('synthetic', 'face', 1, xyz)) == pytest.approx(xyz)
    assert counts['bounds'] == 2
    assert counts['selection_extrema'] == 2
    if change == 'move':
        with pytest.raises(ValueError, match='点|几何|表面'):
            point_for_pick(doc, pick)


@pytest.mark.parametrize('change', ['replacement', 'move', 'reverse', 'explicit'])
def test_root_dependency_changes_rebuild_unique_topology(monkeypatch, change):
    doc = document(BRepPrimAPI_MakeBox(10, 8, 2).Shape())
    geometry = doc.geometries['synthetic']
    counts = native_counts(monkeypatch)
    subshapes(geometry, 'edge')
    subshapes(geometry, 'edge')
    assert counts['maps'] == 1
    if change == 'replacement':
        geometry.shape = BRepPrimAPI_MakeBox(5, 6, 7).Shape()
    elif change == 'move':
        shift = gp_Trsf()
        shift.SetTranslation(gp_Vec(20, -10, 4))
        geometry.shape.Move(TopLoc_Location(shift))
    elif change == 'reverse':
        geometry.shape.Reverse()
    else:
        geometry.invalidate_exact_properties()
    geometry.faces = faces(geometry.shape)
    actual = subshapes(geometry, 'edge')
    assert counts['maps'] == 2
    # A fresh native map supplies the ordering oracle after the dependency edit.
    expected = TopTools_IndexedMapOfShape()
    selection.TopExp.MapShapes_s(geometry.shape, TopAbs_EDGE, expected)
    assert all(item.IsEqual(expected.FindKey(index)) for index, item in enumerate(actual, 1))


@pytest.mark.parametrize('change', ['replacement', 'move', 'reverse'])
def test_current_face_dependency_changes_even_when_root_is_unchanged(monkeypatch, change):
    doc = document(patch())
    geometry = doc.geometries['synthetic']
    root = geometry.shape.Located(geometry.shape.Location())
    pick = GeometryPick('synthetic', 'face', 1, (2., 3., 0.))
    counts = native_counts(monkeypatch)
    assert point_for_pick(doc, pick) == pytest.approx(pick.point)
    assert point_for_pick(doc, pick) == pytest.approx(pick.point)
    assert counts['selection_extrema'] == 1
    xyz = pick.point
    if change == 'replacement':
        geometry.faces[0] = patch(z=2)
        xyz = (2., 3., 2.)
    elif change == 'move':
        shift = gp_Trsf()
        shift.SetTranslation(gp_Vec(0, 0, 2))
        geometry.faces[0].Move(TopLoc_Location(shift))
        xyz = (2., 3., 2.)
    else:
        geometry.faces[0].Reverse()
    assert geometry.shape.IsEqual(root)
    assert point_for_pick(doc, GeometryPick('synthetic', 'face', 1, xyz)) == pytest.approx(xyz)
    assert counts['selection_extrema'] == 2
    assert counts['bounds'] == 1
    if change != 'reverse':
        with pytest.raises(ValueError, match='点|几何|表面'):
            resolve_pick(doc, pick)


@pytest.mark.parametrize('kind,index', [('face', 1), ('point', 1), ('body', 0)])
def test_changed_trimmed_face_invalidates_warm_surface_proof(kind, index):
    doc = document(patch())
    geometry = doc.geometries['synthetic']
    pick = GeometryPick('synthetic', kind, index, (5., 5., 0.))
    assert point_for_pick(doc, pick) == pytest.approx(pick.point)
    # Deliberately replace the current referenced boundary without changing root.
    geometry.faces[0] = patch(hole=True)
    with pytest.raises(ValueError, match='点|修剪|几何|表面'):
        resolve_pick(doc, pick)


@pytest.mark.parametrize('xyz', [(5., 5., 0.), (2., 2., .001),
                                 (math.nan, 2., 0.), (2., math.inf, 0.),
                                 (2., 2., -math.inf)])
def test_warm_cache_does_not_accept_forged_or_nonfinite_points(xyz):
    doc = document(patch(hole=True))
    good = GeometryPick('synthetic', 'face', 1, (2., 2., 0.))
    resolve_pick(doc, good)
    with pytest.raises(ValueError, match='点|修剪|几何|表面|有限|坐标'):
        resolve_pick(doc, GeometryPick('synthetic', 'face', 1, xyz))


@pytest.mark.parametrize('index', [0, -1, 99, True, 1.0])
def test_warm_cache_rechecks_index_contract(index):
    doc = document(patch())
    resolve_pick(doc, GeometryPick('synthetic', 'face', 1, (2., 2., 0.)))
    with pytest.raises(ValueError, match='编号|引用'):
        resolve_pick(doc, GeometryPick('synthetic', 'face', index, (2., 2., 0.)))


def test_warm_cache_rechecks_body_and_current_face_index():
    doc = document(compound([patch(), patch(z=2)]))
    pick = GeometryPick('synthetic', 'face', 1, (2., 2., 0.))
    resolve_pick(doc, pick)
    with pytest.raises(ValueError, match='点|几何|表面'):
        resolve_pick(doc, GeometryPick('synthetic', 'face', 2, pick.point))
    doc.project.bodies.clear()
    with pytest.raises(ValueError, match='引用|失效'):
        resolve_pick(doc, pick)


def test_returned_unique_shape_wrappers_cannot_poison_internal_maps():
    doc = document(BRepPrimAPI_MakeBox(10, 8, 2).Shape())
    geometry = doc.geometries['synthetic']
    first = subshapes(geometry, 'edge')[0]
    expected = first.Located(first.Location())
    shift = gp_Trsf()
    shift.SetTranslation(gp_Vec(100, 200, 300))
    first.Move(TopLoc_Location(shift))
    second = resolve_pick(doc, GeometryPick('synthetic', 'edge', 1))
    assert second.IsEqual(expected)
    second.Reverse()
    assert resolve_pick(doc, GeometryPick('synthetic', 'edge', 1)).IsEqual(expected)


def test_success_proofs_are_bounded_and_do_not_round_distinct_coordinates(monkeypatch):
    doc = document(patch())
    counts = native_counts(monkeypatch)
    for index in range(130):
        pick = GeometryPick('synthetic', 'face', 1, (1 + index / 100, 2., 0.))
        resolve_pick(doc, pick)
        resolve_pick(doc, pick)
    assert counts['selection_extrema'] == 130
    resolve_pick(doc, GeometryPick('synthetic', 'face', 1, (1., 2., 0.)))
    assert counts['selection_extrema'] == 131
    with pytest.raises(ValueError, match='点|几何|表面'):
        resolve_pick(doc, GeometryPick('synthetic', 'face', 1, (1., 2., 1e-5)))


def test_triangulation_preserves_exact_proof_and_native_bounds(monkeypatch):
    doc = document(BRepPrimAPI_MakeBox(10, 8, 2).Shape())
    geometry = doc.geometries['synthetic']
    pick = GeometryPick('synthetic', 'face', plane_face(geometry, 2, 2), (2., 3., 2.))
    counts = native_counts(monkeypatch)
    resolve_pick(doc, pick)
    BRepMesh_IncrementalMesh(geometry.shape, .08, False, .25, False)
    resolve_pick(doc, pick)
    assert counts['bounds'] == 1
    assert counts['selection_extrema'] == 1


def test_shared_tshape_geometry_edit_uses_explicit_native_invalidation(monkeypatch):
    shape = BRepBuilderAPI_MakeVertex(gp_Pnt(1, 2, 3)).Vertex()
    doc = document(shape)
    geometry = doc.geometries['synthetic']
    pick = GeometryPick('synthetic', 'vertex', 1, (1., 2., 3.))
    counts = native_counts(monkeypatch)
    assert point_for_pick(doc, pick) == pytest.approx((1, 2, 3))
    BRep_Builder().UpdateVertex(shape, gp_Pnt(4, 5, 6), 1e-7)
    geometry.invalidate_exact_properties()
    assert point_for_pick(doc, GeometryPick('synthetic', 'vertex', 1)) == pytest.approx((4, 5, 6))
    assert counts['bounds'] == 2
    with pytest.raises(ValueError, match='顶点|一致'):
        point_for_pick(doc, pick)


def test_validated_native_root_bounds_seed_is_shared_without_reintegration(monkeypatch):
    doc = document(BRepPrimAPI_MakeBox(10, 8, 2).Shape())
    geometry = doc.geometries['synthetic']
    top = plane_face(geometry, 2, 2)
    # Simulate the validated worker/native integration entry, never Body.bbox.
    geometry._values_for(geometry.shape)['bounds'] = (0., 0., 0., 10., 8., 2.)
    counts = native_counts(monkeypatch)
    pick = pick_from_ray(doc, 'synthetic', 'face', top, (2, 3, 5), (0, 0, -1))
    assert pick.point == pytest.approx((2, 3, 2))
    assert counts['bounds'] == 0
    assert counts['selection_extrema'] == 1


def test_validated_bounds_seed_invalidates_when_native_root_moves(monkeypatch):
    doc = document(BRepPrimAPI_MakeBox(10, 8, 2).Shape())
    geometry = doc.geometries['synthetic']
    top = plane_face(geometry, 2, 2)
    geometry._values_for(geometry.shape)['bounds'] = (0., 0., 0., 10., 8., 2.)
    counts = native_counts(monkeypatch)
    resolve_pick(doc, GeometryPick('synthetic', 'face', top, (2., 3., 2.)))
    assert counts['bounds'] == 0
    shift = gp_Trsf()
    shift.SetTranslation(gp_Vec(0, 0, 4))
    geometry.shape.Move(TopLoc_Location(shift))
    geometry.faces = faces(geometry.shape)
    resolve_pick(doc, GeometryPick('synthetic', 'face', top, (2., 3., 6.)))
    assert counts['bounds'] == 1
    assert geometry._values_for(geometry.shape)['bounds'] == pytest.approx((0, 0, 4, 10, 8, 6))


def test_cold_bounds_populate_the_shared_native_root_entry(monkeypatch):
    doc = document(BRepPrimAPI_MakeBox(10, 8, 2).Shape())
    geometry = doc.geometries['synthetic']
    counts = native_counts(monkeypatch)
    assert selection._bounds(geometry) == pytest.approx((0, 0, 0, 10, 8, 2))
    values = geometry._values_for(geometry.shape)
    assert values.get('bounds') == pytest.approx((0, 0, 0, 10, 8, 2))
    assert isinstance(values['bounds'], tuple)
    assert counts['bounds'] == 1
