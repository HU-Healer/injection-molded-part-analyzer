"""Self-contained HTML and raw JSON reports; no external asset loading."""
from __future__ import annotations

import base64
from collections import Counter
from dataclasses import asdict
from html import escape
import json
import os
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

from ima.domain.models import Body, Project


_LABELS = {
    "id": "ID", "body_id": "实体 ID", "name": "名称", "kind": "类型",
    "definition_id": "零件定义 ID", "instance_path": "装配实例路径",
    "face_ids": "面 ID", "face_id": "面 ID", "status": "状态", "state": "人工确认状态",
    "origin": "来源类型", "source": "来源", "source_url": "来源链接", "version": "版本",
    "family": "材料族", "grade": "牌号", "formula": "公式", "assumptions": "适用假设与限制",
    "missing": "缺失项", "values": "计算数值", "title": "条目", "measured": "实测值",
    "suggestion": "建议", "conditions": "适用条件", "feature_id": "关联特征 ID",
    "evidence": "几何证据/人工备注", "definition": "壁厚定义", "coverage": "有效采样覆盖率",
    "coverage_definition": "覆盖率定义", "unexamined_faces": "未检查面数",
    "unsupported_face_ids": "无法处理的面 ID", "sampled_faces": "存在有效样本的面数",
    "face_count": "面数", "algorithm_version": "算法版本", "reason": "限制与说明",
    "samples": "可追溯采样路径", "attempted": "尝试样本数", "valid_samples": "有效样本数",
    "min_mm": "样本最小厚度 (mm)", "max_mm": "样本最大厚度 (mm)",
    "p05_mm": "加权 P05 (mm)", "p50_mm": "加权 P50 (mm)", "p95_mm": "加权 P95 (mm)",
    "nominal_mm": "自动名义厚度候选 (mm)", "nominal_thickness_mm": "采用名义厚度 (mm)",
    "nominal_confirmed": "名义厚度人工确认", "draft_axis": "出模轴", "draft_confirmed": "出模轴人工确认",
    "rib_height_branch": "筋高规则分支", "template": "计算模板", "material": "材料",
    "load": "载荷", "support": "支承", "calculation": "计算模板原始输入",
    "dimensions": "当前采用尺寸", "original_dimensions": "原始自动测量值",
}

_CSS = """
:root { color-scheme: light; font: 15px/1.6 'Microsoft YaHei', 'Segoe UI', sans-serif; color: #223140; }
body { margin: 0; background: #edf1f5; }
main { max-width: 1120px; margin: 30px auto; padding: 34px 42px; background: white; }
h1 { margin: 0 0 12px; font-size: 27px; color: #173d5d; }
h2 { border-bottom: 2px solid #d5e1eb; padding: 12px 0 8px; color: #173d5d; }
h3 { margin-top: 24px; color: #34516a; font-size: 18px; }
h4 { margin: 16px 0 8px; font-size: 15px; }
p { margin: 9px 0; }
table { border-collapse: collapse; width: 100%; margin: 12px 0 18px; table-layout: fixed; }
th, td { border: 1px solid #dce3e9; padding: 8px 10px; text-align: left; vertical-align: top; overflow-wrap: anywhere; }
th { width: 29%; background: #f2f6f9; font-weight: 600; }
td table { margin: 0; font-size: 14px; }
td table th { width: 35%; }
ul, ol { padding-left: 24px; margin: 5px 0; }
li { margin: 5px 0; }
a { color: #155a88; overflow-wrap: anywhere; }
.notice { padding: 12px 16px; background: #fff6df; border-left: 4px solid #b78a30; }
.muted { color: #637788; }
.stale { color: #9b4b19; font-weight: 600; }
.summary { display: flex; gap: 20px; flex-wrap: wrap; padding: 12px 0; }
.counts th { width: auto; }
img { max-width: 100%; height: auto; border: 1px solid #dce3e9; }
small { color: #637788; font-weight: 400; }
details { margin: 10px 0; }
summary { cursor: pointer; font-weight: 600; }
section.body { margin-top: 34px; }
@media print {
    body { background: white; font-size: 10pt; }
    main { max-width: none; margin: 0; padding: 0; }
    h2, h3, h4 { break-after: avoid; }
    tr, img { break-inside: avoid; }
    section.body { break-before: page; }
    a { color: inherit; text-decoration: underline; }
    details { display: block; }
    details > * { display: block; }
}
"""


