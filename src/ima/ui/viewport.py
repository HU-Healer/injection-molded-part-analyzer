"""Native OCCT AIS view; B-rep face selection maps to instance-local IDs."""
import ctypes
import math
from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtWidgets import QWidget
from OCP.Aspect import Aspect_DisplayConnection, Aspect_TOTP_RIGHT_LOWER
from OCP.OpenGl import OpenGl_GraphicDriver
from OCP.V3d import V3d_Viewer, V3d_ZBUFFER
from OCP.WNT import WNT_Window
from OCP.AIS import AIS_InteractiveContext, AIS_Shape
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB, Quantity_NOC_GRAY50
from OCP.TopAbs import TopAbs_FACE
from OCP.gp import gp_Pnt
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.Prs3d import Prs3d_TypeOfHighlight_Selected, Prs3d_TypeOfHighlight_LocalSelected
from ima.cad.topology import center


class CadViewport(QWidget):
    selected = Signal(str, int)
    error = Signal(str)
    initialized = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAttribute(Qt.WA_PaintOnScreen)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setMouseTracking(True)
        self.setMinimumSize(300, 250)
        self.context = None
        self.view = None
        self.document = None
        self.actors = {}
        self.overlays = []
        self._press = None
        self._last = None
        self._dragged = False
        self.selection_mode = "body"

    def paintEngine(self):
        return None

    def showEvent(self, event):
        super().showEvent(event)
        if self.context is None:
            QTimer.singleShot(0, self._initialize)

    def _initialize(self):
        if self.context is not None:
            return
        try:
            ctypes.pythonapi.PyCapsule_New.restype = ctypes.py_object
            ctypes.pythonapi.PyCapsule_New.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
            handle = ctypes.pythonapi.PyCapsule_New(ctypes.c_void_p(int(self.winId())), None, None)
            self.driver = OpenGl_GraphicDriver(Aspect_DisplayConnection())
            self.viewer = V3d_Viewer(self.driver)
            self.viewer.SetDefaultLights()
            self.viewer.SetLightOn()
            self.context = AIS_InteractiveContext(self.viewer)
            self.context.DefaultDrawer().SetFaceBoundaryDraw(True)
            self.context.DefaultDrawer().FaceBoundaryAspect().SetColor(Quantity_Color(0.27, 0.36, 0.43, Quantity_TOC_RGB))
            for kind in (Prs3d_TypeOfHighlight_Selected, Prs3d_TypeOfHighlight_LocalSelected):
                self.context.HighlightStyle(kind).SetColor(Quantity_Color(0.42, 0.62, 0.79, Quantity_TOC_RGB))
            self.view = self.viewer.CreateView()
            self.native_window = WNT_Window(handle)
            self.view.SetWindow(self.native_window)
            self.view.SetBackgroundColor(Quantity_Color(0.949, 0.961, 0.973, Quantity_TOC_RGB))
            self.view.SetProj(1, -1, 1)
            self.view.TriedronDisplay(Aspect_TOTP_RIGHT_LOWER, Quantity_Color(Quantity_NOC_GRAY50), 0.08, V3d_ZBUFFER)
            self.view.MustBeResized()
            if self.document:
                self.set_document(self.document)
            self.view.Redraw()
            self.initialized.emit()
        except Exception as error:
            self.error.emit(f"三维显示初始化失败：{error}")

    def set_document(self, document):
        self.document = document
        if not self.context:
            return
        self.context.RemoveAll(False)
        self.actors.clear()
        self.overlays.clear()
        for body in document.project.bodies:
            actor = AIS_Shape(document.geometries[body.id].shape)
            actor.SetColor(Quantity_Color(*body.color, Quantity_TOC_RGB))
            self.context.Display(actor, False)
            self.context.SetDisplayMode(actor, 1, False)
            self.actors[body.id] = actor
            if not body.visible:
                self.context.Erase(actor, False)
        self.set_selection_mode(self.selection_mode)
        self.fit()

    def set_selection_mode(self, mode):
        self.selection_mode = mode
        if not self.context:
            return
        self.context.Deactivate()
        selection = AIS_Shape.SelectionMode_s(TopAbs_FACE) if mode == "face" else 0
        for actor in self.actors.values():
            self.context.Activate(actor, selection, False)

    def set_visible(self, body_id, visible):
        if self.context and body_id in self.actors:
            if not visible:
                self.clear_overlays()
            method = self.context.Display if visible else self.context.Erase
            method(self.actors[body_id], False)
            self.view.Redraw()

    def fit(self):
        if self.view:
            self.view.FitAll(0.08, False)
            self.view.ZFitAll()
            self.view.Redraw()

    def standard_view(self, direction=(1, -1, 1)):
        if self.view:
            self.view.SetProj(*direction)
            self.fit()

    def select_body(self, body_id):
        self.clear_overlays()
        if self.context and body_id in self.actors:
            self.context.SetSelected(self.actors[body_id], True)

    def clear_overlays(self):
        if self.context:
            for actor in self.overlays:
                self.context.Remove(actor, False)
            self.overlays.clear()
            self.view.Redraw()

    def highlight_faces(self, body_id, face_ids, color=(1.0, 0.62, 0.16), clear=True):
        if clear:
            self.clear_overlays()
        if not self.context or not self.document:
            return
        geometry = self.document.geometries[body_id]
        for face_id in face_ids:
            actor = AIS_Shape(geometry.face(face_id))
            actor.SetColor(Quantity_Color(*color, Quantity_TOC_RGB))
            actor.SetTransparency(0.12)
            self.context.Display(actor, False)
            self.context.Deactivate(actor)
            self.overlays.append(actor)
        self.view.Redraw()

    def show_loads(self, body):
        if not self.context or not body.visible:
            return
        load = body.settings.load
        support = body.settings.support
        self.highlight_faces(body.id, load.get("face_ids", []), (0.95, 0.48, 0.08))
        self.highlight_faces(body.id, support.get("face_ids", []), (0.22, 0.68, 0.49), clear=False)
        direction = load.get("direction")
        if not isinstance(direction, list) or len(direction) != 3 or not all(isinstance(v, (float, int)) and math.isfinite(v) for v in direction):
            return
        magnitude = math.hypot(*direction)
        face_ids = load.get("face_ids", [])
        if not magnitude or not math.isfinite(magnitude) or not face_ids:
            return
        geometry = self.document.geometries[body.id]
        positions = [center(geometry.face(i)).Coord() for i in face_ids]
        start = [sum(p[i] for p in positions) / len(positions) for i in range(3)]
        unit = [v / magnitude for v in direction]
        length = max(max(body.dimensions) * 0.3, 1)
        end = [start[i] + unit[i] * length for i in range(3)]
        self.show_path(start, end)
        # Two world-space legs make the direction explicit without suggesting a
        # force distribution or a finite element load solution.
        cross = [unit[1], -unit[0], 0] if abs(unit[2]) < 0.9 else [unit[2], 0, -unit[0]]
        norm = math.hypot(*cross)
        for sign in (-1, 1):
            leg = [end[i] - unit[i] * length * 0.18 + sign * cross[i] / norm * length * 0.08 for i in range(3)]
            self.show_path(end, leg)

    def show_path(self, start, end, color=(0.9, 0.35, 0.06)):
        if self.context and sum((a - b) ** 2 for a, b in zip(start, end)) > 1e-16:
            actor = AIS_Shape(BRepBuilderAPI_MakeEdge(gp_Pnt(*start), gp_Pnt(*end)).Shape())
            actor.SetColor(Quantity_Color(*color, Quantity_TOC_RGB))
            actor.SetWidth(4)
            self.context.Display(actor, False)
            self.context.Deactivate(actor)
            self.overlays.append(actor)
            self.view.Redraw()

    def dump(self, path):
        if not self.view:
            return False
        return self.view.Dump(str(path))

    def paintEvent(self, event):
        if self.view:
            self.view.Redraw()

    def resizeEvent(self, event):
        if self.view:
            self.view.MustBeResized()
            self.view.Redraw()

    def _xy(self, event):
        ratio = self.devicePixelRatioF()
        return int(event.position().x() * ratio), int(event.position().y() * ratio)

    def mousePressEvent(self, event):
        if not self.view:
            return
        self._press = self._last = self._xy(event)
        self._dragged = False
        if event.button() == Qt.LeftButton and not event.modifiers() & Qt.ShiftModifier:
            self.view.StartRotation(*self._press)

    def mouseMoveEvent(self, event):
        if not self.view:
            return
        x, y = self._xy(event)
        if self._press and event.buttons():
            if abs(x - self._press[0]) + abs(y - self._press[1]) > 4:
                self._dragged = True
            if event.buttons() & (Qt.MiddleButton | Qt.RightButton) or event.modifiers() & Qt.ShiftModifier:
                self.view.Pan(x - self._last[0], self._last[1] - y)
            elif event.buttons() & Qt.LeftButton and self._dragged:
                self.view.Rotation(x, y)
            self._last = x, y
        else:
            self.context.MoveTo(x, y, self.view, True)

    def mouseReleaseEvent(self, event):
        if self.context and event.button() == Qt.LeftButton and not self._dragged:
            self.context.MoveTo(*self._xy(event), self.view, True)
            self.context.SelectDetected()
            self.view.Redraw()
            self.context.InitSelected()
            if self.context.MoreSelected():
                actor = self.context.SelectedInteractive()
                for body_id, candidate in self.actors.items():
                    if actor == candidate:
                        face_id = 0
                        if self.context.HasSelectedShape():
                            selected = self.context.SelectedShape()
                            for i, face in enumerate(self.document.geometries[body_id].faces, 1):
                                if selected.IsSame(face):
                                    face_id = i
                                    break
                        self.selected.emit(body_id, face_id)
                        break
        self._press = None

    def wheelEvent(self, event):
        if self.view:
            self.view.SetScale(self.view.Scale() * (1.15 if event.angleDelta().y() > 0 else 1 / 1.15))
            self.view.Redraw()
