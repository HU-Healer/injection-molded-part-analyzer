from PySide6.QtWidgets import QTextBrowser, QCheckBox
from PySide6.QtCore import Signal
from ima.ui.widgets import Panel, rich_details, fmt, KIND


class ModelPanel(Panel):
    measure_requested = Signal()

    def __init__(self):
        super().__init__()
        self.details = QTextBrowser()
        self.details.setOpenExternalLinks(True)
        self.outer.addWidget(self.details, 1)
        self.face_details = self.note("切换到面选择后，单击模型查看面面积和解析类型。")
        self.button("测量两张面之间的最短距离", self.measure_requested.emit)

    def set_body(self, body, geometry=None):
        super().set_body(body, geometry)
        if not body:
            self.details.setPlainText("导入 STEP 后显示真实尺寸、实体和曲面；没有模型时不产生分析数值。")
            return
        preview = body.area_mm2 is None
        self.details.setHtml(rich_details(body.name, [
            ("类型", KIND[body.kind]), ("实例路径", body.instance_path),
            ("预览外形约 X × Y × Z / mm" if preview else "世界坐标外形 X × Y × Z / mm", " × ".join(fmt(v) for v in body.dimensions)),
            ("表面积 / mm²", "分析时计算" if preview else fmt(body.area_mm2)),
            ("体积 / mm³", "分析时计算" if preview else fmt(body.volume_mm3)),
            ("CAD 面数", body.face_count), ("B-rep", "有效" if body.valid else "无效，物理分析受限"),
            ("定义 ID", body.definition_id), ("实例 ID", body.id),
            ("显示 / 分析", f"{'可见' if body.visible else '隐藏'} / {'纳入' if body.included else '排除'}")]))

    def show_face(self, info):
        text = f"面 F{info['id']} · {info['type']}\n面积 {info['area_mm2']:.3f} mm²"
        if "diameter_mm" in info:
            text += f" · 直径 {info['diameter_mm']:.3f} mm"
        self.face_details.setText(text)
