"""AutoCAD resource readers: PAT, LIN and SHP/SHX vector shapes."""
from __future__ import annotations
from .i18n import tr

from dataclasses import dataclass, field
import hashlib
import math
from pathlib import Path
import re

from .pat_parser import Pattern, read_pat_file

SUPPORTED_EXTENSIONS = {'.pat', '.lin', '.shp', '.shx'}


@dataclass
class LineElement:
    length: float = 0
    text: str | None = None
    shape: str | None = None
    style: str = ''
    scale: float = 1
    rotation: float = 0
    x: float = 0
    y: float = 0
    absolute_rotation: bool = False


@dataclass
class Linetype(Pattern):
    elements: list[LineElement] = field(default_factory=list)
    shape_files: dict[str, dict[str, Shape]] = field(default_factory=dict, repr=False)
    kind: str = 'lin'


@dataclass
class Shape(Pattern):
    number: int = 0
    commands: list[int] = field(default_factory=list)
    declared_bytes: int = 0
    library: dict[int, Shape] = field(default_factory=dict, repr=False)
    kind: str = 'shp'


def read_text(path):
    data = Path(path).read_bytes()
    for encoding in ('utf-8-sig', 'cp1251', 'latin-1'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue


def _strip_comment(line):
    quoted = False
    for i, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == ';' and not quoted:
            return line[:i].strip()
    return line.strip()


def _tokens(line):
    """Split commas outside quoted strings and complex LIN elements."""
    result, start, depth, quoted = [], 0, 0, False
    for i, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif not quoted:
            if char == '[':
                depth += 1
            elif char == ']':
                depth -= 1
            elif char == ',' and depth == 0:
                result.append(line[start:i].strip())
                start = i + 1
            if depth < 0:
                raise ValueError(tr('extra closing bracket'))
    if quoted or depth:
        raise ValueError(tr('unterminated string or bracket'))
    result.append(line[start:].strip())
    return result


def _number(text):
    value = float(text)
    if not math.isfinite(value) or abs(value) > 1e9:
        raise ValueError(tr('number outside the supported range'))
    return value


def _angle(text):
    if text.lower().endswith('r'):
        return math.degrees(_number(text[:-1]))
    if text.lower().endswith('g'):
        return _number(text[:-1]) * .9
    return _number(text.rstrip('dD'))


def _lin_records(text):
    pending, first = [], 0
    for lineno, original in enumerate(text.splitlines(), 1):
        line = _strip_comment(original)
        if not line:
            if pending:
                pending.append(original)
            continue
        if line.startswith('*'):
            if pending:
                yield first, '\n'.join(pending), '\n'.join(_strip_comment(p) for p in pending)
                pending = []
            yield lineno, original, line
        else:
            if not pending:
                first = lineno
            elif lineno > first + len(pending):
                pending.extend([''] * (lineno - first - len(pending)))
            pending.append(original)
    if pending:
        yield first, '\n'.join(pending), '\n'.join(_strip_comment(p) for p in pending)


def parse_lin_text(text, source=''):
    result, current, raw = [], None, []

    def finish():
        if current is None:
            return
        current.raw = '\n'.join(raw) + '\n'
        canonical = repr([(e.length, e.text, e.shape, e.style, e.scale,
                           e.rotation, e.x, e.y, e.absolute_rotation) for e in current.elements])
        current.fingerprint = hashlib.sha256(('lin:' + current.name.upper() + canonical).encode()).hexdigest()
        if not current.elements:
            current.errors.append(tr('No linetype sequence.'))
        if current.elements and sum(abs(e.length) for e in current.elements) <= 1e-9:
            current.errors.append(tr('Linetype repeat length must be greater than zero.'))
        result.append(current)

    for lineno, original, line in _lin_records(text):
        if line.startswith('*'):
            finish()
            name, _, description = line[1:].partition(',')
            current = Linetype(name=name.strip(), description=description.strip(), source=source)
            raw = [original]
            if not current.name:
                current.errors.append(tr('Line {0}: empty name.', lineno))
            continue
        if current is None:
            continue
        raw.append(original)
        error_line = lineno
        try:
            if current.elements:
                raise ValueError(tr('extra linetype definition line'))
            parts = _tokens(line)
            if parts[0].upper() != 'A':
                raise ValueError(tr('expected alignment A'))
            offset = line.find(',') + 1
            for token in parts[1:]:
                position = line.find(token, offset)
                error_line = lineno + line.count('\n', 0, position)
                offset = position + len(token) + 1
                if not token.startswith('['):
                    current.elements.append(LineElement(length=_number(token)))
                    continue
                fields = _tokens(token[1:-1])
                if len(fields) < 2:
                    raise ValueError(tr('complex element is missing a text style or shape file'))
                element = LineElement(style=fields[1].strip('"'))
                if fields[0].startswith('"'):
                    element.text = fields[0].strip('"')
                    message = tr('Text uses a system font: the AutoCAD text style is not loaded in the preview.')
                    if message not in current.warnings:
                        current.warnings.append(message)
                else:
                    element.shape = fields[0]
                for option in fields[2:]:
                    key, sep, value = option.partition('=')
                    key = key.strip().upper()
                    if not sep or key not in ('S', 'R', 'A', 'U', 'X', 'Y'):
                        raise ValueError(tr('unsupported parameter {0}', option))
                    if key in ('R', 'A', 'U'):
                        element.rotation = _angle(value)
                        element.absolute_rotation = key == 'A'
                    else:
                        setattr(element, {'S': 'scale', 'X': 'x', 'Y': 'y'}[key], _number(value))
                if element.scale <= 0:
                    raise ValueError(tr('complex element scale must be positive'))
                current.elements.append(element)
        except ValueError as exc:
            current.errors.append(tr('Line {0}: {1}', error_line, exc))
    finish()
    return result


def _shape_integer(token):
    token = token.strip()
    # SHP uses a leading zero for hexadecimal bytes (e.g. 01C).
    unsigned = token.lstrip('+-')
    return int(token, 16 if len(unsigned) > 1 and unsigned.startswith('0') else 10)


def _shape_commands(text):
    # Parentheses group operands in SHP source; they do not occupy bytes.
    tokens = re.findall(r'[(),]|[+-]?[0-9][0-9a-fA-FxX]*', text)
    if ''.join(tokens) != re.sub(r'\s+', '', text):
        raise ValueError(tr('invalid shape code'))
    index = 0

    def sequence(group=False, depth=0):
        nonlocal index
        if depth > 16:
            raise ValueError(tr('too many nested parentheses'))
        values = []
        expect_value = True
        while index < len(tokens):
            token = tokens[index]
            index += 1
            if token == ')':
                if not group or expect_value:
                    raise ValueError(tr('extra parenthesis or empty group'))
                return values
            if expect_value:
                if token == ',':
                    raise ValueError(tr('missing number'))
                if token == '(':
                    values.extend(sequence(True, depth + 1))
                else:
                    values.append(_shape_integer(token))
            elif token != ',':
                raise ValueError(tr('expected a comma'))
            expect_value = not expect_value
        if group:
            raise ValueError(tr('unclosed parenthesis'))
        return values

    return sequence()


def _shape_error_line(text):
    """Locate the first bad operand/separator for editor diagnostics."""
    pattern = r'\s*([(),]|[+-]?[0-9][0-9a-fA-FxX]*)'
    position, stack, expect_value = 0, [], True
    while position < len(text):
        if not text[position:].strip():
            break
        match = re.match(pattern, text[position:])
        if not match:
            return text.count('\n', 0, position) + 1
        token = match[1]
        line = text.count('\n', 0, position + match.start(1)) + 1
        position += match.end()
        if token == '(' and expect_value:
            stack.append(line)
        elif token == ')' and stack and not expect_value:
            stack.pop()
        elif token == ',' and not expect_value:
            expect_value = True
        elif expect_value and token not in ('(', ')', ','):
            try:
                _shape_integer(token)
            except ValueError:
                return line
            expect_value = False
        else:
            return line
    return stack[-1] if stack else max(1, text.count('\n') + 1)


def parse_shp_text(text, source=''):
    result, current, raw = [], None, []
    header_line = 1

    def finish():
        if current is None:
            return
        current.raw = '\n'.join(raw) + '\n'
        body = '\n'.join(_strip_comment(s) for s in raw[1:])
        try:
            current.commands = _shape_commands(body)
        except ValueError as exc:
            current.errors.append(tr('Line {0}: invalid shape code: {1}.', header_line + _shape_error_line(body), exc))
        current.fingerprint = hashlib.sha256(
            f'shp:{current.number}:{current.name}:{current.commands}'.encode()).hexdigest()
        if not current.commands or current.commands[-1] != 0:
            current.errors.append(tr('Shape definition must end with opcode 0.'))
        if current.declared_bytes != len(current.commands):
            current.warnings.append(tr('Declared byte count differs from the definition length.'))
        result.append(current)

    for lineno, original in enumerate(text.splitlines(), 1):
        line = _strip_comment(original)
        if not line:
            if current is not None:
                raw.append(original)
            continue
        if line.startswith('*'):
            finish()
            header_line = lineno
            current = None
            raw = [original]
            try:
                fields = line[1:].split(',', 2)
                number = _shape_integer(fields[0])
                count = int(fields[1])
                name = fields[2].strip()
                current = Shape(name=name or tr('Shape {0}', number), description=tr('Shape #{0}', number),
                                source=source, number=number, declared_bytes=count)
                if number == 0:
                    current.warnings.append(tr('SHP font header: service data rather than a shape.'))
            except (ValueError, IndexError):
                current = Shape(name=line[1:], description=tr('Invalid SHP header'), source=source)
                current.errors.append(tr('Line {0}: expected *number,byte_count,name.', lineno))
            continue
        if current is None:
            continue
        raw.append(original)
    finish()
    library = {s.number: s for s in result}
    for shape in result:
        shape.library = library
    return result


def read_resource_file(path):
    path = Path(path)
    if path.suffix.lower() == '.pat':
        return read_pat_file(path)
    if path.suffix.lower() == '.lin':
        return parse_lin_text(read_text(path), str(path))
    if path.suffix.lower() == '.shp':
        return parse_shp_text(read_text(path), str(path))
    if path.suffix.lower() == '.shx':
        from .shx_reader import ShxError, parse_shx_bytes
        data = path.read_bytes()
        try:
            return parse_shx_bytes(data, str(path))
        except ShxError as exc:
            resource = Shape(name=path.name, description=tr('Could not read SHX'),
                             source=str(path), errors=[str(exc)], kind='shx')
            resource.fingerprint = hashlib.sha256(b'shx-file:' + data).hexdigest()
            return [resource]
    raise ValueError(tr('Unsupported format: {0}', path.suffix))


def bind_shape_files(resources, preferred_directory=None):
    """Resolve LIN SHX/SHP references, preferring files beside the LIN file."""
    libraries = {}
    for resource in resources:
        if isinstance(resource, Shape):
            libraries.setdefault(Path(resource.source).resolve(), {})[resource.name.casefold()] = resource
    for line in (r for r in resources if isinstance(r, Linetype)):
        for element in line.elements:
            if element.shape is None:
                continue
            reference = Path(element.style.replace('\\', '/'))
            names = {reference.with_suffix(ext).name.casefold() for ext in ('.shp', '.shx')}
            candidates = [p for p in libraries if p.name.casefold() in names]
            local = [p for p in candidates if p.parent == Path(line.source).resolve().parent]
            preferred = ([p for p in candidates if p.parent == Path(preferred_directory).resolve()]
                         if preferred_directory is not None else [])
            candidates = local or preferred or candidates
            # The compiled file is authoritative when both source and SHX exist.
            compiled = [p for p in candidates if p.suffix.lower() == '.shx']
            candidates = compiled or candidates
            if len(candidates) == 1:
                line.shape_files[element.style.casefold()] = libraries[candidates[0]]
            library = line.shape_files.get(element.style.casefold(), {})
            if element.shape.casefold() not in library:
                line.warnings.append(tr('Shape {0} from {1} was not found. The preview requires an SHX or SHP in the connected folders.', element.shape, element.style))
            elif library[element.shape.casefold()].errors:
                line.warnings.append(tr('Shape {0} from {1} contains errors.', element.shape, element.style))