def _text(value) -> str:
    return escape(str(value), quote=True)


def _label(key: str) -> str:
    title = _LABELS.get(key)
    return f"{_text(title)} <small>({_text(key)})</small>" if title else _text(key)


def _source(value: str) -> str:
    """Only a whole HTTP(S) URL becomes a link; titled citations stay as text."""
    try:
        parsed = urlsplit(value)
        safe = (parsed.scheme.lower() in {"http", "https"} and parsed.netloc and parsed.hostname
                and not any(character.isspace() or ord(character) < 32 for character in value))
    except ValueError:
        safe = False
    if safe:
        return f'<a href="{_text(value)}" rel="noreferrer noopener">{_text(value)}</a>'
    return _text(value)


def _render_data(value, key: str = "") -> str:
    if value is None:
        return '<span class="muted">未提供</span>'
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, dict):
        if not value:
            return '<span class="muted">未提供 / 未评估</span>'
        items = dict(value)
        if key == "conditions":
            items.setdefault("chemical", None)
        rows = "".join(f"<tr><th>{_label(name)}</th><td>{_render_data(item, name)}</td></tr>"
                       for name, item in items.items())
        return f"<table><tbody>{rows}</tbody></table>"
    if isinstance(value, (list, tuple)):
        if not value:
            return '<span class="muted">无记录</span>'
        if all(not isinstance(item, (dict, list, tuple)) for item in value):
            return ", ".join(_render_data(item, key) for item in value)
        return "<ol>" + "".join(f"<li>{_render_data(item, key)}</li>" for item in value) + "</ol>"
    if value == "":
        if key == "chemical":
            return "已明确无化学接触"
        return '<span class="muted">未提供</span>'
    if isinstance(value, str) and (key in {"source", "source_url", "url"} or key.endswith("_source")):
        return _source(value)
    return _text(value)


def _section(title: str, data) -> str:
    return f"<h3>{_text(title)}</h3>{_render_data(data)}"


def _counts(body: Body) -> str:
    counts = Counter((feature.kind, feature.origin, feature.state) for feature in body.features)
    rows = "".join(f"<tr><td>{_text(kind)}</td><td>{'自动' if origin == 'auto' else '人工'} ({_text(origin)})</td>"
                   f"<td>{_text(state)}</td><td>{count}</td></tr>"
                   for (kind, origin, state), count in sorted(counts.items()))
    if not rows:
        rows = '<tr><td colspan="4">自动未检出候选；人工记录 0</td></tr>'
    return ("<h3>特征候选与人工状态计数</h3>"
            '<p class="notice">自动候选需人工复核；未检出不等于确认不存在。人工补充和尺寸覆盖不能作为自动识别成功率。</p>'
            '<table class="counts"><thead><tr><th>类型</th><th>产生方式</th><th>状态</th><th>数量</th></tr></thead>'
            f"<tbody>{rows}</tbody></table>")


def _features(body: Body) -> str:
    if not body.features:
        return "<p>特征测量：未分析或未检出，尚无人工确认记录。</p>"
    parts = []
    for feature in body.features:
        parts.append(f"<h4>特征 {_text(feature.id)} · {_text(feature.kind)}</h4>")
        record = asdict(feature)
        dimensions = record.pop("dimensions")
        original = record.pop("original_dimensions")
        parts.append(_render_data(record))
        parts.append("<p>当前采用尺寸</p>" + _render_data(dimensions))
        parts.append("<p>原始自动测量值（保留追溯）</p>" + _render_data(original))
        if not original and dimensions and feature.origin == "auto":
            parts.append("<p>原始自动测量基线未记录，无法判定尺寸覆盖；当前采用值需人工复核。</p>")
        else:
            changed = {key: {"原始值": original.get(key), "覆盖后值": dimensions.get(key)}
                       for key in sorted(original.keys() | dimensions.keys()) if original.get(key) != dimensions.get(key)}
            parts.append("<p>人工尺寸覆盖 / 补充</p>" + (_render_data(changed) if changed else "<p>无覆盖记录。</p>"))
    return "".join(parts)


