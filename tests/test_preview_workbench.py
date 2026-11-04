from ima.ui.main_window import MainWindow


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
