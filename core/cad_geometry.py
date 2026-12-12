"""Bounded interpreter for AutoCAD SHP vector instructions."""
from .i18n import tr
import math


class ShapeError(ValueError):
    pass


def shape_segments(shape):
    segments, stack = [], []
    x = y = 0.0
    scale, pen = 1.0, True
    budget = 20000
    directions = ((1, 0), (1, .5), (1, 1), (.5, 1), (0, 1),
                  (-.5, 1), (-1, 1), (-1, .5), (-1, 0),
                  (-1, -.5), (-1, -1), (-.5, -1), (0, -1),
                  (.5, -1), (1, -1), (1, -.5))

    def move(dx, dy, execute):
        nonlocal x, y, budget
        if not execute:
            return
        nx, ny = x + dx * scale, y + dy * scale
        if not all(math.isfinite(v) and abs(v) <= 1e12 for v in (nx, ny, scale)):
            raise ShapeError(tr('Shape coordinates exceed the supported range.'))
        if pen:
            segments.append((x, y, nx, ny))
        x, y = nx, ny
        budget -= 1
        if budget < 0:
            raise ShapeError(tr('Shape instruction limit exceeded.'))

    def arc(radius, start, sweep, execute):
        if radius <= 0:
            raise ShapeError(tr('Arc radius must be positive.'))
        previous = (radius * math.cos(start), radius * math.sin(start))
        count = max(2, math.ceil(abs(sweep) / (math.pi / 48)))
        for i in range(1, count + 1):
            a = start + sweep * i / count
            point = radius * math.cos(a), radius * math.sin(a)
            move(point[0] - previous[0], point[1] - previous[1], execute)
            previous = point

    def bulge(dx, dy, value, execute):
        if not -127 <= value <= 127:
            raise ShapeError(tr('Invalid arc bulge.'))
        if not value or not (dx or dy):
            move(dx, dy, execute)
            return
        b = value / 127
        chord = math.hypot(dx, dy)
        cx = dx / 2 - dy * (1 - b * b) / (4 * b)
        cy = dy / 2 + dx * (1 - b * b) / (4 * b)
        arc(math.hypot(cx, cy), math.atan2(-cy, -cx), 4 * math.atan(b), execute)

    def run(current, depth=0):
        nonlocal scale, pen, x, y, budget
        if depth > 16:
            raise ShapeError(tr('Subshape reference is too deep or cyclic.'))
        commands, index = current.commands, 0

        def take():
            nonlocal index
            if index >= len(commands):
                raise ShapeError(tr('Missing SHP instruction operands.'))
            value = commands[index]
            index += 1
            return value

        def displacement():
            dx, dy = take(), take()
            if not (-128 <= dx <= 127 and -128 <= dy <= 127):
                raise ShapeError(tr('SHP displacement must be between −128 and 127.'))
            return dx, dy

        def instruction(code, execute=True, skip_depth=0):
            nonlocal scale, pen, x, y, budget
            if skip_depth > 16:
                raise ShapeError(tr('Too many nested vertical-text instructions.'))
            budget -= 1
            if budget < 0:
                raise ShapeError(tr('Shape instruction limit exceeded.'))
            if code >= 16 and code <= 255:
                dx, dy = directions[code & 15]
                move(dx * (code >> 4), dy * (code >> 4), execute)
            elif code in (1, 2):
                if execute:
                    pen = code == 1
            elif code in (3, 4):
                factor = take()
                if not 1 <= factor <= 255:
                    raise ShapeError(tr('SHP scale factor must be between 1 and 255.'))
                if execute:
                    scale *= 1 / factor if code == 3 else factor
            elif code == 5:
                if execute:
                    stack.append((x, y))
            elif code == 6:
                if execute:
                    if not stack:
                        raise ShapeError(tr('SHP coordinate stack is empty.'))
                    x, y = stack.pop()
            elif code == 7:
                number = take()
                if execute:
                    subshape = current.library.get(number)
                    if subshape is None:
                        raise ShapeError(tr('Subshape #{0} was not found.', number))
                    run(subshape, depth + 1)
            elif code == 8:
                move(*displacement(), execute)
            elif code in (9, 13):
                while True:
                    dx, dy = displacement()
                    if dx == dy == 0:
                        break
                    if code == 9:
                        move(dx, dy, execute)
                    else:
                        bulge(dx, dy, take(), execute)
            elif code in (10, 11):
                start_offset = end_offset = 0
                if code == 11:
                    start_offset, end_offset = take(), take()
                    radius = take() * 256 + take()
                    if not (0 <= start_offset <= 255 and 0 <= end_offset <= 255):
                        raise ShapeError(tr('Invalid SHP fractional-arc offsets.'))
                else:
                    radius = take()
                spec = take()
                direction = 1 if spec >= 0 else -1
                start_octant, span = divmod(abs(spec), 16)
                if start_octant > 7 or span > 8:
                    raise ShapeError(tr('Invalid SHP octant-arc specification.'))
                span = span or 8
                # Fractional offsets are measured in 1/256 of an octant.
                start = (start_octant + direction * start_offset / 256) * math.pi / 4
                extent = span - start_offset / 256
                if code == 11 and end_offset:
                    extent -= 1 - end_offset / 256
                arc(radius, start, direction * extent * math.pi / 4, execute)
            elif code == 12:
                dx, dy = displacement()
                bulge(dx, dy, take(), execute)
            elif code == 14:
                # Next command is only for vertical text; preview is horizontal.
                instruction(take(), False, skip_depth + 1)
            else:
                raise ShapeError(tr('Unsupported SHP opcode: {0}.', code))

        while index < len(commands):
            code = take()
            if code == 0:
                return
            instruction(code)
        raise ShapeError(tr('Shape is missing the terminating opcode 0.'))

    if shape.number == 0:
        return []  # Font descriptor, never interpret it as geometry.
    run(shape)
    return segments
