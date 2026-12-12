"""Read bounded AutoCAD-86 shapes 1.0/1.1 binary records.

SHX displacements/bulges are signed bytes, while negative octants use a
sign bit plus magnitude. Decode operands before passing them to SHP geometry.
"""
from .i18n import tr
import hashlib
import struct


class ShxError(ValueError):
    pass


class Reader:
    def __init__(self, data):
        self.data = data
        self.position = 0

    def take(self, length):
        end = self.position + length
        if end > len(self.data):
            raise ShxError(tr('Unexpected end of SHX: truncated record or operand.'))
        value = self.data[self.position:end]
        self.position = end
        return value

    def byte(self):
        return self.take(1)[0]

    def signed(self):
        value = self.byte()
        return value if value < 128 else value - 256

    def word(self):
        return struct.unpack('<H', self.take(2))[0]


def decode_commands(data):
    reader, commands = Reader(data), []
    while True:
        code = reader.byte()
        commands.append(code)
        if code == 0:
            if reader.position != len(data):
                raise ShxError(tr('Extra bytes after the end of the SHX shape.'))
            return commands
        if code in (3, 4, 7):
            commands.append(reader.byte())
        elif code == 8:
            commands.extend((reader.signed(), reader.signed()))
        elif code in (9, 13):
            while True:
                x, y = reader.signed(), reader.signed()
                commands.extend((x, y))
                if x == y == 0:
                    break
                if code == 13:
                    commands.append(reader.signed())
        elif code in (10, 11):
            commands.extend(reader.byte() for _ in range(1 if code == 10 else 4))
            octant = reader.byte()
            commands.append(-(octant & 127) if octant & 128 else octant)
        elif code == 12:
            commands.extend(reader.signed() for _ in range(3))
        elif code == 15:
            raise ShxError(tr('Unsupported SHX instruction: 15.'))


def parse_shx_bytes(data, source=''):
    # Import here to keep the shared resource model independent of binary IO.
    from .cad_resources import Shape, parse_shp_text

    if data[:4] == b'\x00\x00\x27\x0a':
        raise ShxError(tr('This is a GIS Shapefile index, not AutoCAD SHX shapes.'))
    headers = (b'AutoCAD-86 shapes 1.0\r\n\x1a', b'AutoCAD-86 shapes 1.1\r\n\x1a')
    header = next((h for h in headers if data.startswith(h)), None)
    if header is None:
        if data.startswith(b'AutoCAD-86 unifont'):
            raise ShxError(tr('Unicode SHX font (unifont) is not supported yet.'))
        if data.startswith(b'AutoCAD-86 bigfont'):
            raise ShxError(tr('Bigfont SHX font is not supported yet.'))
        raise ShxError(tr('Unknown SHX format. AutoCAD-86 shapes 1.0 and 1.1 are supported.'))
    reader = Reader(data[len(header):])
    first, last, count = reader.word(), reader.word(), reader.word()
    if not count:
        raise ShxError(tr('SHX shape index is empty.'))
    table = [(reader.word(), reader.word()) for _ in range(count)]
    if table[0][0] != first or table[-1][0] != last or len({n for n, _ in table}) != count:
        raise ShxError(tr('Corrupt SHX shape index.'))
    result = []
    for number, length in table:
        record = reader.take(length)
        name_bytes, separator, payload = record.partition(b'\x00')
        if not separator:
            raise ShxError(tr('Shape #{0} has no name terminator.', number))
        try:
            name = name_bytes.decode('utf-8')
        except UnicodeDecodeError:
            name = name_bytes.decode('cp1251')
        name = name or tr('Shape {0}', number)
        if number == 0:
            shape = Shape(name=name, description=tr('SHX font header'), source=source,
                          number=number, declared_bytes=len(payload), commands=list(payload))
            shape.warnings.append(tr('Font service data rather than a vector shape.'))
            shape.fingerprint = hashlib.sha256(b'shx-header:' + payload).hexdigest()
            shape.raw = tr('; SHX service record (hex): ') + payload.hex(' ') + '\n'
        else:
            try:
                commands = decode_commands(payload)
                # Canonical SHP fingerprint preserves metadata between source and compiled copies.
                text = f'*{number},{len(commands)},{name}\n' + ','.join(map(str, commands)) + '\n'
                shape = parse_shp_text(text, source)[0]
                shape.raw = tr('; Decoded from SHX; the source file is binary.\n') + text
                shape.description = tr('Compiled shape #{0}', number)
            except ShxError as exc:
                shape = Shape(name=name, description=tr('Compiled shape #{0}', number),
                              source=source, number=number, errors=[str(exc)])
                shape.fingerprint = hashlib.sha256(b'shx-invalid:' + record).hexdigest()
                shape.raw = tr('; Invalid SHX record (hex): ') + record.hex(' ') + '\n'
        shape.kind = 'shx'
        result.append(shape)
    if reader.take(3) != b'EOF' or reader.position != len(reader.data):
        raise ShxError(tr('Corrupt SHX end-of-file marker.'))
    library = {s.number: s for s in result}
    for shape in result:
        shape.library = library
    return result
