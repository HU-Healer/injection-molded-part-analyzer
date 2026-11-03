"""Independent regression oracles from the CAD measurement spec review."""
import math

import pytest
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeVertex
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Lin, gp_Pln, gp_Pnt

from ima.cad.measurement_choices import smart_choices
from ima.cad.measurements import measure
from ima.cad.selection import GeometryPick
from ima.cad.step_reader import CadDocument
from ima.cad.topology import BodyGeometry, faces
from ima.domain.models import Body, Project


def document(*shapes):
    project = Project()
    geometries = {}
    for index, shape in enumerate(shapes):
        body_id = f'synthetic-{index}'
        fs = faces(shape)
        project.bodies.append(Body(id=body_id, name=body_id, kind='surface', face_count=len(fs)))
        geometries[body_id] = BodyGeometry(shape, fs)
    return CadDocument(project, geometries)


def pick(index, kind, point=None):
    return GeometryPick(f'synthetic-{index}', kind, 1, point)


def face_line():
    surface = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(), gp_Dir(0, 0, 1)), 0, 4, 0, 4).Face()
    edge = BRepBuilderAPI_MakeEdge(gp_Pnt(0, 0, 2), gp_Pnt(math.sqrt(3), 0, 3)).Edge()
    return document(surface, edge), [pick(0, 'face', (1, 1, 0)), pick(1, 'edge', (0, 0, 2))]


def test_face_then_line_smart_angle_is_thirty_degrees_and_preserves_source_order():
    doc, picks = face_line()
    choices = smart_choices(doc, 'angle', picks)
    assert choices[0].tool == 'line_plane_angle'
    assert choices[0].results[0].value == pytest.approx(30)
    assert choices[0].results[0].picks == tuple(picks)
    assert choices[0].source_order == (1, 0)


def test_face_then_line_offers_finite_two_and_infinite_zero_with_original_refs():
    doc, picks = face_line()
    choices = [item for item in smart_choices(doc, 'distance', picks) if item.tool == 'line_face']
    values = {choice.reference: choice.results[0].value for choice in choices}
    assert values == pytest.approx({'finite': 2, 'support': 0})
    assert all(choice.results[0].picks == tuple(picks) for choice in choices)


def test_two_circles_offer_both_axis_to_finite_curve_roles():
    c0 = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(), gp_Dir(0, 0, 1)), 2)).Edge()
    c1 = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(10, 0, 3), gp_Dir(1, 0, 0)), 5)).Edge()
    doc, picks = document(c0, c1), [pick(0, 'edge'), pick(1, 'edge')]
    choices = [choice for choice in smart_choices(doc, 'distance', picks)
               if choice.tool == 'axis_line' and choice.reference == 'finite']
    assert sorted(choice.results[0].value for choice in choices) == pytest.approx([3, 10])
    assert {choice.source_order for choice in choices} == {(0, 1), (1, 0)}
    assert len({choice.key for choice in choices}) == 2
    assert all(choice.results[0].picks == tuple(picks) for choice in choices)


def test_old_length_and_smart_length_reject_unbounded_native_edge():
    edge = BRepBuilderAPI_MakeEdge(gp_Lin(gp_Pnt(), gp_Dir(1, 0, 0))).Edge()
    doc, picks = document(edge), [pick(0, 'edge')]
    with pytest.raises(ValueError, match='有限|修剪|适用'):
        measure(doc, 'length', picks)
    with pytest.raises(ValueError, match='有限|修剪|适用'):
        smart_choices(doc, 'length', picks)


@pytest.mark.parametrize('coordinate', [math.nan, math.inf, -math.inf])
def test_point_angles_reject_nonfinite_native_vertices(coordinate):
    vertices = [BRepBuilderAPI_MakeVertex(gp_Pnt(*xyz)).Vertex()
                for xyz in ((coordinate, 0, 0), (0, 0, 0), (0, 1, 0))]
    doc = document(*vertices)
    picks = [pick(index, 'vertex') for index in range(3)]
    with pytest.raises(ValueError, match='有限|坐标'):
        measure(doc, 'point_angle', picks)
    with pytest.raises(ValueError, match='有限|坐标|适用'):
        smart_choices(doc, 'angle', picks)
