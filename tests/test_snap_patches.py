import numpy as np
import pytest

from ima.ui.snap_patches import shell_panel, triangulate


def test_panel_excludes_upper_wall_but_keeps_upright_and_lip():
    assert shell_panel(np.array([[-.4,-11,-3],[.8,-5,3]]), 4.)
    assert not shell_panel(np.array([[-.4,-11,3],[.8,-5,4]]), 4.)
    assert not shell_panel(np.array([[-.4,-3,-3],[.8,1,3]]), 4.)


def test_concave_attachment_keeps_notch_and_uses_only_boundary_vertices():
    points = np.array([(0,0,0),(4,0,0),(4,4,0),(3,4,.01),
                       (3,1,0),(1,1,0),(1,4,0),(0,4,0)], float)
    for loop in (points, points[::-1]):
        triangles = triangulate(loop)
        assert len(triangles) == 6
        area = 0.
        for indices in triangles:
            a,b,c = loop[list(indices),:2]
            area += abs(np.linalg.det([b-a,c-a])) / 2
        assert area == pytest.approx(10.)
