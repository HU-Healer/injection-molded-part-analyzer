"""Synthetic source-to-decoder geometry and physical transport guards."""
import importlib.util
import io
import math
import struct

import pytest

from OCP.BRep import (
    BRep_Builder, BRep_Curve3D, BRep_CurveOn2Surfaces,
    BRep_CurveOnSurface, BRep_PointOnCurve, BRep_PointOnCurveOnSurface,
    BRep_PointOnSurface,
)
from OCP.BinTools import BinTools, BinTools_CurveSet, BinTools_SurfaceSet
from OCP.Geom import (
    Geom_BezierCurve, Geom_BezierSurface, Geom_Circle, Geom_ConicalSurface,
    Geom_CylindricalSurface, Geom_Ellipse, Geom_Hyperbola, Geom_Line,
    Geom_Parabola, Geom_Plane, Geom_RectangularTrimmedSurface,
    Geom_SphericalSurface, Geom_ToroidalSurface,
)
from OCP.Geom2d import Geom2d_Line
from OCP.GeomAbs import GeomAbs_C0
from OCP.GeomTools import GeomTools_CurveSet, GeomTools_SurfaceSet
from OCP.TColgp import TColgp_Array1OfPnt, TColgp_Array2OfPnt
from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import (
    TopoDS, TopoDS_Edge, TopoDS_Face, TopoDS_Shape, TopoDS_Vertex, TopoDS_Wire,
)
from OCP.gp import (
    gp_Ax1, gp_Ax2, gp_Ax3, gp_Dir, gp_Dir2d, gp_Pnt, gp_Pnt2d, gp_Trsf, gp_Vec,
)

from ima.cad.cache_identity import CacheIdentityError, _matrix, _native_state
from ima.cad.topology import BodyGeometry, explore, faces


BBOX = [-40.0, -40.0, -40.0, 40.0, 40.0, 40.0]


def _validate(source, predicted, bbox=BBOX):
    assert importlib.util.find_spec("ima.cad.cache_geometry") is not None, "geometry prediction validator is missing"
    from ima.cad.cache_geometry import validate_geometry_prediction
    return validate_geometry_prediction(source, predicted, bbox)


def _axis():
    # Seed 0 of a reproducible random axis: a second gp_Dir normalization
    # changes its doubles. GeomTools set streams preserve those 17 digits.
    return gp_Ax3(gp_Pnt(3, 7, 11), gp_Dir(.6888437030500962, .515908805880605, -.15885683833831), gp_Dir(.31, .97, .231))


def _line():
    position = _axis()
    return Geom_Line(gp_Ax1(position.Location(), position.Direction()))


def _plane():
    return Geom_Plane(_axis())


def _face(surface=None, edge_reps=(), point_reps=(), location=None):
    builder = BRep_Builder()
    face = TopoDS_Face()
    builder.MakeFace(face, surface if surface is not None else Geom_Plane(gp_Ax3()), TopLoc_Location(), 1e-7)
    if edge_reps or point_reps:
        edge, wire = TopoDS_Edge(), TopoDS_Wire()
        builder.MakeEdge(edge)
        for rep in edge_reps:
            edge.TShape().ChangeCurves().Append(rep)
        if point_reps:
            vertex = TopoDS_Vertex()
            builder.MakeVertex(vertex, gp_Pnt(), 1e-7)
            for rep in point_reps:
                vertex.TShape().ChangePoints().Append(rep)
            builder.Add(edge, vertex)
        builder.MakeWire(wire)
        builder.Add(wire, edge)
        builder.Add(face, wire)
    if location is not None:
        face = TopoDS.Face_s(face.Moved(location))
    return BodyGeometry(face, [face])


def _curve_rep(curve=None, start=-5.0, stop=9.0):
    rep = BRep_Curve3D(curve if curve is not None else _line(), TopLoc_Location())
    rep.SetRange(start, stop)
    return rep


def _roundtrip(geometry):
    stream = io.BytesIO()
    BinTools.Write_s(geometry.shape, stream)
    result = TopoDS_Shape()
    BinTools.Read_s(result, io.BytesIO(stream.getvalue()))
    return BodyGeometry(result, faces(result))


def _primitive_decode(primitive, surface=True):
    table = BinTools_SurfaceSet() if surface else BinTools_CurveSet()
    table.Add(primitive)
    stream = io.BytesIO()
    table.Write(stream)
    decoded = type(table)()
    decoded.Read(io.BytesIO(stream.getvalue()))
    return decoded.Surface(1) if surface else decoded.Curve(1)


def _strict(primitive, surface=True):
    table = GeomTools_SurfaceSet() if surface else GeomTools_CurveSet()
    table.Add(primitive)
    stream = io.BytesIO()
    table.Write(stream)
    return stream.getvalue()


