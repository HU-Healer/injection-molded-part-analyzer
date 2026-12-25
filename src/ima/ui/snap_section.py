"""Temporary local solids in the workbench's existing OCCT view."""
import numpy as np
from ima.cad.snap_frame import latch_axes
from OCP.Graphic3d import Graphic3d_Camera, Graphic3d_ZLayerId_Topmost
from OCP.gp import gp_Pnt, gp_Dir
from OCP.AIS import AIS_Shape
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from .render_style import make_actor
from .snap_callout import Callout


def _isolate_section(v):
    """Retire transient presentations before showing the two cut solids."""
    v._edge_preview(None)
    v.clear_overlays()
    context = v.context
    context.ClearDetected(False)
    context.ClearSelected(False)
    # A selected subshape or an auxiliary wire can be drawn independently
    # of the shaded actor stored in v.actors.
    presentations = context.MainPrsMgr()
    presentations.ClearImmediateDraw()
    context.EraseAll(False)
    # EraseAll hides the current AIS mode (shaded). A second mode-0
    # presentation from a previous highlight can survive even when AIS
    # reports the original body erased. Only discard the body wire cache,
    # before adding local dimensions and without touching the view cube.
    for actor in v.actors.values():
        if presentations.IsDisplayed(actor, 0):
            presentations.Erase(actor, 0)
    v.cube.ensure_visible()


class SnapSection:
    def __init__(self, v, pair, result, hint, previous=None):
        self.v = v
        self.camera = Graphic3d_Camera(v.view.Camera())
        if previous:
            self.camera, self.visible = previous.camera, previous.visible
            self.selected_body = previous.selected_body
            previous.restore(False)
        else:
            self.visible = [a for a in v.actors.values() if v.context.IsDisplayed(a)]
            # Do not promote a selected face or a transient overlay to a body.
            self.selected_body = None
            if v.selection_mode == 'body' and v.context.NbSelected() == 1:
                self.selected_body = next((a for a in self.visible if v.context.IsSelected(a)), None)
        self.actors, self.labels = [], []
        try:
            self.display(pair, result)
            from .snap_meter import SectionMeter
            self.meter = v.snap_meter = SectionMeter(v,pair,result,hint)
        except Exception:
            self.restore()
            raise

    def display(self, pair, result):
        shapes,x,y,z,r = result
        v = self.v
        v.snap_detail = True
        v.snap_pivot = pair.anchor
        _isolate_section(v)
        for shape,color in zip(shapes,[(.085,.46,.96),(.07,.72,.42)]):
            actor = make_actor(shape,color,'solid','source')
            self.actors.append(actor)
            v.context.Display(actor,1,0,False)
        c = np.array(pair.anchor)
        cam = v.view.Camera()
        cam.SetProjectionType(Graphic3d_Camera.Projection_Orthographic)
        cam.SetEyeAndCenter(gp_Pnt(*(c+20*r*(-z+.26*x-.04*y))),gp_Pnt(*c))
        cam.SetUp(gp_Dir(*(-y)))
        cam.OrthogonalizeUp()
        cam.SetScale(2.55*r*max(1.,v.height()/max(1, v.width())))
        v.view.ZFitAll()
        _, _, _, n, tangent = latch_axes(pair)
        gap = n*pair.gap/2
        # For a sloped lock the projected limits are offset on opposite sides.
        left = c+gap-tangent*(pair.depth/2+gap@x)
        right = c-gap+tangent*(pair.depth/2+gap@x)
        a,b = c-x*pair.depth/2-y*r*.55,c+x*pair.depth/2-y*r*.55
        self.dimension([(left,a),(right,b),(a,b)],(a+b)/2,
                       f'扣合量  {pair.depth:.4f} mm',False)
        offset = tangent*r*.69
        a,b = c-gap+offset,c+gap+offset
        self.dimension([(c-gap,a),(c+gap,b),(a,b)],(a+b)/2,
                       f'间隙  {pair.gap:.4f} mm',True)
        v.camera_moved.emit()
        v.view.Redraw()

    def dimension(self,lines,anchor,text,right):
        v = self.v
        for a,b in lines:
            if np.linalg.norm(a-b)<1e-6:
                continue
            edge = AIS_Shape(BRepBuilderAPI_MakeEdge(gp_Pnt(*a),gp_Pnt(*b)).Edge())
            edge.SetWidth(2.)
            edge.SetColor(Quantity_Color(*((.85,.13,.015) if right else (.01,.04,.17)),Quantity_TOC_RGB))
            edge.SetZLayer(Graphic3d_ZLayerId_Topmost)
            self.actors.append(edge)
            v.context.Display(edge,0,-1,False)
        label = Callout(v,tuple(anchor),[],0)
        self.labels.append(label)
        label.setText(text)
        if right:
            label.accent = '#cf4909'
            label.setStyleSheet(label.styleSheet().replace('#053d65','#97370a').replace('#0672bf','#cf4909'))
        label.adjustSize()
        label.move(v.width()-label.width()-32 if right else 32,int(v.height()*(.59 if right else .25)))
        label.show()
        label.sync(False)

    def restore(self, refresh=True):
        v = self.v
        if v.snap_meter:
            v.snap_meter.clear()
            v.snap_meter = None
        v.snap_detail = False
        for label in self.labels:
            label.dispose()
        for actor in self.actors:
            v.context.Remove(actor,False)
        if not refresh:
            return
        visible = {body.id for body in v.document.project.bodies if body.visible}
        for key, actor in v.actors.items():
            if key in visible and actor in self.visible:
                v.context.Display(actor, 1, v._selection_number(), False)
        v.set_selection_mode(v.selection_mode, force=True)
        v.view.SetCamera(self.camera)
        v.appearance.apply_all()
        if (self.selected_body is not None and v.selection_mode == 'body'
                and self.selected_body in v.actors.values()
                and v.context.IsDisplayed(self.selected_body)):
            v.context.SetSelected(self.selected_body, False)
        v.camera_moved.emit()
        v.view.Redraw()
