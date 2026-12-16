"""Validated JSON transport for native measurement choices, without CAD work.

This checks transport structure, request association and numeric consistency.
It does not replace the worker's native geometry and trimmed-point validation.
"""
from dataclasses import asdict
import json
import math

from ima.cad.measurement_choices import MeasurementChoice
from ima.cad.measurements import Measurement
from ima.cad.selection import GeometryPick
from ima.ui.view_tools.measurement_catalog import GEOMETRY, POINTS, TOOLS


_FINITE = ('point', 'vertex', 'edge', 'face')
_DERIVED = {
    'maximum_distance': ((_FINITE, _FINITE), ('finite',)),
    'center_face': ((('edge',), ('face',)), ('finite',)),
    'edge_length': ((('edge',),), ('finite',)),
    'wire_perimeter': ((('wire',),), ('finite',)),
    'face_outer_perimeter': ((('face',),), ('finite',)),
    'face_perimeter': ((('face',),), ('finite',)),
    'axis_axis': ((('face', 'edge'), ('face', 'edge')), ('support',)),
}
_ANGLES = {'angle', 'point_angle', 'line_angle', 'face_angle', 'line_plane_angle'}
_PATH_REQUIRED = {'maximum_distance', 'center_face', 'distance', 'point_distance', 'point_line', 'point_face', 'line_line',
                  'line_face', 'face_face', 'center_distance', 'axis_point', 'axis_line',
                  'axis_face', 'axis_axis', 'radius', 'diameter'}


def _fields(value, expected, label):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ValueError(f'{label}字段无效')


def _text(value, label):
    if not isinstance(value, str) or not value:
        raise ValueError(f'{label}必须为非空文本')
    return value


def _array(value, label):
    if not isinstance(value, (list, tuple)):
        raise ValueError(f'{label}必须为数组')
    return value


def _number(value, label):
    if type(value) not in (int, float):
        raise ValueError(f'{label}必须为有限数值')
    try:
        result = float(value)
    except OverflowError:
        raise ValueError(f'{label}超出有限数值范围') from None
    if not math.isfinite(result):
        raise ValueError(f'{label}必须为有限数值')
    return result


def _xyz(value):
    value = _array(value, '测量坐标')
    if len(value) != 3:
        raise ValueError('测量坐标必须有三个有限数值')
    return tuple(_number(item, '测量坐标') for item in value)


def decode_picks(payload):
    """Restore the unchanged external GeometryPick contract from JSON."""
    result = []
    for item in _array(payload, '测量选择'):
        if isinstance(item, GeometryPick):
            item = asdict(item)
        _fields(item, ('body_id', 'kind', 'index', 'point'), '测量选择')
        body_id, kind = _text(item['body_id'], '对象引用'), item['kind']
        if not isinstance(kind, str) or kind not in GEOMETRY:
            raise ValueError('测量选择类型无效')
        index = item['index']
        if type(index) is not int or (index != 0 if kind == 'body' else index < 1):
            raise ValueError('测量几何编号无效')
        point = None if item['point'] is None else _xyz(item['point'])
        result.append(GeometryPick(body_id, kind, index, point))
    if not result:
        raise ValueError('测量至少需要一个原始选择')
    return tuple(result)


def validate_tool_picks(tool, reference, picks, *, candidate=False):
    """Apply the same ordered kind/count contract as the visible workflow."""
    if not isinstance(tool, str):
        raise ValueError('测量工具无效')
    entry = TOOLS.get(tool)
    if entry is not None:
        steps, references = entry.steps, tuple(key for key, _ in entry.references)
    elif tool in _DERIVED:
        steps, references = _DERIVED[tool]
    else:
        raise ValueError('不支持的测量工具')
    if not isinstance(reference, str) or reference not in references:
        raise ValueError('此测量工具不支持所选参考口径')
    if candidate and tool == 'point_distance':
        # Smart distance also offers the exact click positions on native
        # faces/edges/bodies. These retain the original geometry kinds.
        steps = (GEOMETRY, GEOMETRY)
        if any(pick.kind != 'vertex' and pick.point is None for pick in picks):
            raise ValueError('点到点候选缺少确切点击位置')
    elif tool in {'angle', 'smart_angle'} and picks and picks[0].kind in POINTS:
        steps = (POINTS,) * 3
    elif tool == 'angle' and picks and picks[0].kind in {'face', 'edge'}:
        steps = ((picks[0].kind,),) * 2
    if len(picks) != len(steps):
        raise ValueError(f'此测量需要选择 {len(steps)} 项几何')
    for pick, allowed in zip(picks, steps):
        if pick.kind not in allowed and 'auto' not in allowed:
            raise ValueError('测量选择类型与工具步骤不一致')
    return entry


