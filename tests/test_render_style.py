"""Appearance regressions on real OCCT actors, without an OpenGL window."""
import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.Graphic3d import Graphic3d_TypeOfBackfacingModel_DoubleSided
from OCP.Prs3d import (
    Prs3d_Drawer, Prs3d_TypeOfHighlight_Dynamic,
    Prs3d_TypeOfHighlight_LocalDynamic, Prs3d_TypeOfHighlight_Selected,
    Prs3d_TypeOfHighlight_LocalSelected,
)
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB


def actor_color(actor):
    color = Quantity_Color()
    actor.Color(color)
    return color.Values(Quantity_TOC_RGB)


@pytest.mark.parametrize("kind", ["solid", "surface"])
def test_clear_style_preserves_source_and_uses_opaque_grey_with_dark_edges(kind):
    from ima.ui.render_style import GREY_STYLE, make_actor

    shape = BRepPrimAPI_MakeBox(20, 10, 2).Shape()
    source = [0.82, 0.21, 0.55]
    actor = make_actor(shape, source, kind)
    assert source == [0.82, 0.21, 0.55]
    assert actor.Shape().IsSame(shape)
    assert actor_color(actor) == pytest.approx(GREY_STYLE.surface_color)
    assert actor.Transparency() == 0
    assert actor.DisplayMode() == 1
    drawer = actor.Attributes()
    assert drawer.FaceBoundaryDraw()
    assert drawer.FreeBoundaryDraw()
    assert drawer.UnFreeBoundaryDraw()
    assert drawer.FaceBoundaryAspect().Aspect().Color().Values(Quantity_TOC_RGB) == pytest.approx(GREY_STYLE.edge_color)
    assert max(drawer.FaceBoundaryAspect().Aspect().Color().Values(Quantity_TOC_RGB)) < min(actor_color(actor)) / 3
    assert drawer.UIsoAspect().Number() == drawer.VIsoAspect().Number() == 0
    fill = drawer.ShadingAspect().Aspect()
    assert fill.FaceCulling() == Graphic3d_TypeOfBackfacingModel_DoubleSided
    assert max(fill.FrontMaterial().SpecularColor().Values(Quantity_TOC_RGB)) <= 0.06
    # OCCT's Plastified preset has only 0.24 diffuse reflectance; combined
    # with the actor colour it makes a mid-grey model almost charcoal.
    assert min(fill.FrontMaterial().DiffuseColor().Values(Quantity_TOC_RGB)) >= 0.75


def test_source_style_can_be_restored_without_changing_geometry_or_source():
    from ima.ui.render_style import apply_actor_style, make_actor

    shape = BRepPrimAPI_MakeBox(20, 10, 2).Shape()
    source = [0.82, 0.21, 0.55]
    actor = make_actor(shape, source, "solid")
    apply_actor_style(actor, source, "solid", "source")
    assert actor_color(actor) == pytest.approx(source)
    assert actor.Shape().IsSame(shape)
    assert source == [0.82, 0.21, 0.55]
    apply_actor_style(actor, source, "solid", "clear")
    assert actor_color(actor) != pytest.approx(source)
    assert source == [0.82, 0.21, 0.55]


def test_unknown_style_does_not_partially_restyle_actor():
    from ima.ui.render_style import apply_actor_style, make_actor

    source = [0.82, 0.21, 0.55]
    actor = make_actor(BRepPrimAPI_MakeBox(1, 1, 1).Shape(), source, "solid")
    before = actor_color(actor)
    with pytest.raises(ValueError, match="style"):
        apply_actor_style(actor, source, "solid", "missing")
    assert actor_color(actor) == before


def test_view_configuration_uses_wire_highlights_for_global_and_face_selection():
    from ima.ui.render_style import GREY_STYLE, configure_view

    # Drawers are real OCCT objects. The context/view stand-ins avoid opening
    # an OpenGL window in this unit test; the native sample script covers that.
    class Context:
        drawer = Prs3d_Drawer()
        highlights = {kind: Prs3d_Drawer() for kind in (
            Prs3d_TypeOfHighlight_Dynamic, Prs3d_TypeOfHighlight_LocalDynamic,
            Prs3d_TypeOfHighlight_Selected, Prs3d_TypeOfHighlight_LocalSelected,
        )}

        def DefaultDrawer(self):
            return self.drawer

        def HighlightStyle(self, kind):
            return self.highlights[kind]

    class View:
        background = None

        def SetBackgroundColor(self, color):
            self.background = color

    context, view = Context(), View()
    configure_view(context, view)
    assert view.background.Values(Quantity_TOC_RGB) == pytest.approx(GREY_STYLE.background_color)
    assert context.drawer.FaceBoundaryDraw()
    for kind, drawer in context.highlights.items():
        assert drawer.DisplayMode() == 0
        assert drawer.Transparency() == 0
        assert max(drawer.Color().Values(Quantity_TOC_RGB)) < 0.25
        assert drawer.WireAspect().Aspect().Width() >= 2
