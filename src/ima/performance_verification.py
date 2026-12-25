"""Explicit local native performance QA shared by source and frozen programs.

The output can contain source identities and native references. Keep results
for user models local. Identity-audit time is separate from interaction phases.
"""
from collections import defaultdict, deque
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import time

from PySide6.QtCore import QPoint, QPointF, QTimer, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from ima import __version__
from ima.viewer_verification import (ViewerVerification, _ViewerChecks, _click, _combo,
    _drag, _require, prepare_verification_window)


def _digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block := stream.read(1024 * 1024):
            result.update(block)
    return result.hexdigest()


def distribution(values):
    ordered = sorted(values)
    return {'count': len(ordered), 'max_ms': max(ordered, default=0),
            'p95_ms': ordered[min(len(ordered) - 1, int(len(ordered) * .95))] if ordered else 0}


def _samples(document):
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_Circle, GeomAbs_Line
    from ima.cad.selection import subshapes
    from ima.cad.topology import bounds
    from ima.import_verification import _interior_points
    body = max(document.project.bodies, key=lambda item: len(document.geometries[item.id].faces))
    ordered = sorted(document.geometries[body.id].faces,
                     key=lambda face: BRepAdaptor_Surface(face).GetType() != GeomAbs_Plane)
    targets, planes, circles, lines = [], [], [], []
    circle_frames = {}
    for face in ordered:
        sample = next(iter(_interior_points(face)), None)
        if sample is not None:
            point, normal = sample
            targets.append((body.id, 'face', point.Coord(), normal.Coord()))
        if len(targets) == 2:
            break
    for item in document.project.bodies:
        geometry = document.geometries[item.id]
        if not planes:
            for face in geometry.faces:
                if BRepAdaptor_Surface(face).GetType() == GeomAbs_Plane:
                    sample = next(iter(_interior_points(face)), None)
                    if sample is not None:
                        point, normal = sample
                        planes.append((item.id, 'face', point.Coord(), normal.Coord()))
                        break
        for edge in subshapes(geometry, 'edge'):
            curve = BRepAdaptor_Curve(edge)
            if curve.GetType() not in (GeomAbs_Circle, GeomAbs_Line):
                continue
            first, last = curve.FirstParameter(), curve.LastParameter()
            if not all(math.isfinite(value) and abs(value) < 1e20 for value in (first, last)):
                continue
            point = curve.Value(first + .37 * (last - first)).Coord()
            if curve.GetType() == GeomAbs_Circle and len(circles) < 2:
                circles.append((item.id, 'edge', point, curve.Circle().Axis().Direction().Coord()))
                circle_frames[item.id, point] = bounds(edge)
            elif curve.GetType() == GeomAbs_Line and not lines:
                lines.append((item.id, 'edge', point, (1., -1., 1.)))
    _require(len(targets) == 2, 'Performance QA needs two regular native face samples')
    points = [(item[0], 'point', item[2], item[3]) for item in targets]
    cases = [('point_distance', points), ('point_face', [points[0], targets[1]]),
             ('face_face', targets), ('smart_distance', targets)]
    skipped = []
    for tool, available, pair in (
        ('axis_point', bool(circles), (circles + points)[:1] + points[:1]),
        ('axis_face', bool(circles and planes), circles[:1] + planes[:1]),
        ('axis_line', bool(circles and lines), circles[:1] + lines[:1]),
        ('smart_axis_axis', len(circles) == 2, circles[:2]),
    ):
        if available:
            cases.append((tool, pair))
        else:
            skipped.append({'tool': tool, 'reason': 'No suitable native circular/linear/planar sample; not verified'})
    return cases, skipped, circle_frames


