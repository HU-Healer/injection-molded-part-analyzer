"""Auditable alternatives for smart measurement; callers must confirm one."""
from dataclasses import dataclass, replace

from ima.cad.measurements import Measurement, measure


@dataclass(frozen=True)
class MeasurementChoice:
    key: str
    label: str
    tool: str
    reference: str
    results: tuple[Measurement, ...]
    source_order: tuple[int, ...] = ()


def explicit_choice(document, tool, picks, reference='finite', label=None, order=None):
    original = tuple(picks)
    order = tuple(range(len(original))) if order is None else tuple(order)
    ordered = [original[index] for index in order]
    if tool in ('center_face', 'maximum_distance'):
        from ima.cad.distance_extremes import extra_distance
        results = tuple(extra_distance(document, tool, ordered))
    else:
        results = tuple(measure(document, tool, ordered, reference=reference))
    label = label or results[0].label
    if order != tuple(range(len(original))):
        role = '→'.join(str(index + 1) for index in order)
        label += f'（按原选择{role}项定义角色）'
        explanation = f'计算角色顺序为原选择第{role}项；结果引用保留原选择顺序。'
        results = tuple(replace(result, picks=original, definition=explanation + result.definition,
                                paths=tuple((b, a) for a, b in result.paths) if result.unit == 'mm' else result.paths)
                        for result in results)
    key = f'{tool}:{reference}:' + ','.join(map(str, order))
    return MeasurementChoice(key, label, tool, reference, results, order)


def immediate_distances(document, picks):
    """Cheap references from validated picks, while the worker solves extrema."""
    if len(picks) != 2:
        return []
    result = []
    kinds = tuple(p.kind for p in picks)
    if kinds in (('face', 'face'), ('edge', 'edge')):
        try:
            if kinds[0] == 'face':
                from OCP.BRepAdaptor import BRepAdaptor_Surface
                from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder
                if all(BRepAdaptor_Surface(document.geometries[p.body_id].face(p.index)).GetType()
                       in (GeomAbs_Cylinder, GeomAbs_Cone) for p in picks):
                    result.append(explicit_choice(document, 'axis_axis', picks, 'support'))
            else:
                result.append(explicit_choice(document, 'center_distance', picks))
        except (RuntimeError, ValueError):
            pass
    if all(p.point is not None for p in picks):
        try:
            result.append(explicit_choice(document, 'point_distance', picks))
        except (RuntimeError, ValueError):
            pass
    return result


def smart_choices(document, group, picks):
    """List only applicable native CAD interpretations, in a stable order."""
    proposals = []
    kinds = tuple(pick.kind for pick in picks)
    points = {'point', 'vertex'}
    def offer(tool, reference, label, order=None):
        proposals.append((tool, reference, label, order))
    if group == 'length':
        if kinds == ('edge',):
            offer('length', 'finite', '所选边的真实长度 / 弧长')
        elif kinds == ('wire',):
            offer('wire_perimeter', 'finite', '所选轮廓的唯一边总长')
        elif kinds == ('face',):
            offer('face_outer_perimeter', 'finite', '所选面的外环周长')
            offer('face_perimeter', 'finite', '所选面的全部边界周长（含内孔）')
    elif group == 'angle':
        if len(picks) == 3:
            offer('point_angle', 'finite', '三个确切点，以第二点为顶点')
        elif kinds == ('edge', 'edge'):
            offer('line_angle', 'finite', '两支承直线的无向较小夹角 0–90°')
        elif kinds == ('face', 'face'):
            offer('face_angle', 'finite', '两支承平面的无向较小夹角 0–90°')
        elif kinds == ('edge', 'face'):
            offer('line_plane_angle', 'finite', '支承直线与平面的夹角 0–90°')
        elif kinds == ('face', 'edge'):
            offer('line_plane_angle', 'finite', '支承直线与平面的夹角 0–90°', (1, 0))
    elif group == 'distance' and len(picks) == 2:
        mapping = {('edge', 'edge'): 'line_line', ('edge', 'face'): 'line_face',
                   ('face', 'face'): 'face_face'}
        for order in ((0, 1), (1, 0)):
            a, b = (kinds[index] for index in order)
            tool = mapping.get((a, b))
            if a in points and b == 'edge':
                tool = 'point_line'
            elif a in points and b == 'face':
                tool = 'point_face'
            if tool and (order == (0, 1) or a != b):
                offer(tool, 'finite', '有限CAD几何最短距离', order)
                offer(tool, 'support', '延伸支承直线 / 平面的距离', order)
        if not proposals:
            offer('distance', 'finite', '有限CAD形状集合的最短距离')
        if set(kinds) <= {'face','edge','point','vertex'} and not set(kinds) <= points:
            offer('maximum_distance', 'finite', '最长距离')
        if set(kinds) == {'edge', 'face'}:
            offer('center_face', 'finite', '圆心到面', (kinds.index('edge'), kinds.index('face')))
        offer('point_distance', 'finite', '点击点间距')
        if kinds == ('edge', 'edge'):
            offer('center_distance', 'finite', '两个圆 / 圆弧的三维圆心距')
        for order in ((0, 1), (1, 0)):
            a, b = (kinds[index] for index in order)
            if a not in {'face', 'edge'}:
                continue
            if b in points:
                offer('axis_point', 'finite', '真实CAD无限轴到确切点', order)
            elif b == 'edge':
                offer('axis_line', 'finite', '真实CAD无限轴到有限边', order)
                offer('axis_line', 'support', '真实CAD无限轴到支承直线', order)
            elif b == 'face':
                offer('axis_face', 'finite', '真实CAD无限轴到修剪面', order)
                offer('axis_face', 'support', '真实CAD无限轴到支承平面', order)
        if all(kind in {'face', 'edge'} for kind in kinds):
            offer('axis_axis', 'support', '两个真实CAD无限轴的最短距离')
    choices = []
    for tool, reference, label, order in proposals:
        try:
            choices.append(explicit_choice(document, tool, picks, reference, label, order))
        except (ValueError, RuntimeError):
            # An unsupported geometric interpretation is not offered as a result.
            continue
    if group == 'distance' and len(kinds) == 2 and set(kinds) <= {'edge', 'face'}:
        try:
            angles = smart_choices(document, 'angle', picks)
            choices.extend(option for option in angles if option.results[0].value > 1e-8)
        except (ValueError, RuntimeError):
            pass
    if not choices:
        raise ValueError('所选几何没有适用解释；请选择真实直线 / 平面、圆边或确切点，不支持自由曲面局部切面角')
    choices.sort(key=lambda c: c.results[0].label != '孔中心距')
    return choices
