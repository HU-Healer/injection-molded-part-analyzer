from PySide6.QtCore import Signal
from PySide6.QtWidgets import QTextBrowser, QPushButton, QProgressBar, QLabel, QWidget
from ima.ui.structure_summary import structure_summary
from ima.ui.widgets import Panel, rich_details, STATUS, fmt


class ResultsPanel(Panel):
    locate_minimum = Signal()
    locate_feature = Signal(object)

    def __init__(self):
        super().__init__()
        self.stage = QLabel()
        self.stage.setWordWrap(True)
        self.stage.setStyleSheet('background:#e6f1ff;color:#134679;padding:12px;font-weight:bold')
        self.bar = QProgressBar()
        self.bar.setStyleSheet('QProgressBar {background:#dce6f2;color:#153855;text-align:center;border:0;height:20px} QProgressBar::chunk {background:#65cbb4}')
        for widget in (self.stage, self.bar):
            self.outer.addWidget(widget)
            widget.hide()
        self.space = QWidget()
        self.space.hide()
        self.outer.addWidget(self.space, 1)
        self.details = QTextBrowser()
        self.details.setStyleSheet('QTextBrowser {background:#f8fafd; border:0; padding:3px; font-size:13px;}')
        self.details.setOpenLinks(False)
        self.details.anchorClicked.connect(self.follow)
        self.outer.addWidget(self.details, 1)
        self.minimum = self.button('定位最薄采样点', self.locate_minimum.emit)
        self.loads = QPushButton('可选 · 受力计算')
        self.loads.setToolTip('只有估算受力变形时才需要设置载荷和固定位置')
        self.outer.addWidget(self.loads)

    def checking(self, active):
        self.stage.setVisible(active)
        self.bar.setVisible(active)
        self.space.setVisible(active)
        self.details.setVisible(not active)
        self.loads.setVisible(not active)
        self.minimum.setVisible(not active and bool(self.body and self.body.thickness and not self.body.stale))
        if active:
            self.bar.setRange(0, 0)
            self.stage.setText('正在准备工程几何…')

    def update_progress(self, text):
        if self.bar.isHidden():
            return text
        prefix, _, message = text.partition('] ')
        if prefix.startswith('[') and prefix[1:].isdigit():
            self.bar.setRange(0, 100)
            self.bar.setValue(int(prefix[1:]))
            text = message
        self.stage.setText(text)
        return text

    def follow(self, url):
        key = url.toString()
        if key.startswith('part:'):
            self.locate_feature.emit(self.body.features[int(key.split(':')[1])])
        elif key.startswith('group:'):
            self.details.setHtml(structure_summary(self.body, key.split(':')[1]))
        elif key == 'details':
            self.technical(self.body)
        elif key == 'summary':
            self.set_body(self.body, self.geometry)

    def set_body(self, body, geometry=None):
        super().set_body(body, geometry)
        self.minimum.setVisible(bool(body and body.thickness and not body.stale))
        self.loads.setText('返回受力计算' if body and body.calculation_result.get('values') else '可选 · 受力计算')
        if not body:
            self.details.setPlainText("请先导入 STEP。")
            return
        self.details.setHtml(structure_summary(body))

    def technical(self, body):
        thickness = body.thickness
        calc = body.calculation_result
        self.details.setHtml('<a href="summary">‹ 返回检查建议</a>' + rich_details("本实体分析摘要", [("结果状态", "需重算" if body.stale else "有结果" if thickness else "未分析"), ("参与分析", "是" if body.included else "否"), ("名义主壁 T / mm", fmt(body.settings.nominal_thickness_mm) + (" · 已确认" if body.settings.nominal_confirmed else " · 待确认")), ("法向采样 P05 / P50 / P95 / mm", " / ".join(fmt(thickness.get(k)) for k in ("p05_mm", "p50_mm", "p95_mm"))), ("有效法向样本", f"{thickness.get('valid_samples', 0)} / {thickness.get('attempted', 0)}；未检查面 {thickness.get('unexamined_faces', 0)}"), ("厚度定义 / 覆盖口径", thickness.get("definition", "未分析") + "\n" + thickness.get("coverage_definition", "")), ("特征口径", f"{len(body.features)} 个候选/人工记录；未检出不表示确认不存在"), ("工程计算", STATUS.get(calc.get("status"), "尚未计算")), ("计算值", "\n".join(f"{k} = {fmt(v, 5)}" for k, v in calc.get("values", {}).items()) or "无"), ("缺失条件", "\n".join(calc.get("missing", [])) or "见具体结果的适用边界"), ("公式", calc.get("formula", "")), ("来源", calc.get("source", "")), ("适用边界", "\n".join(calc.get("assumptions", [])))]))

    def show_finding(self, finding):
        self.details.setHtml('<a href="summary">‹ 返回检查建议</a>' + rich_details(finding.title, [("状态", STATUS.get(finding.status, finding.status)), ("测量值", finding.measured), ("建议 / 缺少条件", finding.suggestion), ("公式与代入", finding.formula), ("来源与版本", finding.source), ("适用条件", finding.conditions), ("对象引用", finding.body_id + ("\n" + finding.feature_id if finding.feature_id else ""))]))
