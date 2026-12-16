"""Local-only full import/picking verification for source and frozen programs.

The explicit output directory may contain the user's geometry and names. It
must stay local; release evidence should use separate synthetic fixtures.
"""
import hashlib
import json
import math
from pathlib import Path
import time

from PySide6.QtCore import QTimer, Qt, QPoint
from PySide6.QtTest import QTest
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepTools import BRepTools
from OCP.TopAbs import TopAbs_IN, TopAbs_REVERSED
from OCP.gp import gp_Pnt, gp_Pnt2d, gp_Vec
from OCP.Bnd import Bnd_Box
from OCP.AIS import AIS_SelectionModesConcurrency_Multiple

from ima import __version__


def _interior_points(face):
    surface = BRepAdaptor_Surface(face)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    if not all(math.isfinite(value) for value in (u0, u1, v0, v1)):
        return
    for su, sv in ((.5, .5), (.25, .25), (.75, .75), (.25, .75), (.75, .25)):
        u, v = u0 + (u1-u0)*su, v0 + (v1-v0)*sv
        if BRepClass_FaceClassifier(face, gp_Pnt2d(u, v), 1e-7).State() != TopAbs_IN:
            continue
        point, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
        try:
            surface.D1(u, v, point, du, dv)
        except Exception:
            # A C0/singular parameter is unsuitable for a pick probe. A pass
            # still requires a real matching mouse pick on this same object.
            continue
        normal = du.Crossed(dv)
        if normal.Magnitude() < 1e-12:
            continue
        normal.Normalize()
        if face.Orientation() == TopAbs_REVERSED:
            normal.Reverse()
        yield point, normal


def _verify_picks(window):
    result = []
    document = window.document
    visible = {body.id: body.visible for body in document.project.bodies}
    original = window.current_body_id
    try:
        for body_index, body in enumerate(document.project.bodies, 1):
            for item in document.project.bodies:
                if item.id == body.id:
                    window.viewport.context.Display(window.viewport.actors[item.id], False)
                else:
                    window.viewport.context.Erase(window.viewport.actors[item.id], False)
            window.select_body(body.id)
            window.begin_pick("load")
            for item in document.project.bodies:
                if item.id != body.id:
                    window.viewport.context.SetSelectionModeActive(window.viewport.actors[item.id], -1, False,
                                                                    AIS_SelectionModesConcurrency_Multiple, True)
            selected = None
            geometry = document.geometries[body.id]
            for face_id, face in enumerate(geometry.faces, 1):
                for point, normal in _interior_points(face):
                    window.viewport.view.SetProj(*normal.Coord())
                    # These probes erase actors without editing project flags.
                    # Frame the isolated actor explicitly, rather than asking
                    # the user-facing Fit action to include all visible flags.
                    box = Bnd_Box()
                    box.Update(*body.bbox)
                    window.viewport.view.FitAll(box, .2, False)
                    window.viewport.view.ZFitAll()
                    x, y = window.viewport.view.Convert(*point.Coord())
                    ratio = window.viewport.devicePixelRatioF()
                    target = round(window.viewport.width() * .5 * ratio), round(window.viewport.height() * .47 * ratio)
                    window.viewport.view.Pan(target[0] - x, y - target[1])
                    window.viewport.view.Redraw()
                    x, y = window.viewport.view.Convert(*point.Coord())
                    position = QPoint(round(x/ratio), round(y/ratio))
                    if window.viewport.childAt(position) is not None:
                        continue
                    window.picked_faces.clear()
                    window.viewport.context.ClearSelected(False)
                    QTest.mouseClick(window.viewport, Qt.LeftButton, pos=position)
                    if window.picked_faces == [face_id]:
                        selected = face_id
                        break
                if selected is not None:
                    break
            window.end_pick()
            if selected is None:
                raise RuntimeError(f"对象{body_index}未通过真实鼠标选面一致性验证")
            result.append({"object": body_index, "kind": body.kind, "face_id": selected, "native_mouse_pick": True})
    finally:
        window.end_pick()
        for body_id, shown in visible.items():
            method = window.viewport.context.Display if shown else window.viewport.context.Erase
            method(window.viewport.actors[body_id], False)
        window.select_body(original)
        window.viewport.standard_view()
    return result


