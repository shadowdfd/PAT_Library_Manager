from __future__ import annotations
from .i18n import tr
from dataclasses import dataclass, field
from pathlib import Path
import hashlib

@dataclass
class LineFamily:
    angle: float
    x: float
    y: float
    dx: float
    dy: float
    dashes: tuple[float, ...] = ()

@dataclass
class Pattern:
    name: str
    description: str
    families: list[LineFamily] = field(default_factory=list)
    source: str = ""
    raw: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    fingerprint: str = ""

def _numbers(line: str) -> list[float]:
    return [float(part.strip()) for part in line.split(",")]

def parse_pat_text(text: str, source: str = "") -> list[Pattern]:
    patterns: list[Pattern] = []
    current: Pattern | None = None
    raw_lines: list[str] = []

    def finish():
        nonlocal current, raw_lines
        if current is not None:
            current.raw = "\n".join(raw_lines).strip() + "\n"
            canonical = "\n".join(
                [current.name.strip().upper()] +
                [",".join(f"{v:.12g}" for v in
                    (f.angle, f.x, f.y, f.dx, f.dy, *f.dashes))
                 for f in current.families]
            )
            current.fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if not current.families:
                current.errors.append(tr('Definition contains no line families.'))
            patterns.append(current)
        current, raw_lines = None, []

    for lineno, original in enumerate(text.splitlines(), 1):
        line = original.split(";", 1)[0].strip()
        if not line:
            continue
        if line.startswith("*"):
            finish()
            header = line[1:]
            name, sep, desc = header.partition(",")
            name = name.strip()
            current = Pattern(name=name, description=desc.strip() if sep else "", source=source)
            raw_lines = [original]
            if not name:
                current.errors.append(tr('Line {0}: empty definition name.', lineno))
            if len(name) > 31:
                current.warnings.append(tr('Line {0}: name exceeds 31 characters.', lineno))
            continue
        if current is None:
            continue
        raw_lines.append(original)
        try:
            values = _numbers(line)
            if len(values) < 5:
                raise ValueError(tr('expected at least 5 numeric parameters'))
            if len(values) > 11:
                current.warnings.append(tr('Line {0}: dash sequence contains more than 6 elements.', lineno))
            family = LineFamily(*values[:5], tuple(values[5:]))
            if abs(family.dx) < 1e-12 and abs(family.dy) < 1e-12:
                current.errors.append(tr('Line {0}: both offsets are zero.', lineno))
            if not all(map(lambda x: abs(x) < 1e12, values)):
                current.errors.append(tr('Line {0}: parameter outside the safe range.', lineno))
            current.families.append(family)
        except (ValueError, TypeError) as exc:
            current.errors.append(tr('Line {0}: {1}', lineno, exc))

    finish()
    return patterns

def read_pat_file(path: str | Path) -> list[Pattern]:
    p = Path(path)
    data = p.read_bytes()
    for encoding in ("utf-8-sig", "cp1251", "latin-1"):
        try:
            return parse_pat_text(data.decode(encoding), str(p))
        except UnicodeDecodeError:
            pass
    return parse_pat_text(data.decode("utf-8", errors="replace"), str(p))