class PerformanceVerification(ViewerVerification):
    def __init__(self, window, app, source, directory):
        super().__init__(window, app, directory)
        self.source = Path(source).resolve()
        self.state = {'status': 'running', 'version': __version__, 'private_local_only': True,
                      'protocol': 'native-cold-session-repeat-and-confirmed-measurement-1',
                      'imports': [], 'operations': [], 'native_mouse_release': [],
                      'queued_callbacks': [], 'queued_rotation_zoom': []}
        self.phase = 'audit'
        self.last_tick = time.perf_counter()
        self.gaps = defaultdict(list)
        self.steps = deque()
        self.checks = None
        self.heartbeat = QTimer(self)
        self.heartbeat.setInterval(20)
        self.heartbeat.timeout.connect(self._beat)
        self.timeout.timeout.disconnect()
        self.timeout.timeout.connect(lambda: self.fail('Native performance verification timed out'))
        self.original_release = None

    def _phase(self, name):
        self.phase = name
        self.last_tick = time.perf_counter()
        self.state['stage'] = name

    def _beat(self):
        now = time.perf_counter()
        self.gaps[self.phase].append((now - self.last_tick) * 1000)
        self.last_tick = now

    def start(self):
        self.window.import_finished.connect(self._imported)
        self.window.importer.failed.connect(self.fail)
        self.timeout.start(600000)
        self.heartbeat.start()
        QTimer.singleShot(200, lambda: self._run('audit_source', self._begin))

    def _begin(self):
        self.state['source_sha256'] = _digest(self.source)
        self._load_source()

    def _load_source(self):
        self._phase('cold_import' if not self.state['imports'] else 'session_repeat_import')
        self.window.load_path(self.source)

    def _imported(self, document):
        if self._finishing:
            return
        self._run('accepting_import', lambda: self._accept(document))

    def _accept(self, document):
        _require(document.project.source_sha256 == self.state['source_sha256'], 'Source identity differs')
        row = {'kind': 'cold' if not self.state['imports'] else 'session_repeat',
               'timings': dict(self.window.import_metrics)}
        self.state['imports'].append(row)
        self._phase('settled')
        if len(self.state['imports']) == 1:
            QTimer.singleShot(1100, lambda: self._run('starting_repeat', self._load_source))
        else:
            _require(row['timings'].get('cache_reuse_hit') == 1, 'Session repeat did not reuse accepted preparation')
            QTimer.singleShot(1100, lambda: self._run('auditing_geometry', self._prepare_interactions))

    def _prepare_interactions(self):
        self._phase('identity_audit')
        audit = time.perf_counter()
        self.checks = _ViewerChecks(self.window)
        cases, self.state['unavailable_samples'], self.circle_frames = _samples(self.window.document)
        self.state['auto_edge_preparation'] = 'Smart two-axis samples are framed by exact native circle bounds so a subpixel arc is distinguishable from its seam vertex. Preparation is included in operation wall time; callback time is reported separately. This is not the no-pan layout acceptance protocol.'
        self.state['initial_identity_audit_s'] = time.perf_counter() - audit
        from ima.ui.viewport import CadViewport
        self.original_release = CadViewport.mouseReleaseEvent
        original = self.original_release
        def release(viewport, event):
            started = time.perf_counter()
            dragged = bool(viewport._dragged)
            try:
                return original(viewport, event)
            finally:
                self.state['native_mouse_release'].append({'phase': self.phase, 'dragged': dragged,
                                                           'milliseconds': (time.perf_counter() - started) * 1000})
        CadViewport.mouseReleaseEvent = release
        for tool, targets in cases:
            actual_tool = 'smart_distance' if tool == 'smart_axis_axis' else tool
            initial_kind = 'auto' if actual_tool == 'smart_distance' else targets[0][1]
            for repeat in range(2):
                prefix = f'{tool}_{repeat}'
                self.steps.append((prefix + '_start', lambda t=actual_tool, k=initial_kind: self.checks.start_measurement(t, k)))
                last_target = len(targets) - 1
                for index, target in enumerate(targets):
                    self.steps.append((prefix + f'_pick{index + 1}',
                        lambda t=target, queued=(tool == 'face_face' and index == last_target): self._pick(t, queued)))
                self.steps.append((prefix + '_confirm',
                    lambda candidate='axis_axis' if tool == 'smart_axis_axis' else None: self._confirm(candidate)))
        self.steps.append(('identity_audit_after', self._audit_after))
        QTimer.singleShot(0, self._next)

    def _pick(self, target, queued):
        viewport = self.window.viewport
        if viewport.selection_mode not in (target[1], 'auto'):
            _combo(self.checks.panel.selection_kind_combo, target[1])
        if queued:
            QTimer.singleShot(40, self._queued_input)
        frame = self.circle_frames.get((target[0], target[2])) if self.phase.startswith('smart_axis_axis') else None
        return self.checks.mouse_pick(*target, confirm_measurement=False, frame_bbox=frame)

    def _queued_input(self):
        if self._finishing:
            return
        viewport = self.window.viewport
        started = time.perf_counter()
        computing = self.window.view_tools.measurement.computing
        direction = viewport.view.Camera().Direction().Coord()
        scale = viewport.view.Scale()
        center = viewport.rect().center()
        _drag(viewport, center, center + QPoint(24, 16))
        event = QWheelEvent(QPointF(center), QPointF(viewport.mapToGlobal(center)), QPoint(), QPoint(0, 120),
                            Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
        QApplication.sendEvent(viewport, event)
        self.state['queued_rotation_zoom'].append({'phase': self.phase, 'while_computing': computing,
            'milliseconds': (time.perf_counter() - started) * 1000,
            'rotation_changed': viewport.view.Camera().Direction().Coord() != direction,
            'zoom_changed': viewport.view.Scale() != scale})

    def _confirm(self, candidate=None):
        flow = self.window.view_tools.workflow
        _require(bool(flow.preview), 'Exact measurement has no preview to confirm')
        if candidate is not None:
            choice = next((item for item in flow.choices if item.tool == candidate), None)
            _require(choice is not None, 'Requested exact interpretation is unavailable')
            _combo(self.checks.panel.candidate_combo, choice.key)
        self.state['operations'][-1]['native_picks'] = [asdict(pick) for pick in flow.pending]
        _click(self.checks.panel.confirm_measure_button)

    def _next(self):
        if self._finishing:
            return
        if not self.steps:
            self.state.update(status='passed', stage='complete')
            self.finish(0)
            return
        name, function = self.steps.popleft()
        self._phase(name)
        started = time.perf_counter()
        QTimer.singleShot(0, lambda: self.state['queued_callbacks'].append(
            {'phase': name, 'milliseconds': (time.perf_counter() - started) * 1000}))
        def perform():
            function()
            self.state['operations'].append({'phase': name, 'seconds': time.perf_counter() - started})
        self._run(name, perform)
        if not self._finishing:
            QTimer.singleShot(20, self._next)

    def _audit_after(self):
        self.checks.unchanged()
        _require(_digest(self.source) == self.state['source_sha256'], 'Original source file changed')
        self.state.update(source_unchanged=True, project_unchanged=True, source_faces_unchanged=True)
        self.checks.cleanup()
        self.checks = None

    def _write_result(self):
        if self._written:
            return
        self._written = True
        self.heartbeat.stop()
        if self.original_release is not None:
            from ima.ui.viewport import CadViewport
            CadViewport.mouseReleaseEvent = self.original_release
        self.state['heartbeat_20ms'] = {key: distribution(value) for key, value in self.gaps.items()}
        self.state['elapsed_s'] = time.perf_counter() - self.started
        self.state['workers_released_before_exit'] = not (self.window.importer.busy or self.window.runner.busy)
        self.window.dirty = False
        self.window.close()
        compute = self.window.view_tools.measurement.compute
        self.state['measurement_process_released'] = compute is None or compute.process is None
        (self.directory / 'performance-verification.json').write_text(
            json.dumps(self.state, ensure_ascii=True, allow_nan=False, indent=2), encoding='utf-8')
        self.app.exit(self._exit_code)


def start_performance_verification(window, app, source, directory):
    prepare_verification_window(window)
    verifier = PerformanceVerification(window, app, source, directory)
    window._performance_verification = verifier
    verifier.start()
    return verifier
