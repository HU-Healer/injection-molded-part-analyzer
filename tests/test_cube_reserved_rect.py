from types import SimpleNamespace

from ima.ui.view_cube import ViewCubeController


def test_cube_reserved_area_is_logical_and_fits_viewport():
    viewport = SimpleNamespace(width=lambda: 1000, height=lambda: 600)
    cube = ViewCubeController(viewport)
    rect = cube.logical_rect()
    assert rect.right() < 1000 and rect.top() == 0
    assert 120 <= rect.width() <= 150 and rect.height() == rect.width()
    viewport.width = lambda: 110
    rect = cube.logical_rect()
    assert rect.left() == 0 and rect.width() == 110