def test_native_plane_and_line_axis_reconstruction_passes():
    source = _face(_plane(), [_curve_rep()])
    predicted = _roundtrip(source)
    assert _strict(_plane()) != _strict(_primitive_decode(_plane()))
    assert _strict(_line(), False) != _strict(_primitive_decode(_line(), False), False)
    report = _validate(source, predicted)
    assert report["axis_reconstructions"] >= 2


@pytest.mark.parametrize("kind", ["cylinder", "cone", "sphere", "torus", "circle", "ellipse", "hyperbola", "parabola"])
def test_all_supported_analytic_primitives_use_the_native_prediction(kind):
    axis = _axis()
    ax2 = gp_Ax2(axis.Location(), axis.Direction(), axis.XDirection())
    primitives = {
        "cylinder": lambda: Geom_CylindricalSurface(axis, 3.0),
        "cone": lambda: Geom_ConicalSurface(axis, .4, 3.0),
        "sphere": lambda: Geom_SphericalSurface(axis, 3.0),
        "torus": lambda: Geom_ToroidalSurface(axis, 7.0, 2.0),
        "circle": lambda: Geom_Circle(ax2, 3.0),
        "ellipse": lambda: Geom_Ellipse(ax2, 4.0, 2.0),
        "hyperbola": lambda: Geom_Hyperbola(ax2, 4.0, 2.0),
        "parabola": lambda: Geom_Parabola(ax2, 2.0),
    }
    primitive = primitives[kind]()
    geometry = _face(edge_reps=[_curve_rep(primitive)]) if kind in {"circle", "ellipse", "hyperbola", "parabola"} else _face(primitive)
    _validate(geometry, _roundtrip(geometry))


def test_single_ulp_radius_change_is_rejected():
    source = Geom_CylindricalSurface(_axis(), 3.0)
    modified = _primitive_decode(source)
    modified.SetRadius(math.nextafter(source.Radius(), math.inf))
    with pytest.raises(CacheIdentityError, match="几何|参数"):
        _validate(_face(source), _face(modified))


@pytest.mark.parametrize("kind", ["plane", "line"])
def test_axis_changes_that_are_not_the_exact_native_prediction_are_rejected(kind):
    source = _plane() if kind == "plane" else _line()
    modified = _primitive_decode(source, kind == "plane")
    modified.Rotate(gp_Ax1(gp_Pnt(), gp_Dir(1, 2, 3)), 1e-12)
    pair = (_face(source), _face(modified)) if kind == "plane" else (_face(edge_reps=[_curve_rep(source)]), _face(edge_reps=[_curve_rep(modified)]))
    with pytest.raises(CacheIdentityError, match="几何|原生|预测"):
        _validate(*pair)


def _bezier():
    points = TColgp_Array2OfPnt(1, 2, 1, 2)
    for i in (1, 2):
        for j in (1, 2):
            points.SetValue(i, j, gp_Pnt(i, j, i * j * .1))
    return Geom_BezierSurface(points)


def test_nonanalytic_pole_changes_are_rejected():
    source = _bezier()
    modified = source.Copy()
    modified.SetPole(1, 1, gp_Pnt(math.nextafter(1.0, math.inf), 1, .1))
    with pytest.raises(CacheIdentityError, match="几何|解析"):
        _validate(_face(source), _face(modified))


def test_nonanalytic_curve_pole_changes_are_rejected():
    points = TColgp_Array1OfPnt(1, 3)
    for index in (1, 2, 3):
        points.SetValue(index, gp_Pnt(index, index * index, 0))
    source = Geom_BezierCurve(points)
    modified = source.Copy()
    modified.SetPole(1, gp_Pnt(math.nextafter(1.0, math.inf), 1, 0))
    with pytest.raises(CacheIdentityError, match="几何|解析"):
        _validate(_face(edge_reps=[_curve_rep(source, 0, 1)]), _face(edge_reps=[_curve_rep(modified, 0, 1)]))


def test_wrapper_axis_changes_are_rejected_even_if_native_decoding_caused_them():
    source = Geom_RectangularTrimmedSurface(_plane(), -3, 5, -4, 6)
    modified = _primitive_decode(source)
    assert _strict(source) != _strict(modified)
    with pytest.raises(CacheIdentityError, match="几何|解析"):
        _validate(_face(source), _face(modified))


def test_curve2d_changes_are_rejected():
    surface = Geom_Plane(gp_Ax3())
    before = Geom2d_Line(gp_Pnt2d(1, 2), gp_Dir2d(1, 0))
    after = Geom2d_Line(gp_Pnt2d(math.nextafter(1.0, math.inf), 2), gp_Dir2d(1, 0))
    first = BRep_CurveOnSurface(before, surface, TopLoc_Location())
    second = BRep_CurveOnSurface(after, surface, TopLoc_Location())
    first.SetRange(0, 3)
    second.SetRange(0, 3)
    with pytest.raises(CacheIdentityError, match="几何|二维"):
        _validate(_face(surface, [first]), _face(surface, [second]))


