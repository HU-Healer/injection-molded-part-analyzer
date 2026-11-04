from types import SimpleNamespace

import pytest
from OCP.TopLoc import TopLoc_Location
from OCP.gp import gp_Trsf, gp_Vec

from tests.cad_fixtures import plate
from tests.view_cad_fixtures import parsed_document


def test_reader_retains_native_bounds_without_trusting_project_metadata(tmp_path, monkeypatch):
    import ima.cad.topology as topology
    document = parsed_document(tmp_path, plate())
    body = document.project.bodies[0]
    geometry = document.geometries[body.id]
    body.bbox = [900.] * 6
    monkeypatch.setattr(topology, 'bounds', lambda *_: pytest.fail('repeated root AddOptimal'))
    assert geometry.exact_bounds() == pytest.approx((0, 0, 0, 20, 10, 2))
    assert geometry._values_for(geometry.shape)['source_bounds_s'] >= 0


def test_object_properties_and_display_bbox_share_verified_native_bounds(tmp_path, monkeypatch):
    import ima.cad.model_properties as properties_module
    import ima.cad.topology as topology
    from ima.ui.bounding_box import BoundingBoxOverlay
    from ima.cad.selection import GeometryPick
    document = parsed_document(tmp_path, plate())
    body = document.project.bodies[0]
    body.bbox = [900.] * 6
    monkeypatch.setattr(topology, 'bounds', lambda *_: pytest.fail('repeated root AddOptimal'))
    monkeypatch.setattr(properties_module, 'bounds', lambda *_: pytest.fail('uncached properties bounds'))
    for options in ({}, {'body_id': body.id}, {'pick': GeometryPick(body.id, 'body')}):
        assert properties_module.properties(document, **options)['bbox_mm'] == pytest.approx((0, 0, 0, 20, 10, 2))
    overlay = BoundingBoxOverlay(SimpleNamespace(document=document))
    assert overlay._original_box([body]) == pytest.approx((0, 0, 0, 20, 10, 2))


def test_geometry_location_change_invalidates_original_bounds(tmp_path):
    document = parsed_document(tmp_path, plate())
    body = document.project.bodies[0]
    geometry = document.geometries[body.id]
    transform = gp_Trsf()
    transform.SetTranslation(gp_Vec(30, 0, 0))
    geometry.shape.Move(TopLoc_Location(transform))
    assert geometry.exact_bounds() == pytest.approx((30, 0, 0, 50, 10, 2))
