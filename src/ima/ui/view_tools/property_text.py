"""Format service results without performing any geometry calculations."""


def number(value, unit=''):
    return '不适用 / 未知' if value is None else f'{value:.6g} {unit}'.strip()


def vector(values, unit='mm'):
    return '不适用' if values is None else ', '.join(f'{value:.6g}' for value in values) + ' ' + unit


def property_text(report):
    topology, mesh = report['topology'], report['mesh']
    objects = report['objects']
    lines = [report['title'], '', '单位：mm（源单位：' + ', '.join(report['source_units']) + '）',
             f"对象数量：{objects['total']}（实体{objects['solids']} / 曲面{objects['surfaces']}）", '包围盒最小：' + vector(report['bbox_mm'][:3] if report['bbox_mm'] else None),
             '包围盒最大：' + vector(report['bbox_mm'][3:] if report['bbox_mm'] else None),
             '包围盒尺寸：' + vector(report['dimensions_mm']),
             '表面积：' + number(report['area_mm2'], 'mm²'), '体积：' + number(report['volume_mm3'], 'mm³'),
             report['volume_reason'], '质量：' + number(report['mass_g'], 'g'),
             report['mass_reason'].replace('density_g_cm3', '密度(g/cm³)').replace('density_source', '密度来源'), '',
             f"CAD唯一点 / 边 / 面：{topology['vertices']} / {topology['edges']} / {topology['faces']}",
             f"逐面网格节点 / 三角形：{mesh['nodes']} / {mesh['triangles']}"]
    details = report['details']
    labels = {'name': '名称', 'body_kind': '类型', 'point_mm': '原坐标点(mm)',
              'length_mm': '边长(mm)', 'radius_mm': '半径(mm)', 'diameter_mm': '直径(mm)',
              'curve_type': '曲线类型', 'surface_type': '曲面类型', 'normal': '面法向',
              'center_mm': '中心(mm)', 'axis': '轴方向', 'axis_origin_mm': '轴原点(mm)',
              'semi_angle_deg': '圆锥半角(deg)'}
    for key, label in labels.items():
        if key in details:
            value = details[key]
            if isinstance(value, (list, tuple)):
                value = ', '.join(f'{item:.6g}' for item in value)
            elif isinstance(value, float):
                value = f'{value:.6g}'
            elif key == 'body_kind':
                value = {'solid': '封闭实体', 'surface': '曲面'}.get(value, value)
            lines.append(f'{label}：{value}')
    lines += ['', details['statistics'], details['topology_counting'], details['mesh_counting'], details['coordinates']]
    return '\n'.join(lines)