@pytest.mark.parametrize("name", ["sphere-seam", "torus-seams", "cone-degenerate"])
def test_seams_and_degenerate_edges_without_3d_curves_remain_legal(name):
    from scripts.diagnose_cache_roundtrip import synthetic_shapes
    shape = next(shape for kind, shape in synthetic_shapes() if kind == name)
    source = BodyGeometry(shape, faces(shape))
    _validate(source, _roundtrip(source))


@pytest.mark.parametrize("name", [
    "shared-edges-hole", "nurbs-solid", "bspline-free", "bspline-trim",
    "located-surface", "located-box", "located-cylinder", "compound-location",
    "powered-location", "transformed-nurbs", "reversed-nurbs",
])
def test_native_decode_preserves_other_synthetic_geometries(name):
    from scripts.diagnose_cache_roundtrip import synthetic_shapes
    from ima.cad.topology import bounds
    shape = next(shape for kind, shape in synthetic_shapes() if kind == name)
    source = BodyGeometry(shape, faces(shape))
    _validate(source, _roundtrip(source), bounds(shape))


@pytest.mark.parametrize("kind", ["sphere", "torus"])
def test_mesh_and_polygon_references_do_not_require_fake_geometry(kind):
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere, BRepPrimAPI_MakeTorus
    shape = BRepPrimAPI_MakeSphere(13).Shape() if kind == "sphere" else BRepPrimAPI_MakeTorus(24, 5).Shape()
    BRepMesh_IncrementalMesh(shape, .08, False, .25, True)
    source = BodyGeometry(shape, faces(shape))
    _validate(source, _roundtrip(source))


@pytest.mark.parametrize("container", ["edges", "vertices", "edge_reps", "point_reps"])
def test_ordered_representation_counts_do_not_ignore_tails(container):
    source = _face(edge_reps=[_curve_rep()], point_reps=[BRep_PointOnSurface(0, 0, Geom_Plane(gp_Ax3()), TopLoc_Location())])
    predicted = _roundtrip(source)
    face = predicted.faces[0]
    edge = TopoDS.Edge_s(explore(face, TopAbs_EDGE)[0])
    vertex = TopoDS.Vertex_s(explore(face, TopAbs_VERTEX)[0])
    if container == "edge_reps":
        edge.TShape().ChangeCurves().Append(_curve_rep())
    elif container == "point_reps":
        vertex.TShape().ChangePoints().Append(BRep_PointOnSurface(1, 2, Geom_Plane(gp_Ax3()), TopLoc_Location()))
    elif container == "vertices":
        extra = TopoDS_Vertex()
        BRep_Builder().MakeVertex(extra, gp_Pnt(1, 0, 0), 1e-7)
        edge.Free(True)
        BRep_Builder().Add(edge, extra)
    else:
        extra, wire = TopoDS_Edge(), TopoDS_Wire()
        builder = BRep_Builder()
        builder.MakeEdge(extra)
        builder.MakeWire(wire)
        builder.Add(wire, extra)
        builder.Add(face, wire)
    with pytest.raises(CacheIdentityError, match="数量|引用"):
        _validate(source, predicted)


@pytest.mark.parametrize("kind", ["regularity_second_surface", "vertex_curve", "vertex_pcurve", "vertex_surface"])
def test_every_geometry_reference_is_checked(kind):
    def geometry(changed):
        surface = Geom_Plane(gp_Ax3())
        other = Geom_CylindricalSurface(gp_Ax3(), 2.0 + (1e-5 if changed else 0))
        curve = Geom_Circle(gp_Ax2(), 2.0 + (1e-5 if changed else 0))
        pcurve = Geom2d_Line(gp_Pnt2d(1 + (1e-5 if changed else 0), 2), gp_Dir2d(1, 0))
        if kind == "regularity_second_surface":
            return _face(surface, [BRep_CurveOn2Surfaces(surface, other, TopLoc_Location(), TopLoc_Location(), GeomAbs_C0)])
        point = BRep_PointOnCurve(1, curve, TopLoc_Location()) if kind == "vertex_curve" else BRep_PointOnCurveOnSurface(1, pcurve, surface, TopLoc_Location()) if kind == "vertex_pcurve" else BRep_PointOnSurface(1, 2, other, TopLoc_Location())
        return _face(surface, [_curve_rep(Geom_Line(gp_Ax1()))], [point])
    with pytest.raises(CacheIdentityError, match="几何|参数"):
        _validate(geometry(False), geometry(True))


