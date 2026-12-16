"""Explain R-02/R-03 as provisional comparisons, never a strength verdict."""
from ima.rules.engine import _positive
from ima.ui.panels.feature_dimensions import display_mm as mm


def structure_summary(body, expanded=''):
    if not body.included:
        return '该零件没有勾选检查。请在零件列表勾选后点击「结构检查」。'
    if body.stale:
        return '设置已修改，请重新点击「结构检查」。'
    if not body.thickness:
        return '点击上方「结构检查」，查看筋厚、筋高和柱壁的设计建议。无需设置载荷。'
    t = _positive(body.settings.nominal_thickness_mm)
    branch = body.settings.rib_height_branch
    rows, bosses = set(), []
    groups = {}
    ribs = 0
    for i, feature in enumerate(body.features):
        if feature.state == 'rejected':
            continue
        d = feature.dimensions
        link = f'<a href="part:{i}">'
        if feature.kind == 'boss':
            wall = _positive(d.get('wall_mm')) if d.get('coaxial_same_section') else None
            bosses.append(link + f'柱 {i+1}</a> ' + (mm(wall)+' mm' if wall else '待测'))
        if feature.kind != 'rib':
            continue
        ribs += 1
        tr, h = (_positive(d.get(k)) for k in ('thickness_mm', 'height_mm'))
        limit = 3*tr if branch == '3tr' and tr else 3*t if branch == '3T' and t else None
        def flag(title, suggestion, value):
            rows.add(i)
            groups.setdefault((title, suggestion), []).append(f'{link}筋位 {i+1} · {value}</a>')
        if tr and t and tr > .6*t+1e-10:
            flag('筋偏厚', '根部堆料可能导致外观面缩印。核对能否减薄。', mm(tr)+' mm')
        elif tr and t and tr < .4*t-1e-10:
            flag('筋偏薄', '检查末端能否充满。', mm(tr))
        if h and limit and h > limit+1e-10:
            flag('筋高需确认', '先确认是否为隔板，再核对筋高方向。若确实偏高，考虑降低或分段。', f'{mm(h)} mm（参考上限 {mm(limit)} mm）')
        if not (tr and t and h and limit):
            flag('缺少尺寸', '先测量根部和主壁厚。', '待测')
    html = [f'<h3>建议复核 {len(rows)} 处筋位</h3>', f'找到 {ribs} 处筋位、{len(bosses)} 处柱位。点编号定位，数值单位为 mm。']
    if t:
        state = '已确认' if body.settings.nominal_confirmed else '估算，需核对局部壁厚'
        html.append(f'<p>主壁厚 {mm(t)} mm（{state}）<br>筋厚参考 {mm(.4*t)}–{mm(.6*t)} mm</p>')
    html.append('同一处可能有多项提示。请先确认类型和根部尺寸。')
    def section(key, title, suggestion, links):
        if expanded == key:
            return f'<a href="summary">‹ 返回检查建议</a><h3>{title}</h3>{suggestion}<p>' + '</p><p>'.join(links) + '</p>'
        html.append(f'<h3>{title} · {len(links)} 处</h3>{suggestion}<p>{links[0]}</p>')
        if len(links) > 1:
            html.append(f'<a href="group:{key}">查看全部 {len(links)} 处 ›</a>')
    for j, ((title, suggestion), links) in enumerate(sorted(groups.items())):
        detail = section(str(j), title, suggestion, links)
        if detail:
            return detail
    if not rows:
        html.append('未发现超出参考范围的筋位，仍需检查漏识别。')
    if bosses:
        detail = section('boss', '柱壁厚度', '检查柱根是否堆料。螺钉强度需另算。', bosses)
        if detail:
            return detail
    height = 'Covestro 第 26 页，筋厚的 3 倍' if branch == '3tr' else 'Eastman，主壁厚的 3 倍'
    html.append(f'<p>参考 R-02 / R-03 · Protolabs 筋厚为主壁厚的 40%–60%。筋高参考 {height}。实际需结合树脂和成型条件。</p>')
    return ''.join(html)+'<a href="details">查看采样和计算明细</a>'
