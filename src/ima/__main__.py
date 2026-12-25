"""Thin application entry point; CAD and calculations live behind services."""
import argparse
from pathlib import Path


def main(argv=None):
    import multiprocessing
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(description="注塑零件分析工具")
    parser.add_argument("model", nargs="?", help="STEP 或 .ima-project 路径")
    parser.add_argument("--demo", action="store_true", help="打开明确标识的合成教学样件")
    parser.add_argument("--analyze", type=Path, help="无界面分析 STEP")
    parser.add_argument("--output", type=Path, help="无界面分析的 JSON 输出")
    parser.add_argument("--smoke-dir", type=Path, help="原生窗口/保存恢复/报告交付验证目录")
    parser.add_argument("--verify-import", type=Path, help="对明确指定的本机STEP执行完整导入/拾取验证")
    parser.add_argument("--verify-analysis", type=Path, help="在本机验证含筋位和柱位的 STEP 并保存私有截图")
    parser.add_argument("--verify-review", type=Path, help="本机验证结构确认与拔模检查")
    parser.add_argument('--verify-performance', type=Path, help='对明确指定的本机STEP计时首次/重复导入与原生测量')
    parser.add_argument("--verify-output", type=Path, help="本机导入验证输出（可能含私有模型，不上传）")
    parser.add_argument("--verify-viewer", type=Path, help="合成查看工具与应用图标验证输出目录")
    parser.add_argument("--import-worker", type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--parent-pid', type=int, help=argparse.SUPPRESS)
    parser.add_argument('--measurement-server', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--section-worker', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--bounds-worker', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    import sys
    if getattr(sys, 'frozen', False) and any((args.verify_analysis, args.verify_performance,
            args.verify_review, args.verify_import, args.verify_viewer, args.smoke_dir)):
        parser.error('发行版不包含开发验证工具，请在源码环境运行。')
    if args.verify_review and not args.verify_output:
        parser.error("--verify-review 需要 --verify-output")
    if args.verify_analysis and not args.verify_output:
        parser.error("--verify-analysis 需要 --verify-output 本地输出目录")
    if args.verify_import and not args.verify_output:
        parser.error("--verify-import 需要 --verify-output 本地输出目录")
    if args.verify_performance and not args.verify_output:
        parser.error('--verify-performance 需要 --verify-output 本地输出目录')
    if (args.import_worker or args.measurement_server) and args.parent_pid is not None:
        from ima.tasks.parent_guard import watch_parent
        if not watch_parent(args.parent_pid):
            return 2
    if args.section_worker:
        from ima.tasks.parent_guard import watch_parent
        if not args.parent_pid or not watch_parent(args.parent_pid):
            return 2
        from ima.cad.section_process import run_worker
        return run_worker(args.section_worker, args.parent_pid)
    if args.import_worker:
        from ima.import_worker import run_request
        return run_request(args.import_worker)
    if args.measurement_server:
        from ima.measurement_worker import run_server
        return run_server(args.measurement_server, args.parent_pid)
    if args.bounds_worker:
        from ima.bounds_worker import run_request
        return run_request(args.bounds_worker)
    if args.analyze:
        from ima.application.service import ApplicationService
        from ima.reports.html_report import export_json
        if not args.output:
            parser.error("--analyze 需要 --output")
        service = ApplicationService()
        doc = service.import_step(args.analyze)
        result = service.analyze(doc, [b.id for b in doc.project.bodies if b.included])
        export_json(result.project, args.output)
        return 1 if any(b.stale for b in result.project.bodies if b.included) else 0
    from PySide6.QtCore import QTimer, QStandardPaths
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from ima.ui.app_identity import configure_application
    configure_application(app)
    if not any((args.model, args.demo, args.smoke_dir, args.verify_import, args.verify_viewer,
                args.verify_performance, args.verify_analysis)):
        from ima.ui.file_home import FileHome
        def verify(window):
            from ima.review_verification import verify_review
            verify_review(window, app, args.verify_review, args.verify_output)
        home = FileHome(verify if args.verify_review else None)
        home.show()
        if args.verify_review:
            def ready():
                args.verify_output.mkdir(parents=True, exist_ok=True)
                assert home.start_page.open_step.isEnabled() and home.start_page.open_step.isVisible()
                import time
                (args.verify_output/'ready.txt').write_text(str(time.time()))
                home.grab().save(str(args.verify_output/'home.png'))
                home.load_path(args.verify_review)
            QTimer.singleShot(0, ready)
        try:
            return app.exec()
        finally:
            if home.workbench:
                home.workbench.shutdown()
    from ima.ui.main_window import MainWindow
    window = MainWindow(automated=bool(args.smoke_dir or args.verify_import or args.verify_viewer or args.verify_performance or args.verify_analysis or args.verify_review))
    window.show()
    if args.verify_review:
        from ima.review_verification import verify_review
        verify_review(window, app, args.verify_review, args.verify_output)
    elif args.verify_analysis:
        from ima.analysis_verification import verify_analysis
        verify_analysis(window, app, args.verify_analysis, args.verify_output)
    elif args.verify_viewer:
        from ima.viewer_verification import start_viewer_verification
        start_viewer_verification(window, app, args.verify_viewer)
    elif args.verify_performance:
        from ima.performance_verification import start_performance_verification
        start_performance_verification(window, app, args.verify_performance, args.verify_output)
    elif args.verify_import:
        from ima.import_verification import start_import_verification
        start_import_verification(window, app, args.verify_import, args.verify_output)
    elif args.smoke_dir:
        from ima.smoke import start_smoke
        start_smoke(window, app, args.smoke_dir)
    elif args.model or args.demo:
        def load():
            cache = Path(QStandardPaths.writableLocation(QStandardPaths.CacheLocation)) / "sources"
            path = args.model
            if args.demo:
                from ima.examples import create_demo
                path = create_demo(cache / "synthetic-teaching.step")
            window.load_path(path)
        QTimer.singleShot(0, load)
    try:
        return app.exec()
    finally:
        # Verification modes exit the event loop directly, without closeEvent.
        # Release WGL resources while the native Qt window still exists.
        window.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