def _thickness(body: Body) -> str:
    result = dict(body.thickness)
    samples = result.pop("samples", None)
    content = "<h3>壁厚测量</h3>"
    if not result:
        content += "<p>壁厚：未分析。</p>"
    else:
        content += _render_data(result)
    content += ('<p class="notice">厚度为单实体内材料路径的采样估计；有效样本比例不等于整个表面面积已验证。'
                '样本最小值不是全局精确最小壁厚；未检查面、圆角、交汇和薄小特征需复核。</p>')
    if "unexamined_faces" not in result:
        content += "<p>未检查面数：未记录，覆盖范围待确认。</p>"
    if "coverage_definition" not in result:
        content += "<p>覆盖率定义：未记录，覆盖范围未评估。</p>"
    if samples is not None:
        content += (f"<details><summary>采样路径与面引用（{len(samples)} 条）</summary>"
                    f"{_render_data(samples)}</details>")
    return content


def _pending(body: Body) -> str:
    pending = []
    if not body.included:
        pending.append("本实体未参与当前分析；已有记录仅作历史追溯。")
    if not body.valid:
        pending.append("几何无效或待确认，物理量和分析适用性需复核。")
    if body.stale:
        pending.append("输入已变更，现有结果已失效；重新分析前不能作为当前结论。")
    if not body.thickness:
        pending.append("壁厚未分析。")
    if not body.features:
        pending.append("自动特征未检出或尚未分析，不能确认特征不存在。")
    if not body.settings.nominal_confirmed:
        pending.append("名义壁厚未人工确认。")
    if not body.settings.draft_confirmed:
        pending.append("出模轴未人工确认；未进行模具可达性与完整倒扣求解。")
    else:
        pending.append("出模轴已确认；模具可达性与完整倒扣求解未评估。")
    if not body.findings:
        pending.append("设计规则未评估。")
    if not body.calculation_result:
        pending.append("限定工程计算未分析；没有结构通过结论。")
    elif body.calculation_result.get("status") not in ("within_model", "exceeds"):
        pending.append("工程计算资料不足或不适用，具体缺失项见计算记录。")
    pending.append("完整成型仿真、通用有限元和真实玻纤取向预测未评估。")
    return "<h3>未分析 / 未评估条目</h3><ul>" + "".join(f"<li>{_text(item)}</li>" for item in pending) + "</ul>"


def _body_report(body: Body, index: int) -> str:
    parts = [f'<section class="body"><h2>{index}. {_text(body.name)} <small>({_text(body.id)})</small></h2>']
    if body.stale:
        parts.append('<p class="stale">已失效：本实体保留的分析结果属于此前输入，需重新分析。</p>')
    identity = {"实体 ID": body.id, "类型": body.kind, "definition_id": body.definition_id,
                "instance_path": body.instance_path, "可见": body.visible,
                "参与分析": body.included, "几何有效": body.valid, "结果已失效": body.stale,
                "显示颜色 RGB": body.color}
    parts.append(_render_data(identity))
    measurements = {"包围盒 [xmin,ymin,zmin,xmax,ymax,zmax] (mm)": body.bbox,
                    "外形尺寸 [X,Y,Z] (mm)": body.dimensions, "表面积 (mm²)": body.area_mm2,
                    "体积 (mm³)": body.volume_mm3, "face_count": body.face_count}
    parts.append(_section("几何测量", measurements))
    parts.append(_section("材料与使用工况", {"material": body.settings.material, "conditions": body.settings.conditions}))
    parts.append(_section("主壁、出模与规则设置", {
        "nominal_thickness_mm": body.settings.nominal_thickness_mm,
        "nominal_confirmed": body.settings.nominal_confirmed,
        "draft_axis": body.settings.draft_axis, "draft_confirmed": body.settings.draft_confirmed,
        "rib_height_branch": body.settings.rib_height_branch,
    }))
    parts.append(_thickness(body))
    parts.append(_counts(body))
    parts.append(_features(body))
    parts.append(_section("载荷与支承原始设置", {"load": body.settings.load, "support": body.settings.support}))
    parts.append(_section("限定工程计算原始输入", body.settings.calculation))
    if body.calculation_result:
        calculation = {key: body.calculation_result.get(key)
                       for key in ("status", "values", "missing", "formula", "source", "assumptions")}
        calculation.update(body.calculation_result)
        parts.append(_section("工程计算输出、公式与假设", calculation))
    else:
        parts.append("<h3>工程计算输出、公式与假设</h3><p>未分析；无当前计算结论。</p>")
    parts.append('<p class="notice">within_model 仅表示所选模板及已提供条件内满足输入许用值；需结合失效状态、适用假设与缺失资料判断。</p>')
    parts.append("<h3>问题与候选规则依据</h3><p>候选建议保留来源、适用条件与版本；厂商经验只作限定条件下参考。</p>")
    if body.findings:
        for finding in body.findings:
            parts.append(f"<h4>{_text(finding.title)} · {_text(finding.id)}</h4>")
            parts.append(_render_data(asdict(finding)))
    else:
        parts.append("<p>设计规则：未评估。</p>")
    parts.append(_pending(body))
    parts.append("</section>")
    return "".join(parts)


