from ima.ui.widgets import Panel, number, set_text, select_combo


class MaterialPanel(Panel):
    def __init__(self):
        super().__init__()
        self.note("材料族用于制造参考。受力计算需要具体牌号、状态和有来源的许用值；不按玻纤含量自动增强。")
        self.family = self.combo("材料族", [("未指定", ""), *[(v, v) for v in ("ABS", "POM", "PA", "PC", "PP", "PET", "PBT", "PE", "其他")]])
        self.fields = {}
        for key, label, hint in [
            ("grade", "供应商 / 牌号", "输入具体牌号"),
            ("density_g_cm3", "密度 / g·cm⁻³", "选填；提供后用于模型质量"),
            ("density_source", "密度来源", "供应商资料、状态及页码；不采用默认密度"),
            ("fiber_fraction_pct", "玻纤 / %", "无填料明确填 0"),
            ("elastic_modulus_mpa", "弹性模量 E / MPa", "匹配工况、方向和应变范围"),
            ("allowable_stress_mpa", "许用应力 / MPa", "不是直接套用断裂强度"),
            ("allowable_strain", "许用应变 / 无量纲", "例如 0.01 表示 1%"),
            ("reference_temperature_c", "数据温度 / °C", "材料试验/许用数据温度"),
            ("moisture_state", "数据湿度状态", "如 dry / conditioned"),
            ("direction_basis", "方向性数据依据", "GF 需与计算方向匹配"),
            ("allowable_basis", "许用值依据", "准则、状态与安全系数出处"),
            ("source", "数据来源", "资料、页码或网址"),
            ("version", "数据版本", "原始数据版本/日期"),
        ]:
            self.fields[key] = self.field(label, hint)
        self.environment = {}
        for key, label, hint in [("temperature_c", "使用温度 / °C", "与数据温度分别保存"), ("duration_h", "载荷持续 / h", "需明确，首版仅短期 ≤ 1h"), ("moisture_state", "使用湿度状态", "如 dry / conditioned"), ("chemical", "化学接触", "无接触明确填 none"), ("fiber_direction", "纤维方向假设", "未知 / 已知方向及坐标系")]:
            self.environment[key] = self.field(label, hint)
        self.button("保存本实体材料与工况", self.apply)
        self.outer.addStretch()

    def set_body(self, body, geometry=None):
        super().set_body(body, geometry)
        material = body.settings.material if body else {}
        conditions = body.settings.conditions if body else {}
        select_combo(self.family, material.get("family", ""))
        for key, field in self.fields.items():
            set_text(field, material.get(key))
        for key, field in self.environment.items():
            value = conditions.get(key)
            set_text(field, "none" if key == "chemical" and value == "" else value)

    def apply(self):
        if not self.body:
            return
        numeric = {"fiber_fraction_pct", "elastic_modulus_mpa", "allowable_stress_mpa", "allowable_strain", "reference_temperature_c", "density_g_cm3"}
        material = {"family": self.family.currentData()}
        for key, field in self.fields.items():
            material[key] = number(field.text(), key) if key in numeric else field.text().strip()
        if material['density_g_cm3'] is not None:
            if material['density_g_cm3'] <= 0:
                raise ValueError('密度必须大于零（g/cm³）')
            if not material['density_source']:
                raise ValueError('请填写密度来源后再保存')
        conditions = {key: number(field.text(), key) if key in {"temperature_c", "duration_h"} else field.text().strip() for key, field in self.environment.items()}
        chemical = conditions["chemical"]
        conditions["chemical"] = "" if chemical.casefold() in {"none", "无", "无接触"} else chemical or None
        self.body.settings.material = material
        self.body.settings.conditions = conditions
        self.changed.emit()
