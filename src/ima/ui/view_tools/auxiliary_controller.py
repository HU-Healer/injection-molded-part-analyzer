"""Scope controls for native AABB and appearance; no CAD calculations."""
from PySide6.QtCore import QObject, QSignalBlocker, Qt


class AuxiliaryViewController(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner, self.viewport, self.panel = owner, owner.viewport, owner.overlay
        panel = self.panel
        panel.bbox_scope.currentIndexChanged.connect(self.configure_bbox)
        panel.bbox_toggle.toggled.connect(self.configure_bbox)
        panel.bbox_reset.clicked.connect(self.reset_bbox)
        panel.appearance_scope.currentIndexChanged.connect(self.scope_changed)
        panel.transparent_toggle.stateChanged.connect(lambda state: self.appearance_change('transparent', state))
        panel.edges_toggle.stateChanged.connect(lambda state: self.appearance_change('edges', state))
        panel.transparency_slider.valueChanged.connect(lambda value: self.configure_appearance(transparency=value / 100))
        panel.appearance_reset.clicked.connect(self.reset_appearance)
        self.viewport.bounding_box.changed.connect(self.refresh)
        self.viewport.appearance.changed.connect(self.refresh)
        self.refresh()

    def configure_bbox(self, *_):
        if self.owner.busy or not self.owner.document:
            return
        report = self.viewport.bounding_box.configure(self.panel.bbox_toggle.isChecked(),
                    self.panel.bbox_scope.currentData(), self.owner.window.current_body_id)
        if report['explosion_reset']:
            self.owner.notify('已复位爆炸，包围盒表示原装配世界坐标AABB')

    def toggle_bbox(self):
        module = self.viewport.bounding_box
        enabled = not module.enabled
        report = module.configure(enabled, self.panel.bbox_scope.currentData(), self.owner.window.current_body_id)
        if report['explosion_reset']:
            self.owner.notify('已复位爆炸，包围盒表示原装配世界坐标AABB')
        return enabled

    def reset_bbox(self):
        self.viewport.bounding_box.configure(False, 'current', self.owner.window.current_body_id)

    def configure_appearance(self, **changes):
        if self.owner.busy or not self.owner.document:
            return
        self.viewport.appearance.configure(scope=self.panel.appearance_scope.currentData(),
                    body_id=self.owner.window.current_body_id, **changes)

    def scope_changed(self, *_):
        self.configure_appearance()

    def appearance_change(self, name, state):
        if state == Qt.PartiallyChecked.value:
            return
        self.configure_appearance(**{name: state == Qt.Checked.value})

    def reset_appearance(self):
        self.viewport.appearance.reset(self.panel.appearance_scope.currentData(), self.owner.window.current_body_id)

    def current_body_changed(self):
        body_id = self.owner.window.current_body_id
        box = self.viewport.bounding_box
        if box.scope == 'current':
            box.configure(box.enabled, 'current', body_id)
        appearance = self.viewport.appearance
        appearance.configure(appearance.scope, body_id)
        self.refresh()

    def refresh(self):
        panel = self.panel
        widgets = [panel.bbox_scope, panel.bbox_toggle, panel.appearance_scope,
                   panel.transparent_toggle, panel.transparency_slider, panel.edges_toggle]
        blockers = [QSignalBlocker(widget) for widget in widgets]
        box = self.viewport.bounding_box.report()
        panel.bbox_scope.setCurrentIndex(panel.bbox_scope.findData(box['scope']))
        panel.bbox_toggle.setChecked(box['enabled'])
        panel.buttons['bbox'].setChecked(box['enabled'])
        lines = [box['scope_label'], box['definition']]
        if box['bbox_mm'] is not None:
            lines += ['最小点 / mm：' + ', '.join(f'{value:.6g}' for value in box['bbox_mm'][:3]),
                      '最大点 / mm：' + ', '.join(f'{value:.6g}' for value in box['bbox_mm'][3:]),
                      'X / Y / Z尺寸 / mm：' + ' × '.join(f'{value:.6g}' for value in box['dimensions_mm'])]
            if box['enabled'] and not box['visible']:
                lines.append('当前范围已隐藏或正在爆炸，边框暂不显示；以上仍为原CAD尺寸。')
        else:
            lines.append('当前范围没有可用CAD几何。')
        panel.bbox_text.setPlainText('\n'.join(lines))
        appearance = self.viewport.appearance.report()
        panel.appearance_scope.setCurrentIndex(panel.appearance_scope.findData(appearance['scope']))
        for widget, key in ((panel.transparent_toggle, 'transparent'), (panel.edges_toggle, 'edges')):
            value = appearance[key]
            widget.setTristate(value is None)
            widget.setCheckState(Qt.PartiallyChecked if value is None else Qt.Checked if value else Qt.Unchecked)
        fraction = appearance['transparency']
        panel.transparency_slider.setValue(round(100 * (fraction if fraction is not None else .5)))
        panel.transparency_value.setText('混合透明度；调整滑条将统一本范围' if fraction is None else
            f'{fraction * 100:.0f}% · ' + ('表面透明，CAD边线独立' if appearance['transparent'] else '透明关闭，实际不透明；滑条值已记忆'))
        panel.appearance_mixed.setText('本范围外观不一致；修改某项会将该项统一应用到范围。' if appearance['mixed'] else '')
        del blockers
