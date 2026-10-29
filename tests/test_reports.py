import base64
from html import escape
from html.parser import HTMLParser
import json

import pytest

from ima.domain.models import Body, BodySettings, Feature, Finding, Project


class ReportParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.images = []
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        attributes = dict(attrs)
        if tag == "a":
            self.links.append(attributes.get("href", ""))
        if tag == "img":
            self.images.append(attributes.get("src", ""))
        assert not any(key.startswith("on") for key in attributes)


@pytest.fixture
def report_project():
    body = Body(
        "instance-a", '壳体 <script>alert("body")</script>', "solid", face_count=6,
        bbox=[0, 0, 0, 20, 10, 2], area_mm2=520, volume_mm3=400,
        visible=False, included=True, stale=True,
        settings=BodySettings(
            material={"family": "ABS", "grade": "sample-only", "source": "https://example.com/material", "version": "mat-v2"},
            conditions={"temperature_c": 23, "duration_h": 24, "chemical": "<acid>"},
            load={"body_id": "instance-a", "face_ids": [2], "kind": "force", "magnitude": 1,
                  "direction": [0, 0, 1], "distribution": "single"},
            support={"body_id": "instance-a", "face_ids": [1], "kind": "fixed"},
            calculation={"template": "cantilever", "length_mm": 20, "geometry_confirmed": True},
            nominal_thickness_mm=2.1, nominal_confirmed=True,
            draft_axis=[0, 0, 1], draft_confirmed=True,
        ),
        thickness={"status": "sampled", "min_mm": 1.8, "nominal_mm": 2,
                   "coverage": 0.8, "coverage_definition": "有效样本 / 尝试样本；不是面积覆盖率",
                   "unexamined_faces": 1, "unsupported_face_ids": [6],
                   "algorithm_version": "normal-chord-1.0", "definition": "连续材料内法向弦长",
                   "reason": "圆角及交汇需复核", "samples": [{"face_id": 3, "thickness_mm": 2}]},
        features=[
            Feature("f-auto", "instance-a", "rib", [3], {"root_mm": 1.2},
                    {"root_mm": 1.0}, "原始量测证据", "confirmed", "auto"),
            Feature("f-manual", "instance-a", "boss", [4], {"outer_diameter_mm": 6},
                    {}, "人工补充", "candidate", "manual"),
            Feature("f-reject", "instance-a", "snap", [5], {}, {}, "疑似", "rejected", "auto"),
        ],
        findings=[Finding("r-1", "instance-a", "筋根候选规则", "reference", "tr=1.2 mm",
                          "候选区间 0.4T–0.6T", "tr/T", "https://example.com/rule", "candidate-v3; ABS", "f-auto", [3]),
                  Finding("r-2", "instance-a", "来源文本", "not_evaluated", source="MIT 梁资料 https://example.com/beam v1")],
        calculation_result={"status": "incomplete", "values": {"stress_mpa": 3},
                            "missing": ["真实材料许用依据"], "formula": "sigma = 6 F L / b t²",
                            "source": "https://example.com/beam", "assumptions": ["所选等截面线弹性模板"]},
    )
    second = Body("instance-b", "开放曲面", "surface", face_count=1, valid=False, included=False)
    return Project("input.step", "C:/local/input.step", "a" * 64, ["mm"], None,
                   [body, second], ["<diagnostic>&待复核"])


