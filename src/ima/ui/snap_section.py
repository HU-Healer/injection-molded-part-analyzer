from PySide6.QtCore import Qt, QPointF, QRectF, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QWidget
from ima.cad.snap_section import profiles


class SectionCanvas(QWidget):
    loops = None
    status = '正在剖切公母扣…'

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor('#f6f9fc'))
        if not self.loops:
            p.drawText(self.rect(), Qt.AlignCenter, self.status)
            return
        pair = self.pair
        cx, cy = self.width()*.46, self.height()*.51
        scale = min(self.height()/4.65, self.width()/7, self.width()*.32/pair.depth,
                    self.height()*.35/max(.001,pair.gap))
        for loops,fill,stroke in zip(self.loops, ['#acd9ff','#98e4c9'], ['#165997','#11624c']):
            path = QPainterPath()
            for loop in loops:
                path.addPolygon(QPolygonF([QPointF(cx+x*scale,cy+y*scale) for x,y in loop]))
                path.closeSubpath()
            p.fillPath(path,QColor(fill))
            p.strokePath(path,QPen(QColor(stroke),1.6))

        def line(x,y,u,v):
            p.drawLine(QPointF(x,y),QPointF(u,v))

        def tag(x,y,text,color):
            font = p.font()
            font.setPixelSize(16)
            font.setBold(True)
            p.setFont(font)
            box = QRectF(x-98,y-19,196,38)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawRoundedRect(box,5,5)
            p.setPen(Qt.white)
            p.drawText(box, Qt.AlignCenter, text)

        # The depth is a projection. For sloped locks account for the normal offset.
        import math
        a = math.radians(pair.angle)
        dx = pair.depth*scale/2
        gx,gy = math.sin(a)*pair.gap*scale/2,math.cos(a)*pair.gap*scale/2
        left,right = cx-dx,cx+dx
        level = self.height()*.21
        ink = '#183c67'
        p.setPen(QPen(QColor(ink),1.5))
        for x,sign in [(left,1),(right,-1)]:
            y = cy+sign*gy-(x-cx-sign*gx)*math.tan(a)
            line(x,y,x,level-10)
            line(x,level,x+sign*8,level-4)
            line(x,level,x+sign*8,level+4)
        line(left,level,right,level)
        tag(cx,level-36,f'扣合量  {pair.depth:.4f} mm',ink)
        ink = '#ad440d'
        p.setPen(QPen(QColor(ink),1.6))
        p.save()
        p.translate(cx,cy)
        p.rotate(-pair.angle)
        end = min(self.width()*.33,self.height()*.42)
        for sign in (-1,1):
            y = sign*pair.gap*scale/2
            line(0,y,end+10,y)
            line(end,y,end,y+sign*40)
            line(end,y,end-4,y+sign*9)
            line(end,y,end+4,y+sign*9)
        pos = p.transform().map(QPointF(end,pair.gap*scale/2+56))
        p.restore()
        tag(pos.x(),pos.y(),f'间隙  {pair.gap:.4f} mm',ink)


class SnapSection(QDialog):
    def __init__(self,parent,parts,pair,index):
        super().__init__(parent)
        self.setWindowTitle('卡扣剖面')
        self.resize(940,690)
        self.setMinimumSize(680,470)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row)
        for text,color in [(f'{index+1:02}   扣合剖面   ·   {pair.kind}','#183c67'),('■  公扣','#165997'),('■  母扣','#11624c')]:
            label = QLabel(text)
            label.setStyleSheet(f'color:{color};font-size:16px;font-weight:bold;padding:8px')
            row.addWidget(label)
        row.addStretch()
        back = QPushButton('返回装配体')
        back.clicked.connect(self.accept)
        row.addWidget(back)
        self.canvas = SectionCanvas()
        self.canvas.pair = pair
        layout.addWidget(self.canvas,1)
        def build():
            try:
                self.canvas.loops = profiles(parts,pair)
            except (ValueError,RuntimeError) as exc:
                self.canvas.status = f'剖切失败 · {exc}'
            self.canvas.update()
        QTimer.singleShot(50,self,build)
