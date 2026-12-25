"""Explain R-02/R-03 as provisional comparisons, never a strength verdict."""
from ima.rules.engine import _positive
from ima.ui.panels.feature_dimensions import display_mm as mm


def structure_summary(body, expanded='', overview=None):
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

        if feature.kind == 'boss':
            wall = _positive(d.get('wall_mm')) if d.get('coaxial_same_section') else None
            bosses.append((i, '柱', wall, None))
        if feature.kind != 'rib':
            continue
        ribs += 1
        tr, h = (_positive(d.get(k)) for k in ('thickness_mm', 'height_mm'))
        limit = 3*tr if branch == '3tr' and tr else 3*t if branch == '3T' and t else None
        def flag(title, suggestion, value, reference=None, *, i=i):
            rows.add(i)
            groups.setdefault((title, suggestion), []).append((i, '筋位', value, reference))
        if tr and t and tr > .6*t+1e-10:
            flag('筋偏厚', '根部堆料可能导致外观面缩印。核对能否减薄。', tr, .6*t)
        elif tr and t and tr < .4*t-1e-10:
            flag('筋偏薄', '检查末端能否充满。', tr, .4*t)
        if h and limit and h > limit+1e-10:
            flag('筋高需确认', '先排除隔板。筋位偏高时，可考虑降低或分段。', h, limit)
        if not (tr and t and h and limit):
            flag('缺少尺寸', '先测量根部和主壁厚。', None)
    def card(bg, accent, title, text):
        return (f'<table width="100%" cellspacing="0" cellpadding="10" bgcolor="{bg}"><tr>'
                f'<td><span style="color:{accent};font-size:16px"><b>{title}</b></span>'
                f'<p style="margin-top:6px;margin-bottom:0;color:#314860">{text}</p></td>'
                '</tr></table><div style="font-size:6px">&nbsp;</div>')

    info = f'筋位 {ribs} 处　·　柱位 {len(bosses)} 处　·　候选待核对'
    if t:
        state = '已确认' if body.settings.nominal_confirmed else '估算，需核对'
        info += f'<br>主壁厚 <b>{mm(t)} mm</b>（{state}）<br>筋厚参考 <b>{mm(.4*t)}–{mm(.6*t)} mm</b>'
    html = [card('#deedff', '#114e94', f'建议复核 {len(rows)} 处筋位', info)]
    if overview and ribs and not expanded:
        overview.display('summary', f'{len(rows)} / {ribs} 处筋位需复核',
                         f'柱位 {len(bosses)} 处 · 候选待核对', len(rows)/ribs)
        overview.show()
        html = [card('#deedff', '#114e94', f'主壁厚 {mm(t)} mm · {state}',
                     f'筋厚参考　<b>{mm(.4*t)}–{mm(.6*t)} mm</b>')] if t else []
    height = 'Covestro 第 26 页，筋厚的 3 倍' if branch == '3tr' else 'Eastman，主壁厚的 3 倍'
    def action(target, label, color):
        return (f'<a href="{target}" style="text-decoration:none;color:{color}">'
                f'<b>&nbsp;{label}{"" if target == "summary" else "　›"}&nbsp;</b></a>')

    def button(target, label, bg='#235c96'):
        return (f'<table cellspacing="0" cellpadding="6" bgcolor="{bg}"><tr><td>'
                + action(target, label, '#ffffff') + '</td></tr></table>')

    back = button('summary', '‹ 返回检查建议') + '<div style="font-size:6px">&nbsp;</div>'
    if expanded == 'rules':
        return back + card('#deedff', '#114e94', '参考依据 · R-02 / R-03',
            f'Protolabs 筋厚为主壁厚的 40%–60%。<br>筋高参考 {height}。<br>实际需结合树脂和成型条件。')

    def section(key, title, suggestion, links):
        palette = {'柱壁厚度': ('#e0f5f0', '#006758'), '筋高需确认': ('#eeeaff', '#59399b'),
                   '缺少尺寸': ('#eef1f5', '#465367')}
        colors = palette.get(title, ('#fff0dc', '#994509'))
        heading = f'{title}　·　{len(links)} 处'
        if expanded == key:
            detail = [back, card(*colors, heading, suggestion)]
            bound = '下限' if title == '筋偏薄' else '上限'
            for index, kind, value, ref in links:
                target = f'part:{index}'
                number = mm(value) + ' mm' if value else '待测'
                comparison = ''
                if ref:
                    diff = abs(value-ref)
                    comparison = (f'<br><span style="color:#53647b">参考{bound} {mm(ref)} mm　'
                                  f'{"低" if value < ref else "高"} {mm(diff)} mm</span>')
                detail.append(f'<table width="100%" bgcolor="#ffffff" cellspacing="0" cellpadding="8"><tr>'
                              f'<td bgcolor="{colors[0]}">{action(target, kind+" "+str(index+1), colors[1])}</td>'
                              f'<td><a href="{target}" style="text-decoration:none;color:#153659;font-size:15px"><b>{number}</b>{comparison}</a></td>'
                              f'<td valign="middle" align="center" bgcolor="{colors[1]}">{action(target, "定位", "#ffffff")}</td>'
                              '</tr></table><div style="font-size:6px">&nbsp;</div>')
            return ''.join(detail)
        more = button(f'group:{key}', f'查看全部 {len(links)} 处', colors[1])
        html.append(card(*colors, heading, f'{suggestion}<p style="margin-top:8px">{more}</p>'))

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
    return ''.join(html) + ('<span style="color:#50627a">同一处可有多项提示，请核对类型和尺寸。</span>'
                            + '<p></p>' + button('group:rules', '参考依据') + '<p></p>'
                            + button('details', '采样和计算明细'))
