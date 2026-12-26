"""Viewer workflow and selection arbitration; CAD services own all numbers."""
from PySide6.QtCore import QObject, QSignalBlocker
from PySide6.QtWidgets import QApplication

from ima.cad.model_properties import properties
from ima.ui.view_tools.overlay import ViewerToolsOverlay
from ima.ui.view_tools.property_text import property_text
from ima.ui.view_tools.measurement_controller import MeasurementToolController
from ima.ui.view_tools.auxiliary_controller import AuxiliaryViewController

class ViewToolsController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.viewport = window.viewport
        self.overlay = ViewerToolsOverlay(self.viewport)
        self.active_tool = None
        self.current_pick = None
        self.busy = False
        self._busy_measurement = None
        self.measurement = MeasurementToolController(self)
        self.auxiliary = AuxiliaryViewController(self)
        from ima.ui.diagnosis import WarningLink
        panel = self.overlay
        self.warning_link = WarningLink(panel.section_position, window, lambda: {
            b.id for b in window.document.project.bodies if b.visible})
        panel.tool_requested.connect(self.open_tool)
        panel.closed.connect(self.close_panel)
        panel.property_scope.currentIndexChanged.connect(self.configure_property_selection)
        panel.property_kind.currentIndexChanged.connect(self.configure_property_selection)
        panel.copy_properties.clicked.connect(lambda: QApplication.clipboard().setText(panel.property_text.toPlainText()))
        panel.explode_slider.valueChanged.connect(self.explode_changed)
        panel.explode_reset.clicked.connect(lambda: self.explode_changed(0))
        panel.section_axis.currentIndexChanged.connect(self.section_axis_changed)
        panel.apply_normal.clicked.connect(lambda: self.configure_section(normal=tuple(spin.value() for spin in panel.normal_spins)))
        for slider in (panel.section_slider, panel.explode_slider):
            slider.sliderPressed.connect(lambda: self.viewport.scene.slider_drag(True))
            slider.sliderReleased.connect(lambda: self.viewport.scene.slider_drag(False))
        panel.section_slider.valueChanged.connect(lambda value: self.configure_section(fraction=value / 100))
        panel.reverse.toggled.connect(lambda value: self.configure_section(reversed=value))
        panel.show_plane.toggled.connect(lambda value: self.configure_section(show_plane=value))
        panel.show_gizmo.toggled.connect(lambda value: self.configure_section(show_gizmo=value))
        self._cap_status = ''
        self.viewport.section_edges.status_changed.connect(self._set_cap_status)
        panel.warning_caps.toggled.connect(self.viewport.section_edges.set_warning_caps)
        panel.section_reset.clicked.connect(lambda: panel.warning_caps.setChecked(True))
        panel.section_reset.clicked.connect(self.viewport.scene.reset_section)
        panel.section_exit.clicked.connect(self.exit_section)
        self.viewport.geometry_selected.connect(self.on_pick)
        self.viewport.scene.changed.connect(self.scene_changed)
        self.window.selection_combo.currentIndexChanged.connect(self.normal_selection_changed)

    @property
    def document(self):
        return self.window.document

    @property
    def workflow(self):
        return self.measurement.workflow

    @property
    def measurement_tool(self):
        return self.workflow.tool

    @property
    def pending(self):
        return self.workflow.pending

    @property
    def measurements(self):
        return self.measurement.measurements

    @property
    def _batches(self):
        return self.measurement.batches

    @property
    def record_ids(self):
        return self.measurement.record_ids

    @property
    def annotations(self):
        return self.measurement.annotations

    @property
    def annotation_controls(self):
        return self.measurement.controls

    def notify(self, message):
        self.window.statusBar().showMessage(message)
        self.overlay.instruction.setText(message)

    def bind_document(self, document):
        self._busy_measurement = None
        self.measurement.bind_document()
        self.current_pick = None
        self.close_panel()
        self.scene_changed()

    def current_body_changed(self):
        self.auxiliary.current_body_changed()
        if self.active_tool == 'properties' and self.overlay.property_scope.currentData() == 'body':
            self.refresh_properties()

    def set_busy(self, busy):
        if busy and not self.busy:
            self._busy_measurement = (self.document, self.measurement.snapshot())
        self.busy = busy
        self.viewport.selection_enabled = not busy
        self.annotation_controls.set_enabled(not busy)
        if busy:
            self.cancel_selection()
        self.overlay.toolbar.setEnabled(not busy)
        self.overlay.measure_nav.setEnabled(not busy)
        self.overlay.card.setEnabled(not busy)
        self.overlay.measurement_controls.setEnabled(not busy)
        if not busy:
            saved, self._busy_measurement = self._busy_measurement, None
            if saved is not None and saved[0] is self.document:
                self.measurement.restore(saved[1])
            self.measurement.update_mode()
        if not busy and self.active_tool == 'properties':
            self.configure_property_selection()

    def shutdown(self):
        self.close_panel()
        self.measurement.shutdown()
        self.overlay.toolbar.hide()
        self.overlay.measure_nav.hide()

    def snapshot(self):
        saved = self._busy_measurement
        return {'measurements': tuple(self.measurements), 'batches': tuple(self._batches),
                'pick': self.current_pick, 'active_tool': self.active_tool,
                'panel_open': self.overlay.card.isVisible(),
                'measurement_state': saved[1] if saved is not None and saved[0] is self.document else self.measurement.snapshot()}

    def restore(self, state):
        self._busy_measurement = None
        self.measurement.restore(state['measurement_state'])
        self.current_pick = state['pick']
        self.render_measurements()
        if state['panel_open'] and state['active_tool']:
            self.active_tool = state['active_tool']
            self.overlay.show_tool(self.active_tool)
            if self.active_tool == 'properties':
                self.configure_property_selection()
        self.auxiliary.refresh()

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
            self.viewport.navigation_epoch += 1
            enabled = self.overlay.buttons[name].isChecked()
            if self.viewport.view:
                self.viewport.cube.set_projection(enabled)
            self.overlay.buttons[name].setText('透视' if enabled else '正交')
            return
        if not self.document:
            self.overlay.buttons[name].setChecked(False)
            self.notify('请先导入STEP模型')
            return
        if getattr(self.window, 'review', None):
            self.window.review.reset()
        self.window.workspace.set_mode('preview')
        self.window.statusBar().clearMessage()
        if name == 'bbox' and self.viewport.bounding_box.enabled:
            self.auxiliary.toggle_bbox()
            if self.active_tool == 'bbox':
                self.close_panel()
            return
        if self.active_tool == name and self.overlay.card.isVisible():
            self.close_panel()
            return
        self.cancel_selection()
        self.window.end_pick()
        self.active_tool = name
        self.overlay.show_tool(name)
        if name == 'measure':
            self.measurement.start('smart_distance', require_confirmation=True)
        elif name == 'properties':
            self.configure_property_selection()
        elif name == 'section':
            self.configure_section(enabled=True)
        elif name == 'bbox':
            self.auxiliary.toggle_bbox()
        elif name == 'appearance':
            self.auxiliary.current_body_changed()

    def close_panel(self):
        self.cancel_selection()
        self.active_tool = None
        self.overlay.hide_card()
        self.auxiliary.refresh()

    def configure_measurement_kinds(self, *_):
        self.measurement.configure_kinds()

    def normal_selection_changed(self, *_):
        self.cancel_selection()
        if self.window.current_body:
            self.window._body_summary(self.window.current_body)
        if self.active_tool == 'properties':
            self.close_panel()

    def start_measurement(self, tool, selection_kind=None, *, require_confirmation=False, reference=None):
        self.measurement.start(tool, selection_kind, require_confirmation=require_confirmation, reference=reference)

    def select_measurement_tool(self, tool):
        self.measurement.select_tool(tool)

    def _selection_instruction(self):
        self.overlay.instruction.setText(self.workflow.instruction)
        return self.workflow.required_count

    def cancel_selection(self, *_):
        self.measurement.cancel()

    def prepare_snap_view(self):
        """Remove persistent assembly overlays, even with their cards closed."""
        self.before_engineering_pick()
        v = self.viewport
        if v.scene.section.enabled:
            v.scene.disable_section()
        box = v.bounding_box
        if box.enabled:
            box.configure(False, box.scope, box.body_id)

    def before_engineering_pick(self):
        self.close_panel()
        self.clear_measurements()
        if self.viewport.scene.explosion_percent:
            self.viewport.scene.set_explosion(0)
            self.notify('已复位爆炸，工程选面采用原装配坐标')

    def escape(self):
        if self.viewport.scene.section.enabled:
            self.exit_section()
        else:
            self.close_panel()
        self.window.end_pick()

    def clear_measurements(self):
        self.measurement.clear()

    def on_pick(self, pick):
        self.current_pick = pick
        if self.measurement_tool:
            self.measurement.on_pick(pick)
        elif self.active_tool == 'properties':
            self.refresh_properties()

    def _required_count(self):
        return self.workflow.required_count

    def render_measurements(self):
        self.measurement.render()

    def delete_measurement(self, record_id):
        self.measurement.delete(record_id)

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
        if percent and self.viewport.bounding_box.enabled:
            self.viewport.bounding_box.configure(False, self.overlay.bbox_scope.currentData(), self.window.current_body_id)
            self.notify('已关闭原装配包围盒；爆炸仅改变显示，原CAD尺寸不变')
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
        self._update_section_position()
        panel.reverse.setChecked(scene.section.reversed)
        panel.show_plane.setChecked(scene.section.show_plane)
        panel.show_gizmo.setChecked(scene.section.show_gizmo)
        axes = {(1., 0., 0.): 'x', (0., 1., 0.): 'y', (0., 0., 1.): 'z'}
        panel.section_axis.setCurrentIndex(panel.section_axis.findData(axes.get(scene.section.normal, 'custom')))
        for spin, value in zip(panel.normal_spins, scene.section.normal):
            spin.setValue(value)
        del blockers
        self.annotations.synchronize_clip()
        self.annotation_controls.update_positions()

    def _set_cap_status(self, state):
        if state != self._cap_status:
            self._cap_status = state
            self._update_section_position()

    def _update_section_position(self):
        panel, scene = self.overlay, self.viewport.scene
        position = f'位置 {scene.section.fraction * 100:.1f}%'
        warning = scene.section.enabled and self.viewport.document is not None and any(
            b.visible and b.kind == 'solid' and not b.valid
            for b in self.viewport.document.project.bodies)
        was_visible = not panel.warning_caps.isHidden()
        if warning != was_visible:
            panel.warning_caps.setVisible(warning)
            panel.reposition()
        if warning:
            position += '  ·  实体校验告警'
            if self._cap_status:
                position += '  ·  ' + self._cap_status
        panel.section_position.setText(position)
