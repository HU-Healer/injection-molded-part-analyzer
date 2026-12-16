from ima.ui.main_window import MainWindow
from PySide6.QtCore import QMimeData, QUrl, Qt, QPointF, QPoint
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from tests.cad_fixtures import plate, write_step
from ima.application.service import ApplicationService
from ima.ui.preview_start import dropped_model


def test_main_window_starts_with_preview_and_engineering_remains_reachable(qt_app):
    window = MainWindow(automated=True)
    try:
        assert window.workspace.mode == 'preview'
        assert window.step_bar.isHidden() and window.panels.isHidden()
        assert window.object_tree_host.isHidden() and window.issue_container.isHidden()
        assert window.minimumWidth() <= 640 and window.minimumHeight() <= 340
        window.set_step(4)
        assert window.workspace.mode == 'engineering'
        assert not window.panels.isHidden() and not window.step_bar.isHidden()
        window.workspace.set_mode('preview')
        assert window.panels.isHidden() and window.document is None
    finally:
        window.close()


def test_preview_simplifies_controls_without_changing_analysis_scope(qt_app, tmp_path):
    window = MainWindow(automated=True)
    try:
        assert not window.start_page.isHidden()
        assert window.project_toolbar.isHidden() and window.viewer_toolbar_host.isHidden()
        doc = ApplicationService().import_step(write_step(plate(), tmp_path / 'sample.step'))
        window.pending_action = 'import'
        window.set_document(doc)
        assert not window.dirty and window.start_page.isHidden()
        assert not window.project_toolbar.isHidden() and not window.viewer_toolbar_host.isHidden()
        assert window.object_tree.isColumnHidden(2) and window.issues_button.isHidden()
        assert 'mm' in window.selection_label.text()
        window._picked(window.current_body_id, 1)
        assert 'mm²' in window.selection_label.text()
        window.show_all()
        assert not window.dirty
        window.workspace.set_mode('engineering')
        assert not window.object_tree.isColumnHidden(2)
        window.workspace.set_mode('preview')
        assert window.current_body.included and not window.dirty
        window._included(window.current_body_id, False)
        assert window.dirty
    finally:
        window.close()


def test_drop_one_local_step_or_project_only(qt_app, tmp_path, monkeypatch):
    window = MainWindow(automated=True)
    opened = []
    monkeypatch.setattr(window, 'load_path', opened.append)
    mime = QMimeData()
    try:
        for suffix in ('.STEP', '.stp', '.ima-project'):
            path = tmp_path / ('示例' + suffix)
            path.touch()
            mime.setUrls([QUrl.fromLocalFile(str(path))])
            enter = QDragEnterEvent(QPoint(), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            window.dragEnterEvent(enter)
            assert enter.isAccepted()
            drop = QDropEvent(QPointF(), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            window.dropEvent(drop)
            assert drop.isAccepted() and opened[-1] == path
        assert len(opened) == 3
        window.importer.busy = True
        window.dropEvent(drop)
        assert len(opened) == 3
        invalid = tmp_path / 'bad.txt'
        invalid.touch()
        for urls in ([], [QUrl('https://example.com/m.step')], mime.urls() * 2,
                     [QUrl.fromLocalFile(str(invalid))], [QUrl.fromLocalFile(str(tmp_path/'missing.step'))]):
            mime.setUrls(urls)
            assert dropped_model(mime) is None
    finally:
        window.importer.busy = False
        window.close()
