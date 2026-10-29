"""Candidate references transcribed from docs/02, version v0.1-candidate.

The numerical comparisons retain their source's scope and units. They are not
national standards, a structural solver, or certification of manufacturability.
Rib height branches remain separate. BOSS wall is only a same-section geometric
identity; this module cannot establish screw engagement or pullout capacity.
Recognition state and nominal-wall confirmation gate all applicable comparisons.
The function returns new records and never changes Body or its manual overrides.
"""
from __future__ import annotations

import math

from ima.domain.models import Body, Feature, Finding

VERSION = "v0.1-candidate"
WALL_SOURCE = ("Protolabs: Injection Molding Wall Thickness Guidelines, Plastic Wall Thickness Chart"
               "（网页，无页码；英寸原表；查阅 2026-10-28） "
               "https://www.protolabs.com/resources/design-tips/improving-part-design-with-uniform-wall-thickness/")
RIB_SOURCE = ("Protolabs: Design Essentials for Injection Moulding（网页，无页码；查阅 2026-10-28） "
              "https://www.protolabs.com/en-gb/resources/design-tips/design-essentials-for-injection-moulding/")
COVESTRO = ("Covestro: Part and Mold Design，印刷页 {page} "
            "https://solutions.covestro.com/-/media/covestro/solution-center/brands/downloads/imported/1557222937.pdf")
EASTMAN = ("Eastman: Processing and mold design guidelines，印刷页 6 "
           "https://www.eastman.com/content/dam/eastman/corporate/en/literature/s/sptrs5344.pdf")
SNAP_SOURCE = ("Covestro: Snap-Fit Joints for Plastics，PDF 第 9 页，表 1 矩形等截面分支 "
               "https://solutions.covestro.com/-/media/covestro/solution-center/brands/downloads/imported/1556891135.pdf?rev=7b75ed4c2eba4ffd8072b82fbed0bc4d")
# Keep the unrounded source values: the display rounded to 2 decimals is not a new boundary.
WALL_INCH = {"ABS": (0.045, 0.140), "POM": (0.030, 0.120), "PA": (0.030, 0.115),
             "PC": (0.040, 0.150), "PP": (0.025, 0.150)}


