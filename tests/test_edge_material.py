import pytest
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.gp import gp_Pnt, gp_Ax2, gp_Circ
from ima.cad.topology import BodyGeometry
from ima.ui.pull_direction import straight_edge


def test_oblique_edge_and_arc():
    edge = BRepBuilderAPI_MakeEdge(gp_Pnt(1,2,3),gp_Pnt(3,5,9)).Edge()
    direction, anchor, _ = straight_edge(BodyGeometry(edge, []), 1)
    assert direction == pytest.approx([2/7,3/7,6/7])
    assert anchor == pytest.approx([2,3.5,6])
    arc = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(), 4), 0., 1.).Edge()
    with pytest.raises(ValueError, match='直边'):
        straight_edge(BodyGeometry(arc, []), 1)


def test_private_material_roundtrip(qt_app, tmp_path):
    from PySide6.QtCore import QSettings
    from ima.ui.panels.material_panel import MaterialLibrary
    settings = QSettings(str(tmp_path/'materials.ini'), QSettings.IniFormat)
    dialog = MaterialLibrary(None, {}, settings)
    dialog.add.click()
    dialog.editor.family.setCurrentText('ABS')
    dialog.editor.fields['grade'].setText('Example-X')
    dialog.editor.fields['density_g_cm3'].setText('1.1')
    dialog.commit()
    assert not dialog.result() and '密度来源' in dialog.error.text()
    dialog.editor.fields['density_source'].setText('example')
    dialog.commit()
    assert dialog.result()
    library = MaterialLibrary(None, {}, settings)
    library.search.setText('example-x')
    library.commit()
    assert library.material == dialog.material
    assert library.material['density_g_cm3'] == 1.1


def test_direction_panel_reverses_and_saves(qt_app, tmp_path):
    from ima.ui.main_window import MainWindow
    from ima.application.service import ApplicationService
    from ima.cad.selection import GeometryPick
    from tests.cad_fixtures import plate, write_step
    doc = ApplicationService().import_step(write_step(plate(), tmp_path/'test.step'))
    w = MainWindow(automated=True)
    w.set_document(doc)
    w.set_step(2)
    w.panel_widgets[2].choose.click()
    r = w.review
    assert r.picking_edge and w.viewport.selection_mode == 'edge'
    w.viewport.geometry_selected.emit(GeometryPick(w.current_body_id, 'edge', 1))
    assert not r.picking_edge and w.viewport.selection_mode == 'face'
    axis = r.axis.currentData()
    r.flip.click()
    assert r.axis.currentData() == [-x for x in axis]
    assert not w.current_body.settings.draft_confirmed
    r.save_axis.click()
    assert w.current_body.settings.draft_axis == [-x for x in axis]
    assert w.current_body.settings.draft_confirmed
    r.reset()
    w.draft_button.click()
    assert r.axis.currentData() == [-x for x in axis]
    w.close()


def test_feature_precision_and_edit(qt_app):
    from ima.ui.panels.feature_dimensions import DimensionEditor
    editor = DimensionEditor()
    values = dict(outer_diameter_mm=6.0000000000564, inner_diameter_mm=2.50000000005226,
                  height_mm=12.900000000003, wall_mm=1.756789, coaxial_same_section=True)
    editor.set_values('boss', values)
    assert [f.text() for f in editor.fields.values()] == ['6', '2.5', '12.9', '1.7568']
    assert editor.read_values() == values
    editor.fields['height_mm'].setText('13.25')
    assert editor.read_values() == dict(values, height_mm=13.25)
