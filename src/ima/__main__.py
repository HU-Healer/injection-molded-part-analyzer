"""Thin application entry point; CAD and calculations live behind services."""
import argparse
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description="注塑零件分析工具")
    parser.add_argument("model", nargs="?", help="STEP 或 .ima-project 路径")
    parser.add_argument("--demo", action="store_true", help="打开明确标识的合成教学样件")
    parser.add_argument("--analyze", type=Path, help="无界面分析 STEP")
    parser.add_argument("--output", type=Path, help="无界面分析的 JSON 输出")
    parser.add_argument("--smoke-dir", type=Path, help="原生窗口/保存恢复/报告交付验证目录")
    parser.add_argument("--import-worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.import_worker:
        from ima.import_worker import run_request
        return run_request(args.import_worker)
    from ima.application.service import ApplicationService
    if args.analyze:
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
    from ima.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    app.setOrganizationName("Healer")
    app.setApplicationName("InjectionPartAnalyzer")
    window = MainWindow(automated=bool(args.smoke_dir))
    window.show()
    if args.smoke_dir:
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
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