def _positive(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _fmt(value):
    return f"{value:.6g}"


def _finding(body, code, title, source, conditions, feature=None, **kwargs):
    return Finding(id=f"{feature.id if feature else body.id}/{code}", body_id=body.id,
                   title=title, status=kwargs.pop("status", "incomplete"), source=f"{source}；{VERSION}",
                   conditions=conditions, feature_id=feature.id if feature else "",
                   face_ids=list(feature.face_ids) if feature else [], **kwargs)


def _state(feature, status):
    return status if feature.state == "confirmed" else "needs_confirmation"


def _nominal(body):
    value = _positive(body.settings.nominal_thickness_mm)
    if value is None:
        return None, "incomplete", "缺少有效的局部名义壁厚 T；需选择对应基座并输入正值。"
    if not body.settings.nominal_confirmed:
        return value, "needs_confirmation", "局部名义壁厚 T 尚未人工确认。"
    return value, None, ""


def _reinforcement(material):
    for key in ("fiber_fraction_pct", "gf_percent", "glass_fiber_percent"):
        if key in material:
            try:
                value = float(material[key])
            except (TypeError, ValueError, OverflowError):
                return True
            if not math.isfinite(value) or value < 0 or value > 100 or value > 0:
                return True
    return bool(material.get("filled")) or "GF" in str(material.get("family", "")).upper()


def _wall(body):
    conditions = ("材料族制造参考；英寸原表按 1 in = 25.4 mm 换算；需确认局部名义壁厚。"
                  "不适用于任意增强牌号、长流程/专用薄壁等未核实条件；不表示强度或整体成型合格。")
    t, blocked, reason = _nominal(body)
    material = body.settings.material
    family = str(material.get("family", "")).strip().upper()
    family = {"ACETAL": "POM", "NYLON": "PA"}.get(family, family)
    measured = f"T = {_fmt(t)} mm" if t else "T 未提供/无效"
    if family not in WALL_INCH or _reinforcement(material):
        return _finding(body, "R-01", "主体壁厚材料族参考", WALL_SOURCE, conditions,
                        measured=measured, suggestion="当前材料/填料条件与未增强 ABS/POM/PA/PC/PP 原表不匹配；需对应牌号资料。")
    lo_in, hi_in = WALL_INCH[family]
    low, high = lo_in * 25.4, hi_in * 25.4
    reference = f"{family} 来源参考 {_fmt(low)}–{_fmt(high)} mm（{lo_in:.3f}–{hi_in:.3f} in）。"
    status = blocked or ("reference" if low - 1e-10 <= t <= high + 1e-10 else "exceeds_reference")
    return _finding(body, "R-01", "主体壁厚材料族参考", WALL_SOURCE, conditions, status=status,
                    measured=measured, suggestion=reference + reason,
                    formula="参考范围 / mm = 英寸原表 × 25.4")


def _rib(body, feature):
    d = feature.dimensions
    t, blocked, reason = _nominal(body)
    tr = _positive(d.get("thickness_mm"))
    height = _positive(d.get("height_mm"))
    conditions = ("一般制造缩痕参考；t_r 为排除根部圆角的筋根部截面厚度；T 为该筋对应基座的局部名义壁厚。"
                  "树脂、外观和成型条件需复核；不表示强度合格；规则仍为候选。")
    measured = f"t_r = {_fmt(tr)} mm" if tr else "筋根部厚度未提供/无效"
    suggestion = f"来源参考 {_fmt(0.4 * t)}–{_fmt(0.6 * t)} mm。" if t else ""
    status = blocked
    if tr is None:
        status, reason = "incomplete", reason + "缺少有效筋根部厚度。"
    if not status:
        status = "reference" if 0.4 * t - 1e-10 <= tr <= 0.6 * t + 1e-10 else "exceeds_reference"
    findings = [_finding(body, "R-02", "加强筋根部厚度参考", RIB_SOURCE, conditions, feature,
                         status=_state(feature, status), measured=measured, suggestion=suggestion + reason,
                         formula="0.4 × T ≤ t_r ≤ 0.6 × T")]
    branch = body.settings.rib_height_branch
    source = COVESTRO.format(page="26") if branch == "3tr" else EASTMAN
    formula = "h_r ≤ 3 × t_r" if branch == "3tr" else "h_r ≤ 3 × T" if branch == "3T" else "未选择有效分支"
    limit = 3 * tr if branch == "3tr" and tr else 3 * t if branch == "3T" and t else None
    limit = _positive(limit)
    height_reason = reason if blocked else ""
    height_status = blocked
    if branch not in {"3tr", "3T"}:
        height_status, height_reason = "incomplete", "必须明确选择 3tr 或 3T；不能平均两种指南。"
    elif height is None or limit is None:
        height_status, height_reason = "incomplete", height_reason + "缺少有效筋高或所选分支的厚度基准。"
    if not height_status:
        height_status = "reference" if height <= limit + 1e-10 else "exceeds_reference"
    findings.append(_finding(body, "R-03", f"筋高参考（{branch}）", source, conditions + "3tr 与 3T 使用不同分母，独立保留。", feature,
                             status=_state(feature, height_status), measured=f"h_r = {_fmt(height)} mm" if height else "筋高未提供/无效",
                             suggestion=(f"所选分支参考上限 {_fmt(limit)} mm。" if limit else "") + height_reason, formula=formula))
    return findings


def _boss(body, feature):
    d = feature.dimensions
    outer, inner = _positive(d.get("outer_diameter_mm")), _positive(d.get("inner_diameter_mm"))
    conditions = ("仅限同轴圆形且同高度截面的内外边界；偏心、开口或非圆边界不适用。"
                  "圆锥/拔模柱需分高度测量，不混算顶部内径与根部外径。仅测量参考，未评价螺钉、扭矩、啮合长度或拉拔强度。")
    valid = bool(outer and inner and outer > inner and d.get("coaxial_same_section") is not False)
    valid = valid and d.get("coaxial") is not False and d.get("same_section") is not False
    same_section = d.get("coaxial_same_section") is True or (d.get("coaxial") is True and d.get("same_section") is True)
    measured = (f"Do = {_fmt(outer)} mm；Di = {_fmt(inner)} mm；t_b = {_fmt((outer - inner) / 2)} mm（同高度截面）"
                if valid else "同轴同高度内外径测量资料不足/无效")
    status = "reference" if valid else "incomplete"
    if valid and not same_section:
        status = "needs_confirmation"
        measured = f"Do = {_fmt(outer)} mm；Di = {_fmt(inner)} mm；同轴同高度待确认，条件式 t_b = {_fmt((outer - inner) / 2)} mm"
    return _finding(body, "R-04", "BOSS 同截面壁厚测量参考", COVESTRO.format(page="27–28") + "；同截面环壁关系为几何恒等式", conditions, feature,
                    status=_state(feature, status), measured=measured,
                    suggestion="确认同轴及截面口径；紧固用途和强度需连接系统、材料和载荷资料。", formula="t_b(z) = [D_o(z) − D_i(z)] / 2")


def _snap(body, feature):
    d, calc, material = feature.dimensions, body.settings.calculation, body.settings.material
    length = _positive(d.get("effective_length_mm", d.get("length_mm")))
    thickness = _positive(d.get("thickness_mm"))
    displacement = _positive(calc.get("required_displacement_mm"))
    strain = _positive(material.get("allowable_strain"))
    missing = [label for value, label in ((length, "有效臂长"), (thickness, "弯曲方向厚度"),
                                         (displacement, "扣合位移"), (strain, "材料许用应变及其适用工况依据")) if value is None]
    conditions = ("仅矩形等截面悬臂；需确认根部、有效臂长、弯曲方向、材料许用应变与温度/湿度/时间/重复装配工况匹配。"
                  "此处仅展示指南条件性位移参考；不替代独立计算模块的适用性验证，不评价长期保持力。")
    status, suggestion = "incomplete", "缺少：" + "、".join(missing) if missing else ""
    if not missing:
        try:
            limit = _positive(0.67 * strain * length ** 2 / thickness)
        except OverflowError:
            limit = None
        if limit is None:
            suggestion = "输入导致结果超出有效数值范围，未完成位移参考计算。"
        else:
            status = "reference" if displacement <= limit + 1e-10 else "exceeds_reference"
            suggestion = f"所给许用应变下 y_allow ≈ {_fmt(limit)} mm；需核实指南模型与实际工况。"
            if not calc.get("geometry_confirmed", calc.get("applicability_confirmed", False)):
                status = "needs_confirmation"
                suggestion += "等效矩形悬臂几何尚未确认。"
    return _finding(body, "R-05", "矩形悬臂卡扣装配参考", SNAP_SOURCE, conditions, feature,
                    status=_state(feature, status), measured=f"y_required = {_fmt(displacement)} mm" if displacement else "扣合位移未知",
                    suggestion=suggestion, formula="y_allow ≈ 0.67 × ε_allow × L² / t")


def evaluate(body: Body) -> list[Finding]:
    """Return traceable reference findings; confirmed measurements are not a pass verdict."""
    findings = [_wall(body)]
    for feature in body.features:
        if feature.body_id != body.id or feature.state == "rejected":
            continue
        if feature.kind == "rib":
            findings.extend(_rib(body, feature))
        elif feature.kind == "boss":
            findings.append(_boss(body, feature))
        elif feature.kind == "snap":
            findings.append(_snap(body, feature))
    return findings