def test_large_primitive_origin_cancellation_is_rejected_despite_small_world_frame():
    point = gp_Pnt(1e14, 2e14, -3e14)
    axis = _axis()
    axis.SetLocation(point)
    translation = gp_Trsf()
    translation.SetTranslation(gp_Vec(-point.X(), -point.Y(), -point.Z()))
    source = _face(Geom_Plane(axis), location=TopLoc_Location(translation))
    predicted = _roundtrip(source)
    with pytest.raises(CacheIdentityError, match="保护|偏差"):
        _validate(source, predicted, [-20, -20, -20, 20, 20, 20])


def test_finite_line_ranges_guard_direction_error_at_actual_endpoints():
    source = _face(edge_reps=[_curve_rep(start=1e14, stop=1e14 + 20)])
    with pytest.raises(CacheIdentityError, match="保护|偏差"):
        _validate(source, _roundtrip(source))


def test_unchanged_large_primitive_origin_cancellation_is_legal():
    point = gp_Pnt(1e14, 2e14, -3e14)
    translation = gp_Trsf()
    translation.SetTranslation(gp_Vec(-point.X(), -point.Y(), -point.Z()))
    source = _face(Geom_Plane(gp_Ax3(point, gp_Dir(0, 0, 1))), location=TopLoc_Location(translation))
    # A native Read may change the location's Form decomposition even when
    # Value() is unchanged. This case deliberately keeps native state exact.
    _validate(source, source)


def test_world_axis_overflow_is_rejected_even_when_raw_axis_and_location_are_unchanged():
    translation = gp_Trsf()
    translation.SetTranslation(gp_Vec(1e308, 0, 0))
    source = _face(Geom_Plane(gp_Ax3(gp_Pnt(1e308, 0, 0), gp_Dir(0, 0, 1))), location=TopLoc_Location(translation))
    with pytest.raises(CacheIdentityError, match="几何|有限"):
        _validate(source, source)


@pytest.mark.parametrize("place", ["surface", "vertex", "range", "pole"])
def test_nonfinite_geometry_is_rejected(place):
    source = _face()
    if place == "surface":
        source = _face(Geom_Plane(gp_Ax3(gp_Pnt(math.nan, 0, 0), gp_Dir(0, 0, 1))))
    elif place == "vertex":
        source = _face(edge_reps=[_curve_rep()], point_reps=[BRep_PointOnSurface(0, 0, Geom_Plane(gp_Ax3()), TopLoc_Location())])
        vertex = TopoDS.Vertex_s(explore(source.faces[0], TopAbs_VERTEX)[0])
        vertex.TShape().Pnt(gp_Pnt(math.nan, 0, 0))
    elif place == "range":
        source = _face(edge_reps=[_curve_rep(start=0, stop=math.inf)])
    else:
        surface = _bezier()
        surface.SetPole(1, 1, gp_Pnt(1, math.inf, 0))
        source = _face(surface)
    with pytest.raises(CacheIdentityError, match="有限|几何|偏差"):
        _validate(source, source)


@pytest.mark.parametrize("payload,expected_token", [
    ("000000000000f8ff", b"-nan(ind)"),
    ("010000000000f07f", b"nan(snan)"),
    ("010000000000f0ff", b"-nan(snan)"),
])
def test_windows_native_nan_payload_spellings_are_rejected(payload, expected_token):
    bad_number = struct.unpack("<d", bytes.fromhex(payload))[0]
    assert math.isnan(bad_number)
    surface = _bezier()
    surface.SetPole(1, 1, gp_Pnt(1, bad_number, 0))
    assert expected_token in _strict(surface).split()
    geometry = _face(surface)
    with pytest.raises(CacheIdentityError, match="有限|几何"):
        _validate(geometry, geometry)


def test_hidden_native_transform_state_changes_are_not_skipped():
    point = gp_Pnt(1e14, 2e14, -3e14)
    rotation = gp_Trsf()
    rotation.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(.7160594486272742, -.8950391231113886, .508363982317569)), 1.0675697346625794)
    plane = Geom_Plane(gp_Ax3(point, gp_Dir(0, 0, 1)))
    source = _face(plane, location=TopLoc_Location(rotation))
    predicted = _roundtrip(source)
    before = source.faces[0].Location().Transformation()
    after = predicted.faces[0].Location().Transformation()
    assert _matrix(before) == _matrix(after)
    assert _native_state(before) != _native_state(after)
    with pytest.raises(CacheIdentityError, match="保护|偏差"):
        _validate(source, predicted, BBOX)


@pytest.mark.parametrize("bad_bbox", [[0, 0, 0, math.inf, 1, 1], [0, 0, 0, 1, 1], [1, 0, 0, 0, 1, 1]])
def test_nonfinite_or_invalid_bbox_is_rejected(bad_bbox):
    geometry = _face()
    with pytest.raises(CacheIdentityError, match="范围|有限"):
        _validate(geometry, geometry, bad_bbox)
