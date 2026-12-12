"""Preview dispatch for PAT, LIN and SHP/SHX resources."""
from .i18n import tr
import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen

from .cad_geometry import ShapeError, shape_segments
from .cad_resources import Linetype, Shape
from .pat_renderer import render_pattern


def render_resource(resource, width=420, height=280, fit_density=True, zoom=1.0,
                    foreground='#202020', background='#ffffff', line_width=1.0):
    if not math.isfinite(zoom) or zoom <= 0:
        raise ValueError('Zoom must be a positive finite number')
    if not math.isfinite(line_width) or line_width <= 0:
        raise ValueError('Line width must be a positive finite number')
    if not isinstance(resource, (Shape, Linetype)):
        return render_pattern(resource, width=width, height=height, fit_density=fit_density,
                              zoom=zoom, foreground=foreground, background=background, line_width=line_width)
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(background))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(QPen(QColor(foreground), line_width))
    try:
        if resource.errors:
            _message(painter, image, tr('Definition error'))
        elif isinstance(resource, Shape):
            segments = shape_segments(resource)
            if not segments:
                _message(painter, image, tr('No geometry'))
            else:
                xs = [s[i] for s in segments for i in (0, 2)]
                ys = [s[i] for s in segments for i in (1, 3)]
                scale = (min((width - 20) / max(max(xs) - min(xs), 1),
                             (height - 20) / max(max(ys) - min(ys), 1)) if fit_density else 1) * zoom
                cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
                for x1, y1, x2, y2 in segments:
                    painter.drawLine(QPointF(width / 2 + (x1 - cx) * scale, height / 2 - (y1 - cy) * scale),
                                     QPointF(width / 2 + (x2 - cx) * scale, height / 2 - (y2 - cy) * scale))
        else:
            _linetype(painter, image, resource, fit_density, zoom)
    except (ShapeError, ValueError, OverflowError) as exc:
        _message(painter, image, str(exc))
    finally:
        painter.end()
    return image


def _message(painter, image, message):
    painter.drawText(image.rect().adjusted(6, 6, -6, -6),
                     Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, message)


def _linetype(painter, image, line, fit, zoom):
    period = sum(abs(e.length) for e in line.elements)
    if period <= 1e-9:
        return
    width, height = image.width(), image.height()
    scale = (max(1, width - 20) / (period * 4) if fit else 1) * zoom
    shapes = {}
    complexity = len(line.elements)
    for element in line.elements:
        if element.shape is not None:
            key = element.style.casefold(), element.shape.casefold()
            shape = line.shape_files.get(key[0], {}).get(key[1])
            if shape is not None and key not in shapes:
                shapes[key] = shape_segments(shape)
            complexity += len(shapes.get(key, ()))
    # Bounded work even for very small scales or adversarial definitions.
    repeats = min(max(1, 50000 // max(1, complexity)), 2000,
                  math.ceil(width / (period * scale)) + 2)
    origin = width / 2 - period * scale * (repeats // 2)
    for repeat in range(repeats):
        cursor = origin + repeat * period * scale
        for element in line.elements:
            if element.text is None and element.shape is None:
                length = element.length * scale
                if length > 0:
                    painter.drawLine(QPointF(cursor, height / 2), QPointF(cursor + length, height / 2))
                elif length == 0:
                    painter.drawPoint(QPointF(cursor, height / 2))
                cursor += abs(length)
                continue
            painter.save()
            try:
                painter.translate(cursor + element.x * scale, height / 2 - element.y * scale)
                painter.rotate(-element.rotation)
                factor = element.scale * scale
                if element.text is not None:
                    font = QFont('Arial')
                    font.setPixelSize(max(1, min(4096, round(factor))))
                    painter.setFont(font)
                    painter.drawText(QPointF(0, 0), element.text)
                else:
                    key = element.style.casefold(), element.shape.casefold()
                    if key in shapes:
                        for x1, y1, x2, y2 in shapes[key]:
                            painter.drawLine(QPointF(x1 * factor, -y1 * factor),
                                             QPointF(x2 * factor, -y2 * factor))
                    else:
                        # A visible marker rather than silently claiming an exact preview.
                        painter.drawText(QPointF(0, -3), '?')
            finally:
                painter.restore()
