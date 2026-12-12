"""Render the existing vector app mark into a multiresolution Windows ICO."""
from io import BytesIO
from pathlib import Path
import os
import struct

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]


def main():
    app = QApplication.instance() or QApplication([])
    renderer = QSvgRenderer(str(ROOT / 'assets' / 'hatch.svg'))
    if not renderer.isValid():
        raise ValueError('Invalid source SVG')
    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    images = []
    for size in sizes:
        image = QImage(size, size, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, 'PNG'):
            raise ValueError('Could not encode icon image')
        images.append(bytes(data))
    output = BytesIO()
    output.write(struct.pack('<HHH', 0, 1, len(sizes)))
    offset = 6 + 16 * len(sizes)
    for size, data in zip(sizes, images):
        output.write(struct.pack('<BBBBHHII', size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    for data in images:
        output.write(data)
    path = ROOT / 'assets' / 'app.ico'
    path.write_bytes(output.getvalue())
    print(f'Created {path.name}: {len(images)} sizes, {len(output.getvalue())} bytes')


if __name__ == '__main__':
    main()
