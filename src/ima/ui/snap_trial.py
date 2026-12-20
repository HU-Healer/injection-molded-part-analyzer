"""Standalone sizing aid. Never writes inferred inputs to the engineering project."""
from math import ceil, floor
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QPainter, QColor, QPen, QPolygon
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QProgressBar, QWidget, QGridLayout)
from ima.calculations.snap import sizing, SOURCE


class ArmSketch(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(136)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor('#eff6ff'))
        p.translate((self.width()-450)//2, 0)
        p.fillRect(24, 20, 23, 98, QColor('#90a7bd'))
        p.setPen(QPen(QColor('#1363ac'), 2))
        p.setBrush(QColor('#b9ddff'))
        p.drawPolygon(QPolygon([QPoint(x,y) for x,y in [(47,51),(305,51),(305,30),(348,51),(348,72),(47,72)]]))
        p.drawLine(49,20,304,20)
        for x in (49,304):
            p.drawLine(x,15,x,25)
        p.fillRect(112,5,124,29,QColor('#eff6ff'))
        p.drawText(126,24,'L  有效悬臂长')
        p.drawLine(98,51,98,72)
        p.drawText(106,67,'h  臂厚')
        p.setPen(QPen(QColor('#007a68'),2,Qt.DashLine))
        p.drawLine(47,72,348,111)
        p.setPen(QPen(QColor('#007a68'),2))
        p.drawLine(348,72,348,111)
        p.drawLine(342,105,348,111)
        p.drawLine(354,105,348,111)
        p.drawText(356,96,'y  退让量')
        p.end()


class SnapTrial(QDialog):
    def __init__(self, parent=None, depth=None):
        super().__init__(parent)
        self.setWindowTitle('卡扣试算 · 矩形等厚悬臂')
        self.setMinimumWidth(530)
        self.setStyleSheet('QDialog{background:white} QLineEdit{padding:7px;border-radius:6px;}')
        box = QVBoxLayout(self)
        box.setContentsMargins(22,18,22,18)
        box.setSpacing(10)
        title = QLabel('装配时，扣臂要弯多少？')
        title.setStyleSheet('font-size:19px;font-weight:bold')
        box.addWidget(title)
        box.addWidget(ArmSketch())
        note = QLabel('单件只能手动试算。测扣合量需导入已扣合的两个独立实体。' if depth is None else
                      f'当前扣合量 {depth:.4f} mm。请按装配路径和公差核对实际退让量。')
        note.setWordWrap(True)
        box.addWidget(note)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        box.addLayout(grid)
        self.inputs = []
        for i,(name,hint) in enumerate([('悬臂长 L / mm','留空可反推所需长度'), ('臂厚 h / mm','弯曲方向的厚度'),
                                       ('装配退让量 y / mm','单个扣臂需要让开的距离'),('材料许用应变 / %','按工况填写，1 表示 1%')]):
            row, col = divmod(i,2)
            grid.addWidget(QLabel(name),2*row,col)
            field = QLineEdit()
            field.setPlaceholderText(hint)
            grid.addWidget(field,2*row+1,col)
            self.inputs.append(field)
            field.textChanged.connect(self.refresh)
        if depth is not None:
            use = QPushButton('用当前扣合量估算退让量')
            use.clicked.connect(lambda: self.inputs[2].setText(str(round(float(depth), 8))))
            box.addWidget(use)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setMinimumHeight(75)
        self.result.setToolTip(SOURCE)
        box.addWidget(self.result)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(7)
        box.addWidget(self.bar)
        bottom = QHBoxLayout()
        box.addLayout(bottom)
        desc = QLabel('仅作短期应变估算，未计根部圆角、摩擦和反复拆装。')
        desc.setObjectName('muted')
        bottom.addWidget(desc)
        done = QPushButton('关闭')
        done.clicked.connect(self.accept)
        bottom.addWidget(done)
        self.refresh()

    def refresh(self):
        self.bar.hide()
        self.result.setStyleSheet('background:#edf4ff;color:#164e87;padding:10px;border-radius:8px')
        text = [field.text().strip() for field in self.inputs]
        if not all(text[1:]):
            self.result.setText('填入臂厚、退让量和许用应变，可反推悬臂长度。\n再填现有臂长，即可比较所需应变和材料限值。')
            return
        try:
            args = [float(t) if t else None for t in text]
            if any(v is not None and not .000001 <= v <= 1e5 for v in args):
                raise ValueError()
            values = sizing(*args)
        except (ArithmeticError, ValueError):
            self.result.setText('请填写正数，许用应变须小于 100%。请核对单位和小数点。')
            return
        size = f"臂长至少 {ceil(values['length_min']*10000)/10000:.4f} mm（含模型适用条件）"
        if 'utilization' not in values:
            self.result.setText(size + ('\n当前臂长不足臂厚的 10 倍或退让超过臂长的 5%，需另行验证。' if values.get('outside') else ''))
            return
        ratio = values['utilization']
        risk = ratio > 1
        color, bg = ('#ae4514','#fff1e5') if risk else ('#006a55','#dcf6ec')
        self.result.setStyleSheet(f'background:{bg};color:{color};padding:10px;border-radius:8px')
        status = '超过许用应变，优先加长悬臂或减小退让量' if risk else '估算应变未超过输入限值'
        self.result.setText(f"{status}\n所需应变 {values['required_percent']:.4f}%    占限值 {ratio*100:.1f}%\n{size}\n"
                            f"退让上限 {floor(values['travel_max']*10000)/10000:.4f} mm    臂厚上限 {floor(values['thickness_max']*10000)/10000:.4f} mm（分别保持其余输入不变）")
        self.bar.setStyleSheet(f'QProgressBar{{background:#e6edf4;border:0}} QProgressBar::chunk{{background:{color}}}')
        self.bar.setValue(min(100,round(100*ratio)))
        self.bar.show()
