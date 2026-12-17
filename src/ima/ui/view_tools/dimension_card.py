"""Visual world-axis dimensions, independent of the 3D camera."""
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget


class DimensionCard(QWidget):
    colors = ('#bc4238', '#00795f', '#195db7')

    def __init__(self):
        super().__init__()
        self.setFixedHeight(148)
        self.values = None
        self.hidden_box = False

    def display(self, report):
        self.values = report['dimensions_mm']
        self.hidden_box = report['enabled'] and not report['visible']
        bounds = report['bbox_mm']
        detail = '按原模型坐标轴测量，旋转视图或剖切不会改变尺寸。'
        if bounds:
            for i, axis in enumerate('XYZ'):
                detail += f'\n{axis}  {bounds[i]:.4f} ～ {bounds[i+3]:.4f} mm'
        self.setToolTip(detail)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#f0f5fa'))
        p.drawRoundedRect(self.rect(), 9, 9)
        p.setPen(QColor('#38516c'))
        if not self.values:
            p.drawText(self.rect(), Qt.AlignCenter, '打开尺寸框查看尺寸')
            return
        left = 108 if self.width() >= 260 else 78
        p.save()
        p.translate(left/2, 67)
        scale = (left-12)/100
        p.scale(scale, scale)
        origin = QPointF(2, 47)
        x, y, z = QPointF(-45,-21), QPointF(38,-25), QPointF(0,-61)
        for a,b,c,tint in ((x,y,z,'#c7def9'),(x,z,QPointF(),'#f6d7d1'),(y,z,QPointF(),'#b7e6d9')):
            pt = origin+c
            p.setPen(QPen(QColor('#ffffff'), 1.5))
            p.setBrush(QColor(tint))
            p.drawPolygon(QPolygonF([pt, pt+a, pt+a+b, pt+b]))
        for axis, vec, color in zip('XYZ',(x,y,z),self.colors):
            p.setPen(QPen(QColor(color), 3))
            p.drawLine(origin,origin+vec)
            pt = origin+vec*.5+QPointF(0,14) if axis!='Z' else origin+vec*.5+QPointF(-10,0)
            p.drawText(QRectF(pt.x()-9,pt.y()-9,18,18),Qt.AlignCenter,axis)
        p.restore()
        font = p.font()
        for i,(axis, value, color) in enumerate(zip('XYZ', self.values, self.colors)):
            rect = QRectF(left, 8+i*37, self.width()-left-8, 32)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('white'))
            p.drawRoundedRect(rect,6,6)
            p.setPen(QColor(color))
            font.setBold(True)
            font.setPixelSize(14)
            p.setFont(font)
            p.drawText(rect.adjusted(8,0,0,0),Qt.AlignVCenter,axis)
            text = f'{value:.4f}'.rstrip('0').rstrip('.')
            font.setPixelSize(16 if rect.width()>135 else 13)
            p.setFont(font)
            while p.fontMetrics().horizontalAdvance(text) > rect.width()-34 and font.pixelSize()>9:
                font.setPixelSize(font.pixelSize()-1)
                p.setFont(font)
            p.drawText(rect.adjusted(0,0,-9,0), Qt.AlignRight|Qt.AlignVCenter,text)
        font.setPixelSize(12)
        font.setBold(False)
        p.setFont(font)
        p.setPen(QColor('#425d78'))
        p.drawText(QRectF(0,117,self.width(),28), Qt.AlignCenter,
                   '尺寸框暂时隐藏 · 单位 mm' if self.hidden_box else '按原模型方向测量   ·   单位 mm')
