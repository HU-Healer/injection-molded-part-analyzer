"""OCCT appearance policy, independent of project data and viewport lifecycle.

Call these functions on the GUI thread. They never display objects, mesh shapes,
or change geometry/source colours. RGB values use OCCT's linear RGB space.
"""
from dataclasses import dataclass, replace
from typing import Literal, Sequence

from OCP.AIS import AIS_Shape
from OCP.Aspect import Aspect_TOL_SOLID, Aspect_TOHM_COLOR
from OCP.GeomAbs import GeomAbs_C2
from OCP.Graphic3d import (
    Graphic3d_MaterialAspect, Graphic3d_NameOfMaterial_Plastified,
    Graphic3d_TypeOfBackfacingModel_DoubleSided,
)
from OCP.Prs3d import (
    Prs3d_IsoAspect, Prs3d_LineAspect,
    Prs3d_TypeOfHighlight_Dynamic, Prs3d_TypeOfHighlight_LocalDynamic,
    Prs3d_TypeOfHighlight_Selected, Prs3d_TypeOfHighlight_LocalSelected,
)
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB


RGB = tuple[float, float, float]


@dataclass(frozen=True)
class RenderStyle:
    name: str
    surface_color: RGB | None
    background_color: RGB = (0.855, 0.855, 0.855)
    edge_color: RGB = (0.065, 0.065, 0.065)
    edge_width: float = 1.15
    selected_color: RGB = (0.045, 0.08, 0.12)
    hover_color: RGB = (0.10, 0.15, 0.20)
    selected_width: float = 2.6
    hover_width: float = 2.2


GREY_STYLE = RenderStyle(name="clear", surface_color=(0.60, 0.60, 0.60))
SOURCE_STYLE = replace(GREY_STYLE, name="source", surface_color=None)


def _resolve_style(style: str | RenderStyle) -> RenderStyle:
    if isinstance(style, RenderStyle):
        return style
    try:
        return {"clear": GREY_STYLE, "source": SOURCE_STYLE}[style]
    except (KeyError, TypeError):
        raise ValueError(f"Unknown render style: {style!r}") from None


def _color(rgb: Sequence[float]) -> Quantity_Color:
    return Quantity_Color(*rgb, Quantity_TOC_RGB)


def _set_edges(drawer, rgb: RGB, width: float) -> None:
    # AIS_Shape.SetColor also colours free/shared edges. Reapply independent
    # dark aspects afterwards so source colours cannot wash out CAD detail.
    for setter in (
        drawer.SetFaceBoundaryAspect, drawer.SetFreeBoundaryAspect,
        drawer.SetUnFreeBoundaryAspect, drawer.SetWireAspect,
        drawer.SetLineAspect, drawer.SetSeenLineAspect,
    ):
        setter(Prs3d_LineAspect(_color(rgb), Aspect_TOL_SOLID, width))
    drawer.SetFaceBoundaryDraw(True)
    drawer.SetFreeBoundaryDraw(True)
    drawer.SetUnFreeBoundaryDraw(True)
    drawer.SetWireDraw(True)
    drawer.SetFaceBoundaryUpperContinuity(GeomAbs_C2)
    # Surface parameter isolines are not CAD edges and make curved faces noisy.
    drawer.SetUIsoAspect(Prs3d_IsoAspect(_color(rgb), Aspect_TOL_SOLID, width, 0))
    drawer.SetVIsoAspect(Prs3d_IsoAspect(_color(rgb), Aspect_TOL_SOLID, width, 0))
    drawer.SetIsoOnPlane(False)
    drawer.SetIsoOnTriangulation(False)


def edge_hover(context, style, enabled):
    appearance = _resolve_style(style)
    drawer = context.HighlightStyle(Prs3d_TypeOfHighlight_LocalDynamic)
    rgb = (1., .012, .06) if enabled else appearance.hover_color
    drawer.SetColor(_color(rgb))
    _set_edges(drawer, rgb, 5. if enabled else appearance.hover_width)


def configure_view(context, view, style: str | RenderStyle = "clear") -> None:
    """Configure background, CAD edges, and wire-only hover/selection.

    Existing OCCT highlight drawers are modified in place to retain their
    depth-layer configuration. A wire presentation overlays the shaded actor;
    selection therefore does not replace its surface with a bright solid fill.
    No redraw is requested, allowing initialization and batched GUI display.
    """
    appearance = _resolve_style(style)
    _set_edges(context.DefaultDrawer(), appearance.edge_color, appearance.edge_width)
    for kind, rgb, width in (
        (Prs3d_TypeOfHighlight_Selected, appearance.selected_color, appearance.selected_width),
        (Prs3d_TypeOfHighlight_LocalSelected, appearance.selected_color, appearance.selected_width),
        (Prs3d_TypeOfHighlight_Dynamic, appearance.hover_color, appearance.hover_width),
        (Prs3d_TypeOfHighlight_LocalDynamic, appearance.hover_color, appearance.hover_width),
    ):
        drawer = context.HighlightStyle(kind)
        drawer.SetMethod(Aspect_TOHM_COLOR)
        drawer.SetDisplayMode(0)
        drawer.SetColor(_color(rgb))
        drawer.SetTransparency(0.0)
        _set_edges(drawer, rgb, width)
    view.SetBackgroundColor(_color(appearance.background_color))


def make_actor(shape, source_color: Sequence[float], kind: Literal["solid", "surface"],
               style: str | RenderStyle = "clear") -> AIS_Shape:
    """Create a styled, undisplayed actor; the caller owns context/display."""
    actor = AIS_Shape(shape)
    apply_actor_style(actor, source_color, kind, style)
    return actor


def apply_actor_style(actor: AIS_Shape, source_color: Sequence[float],
                      kind: Literal["solid", "surface"],
                      style: str | RenderStyle = "clear") -> None:
    """Set appearance only; preserve source colour, shape, and surface semantics.

    Both solids and open surfaces are opaque and double sided. This is solely
    a display choice and never sews surfaces or gives them physical thickness.
    For an already displayed actor the caller should Redisplay it afterwards.
    """
    appearance = _resolve_style(style)
    rgb = appearance.surface_color if appearance.surface_color is not None else source_color
    material = Graphic3d_MaterialAspect(Graphic3d_NameOfMaterial_Plastified)
    material.SetDiffuseColor(_color((0.8, 0.8, 0.8)))
    material.SetSpecularColor(_color((0.025, 0.025, 0.025)))
    material.SetShininess(0.08)
    actor.SetMaterial(material)
    actor.SetColor(_color(rgb))
    actor.SetTransparency(0.0)
    actor.SetDisplayMode(1)
    drawer = actor.Attributes()
    drawer.ShadingAspect().Aspect().SetFaceCulling(Graphic3d_TypeOfBackfacingModel_DoubleSided)
    _set_edges(drawer, appearance.edge_color, appearance.edge_width)
