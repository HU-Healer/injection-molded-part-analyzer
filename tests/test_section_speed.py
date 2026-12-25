"""Lifecycle and containment regressions for the small Windows build."""
from threading import Event

import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.gp import gp_Pln, gp_Pnt, gp_Dir

from ima.cad.section_process import SectionProcess, compute
from ima.cad.section_measure import contours
from ima.cad.section_cap import closed_cap, _closed_parts, _assemble
from ima.cad.topology import area
from tests.cad_fixtures import tube, compound


def test_separate_jobs_same_worker_and_changed_plane(tmp_path):
    session = SectionProcess()
    try:
        parts = {'a': BRepPrimAPI_MakeBox(4, 6, 8).Shape()}
        def cut(height):
            plane = gp_Pln(gp_Pnt(0, 0, height), gp_Dir(0, 0, 1))
            return compute(parts, plane, {'a'}, Event(), tmp_path, session=session)['a']
        assert area(cut(4)) == pytest.approx(24)
        pid = session.process.pid
        assert cut(10) is None
        assert session.process.pid == pid
        assert not list(session.root.glob('compute-section-*'))
    finally:
        session.close()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("normal", [(0,0,1), (.2,0,1), (0,.4,1), (0,-.3,-1)])
def test_exact_classification_matches_native(normal):
    plane = gp_Pln(gp_Pnt(0,0,6), gp_Dir(*normal))
    model = compound([tube(), BRepPrimAPI_MakeBox(gp_Pnt(11,1,0),2,3,12).Shape()])
    cut = contours(model, plane)
    rings, uncertain = _closed_parts(cut, lambda: False)
    reference = _assemble(plane, rings, uncertain, lambda: False, combined=False)
    actual = closed_cap(cut, plane)
    assert actual.NbChildren() == reference.NbChildren() == 2
    assert area(actual) == pytest.approx(area(reference), abs=1e-9)
