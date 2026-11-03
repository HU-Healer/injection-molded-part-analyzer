"""Qt workflow orchestration and record ownership; CAD services own numbers."""
from PySide6.QtCore import QObject, QSignalBlocker

from ima.ui.view_tools.measurement_catalog import GROUPS, KINDS, TOOLS
from ima.ui.view_tools.measurement_workflow import MeasurementWorkflow
from ima.ui.view_tools.annotations import MeasurementAnnotations
from ima.ui.view_tools.annotation_controls import AnnotationControls


class MeasurementToolController(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        parent.measurement = self
        self.owner, self.window, self.viewport = parent, parent.window, parent.viewport
        self.panel = parent.overlay
        self.workflow = MeasurementWorkflow(parent.document)
        self.annotations = MeasurementAnnotations(self.viewport)
        self.viewport.display_scale_changed.connect(self.annotations.refresh_scale)
        self.controls = AnnotationControls(self.viewport, self.panel)
        self.measurements, self.batches, self.record_ids = [], [], []
        self.next_id = 1
        self.group = None
        panel = self.panel
        panel.measure_button.clicked.connect(self.start_from_panel)
        panel.cancel_measure_button.clicked.connect(self.cancel)
        panel.clear_measure_button.clicked.connect(self.clear)
        panel.confirm_measure_button.clicked.connect(self.confirm)
        panel.retry_measure_button.clicked.connect(self.retry)
        panel.measure_tool_combo.currentIndexChanged.connect(self.configure_kinds)
        panel.selection_kind_combo.currentIndexChanged.connect(self.kind_changed)
        panel.reference_combo.currentIndexChanged.connect(self.reference_changed)
        panel.candidate_combo.currentIndexChanged.connect(self.candidate_changed)
        panel.measure_nav.group_requested.connect(self.group_requested)
        panel.measure_nav.tool_requested.connect(lambda key: self.start(key, require_confirmation=True))
        panel.measure_nav.back_requested.connect(self.back)
        panel.measure_nav.clear_requested.connect(self.clear)
        panel.measurement_text.delete_requested.connect(self.delete)
        self.controls.delete_requested.connect(self.delete)
        self.configure_kinds()

    def start_from_panel(self):
        tool = self.panel.measure_tool_combo.currentData()
        # During a mixed operation the combo describes the next pick. Restart
        # with the user's original first-step kind rather than that next kind.
        kind = (self.workflow.kind if self.workflow.tool == tool and self.workflow.pending
                else self.panel.selection_kind_combo.currentData())
        self.start(tool, kind, reference=self.panel.reference_combo.currentData(), require_confirmation=True)

    def group_requested(self, group):
        self.cancel()
        self.group = group
        self._populate_tools(group)
        self.configure_kinds()
        self.owner.notify('请选择子工具；预览核对定义后确认。返回与清空位于子栏两端。')

    def _populate_tools(self, group, selected=None):
        combo = self.panel.measure_tool_combo
        blocker = QSignalBlocker(combo)
        combo.clear()
        for key in GROUPS[group] if group else TOOLS:
            combo.addItem(TOOLS[key].label, key)
        if selected is not None:
            combo.setCurrentIndex(combo.findData(selected))
        del blocker

    def select_tool(self, tool):
        if tool not in TOOLS:
            raise ValueError('不支持的测量工具')
        self.group = TOOLS[tool].group
        self.panel.measure_nav.show_group(self.group)
        self._populate_tools(self.group, tool)
        self.configure_kinds()
        self.panel.measure_nav.highlight(tool)

    def back(self):
        if self.group is None:
            self.owner.close_panel()
        else:
            self.cancel()
            self.group = None
            self._populate_tools(None)
            self.configure_kinds()

    def configure_kinds(self, *_):
        self.cancel()
        tool = self.panel.measure_tool_combo.currentData()
        if tool not in TOOLS:
            return
        self._set_kinds(TOOLS[tool].steps[0])
        combo = self.panel.reference_combo
        blocker = QSignalBlocker(combo)
        combo.clear()
        for key, label in TOOLS[tool].references:
            combo.addItem(label, key)
        del blocker
        combo.setEnabled(len(TOOLS[tool].references) > 1)
        self.panel.measure_nav.highlight(tool)

    def _set_kinds(self, kinds, selected=None):
        combo = self.panel.selection_kind_combo
        blocker = QSignalBlocker(combo)
        previous = selected or combo.currentData()
        combo.clear()
        for kind in kinds:
            combo.addItem(KINDS[kind], kind)
        if previous in kinds:
            combo.setCurrentIndex(combo.findData(previous))
        del blocker

    def kind_changed(self, *_):
        kind = self.panel.selection_kind_combo.currentData()
        if self.workflow.tool and self.workflow.pending and not self.workflow.preview:
            if kind in self.workflow.allowed_kinds:
                self.viewport.set_selection_mode(kind)
            return
        if self.workflow.tool:
            tool, reference, confirmation = self.workflow.tool, self.workflow.reference, self.workflow.requires_confirmation
            self.workflow.start(tool, kind, reference=reference, require_confirmation=confirmation)
            self.annotations.clear_pending()
            self.update_mode()

    def reference_changed(self, *_):
        if self.workflow.tool:
            tool, kind, confirmation = self.workflow.tool, self.workflow.kind, self.workflow.requires_confirmation
            self.start(tool, kind, reference=self.panel.reference_combo.currentData(), require_confirmation=confirmation)

    def start(self, tool, selection_kind=None, *, reference=None, require_confirmation=False):
        if not self.owner.document or self.owner.busy:
            return
        self.window.end_pick()
        self.cancel()
        if self.viewport.scene.explosion_percent:
            self.viewport.scene.set_explosion(0)
            self.owner.notify('已复位爆炸，测量采用原装配坐标')
        old_tool = self.panel.measure_tool_combo.currentData()
        previous_reference = self.panel.reference_combo.currentData() if old_tool == tool else None
        self.select_tool(tool)
        kind = selection_kind or TOOLS[tool].steps[0][0]
        reference = reference or previous_reference or TOOLS[tool].references[0][0]
        self.workflow.document = self.owner.document
        self.workflow.start(tool, kind, reference=reference, require_confirmation=require_confirmation)
        for combo, value in ((self.panel.reference_combo, reference), (self.panel.selection_kind_combo, kind)):
            blocker = QSignalBlocker(combo)
            combo.setCurrentIndex(combo.findData(value))
            del blocker
        self.owner.active_tool = 'measure'
        self.panel.show_tool('measure')
        self.update_mode()

    def update_mode(self):
        active = bool(self.workflow.tool) and not self.owner.busy
        self.viewport.tool_selection = active
        if active:
            kinds = self.workflow.allowed_kinds
            current = self.panel.selection_kind_combo.currentData()
            self._set_kinds(kinds, current)
            self.viewport.set_selection_mode(self.panel.selection_kind_combo.currentData())
        self.refresh_preview()

    def on_pick(self, pick):
        try:
            ready = self.workflow.add(pick)
            self.annotations.mark_pending(self.owner.document, self.workflow.pending)
            if ready and not self.workflow.requires_confirmation:
                self.confirm()
                return
            if ready:
                self.annotations.add_results(self.workflow.preview, pending=True)
            self.update_mode()
        except Exception as error:
            self.annotations.clear_pending()
            if self.workflow.pending:
                self.annotations.mark_pending(self.owner.document, self.workflow.pending)
            self.update_mode()
            self.owner.notify(str(error))

    def refresh_preview(self):
        panel, flow = self.panel, self.workflow
        ready = bool(flow.preview)
        panel.confirm_measure_button.setVisible(ready)
        panel.retry_measure_button.setVisible(ready)
        panel.preview_text.setVisible(ready)
        panel.candidate_combo.setVisible(ready and len(flow.choices) > 1)
        blocker = QSignalBlocker(panel.candidate_combo)
        panel.candidate_combo.clear()
        for choice in flow.choices:
            panel.candidate_combo.addItem(choice.label, choice.key)
        if flow.selected_choice:
            panel.candidate_combo.setCurrentIndex(panel.candidate_combo.findData(flow.selected_choice.key))
        del blocker
        panel.preview_text.setPlainText('\n'.join(
            f'{item.label}：{item.value:.6g} {item.unit}\n{item.definition}' for item in flow.preview))
        summary = '；'.join(f'{item.label} {item.value:.6g} {item.unit}' for item in flow.preview)
        panel.instruction.setText((summary + '\n' if summary else '') + flow.instruction)

    def candidate_changed(self, *_):
        if not self.workflow.preview:
            return
        self.workflow.select_choice(self.panel.candidate_combo.currentData())
        self.annotations.mark_pending(self.owner.document, self.workflow.pending)
        self.annotations.add_results(self.workflow.preview, pending=True)
        self.refresh_preview()

    def confirm(self):
        if not self.workflow.preview or self.owner.busy:
            return
        batch = self.workflow.confirm()
        record_id, self.next_id = self.next_id, self.next_id + 1
        self.batches.append(batch)
        self.record_ids.append(record_id)
        self.measurements.extend(batch)
        self.annotations.clear_pending()
        self.annotations.add_results(batch, record_id=record_id)
        self.render()
        self.update_mode()
        self.owner.notify('测量已确认；可继续下一组。' + self.workflow.instruction)

    def retry(self):
        self.workflow.reset()
        self.annotations.clear_pending()
        self.update_mode()

    def cancel(self, *_):
        self.workflow.cancel()
        self.annotations.clear_pending()
        self.viewport.tool_selection = False
        self.viewport.set_selection_mode(self.window.selection_combo.currentData())
        self.refresh_preview()

    def delete(self, record_id):
        if self.owner.busy or record_id not in self.record_ids:
            return
        index = self.record_ids.index(record_id)
        self.record_ids.pop(index)
        self.batches.pop(index)
        self.measurements[:] = [result for batch in self.batches for result in batch]
        self.annotations.remove_record(record_id)
        self.render()

    def render(self):
        records = list(zip(self.record_ids, self.batches))
        self.panel.measurement_text.set_records(records, self.owner.document)
        self.controls.set_records(records)

    def clear(self):
        self.workflow.reset()
        self.measurements.clear()
        self.batches.clear()
        self.record_ids.clear()
        self.annotations.clear()
        self.controls.clear()
        self.render()
        self.update_mode()

    def snapshot(self):
        return {'batches': tuple(self.batches), 'ids': tuple(self.record_ids), 'next_id': self.next_id,
                'workflow': self.workflow.snapshot(), 'group': self.group,
                'selected_tool': self.panel.measure_tool_combo.currentData(),
                'selected_kind': self.panel.selection_kind_combo.currentData(),
                'selected_reference': self.panel.reference_combo.currentData()}

    def restore(self, state):
        self.clear()
        self.workflow.document = self.owner.document
        self.batches.extend(state['batches'])
        self.record_ids.extend(state['ids'])
        self.next_id = max(self.next_id, state['next_id'])
        self.measurements.extend(result for batch in self.batches for result in batch)
        for key, batch in zip(self.record_ids, self.batches):
            self.annotations.add_results(batch, record_id=key)
        self.group = state['group']
        self.panel.measure_nav.show_group(self.group)
        self._populate_tools(self.group, state.get('selected_tool') or state['workflow']['tool'])
        self.configure_kinds()
        self.workflow.restore(state['workflow'])
        reference = self.workflow.reference if self.workflow.tool else state.get('selected_reference')
        for combo, value in ((self.panel.reference_combo, reference),
                             (self.panel.selection_kind_combo, state.get('selected_kind'))):
            blocker = QSignalBlocker(combo)
            index = combo.findData(value)
            if index >= 0:
                combo.setCurrentIndex(index)
            del blocker
        if self.workflow.pending:
            self.annotations.mark_pending(self.owner.document, self.workflow.pending)
            if self.workflow.preview:
                self.annotations.add_results(self.workflow.preview, pending=True)
        self.render()
        self.update_mode()

    def bind_document(self):
        self.cancel()
        self.clear()
        self.workflow.document = self.owner.document
        self.group = None
        self.panel.measure_nav.show_group(None)

    def shutdown(self):
        self.cancel()
        self.clear()
        self.controls.shutdown()
