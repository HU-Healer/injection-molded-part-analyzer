"""Qt workflow orchestration and record ownership; CAD services own numbers."""
import weakref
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
        self.compute = None
        self.computing = False
        self._compute_request = None
        self._compute_document = None
        self._compute_roots = {}
        self._compute_epochs = {}
        self._compute_geometries = None
        self._compute_cache_owner = None
        self._connected_contexts = weakref.WeakSet()
        self._compute_cache_metadata = {}
        self._compute_source = None
        self.annotations = MeasurementAnnotations(self.viewport)
        self.viewport.display_scale_changed.connect(self.annotations.refresh_scale)
        self.controls = AnnotationControls(self.viewport, self.panel)
        self.controls.annotations = self.annotations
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
        panel.measure_tool_combo.activated.connect(lambda _: self.start_from_panel())
        panel.selection_kind_combo.currentIndexChanged.connect(self.kind_changed)
        panel.reference_combo.currentIndexChanged.connect(self.reference_changed)
        panel.candidate_combo.currentIndexChanged.connect(self.candidate_changed)
        panel.measure_nav.group_requested.connect(self.group_requested)
        panel.measure_nav.tool_requested.connect(lambda key: self.start(key, require_confirmation=True))
        panel.measure_nav.back_requested.connect(self.back)
        panel.measure_nav.clear_requested.connect(self.clear)
        panel.measurement_text.delete_requested.connect(self.delete)
        self.controls.delete_requested.connect(self.delete)
        from PySide6.QtGui import QShortcut
        self.clear_current = QShortcut('Delete', panel.measurement_controls)
        self.clear_current.activated.connect(self.retry)
        self.clear_current.setAutoRepeat(False)
        self.viewport.measurement_hint.connect(self.owner.notify)
        self.viewport.measurement_blank.connect(self.clear_selection)
        self.viewport.scene.changed.connect(self.section_changed)
        self.annotations.dismiss_preview = self.retry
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
        if group == 'distance':
            self.start('smart_distance', require_confirmation=True)
            return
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
        self.window.review.reset()
        self.window.feature_overlay.display('off')
        self.window.end_pick()
        self.cancel()
        self.window.workspace.set_mode('preview')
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
        # Prepare the independent solver while the user picks geometry.
        if (tool == 'smart_distance' and self._use_background_solver()
                and self.compute.process is None and self.compute.manifest):
            try:
                self.compute.start(self.compute.manifest)
            except (OSError, RuntimeError):
                self.owner.notify('测量准备未完成，选取后将重试')

    def update_mode(self):
        active = bool(self.workflow.tool) and not self.owner.busy
        self.viewport.smart_distance = active and self.workflow.tool == 'smart_distance'
        self.clear_current.setEnabled(active)
        self.viewport.tool_selection = active
        self.viewport.selection_enabled = not self.owner.busy and (not self.computing or bool(self.workflow.preview))
        self.panel.selection_kind_combo.setEnabled(not self.computing)
        self.panel.reference_combo.setEnabled(not self.computing and self.panel.reference_combo.count() > 1)
        self.panel.measure_button.setEnabled(not self.computing)
        if active:
            kinds = self.workflow.allowed_kinds
            current = self.panel.selection_kind_combo.currentData()
            self._set_kinds(kinds, current)
            self.viewport.set_selection_mode(self.panel.selection_kind_combo.currentData())
        self.refresh_preview()

        self.viewport.section_edges.sync()

    def section_changed(self):
        edges = self.viewport.section_edges
        previous = edges.key
        edges.sync()
        if previous != edges.key and any(p.kind == 'section' for p in self.workflow.pending):
            self.retry()

    def on_pick(self, pick):
        if self.computing and not self.workflow.preview:
            return
        try:
            if self.workflow.preview and self.workflow.tool == 'smart_distance':
                self.retry()
            deferred = pick.kind != 'section' and self._use_background_solver()
            ready = self.workflow.add(pick, compute=not deferred)
            self.annotations.mark_pending(self.owner.document, self.workflow.pending)
            if ready and deferred:
                if self.workflow.tool == 'smart_distance':
                    from ima.cad.measurement_choices import immediate_distances
                    quick = immediate_distances(self.owner.document, self.workflow.pending)
                    if quick:
                        self.workflow.set_choices(quick)
                        self.annotations.add_results(self.workflow.preview, pending=True)
                self._start_compute()
                self.update_mode()
                return
            if ready and not self.workflow.requires_confirmation:
                self.confirm()
                return
            if ready or self.workflow.single:
                self.annotations.add_results(self.workflow.preview or self.workflow.single, pending=True)
            self.update_mode()
        except Exception as error:
            self._cancel_compute()
            self.annotations.clear_pending()
            if self.workflow.pending:
                self.annotations.mark_pending(self.owner.document, self.workflow.pending)
            self.update_mode()
            self.owner.notify(str(error))

    def _start_compute(self):
        self._manual_choice = False
        self.computing = True
        self._compute_document = self.owner.document
        self._compute_request = self.compute.request(self.workflow.tool, self.workflow.reference, self.workflow.pending)

    def _use_background_solver(self):
        flow = self.workflow
        if self.compute is None or not flow.requires_confirmation:
            return False
        document = self.owner.document
        if set(document.geometries) != set(self._compute_roots):
            return False
        return all(self._compute_roots[key].IsEqual(geometry.shape)
                   and self._compute_epochs.get(key) is geometry._values_for(geometry.shape)
                   for key, geometry in document.geometries.items())

    def _cancel_compute(self):
        if self.compute is not None:
            self.compute.cancel()
        self.computing = False
        self._compute_request = self._compute_document = None
        self.viewport.selection_enabled = not self.owner.busy

    def _computed(self, context, request_id, payload):
        if (context is not self.compute or request_id != self._compute_request
                or self._compute_document is not self.owner.document):
            return
        if not self._use_background_solver():
            self._compute_failed(context, request_id, '原始几何已改变，请重新导入后测量', force=True)
            return
        from ima.cad.measurement_protocol import decode_choices
        try:
            choices = decode_choices(payload, expected_picks=self.workflow.pending)
            self.computing = False
            self._compute_request = self._compute_document = None
            selected = self.workflow.selected_choice
            self.workflow.set_choices(choices)
            if selected and (selected.tool != 'point_distance' or self._manual_choice) and any(
                    c.key == selected.key for c in choices):
                self.workflow.select_choice(selected.key)
            if selected:
                self.annotations.mark_pending(self.owner.document, self.workflow.pending)
            self.annotations.add_results(self.workflow.preview, pending=True)
            self.update_mode()
        except (ValueError, RuntimeError, TypeError) as error:
            self._compute_failed(context, request_id, str(error), force=True)

    def _compute_failed(self, context, request_id, error, force=False):
        if not force and (context is not self.compute or request_id != self._compute_request):
            return
        self.computing = False
        self._compute_request = self._compute_document = None
        if not force and self.workflow.preview:
            self.update_mode()
            self.owner.notify('已保留即时测量，其他距离未完成：' + error)
            return
        self.workflow.reset()
        if self.viewport.context:
            self.viewport.context.ClearSelected(False)
        self.annotations.clear_pending()
        self.annotations._redraw()
        self.update_mode()
        self.owner.notify('精确计算未完成：' + error)

    def _bind_compute(self):
        document = self.owner.document
        previous = self.compute
        previous_owner = self._compute_cache_owner
        previous_metadata = getattr(self, '_compute_cache_metadata', {})
        source = (document.project.source_sha256, document.project.geometry_version) if document else None
        key = tuple((name, id(geometry)) for name, geometry in document.geometries.items()) if document else None
        context = getattr(document, '_runtime_measurement_process', None)
        if (context is None and key == self._compute_geometries
                and source == getattr(self, '_compute_source', source)):
            context = self.compute
        epochs = getattr(context, '_ima_parent_epochs', None)
        if context is not None and epochs is not None:
            matches = (document is not None and source == getattr(context, '_ima_parent_source', source)
                and len(epochs) == len(document.geometries)
                and all((geometry := reference()) is not None
                        and document.geometries.get(name) is geometry and root.IsEqual(geometry.shape)
                        and values is geometry._values_for(geometry.shape)
                        for name, reference, root, values in epochs))
            if not matches:
                if context is not self.compute:
                    context.stop()
                    context.setParent(None)
                context = None
        if context is not self.compute and self.compute is not None:
            self.compute.stop()
            # The old document may still own this object for transactional
            # rollback. The controller must not retain every superseded CAD.
            self.compute.setParent(None)
        self.compute = context
        self._compute_geometries = key
        self._compute_source = source
        self._compute_roots = ({name: geometry.shape.Located(geometry.shape.Location())
                                for name, geometry in document.geometries.items()} if document else {})
        self._compute_epochs = ({name: geometry._values_for(geometry.shape)
                                 for name, geometry in document.geometries.items()} if document else {})
        if context is None:
            self._compute_cache_owner = None
            self._compute_cache_metadata = {}
            return
        context.setParent(self)
        if epochs is None:
            context._ima_parent_epochs = tuple((name, weakref.ref(geometry), self._compute_roots[name], self._compute_epochs[name])
                                               for name, geometry in document.geometries.items())
            context._ima_parent_source = source
        self._compute_cache_owner = document._runtime_cache_owner
        if self._compute_cache_owner is None and context is previous:
            self._compute_cache_owner = previous_owner
        # Analysis returns a fresh document sharing the same immutable CAD.
        # Give that derived document the ownership needed for later rollback
        # and cache restart, even after it stops being the current document.
        document._runtime_measurement_process = context
        if self._compute_cache_owner is not None:
            document._runtime_cache_owner = self._compute_cache_owner
        metadata = {}
        for name in ('_runtime_manifest_path', '_runtime_manifest_sha256'):
            value = getattr(document, name, None)
            if value is None and context is previous:
                value = previous_metadata.get(name)
            if value is not None:
                metadata[name] = value
                setattr(document, name, value)
        self._compute_cache_metadata = metadata
        if context not in self._connected_contexts:
            owner_ref, context_ref = weakref.ref(self), weakref.ref(context)
            def succeeded(request, payload):
                owner, current = owner_ref(), context_ref()
                if owner is not None and current is not None:
                    owner._computed(current, request, payload)
            def failed(request, error):
                owner, current = owner_ref(), context_ref()
                if owner is not None and current is not None:
                    owner._compute_failed(current, request, error)
            context.succeeded.connect(succeeded)
            context.failed.connect(failed)
            self._connected_contexts.add(context)

    def refresh_preview(self):
        panel, flow = self.panel, self.workflow
        displayed = flow.preview or flow.single
        ready = bool(displayed)
        panel.confirm_measure_button.setVisible(ready)
        panel.retry_measure_button.setVisible(ready or self.computing)
        panel.preview_text.setVisible(ready)
        panel.candidate_combo.setVisible(ready and len(flow.choices) > 1)
        blocker = QSignalBlocker(panel.candidate_combo)
        panel.candidate_combo.clear()
        for choice in flow.choices:
            label = choice.label
            if flow.tool == 'smart_distance':
                if choice.tool in ('center_distance', 'maximum_distance', 'center_face', 'point_distance'):
                    label = {'center_distance':'圆心距', 'maximum_distance':'最长距离',
                             'center_face':'圆心到面', 'point_distance':'点击点间距'}[choice.tool]
                elif choice.results[0].label == '孔中心距':
                    label = '孔中心距'
                elif choice.tool.startswith('axis'):
                    label = choice.results[0].label + ('（延伸）' if choice.reference == 'support' else '')
                    if choice.tool in ('axis_face', 'axis_line'):
                        label += f' · 第{choice.source_order[0]+1}项为轴'
                elif choice.reference == 'support':
                    label = '延伸线或平面间距'
                else:
                    label = '圆边到面 · 最短距离' if any(c.tool == 'center_face' for c in flow.choices) else '最短距离'
                item = choice.results[0]
                if item.unit == 'deg':
                    label = f'{item.label}   {item.value:.4f}°'
                else:
                    label += f'   {item.value:.4f} mm'
            panel.candidate_combo.addItem(label, choice.key)
        if flow.selected_choice:
            panel.candidate_combo.setCurrentIndex(panel.candidate_combo.findData(flow.selected_choice.key))
        del blocker
        panel.preview_text.setPlainText('\n'.join(
            f'{item.label}：{item.value:.6g} {item.unit}\n{item.definition}' for item in displayed))
        summary = '；'.join(f'{item.label} {item.value:.6g} {item.unit}' for item in displayed)
        panel.instruction.setText((summary + '\n' if summary else '') + flow.instruction)
        if flow.tool == 'smart_distance' and ready:
            panel.instruction.setText(flow.instruction if flow.single else '点空白重新测量 · 确认可保留标注')
        if self.computing:
            status = '正在后台精确计算' if self.compute.is_ready else '正在准备后台精确计算上下文'
            panel.instruction.setText(status + '；可旋转/缩放，Esc或停止选择取消。结果返回后方可确认。')
        if self.computing and ready:
            panel.instruction.setText('已显示' + displayed[0].label + ' · 可确认，其他距离计算中')
        panel.set_measurement_state(ready=ready, computing=self.computing)

    def candidate_changed(self, *_):
        if not self.workflow.preview:
            return
        self._manual_choice = True
        self.workflow.select_choice(self.panel.candidate_combo.currentData())
        self.annotations.mark_pending(self.owner.document, self.workflow.pending)
        self.annotations.add_results(self.workflow.preview, pending=True)
        self.refresh_preview()

    def confirm(self):
        if not (self.workflow.preview or self.workflow.single) or self.owner.busy:
            return
        if self.computing:
            self._cancel_compute()
        labels = self.annotations.labels
        pos = next((labels[id(a)].pos() for a in self.annotations.pending if id(a) in labels), None)
        batch = self.workflow.confirm()
        record_id, self.next_id = self.next_id, self.next_id + 1
        self.batches.append(batch)
        self.record_ids.append(record_id)
        self.measurements.extend(batch)
        self.annotations.clear_pending()
        self.annotations.add_results(batch, record_id=record_id)
        if pos is not None and labels:
            label = next(reversed(labels.values()))
            label.move(pos)
            label.sync()
        self.render()
        self.update_mode()
        self.owner.notify('测量已确认；可继续下一组。' + self.workflow.instruction)

    def clear_selection(self):
        if self.workflow.tool and not self.owner.busy:
            self.retry()

    def retry(self):
        self._cancel_compute()
        self.workflow.reset()
        if self.viewport.context:
            self.viewport.context.ClearSelected(False)
        self.annotations.clear_pending()
        self.annotations._redraw()
        self.update_mode()

    def cancel(self, *_):
        self._cancel_compute()
        self.workflow.cancel()
        tool = self.panel.measure_tool_combo.currentData()
        if tool in TOOLS:
            self._set_kinds(TOOLS[tool].steps[0])
        self.annotations.clear_pending()
        self.viewport.tool_selection = False
        self.viewport.set_selection_mode(self.window.selection_combo.currentData())
        self.update_mode()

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
        self._cancel_compute()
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
        self.workflow.restore(state['workflow'], compute=False)
        if (self.workflow.tool and len(self.workflow.pending) == self.workflow.required_count
                and not self.workflow.preview):
            if self._use_background_solver():
                self._start_compute()
            else:
                self.workflow.compute_choices()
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
            if self.workflow.preview or self.workflow.single:
                self.annotations.add_results(self.workflow.preview or self.workflow.single, pending=True)
        self.render()
        self.update_mode()

    def bind_document(self):
        self.cancel()
        self.clear()
        self.workflow.document = self.owner.document
        self._bind_compute()
        self.group = None
        self.panel.measure_nav.show_group(None)

    def shutdown(self):
        self.cancel()
        self.clear()
        self.controls.shutdown()
        if self.compute is not None:
            self.compute.stop()
        self._compute_cache_owner = None
