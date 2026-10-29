"""Grab real Qt import cards using synthetic states only, without model input.

Run: .venv/Scripts/python.exe scripts/render_progress_samples.py
The boards are 1120 and 700 logical pixels wide. Individual PNGs and the JSON
record actual widget/raster dimensions, text fit, state properties and pixels.
No customer file, model path or reference screenshot is read.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QEventLoop, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from ima.cad.import_progress import ImportProgress
from ima.ui.import_progress import ImportProgressPanel
from ima.ui.theme import STYLE


def rgb(color):
    return [color.red(), color.green(), color.blue()]


def text_fit(label):
    flags = Qt.TextWordWrap if label.wordWrap() else Qt.TextSingleLine
    required = label.fontMetrics().boundingRect(
        QRect(0, 0, label.contentsRect().width(), 10000), flags, label.text()
    )
    return {
        "text": label.text(),
        "available_px": [label.contentsRect().width(), label.contentsRect().height()],
        "required_px": [required.width(), required.height()],
        "fits": required.width() <= label.contentsRect().width()
                and required.height() <= label.contentsRect().height(),
    }


def contrast(first, second):
    def luminance(color):
        values = [channel / 255 for channel in color]
        linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
                  for value in values]
        return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))
    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return round((lighter + 0.05) / (darker + 0.05), 3)


def measure_card(panel, path):
    pixmap = panel.grab()
    if not pixmap.save(str(path)):
        raise RuntimeError(f"Cannot save Qt card grab: {path}")
    image = pixmap.toImage()
    card_image = panel.card.grab().toImage()
    parent_pixmap = panel.parentWidget().grab()
    parent_image = parent_pixmap.toImage()
    parent_ratio = parent_pixmap.devicePixelRatio()
    origin = panel.mapTo(panel.parentWidget(), QPoint(0, 0))
    midpoint = round((origin.x() + panel.width() / 2) * parent_ratio)
    parent_background = parent_image.pixelColor(0, 0)
    outer_gaps = {
        "top": panel.card.y(),
        "bottom": panel.height() - panel.card.geometry().bottom() - 1,
    }
    gap_ranges = (
        (origin.y(), origin.y() + outer_gaps["top"]),
        (origin.y() + panel.height() - outer_gaps["bottom"], origin.y() + panel.height()),
    )
    gap_pixels_match = all(
        parent_image.pixelColor(midpoint, y) == parent_background
        for start, end in gap_ranges
        for y in range(round(start * parent_ratio), round(end * parent_ratio))
    )
    bar_image = panel.bar.grab().toImage()
    column = int(bar_image.width() * 0.15)
    fill = bar_image.pixelColor(column, bar_image.height() // 2)
    fill_rows = sum(bar_image.pixelColor(column, y) == fill for y in range(bar_image.height()))
    text_color = rgb(panel.bar.palette().color(QPalette.Text))
    labels = {name: text_fit(getattr(panel, name))
              for name in ("title", "filename", "stage", "elapsed", "note")}
    return {
        "path": str(path.resolve()),
        "logical_size_px": [panel.width(), panel.height()],
        "raster_size_px": [image.width(), image.height()],
        "card_logical_size_px": [panel.card.width(), panel.card.height()],
        "outer_gaps_logical_px": outer_gaps,
        "outer_gap_midline_pixels_match_parent": gap_pixels_match,
        "parent_background_rgb": rgb(parent_background),
        "device_pixel_ratio": pixmap.devicePixelRatio(),
        "state": panel.property("state"),
        "percent": panel.bar.value(),
        "bar_text": panel.bar.text(),
        "bar_height_logical_px": panel.bar.height(),
        "bar_height_raster_px": bar_image.height(),
        "fill_vertical_raster_px": fill_rows,
        "fill_rgb": rgb(fill),
        "track_or_completed_fill_rgb": rgb(bar_image.pixelColor(int(bar_image.width() * 0.95), bar_image.height() // 2)),
        "bar_text_rgb": text_color,
        "text_fill_contrast": contrast(text_color, rgb(fill)),
        "background_rgb": rgb(card_image.pixelColor(2, card_image.height() // 2)),
        "border_rgb": rgb(card_image.pixelColor(0, card_image.height() // 2)),
        "timer_active": panel.timer.isActive(),
        "clock_valid": panel.clock.isValid(),
        "cancel_visible": panel.cancel_button.isVisible(),
        "cancel_enabled": panel.cancel_button.isEnabled(),
        "labels": labels,
        "all_labels_fit": all(label["fits"] for label in labels.values()),
    }


def create_board(width):
    board = QWidget()
    board.setObjectName("sampleBoard")
    board.setWindowTitle("导入卡片 · 合成状态示例")
    board.setStyleSheet(STYLE + """
        QWidget#sampleBoard { background:#ffffff; }
        QProgressBar { min-height:4px; max-height:4px; border:0; }
    """)
    layout = QVBoxLayout(board)
    layout.setContentsMargins(16, 14, 16, 14)
    # Match MainWindow's outer layout; visible gaps belong to the panel itself.
    layout.setSpacing(0)
    heading = QLabel("导入进度卡片 · 合成示例")
    heading.setObjectName("title")
    layout.addWidget(heading)
    caption = QLabel("仅验证界面状态与可读性；文件名、阶段和百分比均为合成示例，未执行模型导入。")
    caption.setObjectName("muted")
    caption.setWordWrap(True)
    layout.addWidget(caption)
    panels = {}
    for state in ("running", "failed", "cancelled", "succeeded"):
        panel = ImportProgressPanel()
        layout.addWidget(panel)
        panel.start(f"synthetic-{state}-sample.step")
        panels[state] = panel
    panels["running"].update_progress(ImportProgress("transfer", 42, "STEP 几何转换：建立几何实体", 2, 5))
    panels["failed"].update_progress(ImportProgress("transfer", 36, "STEP 几何转换"))
    panels["failed"].fail("合成示例未包含可读取的实体。请检查文件内容，重新选择有效的 STEP 文件。")
    panels["cancelled"].update_progress(ImportProgress("mesh", 67, "准备显示网格"))
    panels["cancelled"].cancel("导入已取消，保留原项目与保存位置")
    panels["succeeded"].update_progress(ImportProgress("complete", 100, "合成示例已走完全部显示阶段。"))
    board.setFixedWidth(width)
    height = layout.totalHeightForWidth(width)
    board.resize(width, height if height > 0 else board.sizeHint().height())
    return board, panels


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/progress-card"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    report = {
        "synthetic_examples_only": True,
        "customer_geometry": False,
        "capture_method": "QWidget.grab",
        "inherited_progress_max_height_px": 4,
        "parent_layout_spacing_px": 0,
        "boards": {},
    }
    invalid = []
    for width in (1120, 700):
        board, panels = create_board(width)
        board.show()
        loop = QEventLoop()
        QTimer.singleShot(120, loop.quit)
        loop.exec()
        board_path = args.output / f"synthetic-progress-{width}.png"
        pixmap = board.grab()
        if not pixmap.save(str(board_path)):
            raise RuntimeError(f"Cannot save Qt board grab: {board_path}")
        states = {name: measure_card(panel, args.output / f"synthetic-{name}-{width}.png")
                  for name, panel in panels.items()}
        report["boards"][str(width)] = {
            "path": str(board_path.resolve()),
            "logical_size_px": [board.width(), board.height()],
            "raster_size_px": [pixmap.width(), pixmap.height()],
            "states": states,
        }
        for name, state in states.items():
            if not (18 <= state["bar_height_logical_px"] <= 22 and state["all_labels_fit"]
                    and state["outer_gaps_logical_px"] == {"top": 8, "bottom": 8}
                    and state["outer_gap_midline_pixels_match_parent"]):
                invalid.append(f"{width}/{name}")
        for panel in panels.values():
            panel.timer.stop()
        board.close()
        board.deleteLater()
        app.processEvents()
    report["validation"] = {"passed": not invalid, "invalid_cards": invalid}
    report_path = args.output / "measurements.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"report": str(report_path.resolve()), "boards": len(report["boards"]),
                      "cards": 8, "validation": report["validation"]}, ensure_ascii=True))
    return 1 if invalid else 0


if __name__ == "__main__":
    raise SystemExit(main())
