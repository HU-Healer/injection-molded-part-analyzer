"""Real-widget checks for the import card, independent of CAD workers."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget

from ima.cad.import_progress import ImportProgress
from ima.ui.import_progress import ImportProgressPanel
from ima.ui.theme import STYLE


@pytest.fixture
def card(qt_app):
    host = QWidget()
    # Reproduce the inherited rule that used to flatten the visible track.
    host.setStyleSheet(STYLE + "QProgressBar { min-height:4px; max-height:4px; border:0; }")
    layout = QVBoxLayout(host)
    panel = ImportProgressPanel()
    layout.addWidget(panel)
    yield host, panel
    panel.timer.stop()
    host.close()
    host.deleteLater()
    qt_app.processEvents()


def show_card(qt_app, host, panel, width=700):
    panel.start("synthetic-progress-sample.step")
    host.resize(width, host.sizeHint().height())
    host.show()
    qt_app.processEvents()


@pytest.mark.parametrize("width", [1120, 700])
def test_track_retains_readable_height_under_inherited_thin_bar_style(qt_app, card, width):
    host, panel = card
    show_card(qt_app, host, panel, width)
    panel.update_progress(ImportProgress("transfer", 42, "正在转换 STEP 几何"))
    qt_app.processEvents()

    assert 18 <= panel.bar.height() <= 22
    assert "42%" in panel.bar.text()
    assert panel.bar.isTextVisible()
    assert panel.bar.width() >= 500
    assert panel.height() <= 190
    # Card body and its straight upper border must be visibly distinct.
    image = panel.grab().toImage()
    assert image.pixelColor(2, image.height() // 2) != image.pixelColor(0, image.height() // 2)
    assert image.pixelColor(2, image.height() // 2).blue() > image.pixelColor(2, image.height() // 2).red()


def test_failure_retains_real_percent_explains_reason_and_stops_clock(qt_app, card):
    host, panel = card
    show_card(qt_app, host, panel)
    panel.update_progress(ImportProgress("transfer", 36, "STEP 几何转换"))
    assert callable(getattr(panel, "fail", None)), "The card needs an explicit failure transition"
    panel.fail("几何转换失败：合成示例缺少可读取的实体 <sample>")
    qt_app.processEvents()

    assert panel.title.text() == "导入失败"
    assert "几何转换失败" in panel.stage.text()
    assert "<sample>" in panel.stage.text()
    assert panel.stage.textFormat() == Qt.PlainText
    assert panel.bar.value() == 36
    assert "中止" in panel.bar.text() and "36%" in panel.bar.text()
    assert not panel.timer.isActive()
    assert not panel.clock.isValid()
    assert panel.cancel_button.isHidden() and not panel.cancel_button.isEnabled()
    elapsed = panel.elapsed.text()
    QTest.qWait(130)
    assert panel.elapsed.text() == elapsed
    image = panel.grab().toImage()
    background = image.pixelColor(2, image.height() // 2)
    assert background.red() > background.blue()


def test_cancellation_has_its_own_title_and_retains_last_stage_percent(qt_app, card):
    host, panel = card
    show_card(qt_app, host, panel)
    panel.update_progress(ImportProgress("mesh", 67, "准备显示网格"))
    assert callable(getattr(panel, "cancel", None)), "The card needs an explicit cancellation transition"
    panel.cancel("导入已取消，保留原项目与保存位置")

    assert panel.title.text() == "导入已取消"
    assert "保留原项目" in panel.stage.text()
    assert panel.bar.value() == 67
    assert "取消" in panel.bar.text() and "67%" in panel.bar.text()
    assert not panel.timer.isActive() and not panel.clock.isValid()
    assert panel.cancel_button.isHidden() and not panel.cancel_button.isEnabled()


def test_success_event_finishes_at_100_with_completed_title(qt_app, card):
    host, panel = card
    show_card(qt_app, host, panel)
    panel.update_progress(ImportProgress("complete", 100, "模型已显示，导入完成"))

    assert panel.bar.value() == 100
    assert hasattr(panel, "title"), "The completed card needs a dedicated status title"
    assert panel.title.text() == "导入完成"
    assert panel.stage.text() == "模型已显示，导入完成"
    assert not panel.timer.isActive() and not panel.clock.isValid()
    assert panel.cancel_button.isHidden() and not panel.cancel_button.isEnabled()


def test_explicit_finish_also_sets_completed_percent(qt_app, card):
    host, panel = card
    show_card(qt_app, host, panel)
    panel.update_progress(ImportProgress("display", 90, "提交显示"))
    panel.finish("模型已显示")

    assert panel.bar.value() == 100
    assert panel.title.text() == "导入完成"
    assert panel.stage.text() == "模型已显示"


@pytest.mark.parametrize("outcome", ["fail", "cancel", "finish"])
def test_new_import_resets_terminal_style_title_clock_and_cancel_control(qt_app, card, outcome):
    host, panel = card
    show_card(qt_app, host, panel)
    panel.update_progress(ImportProgress("transfer", 36, "旧阶段"))
    assert callable(getattr(panel, outcome, None)), f"Missing transition: {outcome}"
    getattr(panel, outcome)("上一次导入的结果")
    panel.start("another-synthetic-sample.step")
    qt_app.processEvents()

    assert panel.title.text() == "正在导入"
    assert panel.property("state") == "running"
    assert "another-synthetic-sample.step" in panel.filename.text()
    assert "上一次" not in panel.stage.text()
    assert panel.bar.value() == 0 and "中止" not in panel.bar.text() and "取消" not in panel.bar.text()
    assert panel.timer.isActive() and panel.clock.isValid()
    assert panel.clock.elapsed() < 250
    assert panel.cancel_button.isVisible() and panel.cancel_button.isEnabled()
    image = panel.grab().toImage()
    background = image.pixelColor(2, image.height() // 2)
    assert background.blue() > background.red()


@pytest.mark.parametrize("outcome", ["fail", "cancel", "finish"])
def test_late_stage_event_cannot_replace_terminal_result(qt_app, card, outcome):
    host, panel = card
    show_card(qt_app, host, panel)
    panel.update_progress(ImportProgress("transfer", 36, "STEP 几何转换"))
    assert callable(getattr(panel, outcome, None)), f"Missing transition: {outcome}"
    getattr(panel, outcome)("最终状态")
    value = panel.bar.value()
    stage = panel.stage.text()
    panel.update_progress(ImportProgress("late", 72, "迟到的阶段"))

    assert panel.stage.text() == stage
    assert panel.bar.value() == value


def test_cancel_button_emits_request_without_faking_cancelled_state(qt_app, card):
    host, panel = card
    show_card(qt_app, host, panel)
    received = []
    panel.cancel_requested.connect(lambda: received.append(True))
    QTest.mouseClick(panel.cancel_button, Qt.LeftButton)

    assert received == [True]
    assert panel.timer.isActive()
    assert panel.bar.value() == 0


@pytest.mark.parametrize("width", [1120, 700])
def test_card_owns_eight_pixel_outer_gaps_and_hiding_removes_them(qt_app, width):
    host = QWidget()
    host.setObjectName("gapHost")
    host.setStyleSheet(STYLE + """
        QWidget#gapHost { background:#dce6ed; }
        QFrame#upperNeighbour { background:#24445c; border:0; }
        QFrame#lowerNeighbour { background:#526f88; border:0; }
    """)
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    upper = QFrame()
    upper.setObjectName("upperNeighbour")
    upper.setFixedHeight(16)
    panel = ImportProgressPanel()
    lower = QFrame()
    lower.setObjectName("lowerNeighbour")
    layout.addWidget(upper)
    layout.addWidget(panel)
    layout.addWidget(lower, 1)
    host.resize(width, 350)
    host.show()
    qt_app.processEvents()
    try:
        assert panel.isHidden()
        assert lower.y() == upper.geometry().bottom() + 1
        panel.start("synthetic-spacing-sample.step")
        qt_app.processEvents()
        image = host.grab().toImage()
        midpoint = host.width() // 2
        background = QColor("#dce6ed")
        # Verify real parent pixels, rather than layout margins alone.
        assert image.pixelColor(midpoint, panel.y()) == background
        assert hasattr(panel, "card"), "The outer gaps must wrap a separate painted card"
        card_top = panel.y() + panel.card.y()
        card_bottom = panel.y() + panel.card.geometry().bottom()
        assert panel.y() == upper.geometry().bottom() + 1
        assert card_top - panel.y() == 8
        assert lower.y() - card_bottom - 1 == 8
        for y in range(panel.y(), card_top):
            assert image.pixelColor(midpoint, y) == background
        for y in range(card_bottom + 1, lower.y()):
            assert image.pixelColor(midpoint, y) == background
        assert image.pixelColor(midpoint, card_top) != background
        assert image.pixelColor(midpoint, card_bottom) != background
        assert image.pixelColor(midpoint, upper.geometry().bottom()) == QColor("#24445c")
        assert image.pixelColor(midpoint, lower.y()) == QColor("#526f88")

        panel.hide()
        qt_app.processEvents()
        assert lower.y() == upper.geometry().bottom() + 1
        image = host.grab().toImage()
        assert image.pixelColor(midpoint, lower.y()) == QColor("#526f88")
    finally:
        panel.timer.stop()
        host.close()
        host.deleteLater()
        qt_app.processEvents()


def test_structure_reuses_import_progress(card, qt_app):
    host, panel = card
    show_card(qt_app, host, panel)
    panel.start_structure()
    assert panel.update_structure('[34] 检查壁厚')
    assert panel.bar.value() == 34 and panel.cancel_button.text() == '取消检查'
    panel.cancel('保留上次结果')
    assert not panel.timer.isActive() and not panel.update_structure('[80] 迟到消息')
    panel.start_structure()
    panel.finish('完成')
    assert panel.bar.value() == 100 and '结构检查完成' in panel.summary_text.text()
    panel.start('shell.step')
    assert panel.filename.isVisible() and panel.cancel_button.text() == '取消导入'
    assert not panel.update_structure('[50] 旧任务')
