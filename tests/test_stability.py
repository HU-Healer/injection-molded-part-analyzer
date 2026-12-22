from types import SimpleNamespace
from PySide6.QtCore import Qt
from OCP.TopAbs import TopAbs_EDGE
from ima.cad.topology import EdgeKey, explore
from ima.features.draft_check import check_draft
from ima.cad.step_reader import read_step
from ima.application.service import ApplicationService
from tests.cad_fixtures import plate, write_step


def test_edge_identity_and_collisions(monkeypatch):
    first, second = explore(plate(), TopAbs_EDGE)[:2]
    assert EdgeKey(first) == EdgeKey(first.Reversed())
    assert hash(EdgeKey(first)) == hash(EdgeKey(first.Reversed()))
    monkeypatch.setattr(EdgeKey, '__hash__', lambda self: 7)
    assert len({EdgeKey(first), EdgeKey(second), EdgeKey(first.Reversed())}) == 2


def test_measurement_source(tmp_path):
    import pytest
    from ima.cad.measurement_source import reopen, write_source
    source = write_step(plate(), tmp_path/'plate.step')
    doc = read_step(source)
    path = tmp_path/'source.json'
    digest = write_source(doc, path)
    assert reopen(path, digest).project.source_sha256 == doc.project.source_sha256
    source.write_bytes(source.read_bytes() + b'\n')
    with pytest.raises(ValueError):
        reopen(path, digest)
    path.write_bytes(b'[]')
    with pytest.raises(ValueError):
        reopen(path, digest)


def test_detached_draft_and_settings(tmp_path):
    source = write_step(plate(), tmp_path/'plate.step')
    preview = read_step(source, preview=True)
    doc = read_step(source)
    ApplicationService.carry_preview_settings(preview, doc)
    body = doc.project.bodies[0]
    body.settings.material['grade'] = 'changed'
    assert preview.project.bodies[0].settings.material.get('grade') != 'changed'
    geo = doc.geometries[body.id]
    other = geo.detached()
    assert not geo.shape.IsSame(other.shape)
    assert all(not a.IsSame(b) for a,b in zip(geo.faces, other.faces))
    assert check_draft(body,geo,(0,0,1),1) == check_draft(body,other,(0,0,1),1)


def test_viewer_failed_initialization(qt_app, monkeypatch):
    from ima.ui import viewport
    class Broken:
        def __init__(self,*args):
            raise RuntimeError('display unavailable')
    monkeypatch.setattr(viewport, 'OpenGl_GraphicDriver', Broken)
    v = viewport.CadViewport()
    v._initialize()
    assert not any((v.view, v.context, v.native_window, v.driver, v.viewer))
    v.paintEvent(None)
    v.resizeEvent(None)
    v.shutdown()


def test_plain_labels(qt_app):
    from ima.ui.widgets import Panel
    p = Panel()
    p.set_body(SimpleNamespace(name='Housing <PC+ABS>'))
    assert p.heading.textFormat() == p.note('x').textFormat() == Qt.PlainText


def test_empty_section_pick(qt_app):
    from ima.ui.viewport import CadViewport
    v = CadViewport()
    actor = object()
    v.section_edges.actors[actor] = 'part'
    v.context = SimpleNamespace(HasDetected=lambda: True, DetectedOwner=lambda: None)
    assert v.section_edges.detected() is None
    v.context.DetectedOwner = lambda: SimpleNamespace(Selectable=lambda: actor)
    v.context.MainSelector = lambda: SimpleNamespace(NbPicked=lambda: 0)
    assert v.section_edges.detected() is None
    v.context = None
    v.shutdown()
