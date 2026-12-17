from PySide6.QtCore import Qt, QByteArray
from PySide6.QtGui import QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame, QLabel, QHBoxLayout, QVBoxLayout


DRAWINGS = {
    'material': '<path d="M13 31 48 13 83 31 48 50Z M13 31v10l35 19 35-19V31M48 50v10"/><path d="M13 49v9l35 19 35-19v-9L48 68Z"/>',
    'draft': '<path d="M20 31v-9h56v9H60l-4 12H40l-4-12Z M20 65h16l4-13h16l4 13h16v10H20Z"/><path fill="none" d="M48 18V3m-6 6 6-6 6 6M48 79v14m-6-6 6 6 6-6"/>',
    'boss': '<path d="M18 27v42a30 14 0 0 0 60 0V27"/><ellipse cx="48" cy="27" rx="30" ry="14"/><ellipse cx="48" cy="27" rx="14" ry="7" fill="white"/><path stroke-dasharray="4 4" d="M34 40v29m28 0V40"/>',
    'rib': '<path d="M8 63h32l3-48h10l3 48h32v12H8Z"/><path fill="none" d="M65 15h14m-7 0v48m-4-42 4-6 4 6m-8 36 4 6 4-6"/>',
    'snap': '<path d="M17 78V18h10v42h42V45l16 16v9H27v8Z"/>',
    'lip': '<path d="M16 78V23h12v25h15v30Z"/>',
    'groove': '<path d="M16 78V23h12v25h16V23h12v55Z"/>',
    'other': '<path d="M15 30 48 12 81 30v36L48 84 15 66Z M15 30l33 18 33-18M48 48v36"/>',
}


def style_panel(panel):
    panel.outer.setSpacing(10)
    panel.setStyleSheet('QPushButton {border-radius:8px; padding:9px;} '
                         'QComboBox,QLineEdit {border-radius:6px; padding:6px;}')


class VisualCard(QFrame):
    def __init__(self, panel):
        super().__init__()
        self.setObjectName('visualCard')
        layout = QHBoxLayout(self)
        self.picture = QLabel()
        self.picture.setFixedSize(84, 84)
        layout.addWidget(self.picture)
        column = QVBoxLayout()
        layout.addLayout(column, 1)
        self.title, self.caption = QLabel(), QLabel()
        for label in (self.title, self.caption):
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            column.addWidget(label)
        self.caption.setStyleSheet('color:#405b72; font-size:12px')
        panel.outer.insertWidget(1, self)
        style_panel(panel)

    def display(self, kind, title, caption, ratio=None):
        shade, ink, tint = ('#e3f6f1', '#00765e', '#a2e2d1') if kind == 'material' else (
            ('#fff1de', '#a44909', '#ffcd92') if kind == 'boss' else ('#e8f2ff', '#145eab', '#a9d3ff'))
        self.setStyleSheet(f'QFrame#visualCard {{background:{shade};border-radius:11px}}')
        self.title.setStyleSheet(f'color:{ink}; font-weight:600; font-size:18px')
        self.title.setText(title)
        self.caption.setText(caption)
        drawing = DRAWINGS.get(kind, DRAWINGS['other'])
        if ratio is not None:
            drawing = ('<circle cx="48" cy="48" r="36" fill="white" stroke-width="9" stroke="#cbddf2"/>'
                       f'<circle cx="48" cy="48" r="36" fill="none" stroke="#d56a13" stroke-width="9" '
                       f'transform="rotate(-90 48 48)" stroke-dasharray="{226.195*ratio} 227"/>')
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96" stroke="{ink}" '
               f'stroke-width="2.5" stroke-linejoin="round" fill="{tint}">{drawing}</svg>')
        pixmap = QPixmap(168, 168)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        QSvgRenderer(QByteArray(svg.encode())).render(painter)
        if ratio is not None:
            font = painter.font()
            font.setPixelSize(37)
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(pixmap.rect(), Qt.AlignCenter, f'{ratio:.0%}')
        painter.end()
        pixmap.setDevicePixelRatio(2)
        self.picture.setPixmap(pixmap)
