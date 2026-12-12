from __future__ import annotations

import math

from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QImage, QPainter, QPen

from .pat_parser import LineFamily, Pattern


def _family_segments(family: LineFamily, bounds: tuple[float, float, float, float]):
    """Yield visible segments in PAT coordinates (X right, Y up).

    Origins are absolute. The repeat vector is local to the line: delta-x
    runs along it and delta-y along its left normal. Dash distances start
    at each repeated line's own origin.
    """
    xmin, ymin, xmax, ymax = bounds
    angle = math.radians(family.angle)
    ux, uy = math.cos(angle), math.sin(angle)
    nx, ny = -uy, ux
    dx = ux * family.dx + nx * family.dy
    dy = uy * family.dx + ny * family.dy
    corners = ((xmin, ymin), (xmin, ymax), (xmax, ymin), (xmax, ymax))

    if abs(family.dy) > 1e-12:
        # Along-line shifts must not reduce the number of parallel lines.
        indices = [((x - family.x) * nx + (y - family.y) * ny) / family.dy
                   for x, y in corners]
        first = math.ceil(min(indices) - 1e-9)
        last = math.floor(max(indices) + 1e-9)
    else:
        first = last = 0

    period = sum(abs(dash) for dash in family.dashes)
    if family.dashes and period < 1e-12:
        return

    for index in range(first, last + 1):
        bx, by = family.x + index * dx, family.y + index * dy
        tmin, tmax = -math.inf, math.inf
        # Clip the infinite line before selecting dash cycles, including when
        # the origin is far outside the viewport or gaps are very long.
        for base, direction, lower, upper in ((bx, ux, xmin, xmax),
                                              (by, uy, ymin, ymax)):
            if abs(direction) < 1e-12:
                if base < lower - 1e-9 or base > upper + 1e-9:
                    tmin, tmax = 1.0, 0.0
                    break
            else:
                a, b = (lower - base) / direction, (upper - base) / direction
                tmin, tmax = max(tmin, min(a, b)), min(tmax, max(a, b))
        if tmin > tmax:
            continue

        def segment(a, b):
            return bx + ux * a, by + uy * a, bx + ux * b, by + uy * b

        if not family.dashes:
            yield segment(tmin, tmax)
            continue

        for cycle in range(math.floor(tmin / period), math.floor(tmax / period) + 1):
            pos = cycle * period
            for dash in family.dashes:
                end = pos + abs(dash)
                if dash >= 0:
                    a, b = max(pos, tmin), min(end, tmax)
                    if a <= b:
                        yield segment(a, b)
                pos = end


def render_pattern(pattern: Pattern, width=420, height=280, background="#ffffff",
                   foreground="#202020", fit_density=True, zoom=1.0, line_width=1.0) -> QImage:
    if not math.isfinite(zoom) or zoom <= 0:
        raise ValueError("Zoom must be a positive finite number")
    if not math.isfinite(line_width) or line_width <= 0:
        raise ValueError("Line width must be a positive finite number")
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(background))
    if not pattern.families:
        return image

    # delta-y is the perpendicular spacing in the local line coordinates.
    spacings = [abs(f.dy) for f in pattern.families if abs(f.dy) > 1e-9]
    scale = (24.0 / (sum(spacings) / len(spacings))) if fit_density and spacings else 1.0
    scale *= zoom
    cx, cy = width / 2.0, height / 2.0
    bounds = (-cx / scale, -cy / scale, (width - cx) / scale, (height - cy) / scale)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(QPen(QColor(foreground), line_width))
    try:
        for family in pattern.families:
            for x1, y1, x2, y2 in _family_segments(family, bounds):
                # Invert Y once, after calculating all geometry in PAT space.
                start = QPointF(cx + x1 * scale, cy - y1 * scale)
                end = QPointF(cx + x2 * scale, cy - y2 * scale)
                if x1 == x2 and y1 == y2:
                    painter.drawPoint(start)
                else:
                    painter.drawLine(start, end)
    finally:
        painter.end()
    return image
