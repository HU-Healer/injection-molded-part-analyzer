from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem, QHeaderView
from ima.ui.widgets import KIND, STATUS


class ObjectTree(QTreeWidget):
    body_selected = Signal(str)
    feature_selected = Signal(str, str)
    visibility_changed = Signal(str, bool)
    inclusion_changed = Signal(str, bool)

    def __init__(self):
        super().__init__()
        self.setHeaderLabels(["对象 / 范围", "显示", "分析"])
        self.setColumnWidth(0, 190)
        self.setColumnWidth(1, 44)
        self.setColumnWidth(2, 44)
        self.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.header().setSectionResizeMode(1, QHeaderView.Fixed)
        self.header().setSectionResizeMode(2, QHeaderView.Fixed)
        self.body_items = {}
        self.itemChanged.connect(self._changed)
        self.currentItemChanged.connect(self._selected)

    def set_document(self, document):
        self.blockSignals(True)
        self.clear()
        self.body_items.clear()
        if document:
            root = QTreeWidgetItem(self, [document.project.source_name])
            groups = {}
            for body in document.project.bodies:
                parent = root
                parts = body.instance_path.split(" / ")[:-1]
                prefix = []
                for name in parts:
                    prefix.append(name)
                    key = tuple(prefix)
                    if key not in groups:
                        groups[key] = QTreeWidgetItem(parent, [name])
                    parent = groups[key]
                item = QTreeWidgetItem(parent, [body.name])
                item.setData(0, Qt.UserRole, (body.id, ""))
                from ima.ui.widgets import safe_hint
                item.setToolTip(0, safe_hint(f"{KIND[body.kind]}\n{body.instance_path}\n{body.id}"))
                item.setCheckState(1, Qt.Checked if body.visible else Qt.Unchecked)
                item.setCheckState(2, Qt.Checked if body.included else Qt.Unchecked)
                self.body_items[body.id] = item
                for index, feature in enumerate(body.features, 1):
                    child = QTreeWidgetItem(item, [f"{index}  {KIND.get(feature.kind, feature.kind)}"])
                    child.setData(0, Qt.UserRole, (body.id, feature.id))
                    child.setToolTip(0, safe_hint(f"{STATUS.get(feature.state, feature.state)}\n{feature.evidence}"))
            self.expandAll()
            for item in self.body_items.values():
                item.setExpanded(False)
        self.blockSignals(False)

    def select_body(self, body_id):
        self.blockSignals(True)
        if body_id in self.body_items:
            self.setCurrentItem(self.body_items[body_id])
        self.blockSignals(False)

    def _changed(self, item, column):
        data = item.data(0, Qt.UserRole)
        if not data or data[1]:
            return
        if column == 1:
            self.visibility_changed.emit(data[0], item.checkState(1) == Qt.Checked)
        elif column == 2:
            self.inclusion_changed.emit(data[0], item.checkState(2) == Qt.Checked)

    def _selected(self, item, previous):
        if item is None:
            return
        data = item.data(0, Qt.UserRole)
        if data:
            if data[1]:
                self.feature_selected.emit(*data)
            else:
                self.body_selected.emit(data[0])
