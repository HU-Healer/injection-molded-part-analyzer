"""Activation signatures retain external invalidation without rebuilding scene."""
from types import SimpleNamespace

from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

from ima.ui.viewport import CadViewport


class FakeContext:
    def HighlightStyle(self, kind):
        from OCP.Prs3d import Prs3d_Drawer
        return Prs3d_Drawer()

    def __init__(self):
        self.active = {}
        self.activations = 0
        self.deactivations = 0

    def Deactivate(self):
        self.active.clear()
        self.deactivations += 1

    def Activate(self, actor, mode, force):
        self.active.setdefault(actor, set()).add(mode)
        self.activations += 1

    def ActivatedModes(self, actor, values):
        for value in self.active.get(actor, ()):
            values.Append(value)

    def SetSelectionModeActive(self, actor, mode, active, concurrency, force):
        self.active.pop(actor, None)


def host():
    shape = BRepPrimAPI_MakeBox(10, 8, 2).Shape()
    actor = SimpleNamespace(Shape=lambda: shape)
    # Hashable actor with a real native shape.
    class Actor:
        def Shape(self):
            return shape
    actor = Actor()
    scene = SimpleNamespace(binds=0, restores=0)
    def bind(reset=False):
        scene.binds += 1
    def restore():
        scene.restores += 1
    scene.bind_document = bind
    scene.reactivate_selection = restore
    value = SimpleNamespace(context=FakeContext(), actors={'a': actor}, scene=scene,
                            document=SimpleNamespace(project=SimpleNamespace(bodies=[SimpleNamespace(id='a', visible=True)]),
                                                     geometries={'a': SimpleNamespace(shape=shape)}),
                            cube=SimpleNamespace(activate=lambda: None), selection_mode='body',
                            _selection_state=None, _scene_selection_state=None)
    value._selection_number = lambda: CadViewport._selection_number(value)
    value.render_style = 'clear'
    value.hover_edge = None
    value._edge_preview = lambda edge: CadViewport._edge_preview(value, edge)
    return value


def test_equal_native_mode_does_not_reactivate_or_rebind_scene():
    value = host()
    CadViewport.set_selection_mode(value, 'face')
    count = value.context.activations
    CadViewport.set_selection_mode(value, 'point')
    CadViewport.set_selection_mode(value, 'face')
    assert value.context.activations == count and value.scene.binds == 1
    assert value.selection_mode == 'face'


def test_external_deactivation_visibility_and_force_are_not_hidden_by_signature():
    value = host()
    CadViewport.set_selection_mode(value, 'face')
    value.context.Deactivate()
    count = value.context.activations
    CadViewport.set_selection_mode(value, 'face')
    assert value.context.activations > count
    value.document.project.bodies[0].visible = False
    CadViewport.set_selection_mode(value, 'face')
    assert not value.context.active
    count = value.context.deactivations
    CadViewport.set_selection_mode(value, 'face', force=True)
    assert value.context.deactivations == count + 1
