"""Real shaded OCCT pixels verify that transparency and CAD edges combine."""
from copy import deepcopy
import importlib.util
from itertools import combinations
import json
import math
from types import SimpleNamespace

import pytest

from tests.test_bounding_box import EVIDENCE, capture, document, native_view  # shared native host/fixture
from ima.cad.topology import face_fingerprints
from ima.ui.render_style import apply_actor_style


def appearance(viewport):
    assert importlib.util.find_spec("ima.ui.model_appearance") is not None, "ModelAppearance module is missing"
    from ima.ui.model_appearance import ModelAppearance
    controller = ModelAppearance(viewport)
    viewport.controllers.append(controller)
    controller.bind_document()
    return controller


def pixel_difference(first, second):
    assert first.size() == second.size()
    return sum(a != b for a, b in zip(first.constBits().tobytes(), second.constBits().tobytes()))


def dark_pixels(image):
    data = image.constBits().tobytes()
    return sum(max(data[index:index + 3]) < 115 for index in range(0, len(data), 4))


def test_native_pixels_prove_transparency_and_cad_edges_are_four_independent_combinations(native_view):
    doc = document((0, 0, 0))
    native_view.bind(doc)
    controller = appearance(native_view)
    original = deepcopy(doc.project.to_dict())
    fingerprints = face_fingerprints(doc.geometries["body-0"])
    images = {}
    for transparent in (False, True):
        for edges in (False, True):
            controller.configure(scope="all", transparent=transparent, transparency=0.65, edges=edges)
            images[transparent, edges] = capture(native_view, f"appearance-transparent-{transparent}-edges-{edges}.png")
    for transparent in (False, True):
        assert pixel_difference(images[transparent, False], images[transparent, True]) > 500
        assert dark_pixels(images[transparent, True]) > dark_pixels(images[transparent, False]) + 100
    for edges in (False, True):
        assert pixel_difference(images[False, edges], images[True, edges]) > 10000
    metrics = {f"{first}-to-{second}": pixel_difference(images[first], images[second])
               for first, second in combinations(images, 2)}
    assert min(metrics.values()) > 500
    (EVIDENCE / "appearance-pixel-differences.json").write_text(
        json.dumps(metrics, indent=2), encoding="utf-8")
    actor = native_view.actors["body-0"]
    assert actor.DisplayMode() == 1
    assert actor.Transparency() == pytest.approx(0.65)
    assert doc.project.to_dict() == original
    assert face_fingerprints(doc.geometries["body-0"]) == fingerprints


def test_transparency_endpoints_and_switch_memory_have_native_pixel_evidence(native_view):
    native_view.bind(document((0, 0, 0)))
    controller = appearance(native_view)
    controller.configure(scope="all", transparent=True, transparency=0, edges=False)
    zero = capture(native_view, "appearance-transparency-zero.png")
    controller.configure(scope="all", transparency=1)
    one = capture(native_view, "appearance-transparency-one.png")
    assert pixel_difference(zero, one) > 10000
    # At 100%, with edges off, every sampled pixel is the plain background.
    background = one.pixel(0, 0)
    assert all(one.pixel(x, y) == background for x in range(25, one.width(), 50)
               for y in range(25, one.height(), 50))
    controller.configure(scope="all", transparent=False)
    disabled = capture(native_view, "appearance-transparency-disabled.png")
    assert pixel_difference(zero, disabled) == 0
    assert controller.state_for("body-0").transparency == 1
    assert native_view.actors["body-0"].Transparency() == 0
    controller.configure(scope="all", transparent=True)
    assert native_view.actors["body-0"].Transparency() == pytest.approx(1)


def test_current_all_and_hidden_actor_state_never_changes_display_or_analysis(native_view):
    doc = document((0, 0, 0), (40, 0, 0))
    hidden = doc.project.bodies[1]
    hidden.visible = False
    hidden.included = False
    native_view.bind(doc)
    controller = appearance(native_view)
    before = deepcopy(doc.project.to_dict())
    controller.configure(scope="current", body_id="body-0", transparent=True, transparency=0.3, edges=False)
    assert native_view.actors["body-0"].Transparency() == pytest.approx(0.3)
    assert native_view.actors["body-1"].Transparency() == 0
    assert controller.state_for("body-1").edges
    controller.configure(scope="all", transparent=True, transparency=0.8, edges=False)
    assert not native_view.context.IsDisplayed(native_view.actors[hidden.id])
    assert all(actor.Transparency() == pytest.approx(0.8) for actor in native_view.actors.values())
    assert all(not actor.Attributes().FaceBoundaryDraw() for actor in native_view.actors.values())
    hidden.visible = True
    native_view.context.Display(native_view.actors[hidden.id], False)
    controller.bind_document(reset=False)
    assert native_view.actors[hidden.id].Transparency() == pytest.approx(0.8)
    hidden.visible = False
    native_view.context.Erase(native_view.actors[hidden.id], False)
    assert doc.project.to_dict() == before
    controller.reset(scope="current", body_id="body-0")
    assert native_view.actors["body-0"].Transparency() == 0
    assert native_view.actors["body-1"].Transparency() == pytest.approx(0.8)
    controller.reset(scope="all")
    assert all(actor.Transparency() == 0 and actor.Attributes().FaceBoundaryDraw()
               for actor in native_view.actors.values())
    assert not native_view.context.IsDisplayed(native_view.actors[hidden.id])


