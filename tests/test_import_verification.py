"""Private-input QA must also work for small, widely separated components."""
from copy import deepcopy

from PySide6.QtTest import QTest

from tests.cad_fixtures import compound, plate, write_step


def test_native_import_probe_frames_each_isolated_component(qt_app, tmp_path):
    from ima.application.service import ApplicationService
    from ima.import_verification import _verify_picks
    from ima.ui.main_window import MainWindow
    source = write_step(compound([plate(), plate(x=10000), plate(y=10000),
                                  plate(x=50000, y=50000, thickness=.2)]), tmp_path / 'widely-spaced.step')
    document = ApplicationService().import_step(source)
    before = deepcopy(document.project.to_dict())
    window = MainWindow(automated=True)
    window.set_document(document)
    window.show()
    QTest.qWait(150)
    try:
        selections = _verify_picks(window)
        assert len(selections) == 4
        assert all(item['native_mouse_pick'] and item['face_id'] > 0 for item in selections)
        assert document.project.to_dict() == before
        assert all(window.viewport.context.IsDisplayed(actor) for actor in window.viewport.actors.values())
    finally:
        window.dirty = False
        window.close()
