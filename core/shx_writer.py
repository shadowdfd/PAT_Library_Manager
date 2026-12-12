"""Compile ordinary AutoCAD SHP vector shapes to indexed SHX shapes 1.1."""
from .i18n import tr
import struct

from .cad_geometry import ShapeError, shape_segments
from .cad_resources import parse_shp_text, _strip_comment


class CompileError(ValueError):
    pass


def encode_commands(commands):
    """Encode typed operands; octant signs differ from signed displacements."""
    output = bytearray()
    index = 0

    def take(low=0, high=255, octant=False):
        nonlocal index
        if index >= len(commands):
            raise CompileError(tr('Missing instruction operands.'))
        value = commands[index]
        index += 1
        if not isinstance(value, int) or not low <= value <= high:
            raise CompileError(tr('Operand {0} must be an integer from {1} to {2}.', value, low, high))
        output.append((abs(value) | 128) if octant and value < 0 else value & 255)
        return value

    while index < len(commands):
        code = take()
        if code == 0:
            if index != len(commands):
                raise CompileError(tr('Extra instructions after the terminating opcode 0.'))
            return bytes(output)
        if code in (3, 4):
            take(1, 255)
        elif code == 7:
            take(1, 255)
        elif code == 8:
            take(-128, 127)
            take(-128, 127)
        elif code in (9, 13):
            while True:
                x, y = take(-128, 127), take(-128, 127)
                if x == y == 0:
                    break
                if code == 13:
                    take(-127, 127)
        elif code in (10, 11):
            for _ in range(1 if code == 10 else 4):
                take()
            take(-127, 127, octant=True)
        elif code == 12:
            take(-128, 127)
            take(-128, 127)
            take(-127, 127)
        elif code == 15:
            raise CompileError(tr('Instruction 15 is not supported.'))
    raise CompileError(tr('Missing terminating opcode 0.'))


def compile_shp_text(text):
    """Return SHX bytes; byte counts are recomputed from the actual records.

    Fonts (record 0, Unicode, Bigfont) are deliberately excluded. Ordinary
    shape IDs and subshape references are limited to 1..255 for AutoCAD shapes.
    """
    seen_header = False
    for lineno, original in enumerate(text.splitlines(), 1):
        line = _strip_comment(original)
        if line.startswith('*'):
            seen_header = True
        elif line and not seen_header:
            raise CompileError(tr('Line {0}: data before the first shape header.', lineno))
    shapes = parse_shp_text(text)
    if not shapes:
        raise CompileError(tr('No shapes to compile. Expected *number,byte_count,name.'))
    numbers, names, records = set(), set(), []
    for shape in shapes:
        prefix = f'{shape.name} (№ {shape.number})'
        if shape.errors:
            raise CompileError(f'{prefix}: ' + ' | '.join(shape.errors))
        if shape.number == 0:
            raise CompileError(tr('SHP font compilation (record #0), Unicode and Bigfont are not supported.'))
        if not 1 <= shape.number <= 255:
            raise CompileError(tr('{0}: ordinary shape number must be from 1 to 255.', prefix))
        if shape.number in numbers:
            raise CompileError(tr('{0}: duplicate shape number.', prefix))
        if shape.name.casefold() in names:
            raise CompileError(tr('{0}: duplicate shape name.', prefix))
        numbers.add(shape.number)
        names.add(shape.name.casefold())
        try:
            name = shape.name.encode('ascii')
        except UnicodeEncodeError:
            raise CompileError(tr('{0}: use ASCII letters, digits and symbols in the shape name.', prefix)) from None
        if not name or any(c <= 32 or c >= 127 or c in b',;*' for c in name):
            raise CompileError(tr('{0}: shape name must not contain spaces or SHP separators.', prefix))
        try:
            payload = encode_commands(shape.commands)
            shape_segments(shape)  # Validate arcs, stacks and subshape references too.
        except (CompileError, ShapeError) as exc:
            raise CompileError(f'{prefix}: {exc}') from exc
        record = name + b'\x00' + payload
        if len(record) > 65535:
            raise CompileError(tr('{0}: record exceeds 65535 bytes.', prefix))
        records.append((shape.number, record))
    records.sort()
    index = struct.pack('<HHH', records[0][0], records[-1][0], len(records))
    index += b''.join(struct.pack('<HH', number, len(record)) for number, record in records)
    return b'AutoCAD-86 shapes 1.1\r\n\x1a' + index + b''.join(record for _, record in records) + b'EOF'
