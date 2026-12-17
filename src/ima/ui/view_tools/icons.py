"""Small neutral CAD symbols, rendered at multiple Qt icon sizes."""
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

PATHS = {
    'check': 'M12 2 3 6v6q0 6 9 10 9-4 9-10V6ZM8 12l3 3 5-6',
    'search': 'M16 9a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM14 14l7 7M6 9h6M9 6v6',
    'draft': 'M3 20h18M6 17l3-12h6l3 12M12 16V2M9 5l3-3 3 3',
    'fit': 'M9 3H3v6M15 3h6v6M3 15v6h6M21 15v6h-6M7 12h10M12 7v10',
    'iso': 'M12 2 3 7v10l9 5 9-5V7ZM3 7l9 5 9-5M12 12v10',
    'projection': 'M3 6h6v12H3ZM15 3l6 4v10l-6 4ZM9 6l6-3M9 18l6 3',
    'measure': 'M3 17 17 3l4 4L7 21ZM7 13l3 3M10 10l2 2M13 7l3 3',
    'properties': 'M5 3h14v18H5ZM8 7h8M8 11h8M8 15h3M8 18h8',
    'explode': 'M12 8 8 10v4l4 2 4-2v-4ZM2 3h5M2 3v5M22 3h-5M22 3v5M2 21h5M2 21v-5M22 21h-5M22 21v-5M5 6l3 3M19 6l-3 3M5 18l3-3M19 18l-3-3',
    'section': 'M4 5h16v14H4ZM2 16 16 2M7 22 22 7M8 12l4 4M11 9l4 4M14 6l4 4',
    'bbox': 'M3 5h14v14H3ZM7 2h14v14M3 5l4-3M17 5l4-3M17 19l4-3M3 19l4-3M7 2v14H3',
    'appearance': 'M12 2 3 7v10l9 5 9-5V7ZM3 7l9 5 9-5M12 12v10M6 8v10M9 10v10',
}


def tool_icon(name):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{PATHS[name]}" fill="none" stroke="#264b63" stroke-width="1.65" stroke-linejoin="round" stroke-linecap="round"/></svg>'
    if name == 'check':
        svg = svg.replace('#264b63', '#ffffff')
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    icon = QIcon()
    for size in (24, 48, 72):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(pixmap)
    return icon