def _measurement(payload):
    _fields(payload, ('label', 'value', 'unit', 'definition', 'picks', 'paths'), '测量结果')
    label = _text(payload['label'], '测量名称')
    value = _number(payload['value'], '测量值')
    unit = _text(payload['unit'], '测量单位')
    if unit not in {'mm', 'mm²', 'mm³', 'deg'}:
        raise ValueError('测量单位无效')
    definition = _text(payload['definition'], '测量定义')
    picks = decode_picks(payload['picks'])
    paths = []
    for path in _array(payload['paths'], '测量路径'):
        path = _array(path, '测量路径')
        if len(path) != 2:
            raise ValueError('测量路径必须有两个端点')
        paths.append(tuple(_xyz(point) for point in path))
    return Measurement(label, value, unit, definition, picks, tuple(paths))


def _validate_result(tool, result):
    signed_coordinate = tool == 'quick' and result.label in {'点 X', '点 Y', '点 Z'}
    if signed_coordinate:
        if (result.unit != 'mm' or result.paths or len(result.picks) != 1
                or result.picks[0].kind not in POINTS or result.picks[0].point is None):
            raise ValueError('确切坐标结果缺少可核对的原始 CAD 点')
        axis = 'XYZ'.index(result.label[-1])
        if not math.isclose(result.value, result.picks[0].point[axis], rel_tol=1e-12, abs_tol=1e-7):
            raise ValueError('坐标结果与原始 CAD 点不一致')
    elif result.value < 0:
        raise ValueError('距离、角度或几何属性测量值不得为负')
    expected_unit = ('deg' if tool in _ANGLES else 'mm²' if tool == 'area'
                     else 'mm³' if tool == 'volume' else 'mm')
    if tool != 'quick' and result.unit != expected_unit:
        raise ValueError('测量单位与工具不一致')
    if result.unit == 'deg' and result.value > 180:
        raise ValueError('角度结果超出有效范围')
    if tool in _PATH_REQUIRED and len(result.paths) != 1:
        raise ValueError('距离或半径结果缺少唯一最近点路径')
    if result.unit == 'mm':
        for start, end in result.paths:
            # This is a transport consistency guard, not a CAD approximation.
            if not math.isclose(math.dist(start, end), result.value, rel_tol=1e-9, abs_tol=1e-7):
                raise ValueError('测量值与返回的原生路径不一致')


def decode_choices(payload, expected_picks=None):
    """Restore typed choices and reject malformed or misassociated results."""
    common = decode_picks(expected_picks) if expected_picks is not None else None
    restored, keys = [], set()
    for item in _array(payload, '测量候选'):
        _fields(item, ('key', 'label', 'tool', 'reference', 'results', 'source_order'), '测量候选')
        key, label = _text(item['key'], '候选引用'), _text(item['label'], '候选名称')
        tool, reference = item['tool'], item['reference']
        results = tuple(_measurement(result) for result in _array(item['results'], '候选结果'))
        if not results:
            raise ValueError('测量候选没有已计算结果')
        if common is None:
            common = results[0].picks
        if any(result.picks != common for result in results):
            raise ValueError('测量结果与原始选择不一致')
        order = tuple(_array(item['source_order'], '角色顺序'))
        if (any(type(index) is not int for index in order)
                or sorted(order) != list(range(len(common)))):
            raise ValueError('测量候选的角色顺序无效')
        entry = validate_tool_picks(tool, reference, tuple(common[index] for index in order), candidate=True)
        if entry is not None and entry.smart:
            raise ValueError('智能测量必须返回已经计算的具体候选')
        if key != f'{tool}:{reference}:' + ','.join(map(str, order)) or key in keys:
            raise ValueError('测量候选引用或角色定义无效')
        for result in results:
            _validate_result(tool, result)
        if tool == 'quick' and common[0].kind in POINTS:
            if tuple(result.label for result in results) != ('点 X', '点 Y', '点 Z'):
                raise ValueError('确切点快捷测量必须返回三个坐标分量')
        restored.append(MeasurementChoice(key, label, tool, reference, results, order))
        keys.add(key)
    if not restored:
        raise ValueError('测量没有已计算候选')
    return restored


def encode_choices(choices):
    """Return only JSON primitives; use the same checks on both IPC ends."""
    choices = list(choices)
    if any(not isinstance(choice, MeasurementChoice) for choice in choices):
        raise ValueError('需要有效的已计算测量候选')
    payload = json.loads(json.dumps([asdict(choice) for choice in choices],
                                    ensure_ascii=True, allow_nan=False))
    decode_choices(payload)
    return payload
