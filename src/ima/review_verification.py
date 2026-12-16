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

    def check():
        nonlocal start
        try:
            if r.mode == 'review':
                b = w.current_body
                result['counts'] = {k:sum(f.kind == k for f in b.features) for k in ('rib','boss')}
                assert all(result['counts'].values()) and not b.thickness
                w.viewport.standard_view((.42,1.,.33))
                capture('review')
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
                r.axis.setCurrentText('+Y')
                start = time.perf_counter()
                click(r.run)
            else:
                result['groups'] = {k:len(v) for k,v in r.report.groups.items()}
                assert sum(result['groups'].values()) == w.current_body.face_count
                capture('draft')
                pick()
                result['picked'] = r.info.text()
                click(r.legend['zero'])
                capture('zero')
                r.limit.setValue(2.)
                assert r.report is None and not w.viewport.overlays
                finish()
        except Exception:
            import traceback
            finish(traceback.format_exc())

    def launch():
        nonlocal start
        start = time.perf_counter()
        click(w.review_button)

    def ready(doc):
        result[str(r.mode)+'_s'] = round(time.perf_counter()-start, 2)
        QTimer.singleShot(700, check)

    w.importer.failed.connect(finish)
    w.runner.failed.connect(finish)
    w.import_finished.connect(lambda doc: QTimer.singleShot(900, launch))
    w.runner.succeeded.connect(ready)
    QTimer.singleShot(180000, lambda: finish('timeout'))
    QTimer.singleShot(200, lambda: w.load_path(source))
