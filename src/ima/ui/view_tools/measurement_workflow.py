"""Pure measurement selection/preview state, independent of Qt rendering."""
from ima.cad.measurement_choices import explicit_choice, smart_choices
from ima.cad.selection import resolve_pick
from ima.ui.view_tools.measurement_catalog import TOOLS, KINDS


class MeasurementWorkflow:
    def __init__(self, document):
        self.document = document
        self.tool = None
        self.kind = None
        self.reference = 'finite'
        self.requires_confirmation = False
        self.pending = []
        self.choices = []
        self.selected_choice = None
        self.preview = ()
        self.single = ()

    def start(self, tool, kind=None, *, reference=None, require_confirmation=False):
        if tool not in TOOLS:
            raise ValueError('不支持的测量工具')
        entry = TOOLS[tool]
        if kind is not None and kind not in entry.steps[0]:
            raise ValueError('该工具不支持此选择类型')
        self.reset()
        self.tool, self.kind = tool, kind
        self.reference = reference or entry.references[0][0]
        if self.reference not in dict(entry.references):
            raise ValueError('此工具不支持所选参考口径')
        self.requires_confirmation = require_confirmation or entry.smart

    @property
    def required_count(self):
        if not self.tool:
            return 0
        if self.tool in {'angle', 'smart_angle'}:
            kind = self.kind if self.kind not in {None, 'auto'} else (self.pending[0].kind if self.pending else None)
            if kind in {'point', 'vertex'}:
                return 3
        return len(TOOLS[self.tool].steps)

    @property
    def allowed_kinds(self):
        if not self.tool:
            return ()
        entry = TOOLS[self.tool]
        if self.tool in {'angle', 'smart_angle'} and self.required_count == 3:
            return ('point', 'vertex')
        step = min(len(self.pending), len(entry.steps) - 1)
        allowed = entry.steps[step]
        if self.tool == 'angle' and self.kind in {'edge', 'face'}:
            return (self.kind,)
        return allowed

    @property
    def instruction(self):
        if not self.tool:
            return '选择测量工具后开始；原装配坐标，Esc停止。'
        count = self.required_count
        step = min(len(self.pending) + 1, count)
        selected = f'{len(self.pending)}/{count}'
        if self.preview:
            return f'已选 {selected}，预览已生成；核对识别结果与定义后确认，或重选。'
        if self.tool == 'smart_distance':
            if self.pending and self.pending[0].kind == 'section':
                return '已选第一条截面边 · 再选对侧截面边'
            if self.pending:
                return '已选 1 项 · 再选一项测间距或夹角，点空白重新测量'
            return '点选面、边或顶点查看尺寸 · 再选一项测间距或夹角'
        kinds = ' / '.join(KINDS[kind] for kind in self.allowed_kinds)
        return f'已选 {selected} · 第{step}次请选择{kinds}；采用原装配坐标，Esc停止。'

    def add(self, pick, *, compute=True):
        if not self.tool:
            raise ValueError('请先开始测量')
        if self.preview:
            raise ValueError('请先确认当前预览或重选')
        allowed = self.allowed_kinds
        if 'auto' not in allowed and pick.kind not in allowed:
            raise ValueError('本次选择类型不符，需要' + ' / '.join(KINDS[kind] for kind in allowed))
        if pick.kind == 'section' or (self.pending and self.pending[0].kind == 'section'):
            if self.tool != 'smart_distance' or pick.kind != 'section' or (self.pending and self.pending[0].kind != 'section'):
                raise ValueError('请选择同一截面的两条轮廓边，或点空白重选')
            if not self.pending:
                self.pending.append(pick)
                return False
            from ima.cad.section_measure import distance_choice
            choice = distance_choice(self.pending[0], pick)
            self.pending.append(pick)
            self.set_choices([choice])
            return True
        resolve_pick(self.document, pick)
        self.pending.append(pick)
        self.single = ()
        if self.tool == 'smart_distance' and len(self.pending) == 1:
            from ima.cad.measurements import measure
            try:
                values = measure(self.document, 'quick', self.pending)
                self.single = tuple(sorted(values, key=lambda m: m.label not in ('半径', '直径')))
            except (ValueError, RuntimeError):
                # A face without a reliable area can still be a distance reference.
                pass
        if len(self.pending) < self.required_count:
            return False
        if not compute:
            return True
        self.compute_choices()
        return True

    def compute_choices(self):
        entry = TOOLS[self.tool]
        try:
            choices = smart_choices(self.document, entry.group, self.pending) if entry.smart else [
                explicit_choice(self.document, self.tool, self.pending, self.reference, entry.label)]
            self.set_choices(choices)
        except Exception:
            self.reset()
            raise

    def set_choices(self, choices):
        if not choices or len(self.pending) != self.required_count:
            raise ValueError('精确计算结果缺少完整选择或适用候选')
        if any(result.picks != tuple(self.pending) for choice in choices for result in choice.results):
            raise ValueError('精确计算结果与当前原始选择不一致')
        self.choices = list(choices)
        self.select_choice(self.choices[0].key)

    def select_choice(self, key):
        choice = next((choice for choice in self.choices if choice.key == key), None)
        if choice is None:
            raise ValueError('识别候选已失效，请重新选择')
        self.selected_choice, self.preview = choice, choice.results

    def confirm(self):
        results = self.preview or self.single
        if not results:
            raise ValueError('没有可以确认的预览')
        self.reset()
        return results

    def reset(self):
        self.pending.clear()
        self.choices.clear()
        self.selected_choice = None
        self.preview = ()
        self.single = ()

    def cancel(self):
        self.reset()
        self.tool = self.kind = None

    def snapshot(self):
        return {'tool': self.tool, 'kind': self.kind, 'reference': self.reference,
                'requires_confirmation': self.requires_confirmation, 'pending': tuple(self.pending),
                'choice': self.selected_choice.key if self.selected_choice else None,
                'choices': tuple(self.choices),
                'native_epochs': tuple((key, geometry, geometry.shape.Located(geometry.shape.Location()),
                                       geometry._values_for(geometry.shape))
                                      for key, geometry in self.document.geometries.items()) if self.document else ()}

    def restore(self, state, *, compute=True):
        self.cancel()
        if state['tool']:
            self.start(state['tool'], state['kind'], reference=state['reference'],
                       require_confirmation=state['requires_confirmation'])
            for pick in state['pending']:
                self.add(pick, compute=False)
            if len(self.pending) != self.required_count:
                return
            epochs = state.get('native_epochs', ())
            same_geometry = (self.document is not None and len(epochs) == len(self.document.geometries)
                and all(self.document.geometries.get(key) is geometry
                        and shape.IsEqual(geometry.shape)
                        and values is geometry._values_for(geometry.shape)
                        for key, geometry, shape, values in epochs))
            if same_geometry and state.get('choices'):
                self.set_choices(state['choices'])
            elif compute:
                self.compute_choices()
            if self.choices and state['choice']:
                self.select_choice(state['choice'])
