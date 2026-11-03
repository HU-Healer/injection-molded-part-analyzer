"""Explicit user-facing tool groups and ordered CAD selection contracts."""
from dataclasses import dataclass


POINTS = ('point', 'vertex')
GEOMETRY = ('face', 'edge', 'body', 'vertex', 'point', 'wire')
FINITE_SUPPORT = (('finite', '有限几何（边 / 修剪面）'), ('support', '延伸支承直线 / 平面'))


@dataclass(frozen=True)
class ToolSpec:
    key: str
    label: str
    group: str
    steps: tuple[tuple[str, ...], ...]
    smart: bool = False
    references: tuple[tuple[str, str], ...] = (('finite', '原始CAD几何'),)


def spec(key, label, group, steps, *, smart=False, references=None):
    return ToolSpec(key, label, group, tuple(steps), smart,
                    references if references is not None else (('finite', '原始CAD几何'),))


_TOOLS = (
    spec('smart_distance', '智能距离', 'distance', (('auto', 'point'), ('auto',)), smart=True),
    spec('radius', '半径', 'distance', (('face', 'edge'),)),
    spec('diameter', '直径', 'distance', (('face', 'edge'),)),
    spec('point_distance', '点到点', 'distance', (POINTS, POINTS)),
    spec('point_line', '点到线', 'distance', (POINTS, ('edge',)), references=FINITE_SUPPORT),
    spec('point_face', '点到面', 'distance', (POINTS, ('face',)), references=FINITE_SUPPORT),
    spec('line_line', '线到线', 'distance', (('edge',), ('edge',)), references=FINITE_SUPPORT),
    spec('line_face', '线到面', 'distance', (('edge',), ('face',)), references=FINITE_SUPPORT),
    spec('face_face', '面到面', 'distance', (('face',), ('face',)), references=FINITE_SUPPORT),
    spec('center_distance', '圆心距', 'distance', (('edge',), ('edge',))),
    spec('axis_point', '孔轴到点', 'distance', (('face', 'edge'), POINTS)),
    spec('axis_line', '孔轴到线', 'distance', (('face', 'edge'), ('edge',)), references=FINITE_SUPPORT),
    spec('axis_face', '孔轴到面', 'distance', (('face', 'edge'), ('face',)), references=FINITE_SUPPORT),
    spec('distance', '两形状最短距离', 'distance', (GEOMETRY, GEOMETRY)),
    spec('smart_length', '智能长度', 'length', (('auto', 'wire', 'face', 'edge'),), smart=True),
    spec('length', '线测量 / 弧长', 'length', (('edge',),)),
    spec('perimeter', '周长', 'length', (('wire', 'face'),),
         references=(('all', '全部边界（外环和内环）'), ('outer', '仅面外环'))),
    spec('smart_angle', '智能角度', 'angle', (('auto', 'point'), ('auto',)), smart=True),
    spec('line_angle', '线夹角', 'angle', (('edge',), ('edge',))),
    spec('face_angle', '面夹角', 'angle', (('face',), ('face',))),
    spec('line_plane_angle', '线面夹角', 'angle', (('edge',), ('face',))),
    spec('point_angle', '三点角', 'angle', (POINTS, POINTS, POINTS)),
    spec('angle', '角度（选择类型）', 'angle', (('edge', 'face', 'point', 'vertex'),) * 2),
    spec('quick', '快捷测量', 'other', (('face', 'edge', 'body', 'point', 'vertex'),)),
    spec('thickness', '局部壁厚', 'other', (('point',),)),
    spec('area', '面积', 'other', (('face', 'body'),)),
    spec('volume', '体积', 'other', (('body',),)),
)
TOOLS = {tool.key: tool for tool in _TOOLS}
GROUPS = {group: tuple(tool.key for tool in _TOOLS if tool.group == group)
          for group in ('distance', 'length', 'angle', 'other')}
GROUP_LABELS = {'distance': '距离', 'length': '长度', 'angle': '角度', 'other': '其他测量'}
KINDS = {'auto': '智能拾取（点 / 边 / 面）', 'point': '面上的确切点', 'vertex': 'CAD顶点',
         'edge': 'CAD边', 'face': 'CAD面', 'body': '实体 / 对象', 'wire': 'CAD轮廓 wire'}
