"""Local-only end-to-end analysis test for a STEP with ribs and bosses."""
import json
from pathlib import Path
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest


def verify_analysis(window, app, source, directory):
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    result = {}

    def finish(error=None):
        result.update(status='failed' if error else 'passed', error=str(error or ''))
        (folder/'analysis.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
        app.exit(int(bool(error)))

    def capture(name):
        QTest.qWait(320)
        screen = window.screen().grabWindow(int(window.winId()))
        if not screen.save(str(folder/(name + '.png'))):
            raise RuntimeError('无法保存本机窗口截图')
        if name in ('all', 'rib', 'boss', 'off'):
            # Sample the CAD viewport only, excluding toolbar swatches and cube.
            v = window.viewport
            origin = v.mapTo(window, v.rect().topLeft())
            image = screen.toImage()
            scale = screen.devicePixelRatio()
            blue = orange = 0
            for y in range(30, v.height()-40, 4):
                for x in range(50, v.width()-130, 4):
                    px = image.pixelColor(round((origin.x()+x)*scale), round((origin.y()+y)*scale))
                    blue += px.blue() - px.red() > 65
                    orange += px.red() - px.blue() > 85
            result.setdefault('color_samples', {})[name] = [blue, orange]
            if (blue > 50) != (name in ('all','rib')) or (orange > 50) != (name in ('all','boss')):
                raise RuntimeError(f"模型高亮颜色检查失败 {name} / {blue} / {orange}")

    def check():
        try:
            body = window.current_body
            result.update(timings=window.document.timings, counts={kind: sum(f.kind == kind for f in body.features)
                          for kind in ('rib', 'boss')}, thickness={k:v for k,v in body.thickness.items() if k != 'samples'},
                          faces=[(f.kind, f.face_ids) for f in body.features])
            if not all(result['counts'].values()) or body.thickness.get('status') != 'sampled':
                raise RuntimeError("未完成壁厚或两类候选检测")
            panel = window.feature_overlay
            if not panel.isVisible() or not window.viewport.overlays:
                raise RuntimeError("分析后没有自动高亮")
            window.viewport.standard_view((.42, 1., .33))
            capture('analysis')
            window.workspace_combo.setCurrentIndex(0)
            QTest.qWait(300)
            window.viewport.standard_view((.42, 1., .33))
            for key in ('all', 'rib', 'boss', 'off'):
                QTest.mouseClick(panel.buttons[key], Qt.LeftButton)
                if bool(window.viewport.overlays) != (key != 'off'):
                    raise RuntimeError("候选筛选状态错误")
                capture(key)
            window.viewport.standard_view((-.48, 1., .39))
            QTest.mouseClick(panel.buttons['all'], Qt.LeftButton)
            capture('rotated')
            from ima.storage.project import save_project
            path = save_project(window.document.project, folder/'private-analysis.ima-project')
            restored = window.service.open_project(path, folder/'restore')
            if restored.project.to_dict() | {'source_path':''} != window.document.project.to_dict() | {'source_path':''}:
                raise RuntimeError("工程结果恢复不一致")
            finish()
        except Exception as exc:
            finish(exc)

    def launch():
        window.workspace_combo.setCurrentIndex(1)
        QTest.mouseClick(window.analyze_button, Qt.LeftButton)

    window.importer.failed.connect(finish)
    window.runner.failed.connect(finish)
    window.import_finished.connect(lambda doc: QTimer.singleShot(1000, launch))
    window.runner.succeeded.connect(lambda doc: QTimer.singleShot(1200, check))
    QTimer.singleShot(200, lambda: window.load_path(source))
