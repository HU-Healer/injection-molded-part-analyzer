"""Disposable compatibility probe: OCCT AIS embedded in a native Qt widget."""
import ctypes
from pathlib import Path
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication, QWidget
from OCP.Aspect import Aspect_DisplayConnection
from OCP.OpenGl import OpenGl_GraphicDriver
from OCP.V3d import V3d_Viewer
from OCP.WNT import WNT_Window
from OCP.AIS import AIS_InteractiveContext, AIS_Shape
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB

app = QApplication([])
widget = QWidget()
widget.setAttribute(Qt.WA_NativeWindow)
widget.setAttribute(Qt.WA_PaintOnScreen)
widget.resize(800, 600)
widget.setWindowTitle("OCCT compatibility probe")
widget.show()
ctypes.pythonapi.PyCapsule_New.restype = ctypes.py_object
ctypes.pythonapi.PyCapsule_New.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
handle = ctypes.pythonapi.PyCapsule_New(ctypes.c_void_p(int(widget.winId())), None, None)
driver = OpenGl_GraphicDriver(Aspect_DisplayConnection())
viewer = V3d_Viewer(driver)
viewer.SetDefaultLights()
viewer.SetLightOn()
context = AIS_InteractiveContext(viewer)
view = viewer.CreateView()
window = WNT_Window(handle)
view.SetWindow(window)
view.SetBackgroundColor(Quantity_Color(0.94, 0.96, 0.98, Quantity_TOC_RGB))
context.Display(AIS_Shape(BRepPrimAPI_MakeBox(20, 10, 2).Shape()), True)
context.SetDisplayMode(1, True)
view.SetProj(1, -1, 1)
view.FitAll()
view.Redraw()

def finish():
    output = Path("artifacts/probe.png")
    print("DUMP", view.Dump(str(output)), flush=True)
    context.RemoveAll(False)
    view.Remove()
    app.quit()

QTimer.singleShot(1200, finish)
app.exec()
