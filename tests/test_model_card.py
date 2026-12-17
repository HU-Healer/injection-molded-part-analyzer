from PySide6.QtWidgets import QApplication
from ima.domain.models import Body
from ima.ui.panels.model_panel import ModelPanel


def test_model_card_preview_and_switch():
    app = QApplication.instance() or QApplication([])
    panel = ModelPanel()
    body = Body('one', 'sample', 'solid', bbox=[0, 0, 0, 2, 5, 10], area_mm2=None)
    panel.set_body(body)
    assert panel.dimensions.values == [2, 5, 10]
    assert '估算' in panel.size_title.text() and '检查后显示' in panel.area.text()
    panel.more.click()
    assert not panel.details.isHidden() and 'one' in panel.details.text()
    panel.set_body(Body('two', 'sheet', 'surface', area_mm2=12, included=False))
    assert panel.details.isHidden() and 'one' not in panel.details.text()
    assert '不适用' in panel.volume.text() and panel.tags[2].text() == '不检查'
    panel.set_body(None)
    assert panel.dimensions.isHidden()
    panel.close()