def test_html_is_local_printable_and_contains_traceable_per_body_results(report_project, tmp_path):
    from ima.reports.html_report import export_html
    path = export_html(report_project, tmp_path / "report.html")
    assert path == tmp_path / "report.html"
    content = path.read_text(encoding="utf-8")
    for expected in ["注塑零件分析工具", "instance-a", "instance-b", "可见", "参与分析", "几何有效",
                     "已失效", "520", "400", "ABS", "sample-only", "mat-v2", "temperature_c",
                     "24", "载荷", "支承", "direction", "distribution", "2.1", "出模", "cantilever",
                     "f-auto", "f-manual", "f-reject", "自动", "人工", "confirmed", "rejected",
                     "root_mm", "原始", "覆盖", "1.2", "1.0", "0.8", "不是面积覆盖率",
                     "未检查面", "连续材料内法向弦长", "normal-chord-1.0", "圆角及交汇需复核",
                     "stress_mpa", "真实材料许用依据", "sigma = 6 F L / b t²", "所选等截面线弹性模板",
                     "筋根候选规则", "candidate-v3", "0.4T–0.6T", "未分析", "未评估", "未检出"]:
        assert expected in content, expected
    assert "全部合格" not in content
    assert "@media print" in content
    parser = ReportParser()
    parser.feed(content)
    assert "script" not in parser.tags
    assert "link" not in parser.tags
    assert {"https://example.com/material", "https://example.com/rule", "https://example.com/beam"} <= set(parser.links)


def test_every_user_text_field_is_escaped_and_sources_are_safe(report_project, tmp_path):
    from ima.reports.html_report import export_html
    payload = '<img src=x onerror="alert(1)">&'
    report_project.source_name = payload
    report_project.diagnostics = [payload]
    body = report_project.bodies[0]
    body.settings.material[payload] = payload
    body.settings.material["source"] = "javascript:alert('material')"
    body.features[0].evidence = payload
    body.features[0].dimensions = {payload: payload}
    body.findings[0].source = 'javascript:alert("finding")'
    body.findings[0].title = payload
    body.findings[0].suggestion = payload
    body.calculation_result["formula"] = payload
    body.calculation_result["source"] = "data:text/html,<script>alert(1)</script>"
    content = export_html(report_project, tmp_path / "safe.html").read_text(encoding="utf-8")
    assert payload not in content
    assert escape(payload, quote=True) in content
    assert escape(body.name, quote=True) in content
    parser = ReportParser()
    parser.feed(content)
    assert "script" not in parser.tags
    assert "img" not in parser.tags
    assert all(url.startswith(("http://", "https://")) for url in parser.links)
    assert "MIT 梁资料 https://example.com/beam v1" in content


def test_optional_local_screenshot_is_embedded_as_data(report_project, tmp_path):
    from ima.reports.html_report import export_html
    image_bytes = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aRz8AAAAASUVORK5CYII=")
    screenshot = tmp_path / "截图.png"
    screenshot.write_bytes(image_bytes)
    content = export_html(report_project, tmp_path / "with-image.html", screenshot).read_text(encoding="utf-8")
    parser = ReportParser()
    parser.feed(content)
    assert len(parser.images) == 1
    assert parser.images[0] == "data:image/png;base64," + base64.b64encode(image_bytes).decode("ascii")
    assert str(screenshot) not in content


def test_active_svg_screenshot_is_rejected_without_replacing_report(report_project, tmp_path):
    from ima.reports.html_report import export_html
    screenshot = tmp_path / "unsafe.svg"
    screenshot.write_text('<svg onload="alert(1)"></svg>', encoding="utf-8")
    target = tmp_path / "existing.html"
    target.write_text("previous report", encoding="utf-8")
    with pytest.raises(ValueError, match="(截图|图像|图片)"):
        export_html(report_project, target, screenshot)
    assert target.read_text(encoding="utf-8") == "previous report"


def test_empty_project_report_explicitly_has_no_analysed_objects(tmp_path):
    from ima.reports.html_report import export_html
    content = export_html(Project(), tmp_path / "empty.html").read_text(encoding="utf-8")
    assert "尚未导入" in content
    assert "未评估" in content
    assert "全部合格" not in content


