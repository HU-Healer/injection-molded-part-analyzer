"""Draggable, screen-space measurement value with a projected CAD leader."""
from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtWidgets import QLabel
from OCP.AIS import AIS_Line
from OCP.Geom import Geom_CartesianPoint
from OCP.Graphic3d import Graphic3d_ZLayerId_Topmost
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.gp import gp_Pnt


class Callout(QLabel):
    def __init__(self, view, anchor, batch, index, dismiss=None):
        super().__init__(view)
        self.v, self.anchor = view, anchor
        self.leader = self.press = self.last = None
        self.setAttribute(Qt.WA_NativeWindow)
        self.setStyleSheet('background:#ffffff;color:#053d65;border:2px solid #0672bf;border-radius:5px;padding:7px;font: bold 14px "Microsoft YaHei";')
        self.setCursor(Qt.SizeAllCursor)
        self.setToolTip('按住左键拖动数值，引线指向测量位置')
        self.setText('\n'.join(f'{m.label}  {m.value:.4f}'.rstrip('0').rstrip('.') + ' '+m.unit for m in batch))
        if dismiss:
            from PySide6.QtWidgets import QToolButton
            self.setContentsMargins(0, 0, 28, 0)
            self.close_preview = QToolButton(self)
            self.close_preview.setText('×')
            self.close_preview.setCursor(Qt.PointingHandCursor)
            self.close_preview.setToolTip('清除本次测量 (Delete)')
            self.close_preview.setStyleSheet('QToolButton {color:#b63425; background:#ffebe6; border:0; border-radius:4px; padding:0; font:bold 17px;}')
            self.close_preview.clicked.connect(dismiss)
        self.adjustSize()
        if dismiss:
            self.close_preview.setGeometry(self.width()-27, (self.height()-22)//2, 22, 22)
        x,y = view.view.Convert(*anchor)
        left = x <= view.width()*view.devicePixelRatioF()/2
        self.move(14 if left else view.width()-self.width()-38, min(180, view.height()//2) + index*(self.height()+8))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sync)
        self.timer.start(250)  # Camera changes outside direct navigation.
        view.camera_moved.connect(self.follow_camera)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.press = event.globalPosition().toPoint()-self.pos()
            self.origin = event.globalPosition().toPoint()

    def mouseMoveEvent(self, event):
        if self.press is not None:
            self.move(event.globalPosition().toPoint()-self.press)
            self.sync()

    def mouseReleaseEvent(self, event):
        click = self.press is not None and (event.globalPosition().toPoint()-self.origin).manhattanLength() < 5
        self.mouseMoveEvent(event)
        self.press = None
        if click and getattr(self,'on_click',None):
            self.on_click()

    def follow_camera(self):
        self.sync(redraw=False)

    def sync(self, redraw=True):
        v = self.v
        if not self.isVisible() or not v.view or not v.context:
            return
        self.move(max(0,min(self.x(),v.width()-self.width()-22)),max(0,min(self.y(),v.height()-self.height())))
        p = self.geometry().center()*v.devicePixelRatioF()
        end = v.view.ConvertWithProj(p.x(),p.y())[:3]
        if end == self.last:
            return
        self.last = end
        if gp_Pnt(*self.anchor).Distance(gp_Pnt(*end)) > 1e-7:
            start_point = Geom_CartesianPoint(gp_Pnt(*self.anchor))
            end_point = Geom_CartesianPoint(gp_Pnt(*end))
            if self.leader is not None:
                self.leader.SetPoints(start_point, end_point)
                v.context.Redisplay(self.leader, False)
                if redraw:
                    v.view.Redraw()
                return
            line = AIS_Line(start_point, end_point)
            line.SetColor(Quantity_Color(.01,.21,.61,Quantity_TOC_RGB))
            line.SetWidth(2.)
            line.SetInfiniteState(True)
            line.SetZLayer(Graphic3d_ZLayerId_Topmost)
            v.context.Display(line,0,-1,False)
            self.leader = line
        else:
            self.remove_line()
        if redraw:
            v.view.Redraw()

    def remove_line(self):
        if self.leader is not None and self.v.context:
            self.v.context.Remove(self.leader,False)
        self.leader = self.last = None

    def dispose(self):
        self.timer.stop()
        self.v.camera_moved.disconnect(self.follow_camera)
        self.hide()
        self.remove_line()
        self.deleteLater()
