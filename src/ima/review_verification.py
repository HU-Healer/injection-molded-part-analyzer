"""Window-level verification on a local housing, no model included."""
import json
import time
from PySide6.QtCore import Qt, QTimer, QPoint
from PySide6.QtTest import QTest


def verify_review(w, app, source, folder):
    folder.mkdir(parents=True, exist_ok=True)
    result = {}
    r = w.review
    start = 0

    def finish(error=None):
        result.update(status='failed' if error else 'passed', error=str(error or ''))
        (folder/'review.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
        app.exit(int(bool(error)))

    def click(item):
        if not item.isEnabled() or not item.isVisible():
            raise RuntimeError('不可点击 ' + item.text())
        QTest.mouseClick(item, Qt.LeftButton)

    def capture(name):
        QTest.qWait(450)
        if not w.screen().grabWindow(int(w.winId())).save(str(folder/(name+'.png'))):
            raise RuntimeError('无法保存截图')

    def pick():
        v = w.viewport
        for x in (.5,.45,.55,.4,.6):
            point = QPoint(round(v.width()*x), v.height()//2)
            QTest.mouseMove(v, point)
            QTest.qWait(60)
            QTest.mouseClick(v, Qt.LeftButton, pos=point)
            if (r.mode == 'review' and r.faces) or (r.mode == 'draft' and r.info.text().startswith('面 ')):
                return
        raise RuntimeError('无法拾取模型面')

    def select_edge():
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        from ima.cad.selection import subshapes
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.GeomAbs import GeomAbs_Line
        v = w.viewport
        options = []
        for edge in subshapes(w.document.geometries[w.current_body_id], 'edge'):
            c = BRepAdaptor_Curve(edge)
            if c.GetType() == GeomAbs_Line and abs(c.Line().Direction().Y()) > .99:
                midpoint = c.Value((c.LastParameter()+c.FirstParameter())/2).Coord()
                options.append((c.LastParameter()-c.FirstParameter(), midpoint))
        for _, point in sorted(options, reverse=True):
            pos = QPoint(*(round(i/v.devicePixelRatioF()) for i in v.view.Convert(*point)))
            app.sendEvent(v, QMouseEvent(QEvent.MouseMove, pos, v.mapToGlobal(pos), Qt.NoButton, Qt.NoButton, Qt.NoModifier))
            if v.hover_edge is None:
                continue
            capture('hover')
            QTest.mouseClick(v, Qt.LeftButton, pos=pos)
            if r.edge is not None:
                return
        raise RuntimeError('直边拾取失败')

    def check():
        nonlocal start
        try:
            if r.mode == 'review':
                b = w.current_body
                result['counts'] = {k:sum(f.kind == k for f in b.features) for k in ('rib','boss')}
                assert all(result['counts'].values())
                w.viewport.standard_view((.42,1.,.33))
                w.feature_overlay.display('boss')
                capture('boss')
                w.viewport.standard_view((-.48, 1., .39))
                w.viewport.view.SetZoom(1.17)
                w.viewport.view.Redraw()
                capture('boss_inside')
                section = w.viewport.scene
                saved_scene = section.snapshot()
                section.configure_section(enabled=True, normal=(0, 1, 0), fraction=.68,
                                          reversed=True, show_plane=False, show_gizmo=False)
                capture('section')
                section.configure_section(normal=(0, 0, 1), fraction=.5)
                capture('section-side')
                section.restore(saved_scene)
                w.viewport.standard_view((.42, -1., .33))
                capture('boss_outside')
                w.viewport.standard_view((.42, 1., .33))
                r.focus_item(1)
                capture('review')
                r.reset()
                w.workspace_combo.setCurrentIndex(1)
                w.set_step(3)
                w.panel_widgets[3].select_feature(b.features[1].id)
                capture('feature')
                w.panel_widgets[3].select_feature(next(item.id for item in b.features if item.kind == 'rib'))
                capture('feature-rib')
                w.set_step(1)
                capture('conditions')
                if not w.panel_widgets[1].conditions.isChecked():
                    click(w.panel_widgets[1].conditions)
                capture('conditions-expanded')
                from PySide6.QtWidgets import QApplication
                def library():
                    dialog = QApplication.activeModalWidget()
                    dialog.grab().save(str(folder/'materials.png'))
                    click(dialog.add)
                    dialog.grab().save(str(folder/'add.png'))
                    dialog.reject()
                QTimer.singleShot(400, library)
                click(w.panel_widgets[1].choose)
                w.set_step(2)
                capture('direction')
                click(w.panel_widgets[2].choose)
                assert r.picking_edge
                r.reset()
                w.workspace_combo.setCurrentIndex(0)
                click(w.review_button)
                click(r.next)
                assert b.features[0].state == 'candidate'
                click(r.types['lip'])
                assert b.features[1].kind == 'lip' and not b.features[1].dimensions
                click(r.manual)
                pick()
                click(r.types['groove'])
                assert b.features[-1].kind == 'groove' and b.features[-1].state == 'confirmed'
                from ima.storage.project import save_project
                path = save_project(w.document.project, folder/'test.ima-project')
                restored = w.service.open_project(path, folder/'restore')
                assert b.features == restored.project.bodies[0].features
                result['roundtrip'] = True
                click(w.draft_button)
                click(r.edge_button)
                QTest.qWait(350)
                select_edge()
                result['edge'] = r.axis.currentData()
                capture('edge')
                click(r.flip)
                result['reversed'] = r.axis.currentData()
                assert result['reversed'] == [-v for v in result['edge']]
                capture('reverse')
                click(r.save_axis)
                assert b.settings.draft_axis == result['reversed'] and b.settings.draft_confirmed
                start = time.perf_counter()
                click(r.run)
            else:
                result['groups'] = {k:len(v) for k,v in r.report.groups.items()}
                assert sum(result['groups'].values()) == w.current_body.face_count
                capture('draft')
                from PySide6.QtWidgets import QToolTip
                from PySide6.QtGui import QEnterEvent
                from ima.ui.review_tools import DRAFT_HELP
                for key, item in r.legend.items():
                    pos = item.rect().center()
                    app.sendEvent(item, QEnterEvent(pos, item.mapTo(w,pos), item.mapToGlobal(pos)))
                    assert r.details.text() == DRAFT_HELP[key] and DRAFT_HELP[key] in item.toolTip()
                    capture('tooltip-' + key)
                result['tips_checked'] = len(r.legend)
                QToolTip.hideText()
                pick()
                result['picked'] = r.info.text()
                click(r.legend['zero'])
                capture('zero')
                r.limit.setValue(2.)
                assert r.report is None and len(w.viewport.overlays) == 3
                finish()
        except Exception:
            import traceback
            finish(traceback.format_exc())

    def measure():
        import os
        if os.getenv('IMA_SECTION_QA'):
            try:
                from ima.section_verification import verify_sections
                verify_sections(w, capture, result)
                finish()
            except Exception:
                import traceback
                finish(traceback.format_exc())
            return
        nonlocal start
        try:
            from OCP.BRep import BRep_Tool
            from OCP.TopAbs import TopAbs_VERTEX
            from ima.cad.selection import subshapes
            from PySide6.QtCore import QEvent
            from PySide6.QtGui import QMouseEvent
            tools, v = w.view_tools, w.viewport
            panel = tools.overlay
            v.standard_view((.42,1.,.33))
            click(panel.buttons['measure'])
            QTest.qWait(300)
            assert tools.workflow.tool == 'smart_distance'
            click(panel.measure_nav.tool_buttons['smart_distance'])
            assert tools.workflow.tool == 'smart_distance' and v.selection_mode == 'auto'
            def blank():
                QTest.mouseClick(v, Qt.LeftButton, pos=QPoint(40, v.height()-70))
                QTest.qWait(160)
                assert not tools.pending and not tools.annotations.labels and v.tool_selection

            v.standard_view((0,1,.22))
            QTest.qWait(250)
            def pick_at(x, y):
                pos = QPoint(round(v.width()*x), round(v.height()*y))
                QTest.mouseClick(v, Qt.LeftButton, pos=pos)
                QTest.qWait(120)
            pick_at(.446,.294)
            result['slot'] = [m.label for m in tools.workflow.single]
            assert '半径' in result['slot'] and '直径' in result['slot']
            capture('radius')
            blank()
            v.view.SetScale(v.view.Scale() * 2)
            v.view.Redraw()
            QTest.qWait(200)
            pick_at(.539,.059)
            pick_at(.610,.140)
            for _ in range(250):
                if tools.workflow.preview:
                    break
                QTest.qWait(100)
            assert tools.workflow.preview
            result['pair'] = tools.workflow.preview[0].value
            capture('pair')
            active = next(iter(tools.annotations.labels.values()))
            leader = active.leader
            pos = v.rect().center()
            QTest.mousePress(v, Qt.RightButton, pos=pos)
            origin = v.view.Convert(*active.anchor)
            errors = []
            for offset in range(10, 161, 10):
                QTest.mouseMove(v, pos + QPoint(offset, offset))
                corner = active.geometry().center() * v.devicePixelRatioF()
                errors.append((QPoint(*v.view.Convert(*active.last)) - corner).manhattanLength())
                assert active.leader is leader and leader is not None
            QTest.mouseRelease(v, Qt.RightButton, pos=pos + QPoint(160, 160))
            result['pixel_error'] = errors
            result['pan_px'] = (QPoint(*origin)-QPoint(*v.view.Convert(*active.anchor))).manhattanLength()
            assert result['pan_px'] > 100 and max(errors) <= 2
            capture('pan')
            blank()
            v.standard_view((.42,1.,.33))
            QTest.qWait(200)
            for vertex in subshapes(w.document.geometries[w.current_body_id], 'vertex'):
                xyz = BRep_Tool.Pnt_s(vertex).Coord()
                pos = QPoint(*(round(a/v.devicePixelRatioF()) for a in v.view.Convert(*xyz)))
                app.sendEvent(v, QMouseEvent(QEvent.MouseMove,pos,v.mapToGlobal(pos),Qt.NoButton,Qt.NoButton,Qt.NoModifier))
                if v.hover_edge and v.hover_edge.Shape().ShapeType() == TopAbs_VERTEX:
                    result['vertex'] = [pos.x(), pos.y()]
                    capture('vertex')
                    break
            assert 'vertex' in result
            for x in (.36,.64,.42,.56,.5):
                pos = QPoint(round(v.width()*x), v.height()//2)
                app.sendEvent(v, QMouseEvent(QEvent.MouseMove,pos,v.mapToGlobal(pos),Qt.NoButton,Qt.NoButton,Qt.NoModifier))
                QTest.mouseClick(v, Qt.LeftButton, pos=pos)
                if len(tools.workflow.pending)==2:
                    break
            for _ in range(250):
                if tools.workflow.preview:
                    break
                QTest.qWait(100)
            assert tools.workflow.preview, panel.instruction.text()
            label = next(iter(tools.annotations.labels.values()))
            result['measure'] = label.text()
            capture('smart')
            blank()
            capture('cleared')
            for x in (.36,.64):
                QTest.mouseClick(v, Qt.LeftButton, pos=QPoint(round(v.width()*x),v.height()//2))
            for _ in range(250):
                if tools.workflow.preview:
                    break
                QTest.qWait(100)
            assert tools.workflow.preview
            label = next(iter(tools.annotations.labels.values()))
            result['options'] = [panel.candidate_combo.itemText(i) for i in range(panel.candidate_combo.count())]
            for i, choice in enumerate(tools.workflow.choices):
                if choice.tool == 'maximum_distance':
                    panel.candidate_combo.setCurrentIndex(i)
                    assert tools.workflow.selected_choice == choice
                    capture('maximum')
                    panel.candidate_combo.setCurrentIndex(0)
                    label = next(iter(tools.annotations.labels.values()))
                    break
            before = label.pos()
            pt = label.rect().center()
            QTest.mousePress(label,Qt.LeftButton,pos=pt)
            QTest.mouseRelease(label,Qt.LeftButton,pos=pt+QPoint(0,180))
            assert label.pos() != before
            after = label.pos()
            click(panel.confirm_measure_button)
            capture('drag')
            assert next(iter(tools.annotations.labels.values())).pos() == after
            click(panel.clear_measure_button)
            assert not tools.measurements and not tools.annotations.labels
            tools.close_panel()
            v.standard_view()
            click(panel.buttons['bbox'])
            QTest.qWait(500)
            capture('dimensions')
            assert panel.bbox_text.values
            tick = time.perf_counter()
            panel.bbox_scope.setCurrentIndex(1)
            app.processEvents()
            result['scope_ms'] = round(1000*(time.perf_counter()-tick),1)
            panel.bbox_scope.setCurrentIndex(0)
            click(panel.buttons['bbox'])
            start = time.perf_counter()
            def progress_shot():
                bar = w.import_progress.bar
                if bar.isVisible() and bar.value() >= 32:
                    w.screen().grabWindow(int(w.winId())).save(str(folder/'progress.png'))
                elif w.runner.busy:
                    QTimer.singleShot(250, progress_shot)
            tick = time.perf_counter()
            click(w.analyze_button)
            result['check_click_ms'] = round(1000*(time.perf_counter()-tick), 1)
            assert w.import_progress.bar.isVisible()
            QTimer.singleShot(250, progress_shot)
        except Exception:
            import traceback
            finish(traceback.format_exc())

    def launch():
        nonlocal start
        start = time.perf_counter()
        click(w.review_button)
        if r.mode == 'review':
            QTimer.singleShot(500, check)

    def analyzed():
        try:
            QTest.qWait(400)
            capture('summary')
            result['page_ms'] = []
            for i in (0, 1, 2, 3, 5):
                tick = time.perf_counter()
                click(w.step_buttons[i])
                app.processEvents()
                result['page_ms'].append(round(1000*(time.perf_counter()-tick),1))
            click(w.step_buttons[0])
            capture('model-overview')
            click(w.step_buttons[5])
            assert w.current_body.thickness and w.panels.currentIndex()==5
            browser = w.panel_widgets[5].details
            def follow(prefix):
                for y in range(4, browser.viewport().height(), 4):
                    point = QPoint(48, y)
                    if browser.anchorAt(point).startswith(prefix):
                        QTest.mouseClick(browser.viewport(), Qt.LeftButton, pos=point)
                        QTest.qWait(200)
                        return
                raise RuntimeError(prefix)
            follow('group:1')
            capture('group')
            follow('part:')
            capture('location')
            follow('summary')
            w.viewport.standard_view((-.3,1.,.32))
            w.feature_overlay.display('rib')
            capture('ribs')
            result['ribs'] = sum(f.kind=='rib' for f in w.current_body.features)
            launch()
        except Exception:
            import traceback
            finish(traceback.format_exc())

    def ready(doc):
        result[(r.mode or 'structure')+'_s'] = round(time.perf_counter()-start, 2)
        if r.mode is None:
            result['timings'] = dict(w.document.timings)
            (folder/'checked.json').write_text(json.dumps(w.document.project.to_dict(), sort_keys=True))
        QTimer.singleShot(700, analyzed if r.mode is None else check)

    w.importer.failed.connect(finish)
    w.runner.failed.connect(finish)
    w.import_finished.connect(lambda doc: QTimer.singleShot(900, measure))
    w.runner.succeeded.connect(ready)
    QTimer.singleShot(300000, lambda: finish('timeout'))
    QTimer.singleShot(200, lambda: w.load_path(source))