def test_json_export_preserves_complete_raw_input_overrides_and_results(report_project, tmp_path):
    from ima.reports.html_report import export_json
    before = report_project.to_dict()
    target = export_json(report_project, tmp_path / "raw.json")
    assert target == tmp_path / "raw.json"
    assert json.loads(target.read_text(encoding="utf-8")) == before
    assert report_project.to_dict() == before
    assert "source_bytes" not in target.read_text(encoding="utf-8")


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_json_export_rejects_nonfinite_numbers_and_keeps_previous_export(report_project, tmp_path, value):
    from ima.reports.html_report import export_json
    target = tmp_path / "raw.json"
    target.write_text("previous", encoding="utf-8")
    report_project.bodies[0].settings.material["elastic_modulus_mpa"] = value
    with pytest.raises(ValueError, match="(有限|JSON|数值)"):
        export_json(report_project, target)
    assert target.read_text(encoding="utf-8") == "previous"


def test_missing_calculation_provenance_is_explicitly_shown(report_project, tmp_path):
    from ima.reports.html_report import export_html
    report_project.bodies[0].calculation_result = {"status": "incomplete", "missing": ["E"]}
    content = export_html(report_project, tmp_path / "incomplete.html").read_text(encoding="utf-8")
    for label in ["计算数值", "适用假设与限制", "公式"]:
        assert label in content


def test_no_original_baseline_is_not_reported_as_a_manual_override(report_project, tmp_path):
    from ima.reports.html_report import export_html
    report_project.bodies[0].features = [Feature("new-auto", "instance-a", "rib", [3],
                                                {"height_mm": 8}, origin="auto")]
    content = export_html(report_project, tmp_path / "no-baseline.html").read_text(encoding="utf-8")
    assert "无法判定尺寸覆盖" in content


@pytest.mark.parametrize("format_name", ["html", "json"])
def test_report_export_cannot_overwrite_the_original_step(report_project, tmp_path, format_name):
    from ima.reports.html_report import export_html, export_json
    source = tmp_path / "input.step"
    source.write_bytes(b"original geometry")
    report_project.source_path = str(source)
    exporter = export_html if format_name == "html" else export_json
    with pytest.raises(ValueError, match="(源|覆盖|相同)"):
        exporter(report_project, source)
    assert source.read_bytes() == b"original geometry"


def test_explicit_empty_chemical_means_no_contact_and_preserves_original_data(report_project, tmp_path):
    from ima.reports.html_report import export_html, export_json
    report_project.bodies[0].settings.conditions["chemical"] = ""
    before = report_project.to_dict()
    content = export_html(report_project, tmp_path / "no-contact.html").read_text(encoding="utf-8")
    assert '<th>chemical</th><td>已明确无化学接触</td>' in content
    assert report_project.to_dict() == before
    raw = json.loads(export_json(report_project, tmp_path / "no-contact.json").read_text(encoding="utf-8"))
    assert raw["bodies"][0]["settings"]["conditions"]["chemical"] == ""


@pytest.mark.parametrize("state", ["absent", "none"])
def test_missing_or_null_chemical_is_not_assumed_to_be_no_contact(report_project, tmp_path, state):
    from ima.reports.html_report import export_html
    conditions = report_project.bodies[0].settings.conditions
    if state == "absent":
        del conditions["chemical"]
    else:
        conditions["chemical"] = None
    before = report_project.to_dict()
    content = export_html(report_project, tmp_path / "unknown-contact.html").read_text(encoding="utf-8")
    assert '<th>chemical</th><td><span class="muted">未提供</span></td>' in content
    assert "已明确无化学接触" not in content
    assert report_project.to_dict() == before


def test_nonempty_chemical_and_other_empty_fields_keep_their_distinct_meanings(report_project, tmp_path):
    from ima.reports.html_report import export_html
    report_project.bodies[0].settings.material["grade"] = ""
    content = export_html(report_project, tmp_path / "acid-contact.html").read_text(encoding="utf-8")
    assert '<th>chemical</th><td>&lt;acid&gt;</td>' in content
    assert '牌号 <small>(grade)</small></th><td><span class="muted">未提供</span></td>' in content
    assert "已明确无化学接触" not in content
