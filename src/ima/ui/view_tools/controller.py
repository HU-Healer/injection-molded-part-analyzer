"""Viewer workflow and selection arbitration; CAD services own all numbers."""
from PySide6.QtCore import QObject, QSignalBlocker
from PySide6.QtWidgets import QApplication

from ima.cad.measurements import measure
from ima.cad.model_properties import properties
from ima.ui.view_tools.annotations import MeasurementAnnotations
from ima.ui.view_tools.overlay import ViewerToolsOverlay, KINDS
from ima.ui.view_tools.property_text import property_text

ALLOWED = {
    'point_distance': ('point', 'vertex'), 'distance': ('face', 'edge', 'body', 'vertex', 'point'),
    'length': ('edge',), 'angle': ('edge', 'face', 'point', 'vertex'),
    'radius': ('face', 'edge'), 'diameter': ('face', 'edge'),
    'quick': ('face', 'edge', 'body', 'point', 'vertex'), 'thickness': ('point',),
    'area': ('face', 'body'), 'volume': ('body',),
}


class ViewToolsController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.viewport = window.viewport
        self.overlay = ViewerToolsOverlay(self.viewport)
        self.annotations = MeasurementAnnotations(self.viewport)
        self.active_tool = None
        self.measurement_tool = None
        self.pending = []
        self.measurements = []
        self._batches = []
        self.current_pick = None
        self.busy = False
        panel = self.overlay
        panel.tool_requested.connect(self.open_tool)
        panel.closed.connect(self.close_panel)
        panel.measure_button.clicked.connect(lambda: self.start_measurement(panel.measure_tool_combo.currentData(), panel.selection_kind_combo.currentData()))
        panel.cancel_measure_button.clicked.connect(self.cancel_selection)
        panel.clear_measure_button.clicked.connect(self.clear_measurements)
        panel.measure_tool_combo.currentIndexChanged.connect(self.configure_measurement_kinds)
        panel.selection_kind_combo.currentIndexChanged.connect(self.cancel_selection)
        panel.property_scope.currentIndexChanged.connect(self.configure_property_selection)
        panel.property_kind.currentIndexChanged.connect(self.configure_property_selection)
        panel.copy_properties.clicked.connect(lambda: QApplication.clipboard().setText(panel.property_text.toPlainText()))
        panel.explode_slider.valueChanged.connect(self.explode_changed)
        panel.explode_reset.clicked.connect(lambda: self.explode_changed(0))
        panel.section_axis.currentIndexChanged.connect(self.section_axis_changed)
        panel.apply_normal.clicked.connect(lambda: self.configure_section(normal=tuple(spin.value() for spin in panel.normal_spins)))
        panel.section_slider.valueChanged.connect(lambda value: self.configure_section(fraction=value / 100))
        panel.reverse.toggled.connect(lambda value: self.configure_section(reversed=value))
        panel.show_plane.toggled.connect(lambda value: self.configure_section(show_plane=value))
        panel.show_gizmo.toggled.connect(lambda value: self.configure_section(show_gizmo=value))
        panel.section_reset.clicked.connect(self.viewport.scene.reset_section)
        panel.section_exit.clicked.connect(self.exit_section)
        self.viewport.geometry_selected.connect(self.on_pick)
        self.viewport.scene.changed.connect(self.scene_changed)
        self.window.selection_combo.currentIndexChanged.connect(self.normal_selection_changed)
        self.configure_measurement_kinds()

    @property
    def document(self):
        return self.window.document

    def notify(self, message):
        self.window.statusBar().showMessage(message)
        self.overlay.instruction.setText(message)

    def bind_document(self, document):
        self.cancel_selection()
        self.clear_measurements()
        self.current_pick = None
        self.close_panel()
        self.scene_changed()

    def current_body_changed(self):
        if self.active_tool == 'properties' and self.overlay.property_scope.currentData() == 'body':
            self.refresh_properties()

    def set_busy(self, busy):
        self.busy = busy
        if busy:
            self.cancel_selection()
        self.overlay.toolbar.setEnabled(not busy)
        self.overlay.card.setEnabled(not busy)
        if not busy and self.active_tool == 'properties':
            self.configure_property_selection()

    def shutdown(self):
        self.close_panel()
        self.clear_measurements()
        self.overlay.toolbar.hide()

    def snapshot(self):
        return {'measurements': tuple(self.measurements), 'batches': tuple(self._batches),
                'pick': self.current_pick, 'active_tool': self.active_tool,
                'panel_open': self.overlay.card.isVisible()}

    def restore(self, state):
        self.clear_measurements()
        self.measurements.extend(state['measurements'])
        self._batches.extend(state['batches'])
        for batch in self._batches:
            self.annotations.add_results(batch)
        self.current_pick = state['pick']
        self.render_measurements()
        if state['panel_open'] and state['active_tool']:
            self.active_tool = state['active_tool']
            self.overlay.show_tool(self.active_tool)
            if self.active_tool == 'properties':
                self.configure_property_selection()

    def open_tool(self, name):
        if self.busy:
            return
        if name == 'fit':
            self.viewport.fit()
            return
        if name == 'iso':
            self.viewport.standard_view()
            return
        if name == 'projection':
            enabled = self.overlay.buttons[name].isChecked()
            if self.viewport.view:
                self.viewport.cube.set_projection(enabled)
            self.overlay.buttons[name].setText('透视' if enabled else '正交')
            return
        if not self.document:
            self.overlay.buttons[name].setChecked(False)
            self.notify('请先导入STEP模型')
            return
        if self.active_tool == name and self.overlay.card.isVisible():
            self.close_panel()
            return
        self.cancel_selection()
        self.window.end_pick()
        self.active_tool = name
        self.overlay.show_tool(name)
        if name == 'properties':
            self.configure_property_selection()
        elif name == 'section':
            self.configure_section(enabled=True)

    def close_panel(self):
        self.cancel_selection()
        self.active_tool = None
        self.overlay.hide_card()

    def configure_measurement_kinds(self, *_):
        self.cancel_selection()
        panel = self.overlay
        kinds = ALLOWED[panel.measure_tool_combo.currentData()]
        blocker = QSignalBlocker(panel.selection_kind_combo)
        panel.selection_kind_combo.clear()
        for kind in kinds:
            panel.selection_kind_combo.addItem(KINDS[kind], kind)
        del blocker

    def normal_selection_changed(self, *_):
        self.cancel_selection()
        if self.active_tool == 'properties':
            self.close_panel()

    def start_measurement(self, tool, selection_kind=None):
        if not self.document or self.busy:
            return
        if tool not in ALLOWED:
            raise ValueError('不支持的测量工具')
        self.window.end_pick()
        self.cancel_selection()
        if self.viewport.scene.explosion_percent:
            self.viewport.scene.set_explosion(0)
            self.notify('已复位爆炸，测量采用原装配坐标')
        panel = self.overlay
        index = panel.measure_tool_combo.findData(tool)
        panel.measure_tool_combo.setCurrentIndex(index)
        kind = selection_kind or ALLOWED[tool][0]
        if kind not in ALLOWED[tool]:
            raise ValueError('该工具不支持此选择类型')
        panel.selection_kind_combo.setCurrentIndex(panel.selection_kind_combo.findData(kind))
        self.active_tool = 'measure'
        panel.show_tool('measure')
        self.measurement_tool = tool
        self.viewport.tool_selection = True
        self.viewport.set_selection_mode(kind)
        self._selection_instruction()

    def _selection_instruction(self):
        count = 2 if self.measurement_tool in {'point_distance', 'distance'} else 3 if self.measurement_tool == 'angle' and self.viewport.selection_mode in {'point', 'vertex'} else 2 if self.measurement_tool == 'angle' else 1
        self.overlay.instruction.setText(f'选择{count}个{KINDS[self.viewport.selection_mode]} · 已选{len(self.pending)}个；原装配坐标，Esc停止。')
        return count

    def cancel_selection(self, *_):
        self.measurement_tool = None
        self.pending.clear()
        self.annotations.clear_pending()
        self.viewport.tool_selection = False
        self.viewport.set_selection_mode(self.window.selection_combo.currentData())

    def before_engineering_pick(self):
        self.close_panel()
        self.clear_measurements()
        if self.viewport.scene.explosion_percent:
            self.viewport.scene.set_explosion(0)
            self.notify('已复位爆炸，工程选面采用原装配坐标')

    def escape(self):
        self.close_panel()
        self.window.end_pick()

    def clear_measurements(self):
        self.pending.clear()
        self.measurements.clear()
        self._batches.clear()
        self.annotations.clear()
        self.overlay.measurement_text.setPlainText('')

    def on_pick(self, pick):
        self.current_pick = pick
        if not self.measurement_tool:
            if self.active_tool == 'properties':
                self.refresh_properties()
            return
        self.pending.append(pick)
        try:
            self.annotations.mark_pending(self.document, self.pending)
            if len(self.pending) < self._selection_instruction():
                return
            results = measure(self.document, self.measurement_tool, self.pending)
            self.measurements.extend(results)
            self._batches.append(tuple(results))
            self.annotations.clear_pending()
            self.annotations.add_results(results)
            self.render_measurements()
            self.notify('测量完成，可继续选择下一组；结果与面引用均采用原装配坐标')
        except (ValueError, RuntimeError) as error:
            self.notify(str(error))
        finally:
            if len(self.pending) >= self._required_count():
                self.pending.clear()
                self.annotations.clear_pending()

    def _required_count(self):
        if self.measurement_tool in {'point_distance', 'distance'}:
            return 2
        if self.measurement_tool == 'angle':
            return 3 if self.viewport.selection_mode in {'point', 'vertex'} else 2
        return 1

    def render_measurements(self):
        lines = []
        for index, result in enumerate(self.measurements, 1):
            refs = []
            for pick in result.picks:
                body = next(body for body in self.document.project.bodies if body.id == pick.body_id)
                ref = {'face': 'F', 'edge': 'E', 'vertex': 'V', 'point': '面上点F', 'body': '对象'}[pick.kind]
                refs.append(f'{body.name} / {ref}{pick.index if pick.index else ""}')
            lines += [f'{index}. {result.label}：{result.value:.6g} {result.unit}', '；'.join(refs), result.definition, '']
        self.overlay.measurement_text.setPlainText('\n'.join(lines))

    def configure_property_selection(self, *_):
        if self.active_tool != 'properties':
            return
        self.cancel_selection()
        if self.overlay.property_scope.currentData() == 'pick':
            self.viewport.tool_selection = True
            self.viewport.set_selection_mode(self.overlay.property_kind.currentData())
        self.refresh_properties()

    def refresh_properties(self):
        if not self.document:
            return
        scope = self.overlay.property_scope.currentData()
        if scope == 'pick' and self.current_pick is None:
            self.overlay.property_text.setPlainText('请在模型中拾取所选类型的几何。')
            return
        try:
            report = properties(self.document, body_id=self.window.current_body_id if scope == 'body' else None,
                                pick=self.current_pick if scope == 'pick' else None)
            self.overlay.property_text.setPlainText(property_text(report))
        except ValueError as error:
            self.overlay.property_text.setPlainText(str(error))

    def explode_changed(self, percent):
        if not self.document or self.busy:
            return
        self.cancel_selection()
        self.clear_measurements()
        self.window.end_pick()
        try:
            self.viewport.scene.set_explosion(percent)
        except ValueError as error:
            self.notify(str(error))
            self.scene_changed()

    def section_axis_changed(self, *_):
        axis = self.overlay.section_axis.currentData()
        normal = {'x': (1, 0, 0), 'y': (0, 1, 0), 'z': (0, 0, 1)}.get(axis)
        if normal:
            self.configure_section(normal=normal)

    def configure_section(self, **kwargs):
        if not self.document or self.busy:
            return
        try:
            self.viewport.scene.configure_section(**kwargs)
        except ValueError as error:
            self.notify(str(error))

    def exit_section(self):
        self.viewport.scene.disable_section()
        self.close_panel()

    def scene_changed(self):
        panel, scene = self.overlay, self.viewport.scene
        widgets = [panel.explode_slider, panel.section_slider, panel.reverse, panel.show_plane, panel.show_gizmo, panel.section_axis, *panel.normal_spins]
        blockers = [QSignalBlocker(widget) for widget in widgets]
        panel.explode_slider.setValue(round(scene.explosion_percent))
        panel.explode_value.setText(f'{scene.explosion_percent:.0f}% · ' + ('原装配位置' if not scene.explosion_percent else '仅改变显示'))
        panel.section_slider.setValue(round(scene.section.fraction * 100))
        panel.section_position.setText(f'位置 {scene.section.fraction * 100:.1f}%')
        panel.reverse.setChecked(scene.section.reversed)
        panel.show_plane.setChecked(scene.section.show_plane)
        panel.show_gizmo.setChecked(scene.section.show_gizmo)
        axes = {(1., 0., 0.): 'x', (0., 1., 0.): 'y', (0., 0., 1.): 'z'}
        panel.section_axis.setCurrentIndex(panel.section_axis.findData(axes.get(scene.section.normal, 'custom')))
        for spin, value in zip(panel.normal_spins, scene.section.normal):
            spin.setValue(value)
        del blockers
        self.annotations.synchronize_clip()
