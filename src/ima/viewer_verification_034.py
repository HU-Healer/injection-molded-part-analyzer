"""Grouped measurement and auxiliary display QA shared by source and EXE.

Every pick travels through the native AIS owner and Qt mouse handler. Analytic
expectations belong only to the explicitly generated synthetic input.
"""
from dataclasses import asdict
import hashlib
import math
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from ima.viewer_verification import _ViewerChecks, _click, _close, _combo, _require, _slider


def verify_auxiliary_display(checks):
    """Dimension-agnostic checks, also safe for explicitly requested local CAD."""
    from ima.cad.topology import bounds

    viewport, panel, document = checks.viewport, checks.panel, checks.document
    checks.restore_visibility()
    body = next(body for body in document.project.bodies if body.visible)
    checks.window.select_body(body.id)
    checks.open_tool('bbox')
    _combo(panel.bbox_scope, 'current')
    if not panel.bbox_toggle.isChecked():
        _click(panel.bbox_toggle)
    expected = bounds(document.geometries[body.id].shape)
    _close(viewport.bounding_box.report()['bbox_mm'], expected, 'Current exact CAD AABB')
    _combo(panel.bbox_scope, 'all')
    all_boxes = [bounds(geometry.shape) for geometry in document.geometries.values()]
    expected = ([min(box[i] for box in all_boxes) for i in range(3)] +
                [max(box[i + 3] for box in all_boxes) for i in range(3)])
    report = viewport.bounding_box.report()
    _close(report['bbox_mm'], expected, 'Whole original assembly AABB')
    viewport.view.SetProj(-1, 1, 2)
    viewport.bounding_box.synchronize()
    _close(viewport.bounding_box.report()['bbox_mm'], expected, 'AABB after camera rotation')
    _require(report['logical_edge_count'] == 12 and all(actor.IsInfinite() for actor in viewport.bounding_box.actors),
             'Bounding helpers affect model fitting')
    _require(all(actor not in viewport.actors.values() for actor in viewport.bounding_box.actors),
             'Bounding helper entered model selection')
    _click(panel.bbox_reset)
    checks.open_tool('appearance')
    _combo(panel.appearance_scope, 'current')
    _slider(panel.transparency_slider, 65)
    if not panel.transparent_toggle.isChecked():
        _click(panel.transparent_toggle)
    actor = viewport.actors[body.id]
    _close(actor.Transparency(), .65, 'Current body transparency')
    _click(panel.transparent_toggle)
    _close(actor.Transparency(), 0, 'Transparency off')
    _slider(panel.transparency_slider, 0)
    _click(panel.transparent_toggle)
    _close(actor.Transparency(), 0, 'Transparency lower endpoint')
    _slider(panel.transparency_slider, 100)
    _close(actor.Transparency(), 1, 'Transparency upper endpoint')
    _slider(panel.transparency_slider, 65)
    _click(panel.transparent_toggle)
    _click(panel.transparent_toggle)
    _close(actor.Transparency(), .65, 'Remembered transparency after toggle')
    _click(panel.edges_toggle)
    _require(not actor.Attributes().FaceBoundaryDraw() and actor.DisplayMode() == 1,
             'CAD edges toggle changed the shaded display mode')
    _combo(checks.window.style_combo, 'source')
    _close(actor.Transparency(), .65, 'Source color style preserves transparency')
    _require(not actor.Attributes().FaceBoundaryDraw(), 'Source color style reset edge visibility')
    _combo(checks.window.style_combo, 'clear')
    _combo(panel.appearance_scope, 'all')
    _click(panel.appearance_reset)
    _require(all(item.Transparency() == 0 and item.Attributes().FaceBoundaryDraw()
                 for item in viewport.actors.values()), 'Restore appearance defaults failed')
    checks.unchanged()
    return {'current_and_all_world_aabb': True, 'camera_independent': True,
            'logical_edges': 12, 'helpers_separate': True, 'transparency_endpoints': [0, 100],
            'toggle_memory': True, 'cad_edges_independent': True, 'source_color_style': True,
            'defaults_restored': True, 'source_unchanged': True}