def _screenshot(path: str | os.PathLike) -> str:
    try:
        source = Path(path)
        if source.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("截图大小超过 32 MB 上限")
        content = source.read_bytes()
    except OSError as error:
        raise ValueError(f"无法读取报告截图：{error}") from error
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif content.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif content.startswith((b"GIF87a", b"GIF89a")):
        mime = "image/gif"
    elif content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        mime = "image/webp"
    else:
        raise ValueError("报告截图格式不支持；请使用 PNG、JPEG、GIF 或 WebP 图像")
    encoded = base64.b64encode(content).decode("ascii")
    return ("<h2>模型截图</h2><p>可与报告中的实例 ID、面 ID 对照；截图仅记录导出时视图，不替代几何测量。</p>"
            f'<img alt="导出时模型视图" src="data:{mime};base64,{encoded}">')


def _atomic_text(path: str | os.PathLike, content: str) -> Path:
    target = Path(path)
    temporary = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=target.parent,
                                         prefix=f".{target.name}.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        return target
    except (OSError, UnicodeError) as error:
        raise ValueError(f"导出报告失败：{error}") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _protect_source(project: Project, path: str | os.PathLike) -> None:
    if not project.source_path:
        return
    try:
        target = Path(path)
        source = Path(project.source_path)
        same = target.resolve() == source.resolve()
        if not same and target.exists() and source.exists():
            same = os.path.samefile(target, source)
        if same:
            raise ValueError("报告目标不能与源 STEP 文件相同，拒绝覆盖源文件")
    except (OSError, RuntimeError) as error:
        raise ValueError(f"无法核对报告目标与源文件路径：{error}") from error


def export_html(project: Project, path: str | os.PathLike, screenshot_path: str | os.PathLike | None = None) -> Path:
    """Export a printable offline report, escaping all project-provided text."""
    _protect_source(project, path)
    screenshot = _screenshot(screenshot_path) if screenshot_path is not None else ""
    parts = ['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             '<meta http-equiv="Content-Security-Policy" content="default-src &#x27;none&#x27;; img-src data:; style-src &#x27;unsafe-inline&#x27;">',
             '<title>注塑零件分析工具 · 分析报告</title>', f"<style>{_CSS}</style></head><body><main>",
             "<h1>注塑零件分析工具 · 分析报告</h1>",
             '<p class="notice">本报告逐实体记录已完成项、人工覆盖、失效状态与未评估项。结果限于原始 STEP、所选规则和明确计算模型，不能据此形成无条件的整件通过结论。</p>',
             f'<div class="summary"><span>实体：{len(project.bodies)}</span><span>参与分析：{sum(body.included for body in project.bodies)}</span>'
             f'<span>结果已失效：{sum(body.stale for body in project.bodies)}</span></div>',
             _render_data({"源文件": project.source_name, "原始源路径（仅追溯）": project.source_path,
                           "源 STEP SHA256": project.source_sha256, "源单位": project.source_units,
                           "人工单位覆盖": project.unit_override, "项目格式版本": project.schema_version}),
             _section("导入诊断", project.diagnostics), screenshot]
    if not project.bodies:
        parts.append("<h2>尚未导入几何对象</h2><p>所有几何、特征、规则和工程计算均未评估。</p>")
    parts.extend(_body_report(body, index) for index, body in enumerate(project.bodies, 1))
    parts.append("</main></body></html>")
    return _atomic_text(path, "\n".join(parts))


def export_json(project: Project, path: str | os.PathLike) -> Path:
    """Export complete traceable raw data, without embedding the source bytes."""
    _protect_source(project, path)
    try:
        content = json.dumps(project.to_dict(), ensure_ascii=False, allow_nan=False, indent=2)
    except (TypeError, ValueError, OverflowError, RecursionError) as error:
        raise ValueError(f"无法导出项目 JSON；数据类型不支持或含非有限数值：{error}") from error
    return _atomic_text(path, content + "\n")