def start_import_verification(window, app, source, directory):
    source, directory = Path(source).resolve(), Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    started, last, gaps = [0.0], [0.0], []
    state = {"status": "running", "version": __version__, "local_private_input": True}
    timer = QTimer(window)
    timer.setInterval(20)
    def beat():
        now = time.perf_counter()
        gaps.append((now-last[0])*1000)
        last[0] = now
    timer.timeout.connect(beat)

    def write_result(code):
        state["elapsed_s"] = round(time.perf_counter()-started[0], 3)
        (directory/"import-verification.json").write_text(json.dumps(state, ensure_ascii=True, indent=2), encoding="utf-8")
        window.dirty = False
        app.exit(code)

    def finish(code):
        timer.stop()
        if window.importer.busy or window.runner.busy:
            def released(busy):
                if not busy and not window.importer.busy and not window.runner.busy:
                    window.task_busy_changed.disconnect(released)
                    write_result(code)
            window.task_busy_changed.connect(released)
            window.cancel_active_task()
        else:
            write_result(code)

    def failed(message):
        state.update(status="failed", error=str(message), last_percent=window.import_progress.bar.value(), panel_state=window.import_progress.property("state"), panel_title=window.import_progress.title.text(), controls_ready=window.import_button.isEnabled())
        window.import_progress.grab().save(str(directory/"private-progress-failed.png"))
        finish(1)

    def imported(document):
        timer.stop()
        if document.preview_only:
            state["preview_timings_s"] = dict(window.import_metrics)
            def record_preview():
                try:
                    if (document.draft_candidates or any(b.face_fingerprints or b.thickness or b.features
                                                         for b in document.project.bodies)):
                        raise RuntimeError("预览时提前执行了工程计算")
                    def capture(label):
                        frame = window.screen().grabWindow(int(window.winId()))
                        if not frame.save(str(directory / f"private-{label}.png")):
                            raise RuntimeError("无法保存窗口截图")
                    capture("preview")
                    viewport = window.viewport
                    center = viewport.rect().center()
                    before = viewport.view.Proj()
                    QTest.mousePress(viewport, Qt.LeftButton, pos=center)
                    for index in range(1, 9):
                        QTest.mouseMove(viewport, center + QPoint(15*index, 12*index), delay=20)
                    QTest.mouseRelease(viewport, Qt.LeftButton, pos=center + QPoint(120, 96))
                    QTest.qWait(200)
                    if before == viewport.view.Proj():
                        raise RuntimeError("拖动未改变模型视角")
                    capture("rotate")
                    panel = window.view_tools.overlay
                    for key in ("iso", "fit", "section"):
                        QTest.mouseClick(panel.buttons[key], Qt.LeftButton)
                        QTest.qWait(150)
                    if not viewport.scene.section.enabled:
                        raise RuntimeError("剖切未开启")
                    capture("section")
                    QTest.mouseClick(panel.section_exit, Qt.LeftButton)
                    if viewport.scene.section.enabled:
                        raise RuntimeError("剖切未退出")
                    state["preview_interactions"] = ["rotate", "fit", "section", "exit_section"]
                    window._prepare_engineering(lambda: imported(window.document))
                except Exception as error:
                    failed(error)
            QTimer.singleShot(1600, record_preview)
            return
        try:
            if window.import_progress.bar.value() != 100 or not window.import_button.isEnabled() or window.import_progress.property("state") != "succeeded":
                raise RuntimeError("100%时模型/控件状态未就绪")
            if any(body.id not in window.object_tree.body_items for body in document.project.bodies):
                raise RuntimeError("对象树未包含全部独立对象")
            input_hash = hashlib.sha256(source.read_bytes()).hexdigest()
            if input_hash != document.project.source_sha256:
                raise RuntimeError("导入后源文件哈希不一致")
            selections = _verify_picks(window)
            from ima.viewer_verification import verify_existing_viewer
            state['viewer_checks'] = verify_existing_viewer(window)
            window.import_progress.grab().save(str(directory/"private-progress-ready.png"))
            if not window.viewport.dump(directory/"private-model.png"):
                raise RuntimeError("原生模型渲染输出失败")
            from ima.storage.project import save_project
            project = save_project(document.project, directory/"private-restored.ima-project")
            restored = window.service.open_project(project, directory/"private-source-cache")
            if restored.project.to_dict() | {"source_path": ""} != document.project.to_dict() | {"source_path": ""}:
                raise RuntimeError("同一输入的面引用/设置保存恢复不一致")
            values = sorted(gaps)
            state.update(status="passed", input_sha256=input_hash, objects=len(document.project.bodies), solids=sum(body.kind == "solid" for body in document.project.bodies), surfaces=sum(body.kind != "solid" for body in document.project.bodies), faces=sum(body.face_count for body in document.project.bodies), selections=selections, import_timings_s=window.import_metrics, import_heartbeat_ms={"ticks":len(gaps), "max":round(max(gaps),3), "p95":round(values[min(len(values)-1,int(.95*len(values)))],3)})
            finish(0)
        except Exception as error:
            failed(error)

    def begin():
        started[0] = last[0] = time.perf_counter()
        timer.start()
        window.load_path(source)

    window.import_finished.connect(imported)
    window.importer.failed.connect(failed)
    QTimer.singleShot(200, begin)
    QTimer.singleShot(300000, lambda: failed("本机导入验证超时") if state["status"] == "running" else None)
