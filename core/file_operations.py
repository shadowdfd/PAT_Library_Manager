from .i18n import tr
import os
from pathlib import Path
from .cad_resources import SUPPORTED_EXTENSIONS


def move_pat_files(sources, destination, roots):
    """Move distinct CAD resource files without overwriting files."""
    sources = list(dict.fromkeys(Path(source).resolve() for source in sources))
    if not sources:
        raise ValueError(tr('Select PAT, SHP, SHX or LIN files to move.'))
    destination = Path(destination).resolve()
    roots = [Path(root).resolve() for root in roots]
    if not any(all(source.is_relative_to(root) for source in sources)
               and destination.is_relative_to(root) for root in roots):
        raise ValueError(tr('Select files and a subfolder within a single connected folder.'))
    if not destination.is_dir():
        raise ValueError(tr('Destination folder does not exist.'))
    common = Path(os.path.commonpath([source.parent for source in sources]))
    if destination == common or not destination.is_relative_to(common):
        raise ValueError(tr('Select a subfolder inside the common directory of the selected files.'))
    pairs = []
    names = set()
    for source in sources:
        if source.suffix.lower() not in SUPPORTED_EXTENSIONS or not source.is_file():
            raise ValueError(tr('PAT/SHP/SHX/LIN file not found: {0}', source))
        if destination == source.parent:
            raise ValueError(tr('File is already in the selected folder: {0}', source.name))
        target = destination / source.name
        if target.exists() or source.name.casefold() in names:
            raise ValueError(tr('A file with this name already exists in the destination folder: {0}', source.name))
        names.add(source.name.casefold())
        pairs.append((source, target))
    moved = []
    try:
        for source, target in pairs:
            if target.exists():
                raise FileExistsError(tr('File already exists: {0}', target))
            source.rename(target)
            moved.append((source, target))
    except OSError as exc:
        rollback_errors = []
        for source, target in reversed(moved):
            try:
                if source.exists():
                    raise FileExistsError(str(source))
                target.rename(source)
            except OSError as rollback:
                rollback_errors.append(f"{target} → {source}: {rollback}")
        message = tr('Could not move files: {0}', exc)
        if rollback_errors:
            message += tr('\nCould not restore files to their original locations:\n') + '\n'.join(rollback_errors)
        raise OSError(message) from exc
    return dict(pairs)
