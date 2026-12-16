"""Display-only workspace state, independent of CAD and native rendering."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMainWindow, QWidget, QComboBox, QPushButton


def workspace(qt_app):
    from ima.ui.workspace_layout import WorkspaceLayout
    host = QMainWindow()
    host.review = SimpleNamespace(mode=None)
    host.resize(1480, 940)
    for name in ('step_bar', 'object_tree_host', 'panels', 'issue_container', 'report_button', 'analyze_button'):
        setattr(host, name, QWidget(host))
    host.objects_button = QPushButton(host)
    host.objects_button.setCheckable(True)
    host.issues_button = QPushButton(host)
    host.issues_button.setCheckable(True)
    host.workspace_combo = QComboBox(host)
    for mode in ('preview', 'engineering'):
        host.workspace_combo.addItem(mode, mode)
    return host, WorkspaceLayout(host)


def test_default_preview_removes_unused_permanent_regions(qt_app):
    host, controller = workspace(qt_app)
    try:
        assert controller.mode == 'preview'
        assert all(getattr(host, name).isHidden() for name in
                   ('step_bar', 'object_tree_host', 'panels', 'issue_container', 'report_button', 'analyze_button'))
        controller.set_objects_visible(True)
        assert not host.object_tree_host.isHidden() and host.objects_button.isChecked()
        controller.set_objects_visible(False)
        assert host.object_tree_host.isHidden()
    finally:
        host.close()


def test_engineering_is_reachable_and_switching_only_changes_display(qt_app):
    host, controller = workspace(qt_app)
    marker = host.project = {'settings': {'material': 'synthetic'}, 'results': [1]}
    try:
        controller.set_mode('engineering')
        assert all(not getattr(host, name).isHidden() for name in
                   ('step_bar', 'object_tree_host', 'panels', 'report_button', 'analyze_button'))
        assert host.issue_container.isHidden()
        controller.set_issue_count(3, reveal=True)
        assert not host.issue_container.isHidden()
        controller.set_mode('preview')
        assert host.issue_container.isHidden() and host.panels.isHidden()
        assert host.project is marker and marker['results'] == [1]
        controller.set_issue_count(0, reveal=True)
        assert host.issue_container.isHidden() and not host.issues_button.isEnabled()
    finally:
        host.close()


def test_workspace_rejects_unknown_mode_without_mutation(qt_app):
    host, controller = workspace(qt_app)
    try:
        with pytest.raises(ValueError):
            controller.set_mode('invalid')
        assert controller.mode == 'preview'
    finally:
        host.close()
