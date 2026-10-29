from PySide6.QtCore import Signal
from PySide6.QtWidgets import QTextBrowser
from ima.ui.widgets import Panel, rich_details, STATUS, fmt


class ResultsPanel(Panel):
    locate_minimum = Signal()

    def __init__(self):
        super().__init__()
        self.details = QTextBrowser()
        self.details.setOpenExternalLinks(True)
        self.outer.addWidget(self.details, 1)
        self.button("定位最薄有效法向样本", self.locate_minimum.emit)

    def set_body(self, body, geometry=None):
        super().set_body(body, geometry)
        if not body:
            self.details.setPlainText("请先导入 STEP。")
            return
        thickness = body.thickness
        calc = body.calculation_result
        self.details.setHtml(rich_details("本实体分析摘要", [("结果状态", "需重算" if body.stale else "有结果" if thickness else "未分析"), ("参与分析", "是" if body.included else "否"), ("名义主壁 T / mm", fmt(body.settings.nominal_thickness_mm) + (" · 已确认" if body.settings.nominal_confirmed else " · 待确认")), ("法向采样 P05 / P50 / P95 / mm", " / ".join(fmt(thickness.get(k)) for k in ("p05_mm", "p50_mm", "p95_mm"))), ("有效法向样本", f"{thickness.get('valid_samples', 0)} / {thickness.get('attempted', 0)}；未检查面 {thickness.get('unexamined_faces', 0)}"), ("厚度定义 / 覆盖口径", thickness.get("definition", "未分析") + "\n" + thickness.get("coverage_definition", "")), ("特征口径", f"{len(body.features)} 个候选/人工记录；未检出不表示确认不存在"), ("工程计算", STATUS.get(calc.get("status"), "尚未计算")), ("计算值", "\n".join(f"{k} = {fmt(v, 5)}" for k, v in calc.get("values", {}).items()) or "无"), ("缺失条件", "\n".join(calc.get("missing", [])) or "见具体结果的适用边界"), ("公式", calc.get("formula", "")), ("来源", calc.get("source", "")), ("适用边界", "\n".join(calc.get("assumptions", [])))]))

    def show_finding(self, finding):
        self.details.setHtml(rich_details(finding.title, [("状态", STATUS.get(finding.status, finding.status)), ("测量值", finding.measured), ("建议 / 缺少条件", finding.suggestion), ("公式与代入", finding.formula), ("来源与版本", finding.source), ("适用条件", finding.conditions), ("对象引用", finding.body_id + ("\n" + finding.feature_id if finding.feature_id else ""))]))