def _measurement(checks, tool, kind, targets, expected, *, reference=None, tolerance=1e-6):
    checks.start_measurement(tool, kind)
    if reference:
        _combo(checks.panel.reference_combo, reference)
    before = len(checks.tools.record_ids)
    picks = []
    for body_id, pick_kind, point, direction in targets:
        if checks.viewport.selection_mode not in (pick_kind, 'auto'):
            _combo(checks.panel.selection_kind_combo, pick_kind)
        picks.append(checks.mouse_pick(body_id, pick_kind, point, direction, confirm_measurement=False))
    flow = checks.tools.workflow
    _require(bool(flow.preview) and len(checks.tools.record_ids) == before,
             tool + ' bypassed the explicit preview/confirmation boundary')
    _close(flow.preview[0].value, expected, tool + ' analytic preview', tolerance=tolerance)
    _require(flow.preview[0].picks == tuple(picks), tool + ' lost native source references')
    _click(checks.panel.confirm_measure_button)
    _require(len(checks.tools.record_ids) == before + 1 and not flow.pending and not flow.preview,
             tool + ' did not commit exactly one continuous record')
    return {'tool': tool, 'reference': reference, 'value': checks.tools.measurements[-1].value,
            'expected': expected, 'native_picks': [asdict(pick) for pick in picks],
            'preview_then_confirm': True, 'continuous_ready': True}


def _appearance_pixels(checks, directory):
    checks.tools.clear_measurements()
    checks.restore_visibility()
    checks.viewport.standard_view()
    checks.open_tool('appearance')
    panel, viewport = checks.panel, checks.viewport
    _combo(panel.appearance_scope, 'all')
    _click(panel.appearance_reset)
    _slider(panel.transparency_slider, 65)
    images, receipt = {}, []
    for transparent, edges in ((False, True), (False, False), (True, False), (True, True)):
        if panel.transparent_toggle.isChecked() != transparent:
            _click(panel.transparent_toggle)
        if panel.edges_toggle.isChecked() != edges:
            _click(panel.edges_toggle)
        viewport.context.ClearDetected(False)
        viewport.context.ClearSelected(False)
        viewport.view.Redraw()
        path = directory / f'synthetic-appearance-{int(transparent)}-{int(edges)}.png'
        _require(viewport.dump(path), 'Cannot capture native appearance pixels')
        image = QImage(str(path)).convertToFormat(QImage.Format_RGB32)
        _require(not image.isNull(), 'Native appearance capture is empty')
        pixels = bytes(image.constBits())
        images[transparent, edges] = pixels
        for actor in viewport.actors.values():
            _close(actor.Transparency(), .65 if transparent else 0, 'Appearance actor transparency')
            _require(actor.Attributes().FaceBoundaryDraw() == edges, 'Appearance actor edge state')
        receipt.append({'transparent': transparent, 'edges': edges, 'image': path.name,
                        'pixel_sha256': hashlib.sha256(pixels).hexdigest()})
    differences = []
    for first, second in (((False, True), (False, False)), ((True, True), (True, False)),
                          ((False, True), (True, True)), ((False, False), (True, False))):
        count = sum(images[first][i:i+4] != images[second][i:i+4] for i in range(0, len(images[first]), 4))
        _require(count > 50, 'Appearance controls did not change actual native pixels')
        differences.append({'first': first, 'second': second, 'changed_pixels': count})
    _click(panel.appearance_reset)
    return {'four_native_combinations': receipt, 'pixel_differences': differences}


