import numpy as np
from OCP.AIS import AIS_Shape
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.Graphic3d import Graphic3d_ZLayerId_Topmost
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.gp import gp_Pnt
from ima.cad.snap_meter import contours, measure
from .snap_callout import Callout


class SectionMeter:
    def __init__(self,v,pair,result,hint):
        self.v,self.hint = v,hint
        self.edges = list(contours(result,pair.anchor))
        self.span = 2*result[-1]
        self.actors = []
        self.label = self.first = self.mode = None

    def clear(self):
        self.v._edge_preview(None)
        for actor in self.actors:
            self.v.context.Remove(actor,False)
        self.actors.clear()
        if self.label:
            self.label.dispose()
        self.label = self.first = None
        self.v.view.Redraw()

    def start(self,mode):
        self.clear()
        self.mode = mode
        guide = {'清除':'蓝色公扣 · 绿色母扣   拖动旋转，点空白返回',
                 '厚度':'点截面上同一零件的两条对边，量最短距离',
                 '角度':'点两条截面直边，量较小夹角（0–90°）',
                 '长度':'点一条完整截面边，量边长'}
        self.hint.setText(f'范围 {self.span:.2f} mm  ·  '+guide[mode])

    def hit(self,x,y):
        if self.mode in (None,'清除'):
            return None
        best,found = (8*self.v.devicePixelRatioF())**2,None
        for item in self.edges:
            points = np.array([self.v.view.Convert(*p) for p in item[1]],float)
            d = np.diff(points,axis=0)
            delta = [x,y]-points[:-1]
            t = np.clip((delta*d).sum(1)/np.maximum((d*d).sum(1),1),0,1)
            distance = ((delta-t[:,None]*d)**2).sum(1).min()
            if distance<best:
                best,found = distance,item
        return found

    def hover(self,x,y):
        item = self.hit(x,y)
        self.v._edge_preview(item[0] if item else None)

    def mark(self,edge):
        actor = AIS_Shape(edge)
        actor.SetWidth(4.)
        actor.SetColor(Quantity_Color(1.,.08,.28,Quantity_TOC_RGB))
        actor.SetZLayer(Graphic3d_ZLayerId_Topmost)
        self.v.context.Display(actor,0,-1,False)
        self.actors.append(actor)

    def click(self,x,y):
        item = self.hit(x,y)
        if not item:
            return False
        if self.label:
            self.start(self.mode)
        self.v._edge_preview(None)
        if self.mode=='角度' and len(item[1])!=2:
            self.hint.setText('请选择直边，圆角和曲边没有固定方向')
            return True
        if self.mode!='长度' and not self.first:
            self.first = item
            self.mark(item[0])
            self.hint.setText('已选第一条边，请点第二条边')
        else:
            try:
                text,anchor,lines = measure(self.mode,self.first or item,item)
            except ValueError as exc:
                self.hint.setText(str(exc))
                return True
            self.mark(item[0])
            for a,b in lines:
                self.mark(BRepBuilderAPI_MakeEdge(gp_Pnt(*a),gp_Pnt(*b)).Edge())
            self.label = Callout(self.v,tuple(anchor),[],0)
            self.label.setText(text)
            self.label.accent = '#dc3260'
            self.label.setStyleSheet('background:white;color:#a31346;border:2px solid #dc3260;border-radius:6px;padding:8px;font:bold 15px "Microsoft YaHei UI";')
            self.label.adjustSize()
            self.label.move(32,int(self.v.height()*.69))
            self.label.show()
            self.label.sync(False)
            self.hint.setText(text+'   ·   继续点边重测，点空白返回装配体')
        self.v.view.Redraw()
        return True
