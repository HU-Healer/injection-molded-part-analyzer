"""The selected identity must survive source and frozen resource loading."""
from pathlib import Path
import hashlib
import struct

from PySide6.QtCore import QSize
from PySide6.QtGui import QImage


ROOT = Path(__file__).resolve().parents[1]
SIZES = (16, 24, 32, 48, 64, 128, 256)


def test_selected_source_and_scaled_resources():
    source = ROOT / 'docs/assets/icons/proposals-v2/A-folded-m.png'
    assert hashlib.sha256(source.read_bytes()).hexdigest() == '03aecadef6c3ecb7ba2258a7b2b3cffe32ffacaed409458ebf52476a0056e470'
    for size in SIZES:
        image = QImage(str(ROOT / f'src/ima/resources/icons/app-{size}.png'))
        assert not image.isNull(), f'missing {size}px application resource'
        assert (image.width(), image.height()) == (size, size)
        assert image.hasAlphaChannel() and image.pixelColor(0, 0).alpha() == 0
        # The white inner fold remains visible at every actual display size.
        white = sum(image.pixelColor(x, y).red() > 210 and image.pixelColor(x, y).green() > 210 and image.pixelColor(x, y).blue() > 210 and image.pixelColor(x, y).alpha() > 200 for x in range(size) for y in range(size))
        assert white >= max(2, size * size // 100)


def test_ico_contains_complete_png_images_at_all_windows_sizes():
    path = ROOT / 'src/ima/resources/icons/app.ico'
    assert path.is_file(), 'multi-size application ICO is missing'
    data = path.read_bytes()
    reserved, kind, count = struct.unpack_from('<HHH', data)
    assert (reserved, kind, count) == (0, 1, len(SIZES))
    for index, expected in enumerate(SIZES):
        width, height, _, _, planes, depth, length, offset = struct.unpack_from('<BBBBHHII', data, 6 + index * 16)
        assert (width or 256, height or 256, planes, depth) == (expected, expected, 1, 32)
        image = QImage.fromData(data[offset:offset + length], 'PNG')
        assert image.size() == QSize(expected, expected)


def test_qt_application_and_window_have_selected_icon(qt_app):
    from ima.ui.app_identity import configure_application, application_icon, WINDOWS_APP_ID
    configure_application(qt_app)
    assert WINDOWS_APP_ID == 'HU-Healer.InjectionPartAnalyzer'
    assert not application_icon().isNull()
    assert not qt_app.windowIcon().isNull()
    from ima.ui.main_window import MainWindow
    window = MainWindow(automated=True)
    assert not window.windowIcon().isNull()
    assert window.windowIcon().pixmap(32, 32).deviceIndependentSize().toSize() == QSize(32, 32)
    window.close()