def verify_extended_viewer(window, directory):
    """Run against create_extended_input(), imported by the ordinary worker."""
    checks = _ViewerChecks(window)
    result = {'status': 'running', 'synthetic': True}
    stage = 'measurement_groups'
    try:
        document, tools, panel = checks.document, checks.tools, checks.panel
        board = next(body for body in document.project.bodies if 'BOARD' in body.name)
        cylinder = next(body for body in document.project.bodies if 'CYLINDER' in body.name)
        top = (board.id, 'face', (20., 20., 4.), (0, 0, 1))
        edge_x = (board.id, 'edge', (20., 0., 4.), (0, -1, 1))
        edge_y = (board.id, 'edge', (0., 20., 4.), (-1, 0, 1))
        # Avoid the circle's seam vertex when testing automatic edge detection.
        hole = (board.id, 'edge', (10., 13., 4.), (0, 0, 1))
        circle = (cylinder.id, 'edge', (65., 21., 18.), (0, 0, 1))
        point = (cylinder.id, 'point', (65., 15., 18.), (0, 0, 1))
        operations = []
        cases = (
            ('point_line', 'point', (point, edge_x), math.sqrt(25**2 + 15**2 + 14**2), 'finite', .3),
            ('point_line', 'point', (point, edge_x), math.sqrt(15**2 + 14**2), 'support', .3),
            ('center_distance', 'edge', (hole, circle), math.sqrt(3246), None, 1e-6),
            ('axis_face', 'edge', (hole, top), 3, 'finite', 1e-6),
            ('axis_face', 'edge', (hole, top), 0, 'support', 1e-6),
            ('line_plane_angle', 'edge', (edge_x, top), 0, None, 1e-6),
            ('line_angle', 'edge', (edge_x, edge_y), 90, None, 1e-6),
            ('face_angle', 'face', (top, (board.id, 'face', (20., 0., 2.), (0, -1, 0))), 90, None, 1e-6),
            ('length', 'edge', (hole,), 6 * math.pi, None, 1e-6),
            ('perimeter', 'face', (top,), 140, 'outer', 1e-6),
            ('perimeter', 'face', (top,), 140 + 12 * math.pi, 'all', 1e-6),
            ('smart_angle', 'auto', ((board.id, 'vertex', (40., 0., 4.), (1, -1, 1)),
                                    (board.id, 'vertex', (0., 0., 4.), (-1, -1, 1)),
                                    (board.id, 'vertex', (0., 30., 4.), (-1, 1, 1))), 90, None, 1e-6),
            ('smart_length', 'auto', (edge_x,), 40, None, 1e-6),
        )
        for tool, kind, targets, expected, reference, tolerance in cases:
            stage = tool + ':' + str(reference)
            operations.append(_measurement(checks, tool, kind, targets, expected,
                                           reference=reference, tolerance=tolerance))
        stage = 'native_wire'
        checks.start_measurement('perimeter', 'wire')
        wire = checks.mouse_pick(board.id, 'wire', edge_x[2], edge_x[3], confirm_measurement=False)
        value = tools.workflow.preview[0].value
        # A shared top/front edge belongs to two real wires. OCCT may choose
        # either owner; both are valid CAD references with independent formulas.
        _require(any(math.isclose(value, item, abs_tol=1e-6) for item in (140, 88)),
                 'Selected rectangular wire has an incorrect analytic perimeter')
        _click(panel.confirm_measure_button)
        result['wire'] = {'native_pick': asdict(wire), 'value_mm': value, 'valid_rectangle_perimeters': [140, 88]}
        stage = 'smart_candidates'
        checks.start_measurement('smart_distance', 'auto')
        checks.mouse_pick(*hole, confirm_measurement=False)
        checks.mouse_pick(*circle, confirm_measurement=False)
        choice = next(item for item in tools.workflow.choices if item.tool == 'axis_axis')
        _combo(panel.candidate_combo, choice.key)
        _close(tools.workflow.preview[0].value, math.hypot(55, 5), 'Smart two-axis distance')
        _require(len(tools.workflow.choices) > 1, 'Smart interpretation alternatives are missing')
        result['smart_candidates'] = {'count': len(tools.workflow.choices), 'explicit_choice': choice.tool,
                                      'axis_distance_mm': tools.workflow.preview[0].value}
        _click(panel.confirm_measure_button)
        stage = 'stable_record_delete'
        first, last = tools.record_ids[0], tools.record_ids[-1]
        original = list(tools.record_ids)
        if not panel.details_button.isChecked():
            _click(panel.details_button)
        _click(panel.measurement_text.delete_buttons[first])
        _require(tools.record_ids == original[1:] and last in tools.record_ids, 'List delete changed another stable record')
        tools.close_panel()
        # Position the last dimension's native anchor in the unobscured view.
        anchor = tools.annotation_controls.anchor(tools._batches[-1])
        ratio = checks.viewport.devicePixelRatioF()
        x, y = checks.viewport.view.Convert(*anchor)
        checks.viewport.view.Pan(round(checks.viewport.width() * .6 * ratio) - x,
                                 y - round(checks.viewport.height() * .5 * ratio))
        tools.annotation_controls.update_positions()
        button = tools.annotation_controls.buttons[last]
        _require(button.isVisible() and QApplication.widgetAt(button.mapToGlobal(button.rect().center())) is button,
                 'Viewport record close is not routed to its actual Qt control')
        _click(button)
        _require(last not in tools.record_ids and tools.record_ids == original[1:-1], 'Viewport delete changed another record')
        _require(not checks.window.picked_faces and checks.window.pick_mode is None, 'Record close leaked to engineering selection')
        checks.open_tool('measure')
        _click(panel.measure_nav.clear_button)
        _require(not tools.record_ids and not tools.annotations.actors, 'Grouped clear left native records')
        _click(panel.measure_nav.back_button)
        _require(panel.measure_nav.current_group is None, 'Back did not return to measurement groups')
        result['records'] = {'list_and_viewport_delete_one': True, 'stable_ids': True, 'clear_and_back': True}
        result['operations'] = operations
        stage = 'auxiliary_display'
        result['auxiliary_display'] = verify_auxiliary_display(checks)
        stage = 'appearance_pixels'
        result['appearance'] = _appearance_pixels(checks, Path(directory))
        checks.unchanged()
        result.update(status='passed', project_unchanged=True, source_faces_unchanged=True)
        return result
    except Exception as error:
        result.update(status='failed', failed_check=stage, error=str(error))
        error.viewer_checks = result
        raise
    finally:
        checks.cleanup()