def test_snapshot_restore_and_reapply_after_source_style_preserve_native_selection_and_shapes(native_view):
    from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
    doc = document((0, 0, 0), (40, 0, 0))
    native_view.bind(doc)
    controller = appearance(native_view)
    controller.configure(scope="current", body_id="body-0", transparent=True, transparency=0.4, edges=False)
    controller.configure(scope="current", body_id="body-1", edges=False)
    state = deepcopy(controller.snapshot())
    before = deepcopy(doc.project.to_dict())
    shapes = {key: geometry.shape for key, geometry in doc.geometries.items()}
    native_view.bind(doc)
    controller.bind_document()
    controller.restore(state)
    assert controller.snapshot() == state
    for body in doc.project.bodies:
        actor = native_view.actors[body.id]
        apply_actor_style(actor, body.color, body.kind, "source")
    controller.apply_all()
    color = Quantity_Color()
    native_view.actors["body-0"].Color(color)
    assert color.Values(Quantity_TOC_RGB) == pytest.approx(doc.project.bodies[0].color)
    assert native_view.actors["body-0"].Transparency() == pytest.approx(0.4)
    assert not native_view.actors["body-0"].Attributes().FaceBoundaryDraw()
    selector = native_view.context.MainSelector()
    selector.Pick(*native_view.view.Convert(10, 5, 6), native_view.view)
    assert selector.NbPicked() > 0
    assert selector.Picked(1).Selectable() == native_view.actors["body-0"]
    assert doc.project.to_dict() == before
    assert all(native_view.actors[key].Shape().IsSame(shape) for key, shape in shapes.items())


@pytest.mark.parametrize("value", [-0.01, 1.01, math.nan, math.inf, -math.inf, "bad"])
def test_invalid_transparency_is_rejected_atomically_without_a_native_context(value):
    assert importlib.util.find_spec("ima.ui.model_appearance") is not None, "ModelAppearance module is missing"
    from ima.ui.model_appearance import ModelAppearance
    pending = SimpleNamespace(context=None, view=None, document=None, actors={})
    controller = ModelAppearance(pending)
    before = controller.snapshot()
    with pytest.raises(ValueError):
        controller.configure(scope="all", transparent=True, transparency=value, edges=False)
    assert controller.snapshot() == before


def test_default_pending_document_and_empty_current_are_safe(qt_app):
    assert importlib.util.find_spec("ima.ui.model_appearance") is not None, "ModelAppearance module is missing"
    from ima.ui.model_appearance import ModelAppearance
    pending = SimpleNamespace(context=None, view=None, document=None, actors={})
    controller = ModelAppearance(pending)
    assert controller.state_for("future").transparency == 0.5
    assert controller.state_for("future").edges
    assert not controller.state_for("future").transparent
    controller.configure(scope="current", transparent=True)
    assert controller.report()["body_ids"] == []
    controller.bind_document()
    controller.apply_all()


def test_appearance_keeps_native_explosion_clip_and_selection_modes(native_view):
    from OCP.TColStd import TColStd_ListOfInteger
    from ima.ui.scene_tools import SceneTools
    doc = document((0, 0, 0), (40, 0, 0))
    native_view.bind(doc)
    native_view.scene = SceneTools(native_view)
    native_view.scene.bind_document()
    native_view.scene.set_explosion(35)
    native_view.scene.configure_section(enabled=True, show_plane=False, show_gizmo=False)
    controller = appearance(native_view)
    before = deepcopy(doc.project.to_dict())
    states = {}
    for key, actor in native_view.actors.items():
        modes = TColStd_ListOfInteger()
        native_view.context.ActivatedModes(actor, modes)
        states[key] = (actor.LocalTransformation().TranslationPart().Coord(), list(modes))
    controller.configure(scope="all", transparent=True, transparency=0.6, edges=False)
    for key, actor in native_view.actors.items():
        modes = TColStd_ListOfInteger()
        native_view.context.ActivatedModes(actor, modes)
        assert actor.LocalTransformation().TranslationPart().Coord() == pytest.approx(states[key][0])
        assert list(modes) == states[key][1]
        assert actor.ClipPlanes().Size() == 1
        plane = actor.ClipPlanes().First()
        assert plane == native_view.scene._solid_clip and plane.IsCapping()
        assert plane.ToPlane().Coefficients() == native_view.scene.clip_plane.ToPlane().Coefficients()
        assert actor.DisplayMode() == 1
    assert doc.project.to_dict() == before


def test_pending_appearance_survives_late_context_activation_and_bind_false(native_view):
    assert importlib.util.find_spec("ima.ui.model_appearance") is not None, "ModelAppearance module is missing"
    from ima.ui.model_appearance import ModelAppearance
    doc = document((0, 0, 0))
    pending = SimpleNamespace(context=None, view=None, document=doc, actors={})
    controller = ModelAppearance(pending)
    controller.configure(scope="all", transparent=True, transparency=0.2, edges=False)
    saved = controller.snapshot()
    native_view.bind(doc)
    controller.viewport = native_view
    native_view.controllers.append(controller)
    controller.bind_document(reset=False)
    assert controller.snapshot() == saved
    assert native_view.actors["body-0"].Transparency() == pytest.approx(0.2)
    assert not native_view.actors["body-0"].Attributes().FaceBoundaryDraw()
