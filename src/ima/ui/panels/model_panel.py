from PySide6.QtWidgets import QLabel, QHBoxLayout, QPushButton
from PySide6.QtCore import Signal, Qt
from ima.ui.widgets import Panel, fmt
from ima.ui.view_tools.dimension_card import DimensionCard
from ima.ui.view_tools.icons import tool_icon


class ModelPanel(Panel):
    measure_requested = Signal()

    def __init__(self):
        super().__init__()
        self.heading.setTextFormat(Qt.PlainText)
        self.outer.setSpacing(10)
        self.outer.setAlignment(Qt.AlignTop)
        row = QHBoxLayout()
        self.outer.addLayout(row)
        self.tags = []
        for _ in range(3):
            tag = QLabel()
            tag.setAlignment(Qt.AlignCenter)
            row.addWidget(tag)
            self.tags.append(tag)
        self.size_title = QLabel()
        self.size_title.setStyleSheet('font-weight:600;padding-top:6px')
        self.outer.addWidget(self.size_title)
        self.dimensions = DimensionCard()
        self.outer.addWidget(self.dimensions)
        metrics = QHBoxLayout()
        self.outer.addLayout(metrics)
        self.area = self.metric(metrics, '#eaf3ff', '#155dad')
        self.volume = self.metric(metrics, '#e3f6f1', '#006e5c')
        self.face_count = QLabel()
        self.face_count.setStyleSheet('padding:10px;background:#edf2f8;border-radius:8px')
        self.outer.addWidget(self.face_count)
        self.more = QPushButton('查看零件编号与路径  ▾')
        self.more.setCheckable(True)
        self.outer.addWidget(self.more)
        self.details = self.note('')
        self.details.setTextFormat(Qt.PlainText)
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.more.toggled.connect(self.toggle_details)
        self.toggle_details(False)
        self.face_details = self.note('')
        self.measure = self.button('测量两面最短距离', self.measure_requested.emit)
        self.measure.setIcon(tool_icon('measure'))
        self.outer.addStretch()

    @staticmethod
    def metric(row, background, color):
        label = QLabel()
        label.setAlignment(Qt.AlignCenter)
        label.setStyleSheet(f'background:{background};color:{color};border-radius:9px;padding:12px 2px')
        row.addWidget(label, 1)
        return label

    def toggle_details(self, visible):
        self.details.setVisible(visible)
        self.more.setText('收起零件信息  ▴' if visible else '查看零件编号与路径  ▾')

    def set_body(self, body, geometry=None):
        super().set_body(body, geometry)
        self.more.setChecked(False)
        self.face_details.hide()
        for widget in (*self.tags, self.size_title, self.dimensions, self.area, self.volume,
                       self.face_count, self.more, self.measure):
            widget.setVisible(body is not None)
        if not body:
            self.details.clear()
            return
        solid = body.kind == 'solid'
        preview = body.area_mm2 is None
        states = [('实体' if solid else '曲面') + (' ✓' if body.valid else ' 无效'),
                  '可见' if body.visible else '已隐藏', '参与检查' if body.included else '不检查']
        for tag, text, ok in zip(self.tags, states, (body.valid, body.visible, body.included)):
            tag.setText(text)
            style = 'color:#006e5c;background:#dbf4eb' if ok else 'color:#924400;background:#fff0db'
            tag.setStyleSheet(style + ';border-radius:10px;padding:5px')
        self.tags[0].setToolTip('几何有效性仅表示模型数据是否有效，结构设计仍需检查。')
        self.size_title.setText('外形尺寸 · 预览估算' if preview else '外形尺寸')
        self.dimensions.display(dict(dimensions_mm=body.dimensions, bbox_mm=body.bbox, enabled=False))
        for label, title, value in ((self.area, '表面积  mm²', body.area_mm2),
                                    (self.volume, '体积  mm³', body.volume_mm3)):
            text = fmt(value) if value is not None else '检查后显示' if preview else '不适用'
            if label is self.volume and (not solid or not body.valid):
                text = '不适用'
            label.setText(f'{title}<br><span style="font-size:16px;font-weight:600">{text}</span>')
        self.face_count.setText(f'模型面数　<b>{body.face_count:,}</b>')
        self.details.setText(f'装配路径　{body.instance_path}\n定义编号　{body.definition_id}\n实例编号　{body.id}')

    def show_face(self, info):
        text = f"面 F{info['id']} · {info['type']}\n面积 {info['area_mm2']:.3f} mm²"
        if 'diameter_mm' in info:
            text += f" · 直径 {info['diameter_mm']:.3f} mm"
        self.face_details.setText(text)
        self.face_details.show()
