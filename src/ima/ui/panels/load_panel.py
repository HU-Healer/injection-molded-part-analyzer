from math import hypot, isfinite
from PySide6.QtWidgets import QCheckBox
from ima.ui.widgets import Panel, number, set_text, select_combo


class LoadPanel(Panel):
    def __init__(self):
        super().__init__()
        self.note("点选面或圆柱孔壁记录归属。解析模板只支持一个作用位置和一个固定面；压力/扭矩可记录，尚无对应求解模板。")
        self.template = self.combo("计算模板", [("矩形等截面悬臂", "cantilever"), ("矩形悬臂卡扣", "snap")])
        self.load_kind = self.combo("载荷类型", [("端部横向力 / N", "force"), ("装配位移 / mm", "displacement"), ("压力 / MPa（记录）", "pressure"), ("扭矩 / N·mm（记录）", "torque")])
        self.magnitude = self.field("载荷数值", "力 N / 位移 mm / 压力 MPa / 扭矩 N·mm")
        self.direction = self.field("方向 X, Y, Z", "所属世界坐标系，禁止零向量")
        self.load_faces = self.field("作用面 ID", "逗号分隔，1 起始")
        self.button("从模型选择受力面 / 孔壁", lambda: self.request_faces.emit("load"))
        self.support_faces = self.field("固定面 ID", "理想固定；不是自动从接触推断")
        self.button("从模型选择固定面", lambda: self.request_faces.emit("support"))
        self.distribution = self.combo("载荷分配口径", [("单个位置", "single"), ("选中位置总量（不自动均分）", "total"), ("每个位置的数值（记录）", "per_target")])
        self.fields = {}
        for key, label in [("length_mm", "有效臂长 L / mm"), ("width_mm", "截面宽度 b / mm"), ("thickness_mm", "弯曲方向厚度 t / mm"), ("allowable_deflection_mm", "许用端挠度 / mm"), ("required_displacement_mm", "卡扣所需位移 / mm"), ("small_deflection_limit_ratio", "小变形筛查位移 / L")]:
            self.fields[key] = self.field(label, "人工确认的等效模型参数")
        self.confirmed = QCheckBox("确认等效矩形截面、有效臂长与弯曲方向\n端部作用位置及理想固定支承")
        self.outer.addWidget(self.confirmed)
        self.note("模型筛查 L/t ≥ 10，位移/L 默认 ≤ 0.05，只可调紧；这是首版工程假设，不是强制标准。复杂基座、接触与长期性能未求解。")
        self.button("保存本实体载荷与等效模型", self.apply)
        self.outer.addStretch()

    @staticmethod
    def face_ids(text):
        if not text.strip():
            return []
        try:
            return [int(v.strip().lstrip("Ff")) for v in text.replace("，", ",").split(",")]
        except ValueError:
            raise ValueError("面 ID 应为逗号分隔的整数，例如 2, 5") from None

    def set_body(self, body, geometry=None):
        super().set_body(body, geometry)
        load = body.settings.load if body else {}
        support = body.settings.support if body else {}
        calc = body.settings.calculation if body else {}
        select_combo(self.template, calc.get("template", "cantilever"))
        select_combo(self.load_kind, load.get("kind", "force"))
        select_combo(self.distribution, load.get("distribution", "single"))
        set_text(self.magnitude, load.get("magnitude"))
        set_text(self.direction, ", ".join(str(v) for v in load.get("direction", [])))
        set_text(self.load_faces, ", ".join(str(v) for v in load.get("face_ids", [])))
        set_text(self.support_faces, ", ".join(str(v) for v in support.get("face_ids", [])))
        for key, field in self.fields.items():
            set_text(field, calc.get(key, 0.05 if key == "small_deflection_limit_ratio" else None))
        self.confirmed.setChecked(calc.get("geometry_confirmed") is True)

    def apply(self):
        if not self.body:
            return
        parts = self.direction.text().replace("，", ",").split(",")
        if len(parts) != 3:
            raise ValueError("载荷方向需要三个逗号分隔的数")
        direction = [number(v, "载荷方向", False) for v in parts]
        if not isfinite(hypot(*direction)):
            raise ValueError("载荷方向模长超出范围，请缩小方向分量")
        if not any(direction):
            raise ValueError("载荷方向不能为零向量")
        load_ids = self.face_ids(self.load_faces.text())
        support_ids = self.face_ids(self.support_faces.text())
        for face_id in load_ids + support_ids:
            self.geometry.face(face_id)
        calculation = {key: number(field.text(), key) for key, field in self.fields.items()}
        calculation.update(template=self.template.currentData(), geometry_confirmed=self.confirmed.isChecked())
        if calculation["small_deflection_limit_ratio"] is None:
            calculation.pop("small_deflection_limit_ratio")
        load = {"body_id": self.body.id, "face_ids": load_ids, "kind": self.load_kind.currentData(), "magnitude": number(self.magnitude.text(), "载荷数值"), "direction": direction, "distribution": self.distribution.currentData()}
        support = {"body_id": self.body.id, "face_ids": support_ids, "kind": "fixed"}
        self.body.settings.calculation = calculation
        self.body.settings.load = load
        self.body.settings.support = support
        self.changed.emit()

    def picked(self, mode, face_ids):
        target = self.load_faces if mode == "load" else self.support_faces
        target.setText(", ".join(str(v) for v in face_ids))
