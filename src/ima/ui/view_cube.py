"""Screen-persistent native OCCT view cube, independent of model actors."""
import math
import re

from OCP.AIS import AIS_ViewCube, AIS_ViewCubeOwner
from OCP.Aspect import Aspect_TOTP_RIGHT_UPPER
from OCP.Graphic3d import (
    Graphic3d_Camera, Graphic3d_TMF_TriedronPers, Graphic3d_TransformPers,
    Graphic3d_Vec2i,
)
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.TCollection import TCollection_AsciiString
from OCP import V3d
from OCP.gp import gp_Dir
from PySide6.QtCore import QRect


class ViewCubeController:
    """Own the navigation actor and consume its mouse gesture before CAD tools.

    Coordinates passed to the mouse methods are physical viewport pixels, just
    like AIS_InteractiveContext.MoveTo. The host retains its ordinary MoveTo
    hover path; the cube's native sensitive owners follow the current camera.
    """

    def __init__(self, viewport):
        self.viewport = viewport
        self.cube = None
        self._pressed = None
        self._pixel_ratio = None

    def install(self):
        if self.cube is None:
            cube = self.cube = AIS_ViewCube()
            cube.SetDrawAxes(False)
            cube.SetFont(TCollection_AsciiString("Microsoft YaHei"))
            cube.SetBoxColor(Quantity_Color(0.67, 0.75, 0.82, Quantity_TOC_RGB))
            cube.SetInnerColor(Quantity_Color(0.23, 0.32, 0.41, Quantity_TOC_RGB))
            cube.SetTextColor(Quantity_Color(0.08, 0.14, 0.20, Quantity_TOC_RGB))
            border = cube.BoxSideStyle().Aspect()
            # OCCT already provides bevels between the 26 sensitive parts.
            # Polygon edges expose triangulation diagonals across the labels.
            border.SetEdgeOff()
            for orientation, label in (
                (V3d.V3d_Yneg, "前"), (V3d.V3d_Ypos, "后"),
                (V3d.V3d_Xneg, "左"), (V3d.V3d_Xpos, "右"),
                (V3d.V3d_Zpos, "顶"), (V3d.V3d_Zneg, "底"),
            ):
                cube.SetBoxSideLabel(orientation, TCollection_AsciiString(label))
            cube.SetInfiniteState(True)
            cube.SetAutoStartAnimation(False)
            cube.SetFixedAnimationLoop(False)
        self.update_scale()
        self.viewport.context.Display(self.cube, 0, 0, False)
        self.viewport.view.Redraw()

    def update_scale(self):
        """Refresh physical sizes after a host resize or screen/DPI change."""
        if self.cube is None:
            return
        ratio = self.viewport.devicePixelRatioF()
        if ratio == self._pixel_ratio:
            return
        self._pixel_ratio = ratio
        self.cube.SetSize(52 * ratio)
        self.cube.SetBoxEdgeMinSize(6 * ratio)
        self.cube.SetBoxCornerMinSize(8 * ratio)
        self.cube.SetFontHeight(17 * ratio)
        self.cube.SetTransformPersistence(Graphic3d_TransformPers(
            Graphic3d_TMF_TriedronPers, Aspect_TOTP_RIGHT_UPPER,
            Graphic3d_Vec2i(round(72 * ratio), round(72 * ratio)),
        ))
        if self.viewport.context.IsDisplayed(self.cube):
            self.viewport.context.Redisplay(self.cube, False)
            self.viewport.context.RecomputeSelectionOnly(self.cube)
            self.viewport.view.Redraw()

    def ensure_visible(self):
        """Restore navigation after the host replaces all document actors."""
        if self.cube is None:
            self.install()
        else:
            self.update_scale()
            if not self.viewport.context.IsDisplayed(self.cube):
                self.viewport.context.Display(self.cube, 0, 0, False)

    def logical_rect(self):
        width, height = self.viewport.width(), self.viewport.height()
        size = min(148, width)
        return QRect(max(0, width - size), 0, size, min(148, height))

    def activate(self):
        """Restore native cube owners after a global selection-mode reset."""
        self.ensure_visible()
        self.viewport.context.Activate(self.cube, 0, False)

    def _detected_owner(self, x, y):
        self.viewport.context.MoveTo(x, y, self.viewport.view, False)
        owner = self.viewport.context.DetectedOwner()
        if isinstance(owner, AIS_ViewCubeOwner) and owner.Selectable() == self.cube:
            return owner
        return None

    def handle_press(self, x, y):
        owner = self._detected_owner(x, y)
        self._pressed = (owner, x, y) if owner is not None else None
        return owner is not None

    def handle_release(self, x, y):
        pressed, self._pressed = self._pressed, None
        owner = self._detected_owner(x, y)
        if pressed is None:
            return owner is not None
        previous, px, py = pressed
        if (owner is not None
                and owner.MainOrientation() == previous.MainOrientation()
                and math.hypot(x - px, y - py) <= 8 * self.viewport.devicePixelRatioF()):
            values = {"X": 0, "Y": 0, "Z": 0}
            for axis, sign in re.findall(r"([XYZ])(pos|neg)", owner.MainOrientation().name):
                values[axis] = 1 if sign == "pos" else -1
            self.standard_view(tuple(values.values()))
        return True

    def standard_view(self, direction=(1, -1, 1)):
        x, y, z = direction
        camera = self.viewport.view.Camera()
        camera.SetDirection(gp_Dir(-x, -y, -z))
        # Opposite vertical views need opposite up directions so the native
        # Chinese face labels remain upright on both the top and the bottom.
        up = gp_Dir(0, 1 if z > 0 else -1, 0) if x == y == 0 else gp_Dir(0, 0, 1)
        camera.SetUp(up)
        camera.OrthogonalizeUp()
        self.viewport.view.Redraw()

    def set_projection(self, perspective):
        """Change projection without a fit, keeping center, scale and roll."""
        camera = self.viewport.view.Camera()
        scale = camera.Scale()
        camera.SetProjectionType(
            Graphic3d_Camera.Projection_Perspective if perspective
            else Graphic3d_Camera.Projection_Orthographic,
        )
        # In perspective Scale is derived from distance and FOV. OCCT's type
        # switch otherwise changes the visible height even at the same center.
        camera.SetScale(scale)
        self.viewport.view.Redraw()
