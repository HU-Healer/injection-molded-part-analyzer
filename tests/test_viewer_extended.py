"""Independent analytic expectations for the redistributable 0.3.4 input."""
import math

import pytest


def test_extended_input_has_two_holes_and_world_bounds(tmp_path):
    from ima.examples_viewer_034 import create_extended_input
    from ima.application.service import ApplicationService
    from ima.cad.length_measurements import measure_length
    from ima.cad.selection import GeometryPick
    from ima.viewer_verification import _target_reference

    path = create_extended_input(tmp_path)
    document = ApplicationService().import_step(path)
    assert len(document.project.bodies) == 2
    board = next(body for body in document.project.bodies if 'BOARD' in body.name)
    cylinder = next(body for body in document.project.bodies if 'CYLINDER' in body.name)
    assert board.volume_mm3 == pytest.approx(4800 - 72 * math.pi)
    assert cylinder.bbox == pytest.approx([59, 9, 0, 71, 21, 18])
    point = (20., 20., 4.)
    pick = GeometryPick(board.id, 'face', _target_reference(document, board.id, 'face', point), point)
    assert measure_length(document, 'face_outer_perimeter', [pick])[0].value == pytest.approx(140)
    assert measure_length(document, 'face_perimeter', [pick])[0].value == pytest.approx(140 + 12 * math.pi)
