"""Stable resource and writable data locations for source and frozen builds."""
import os
from pathlib import Path
import sys

SOURCE_ROOT = Path(__file__).resolve().parents[1]


def resource_directory(name):
    if getattr(sys, 'frozen', False):
        external = Path(sys.executable).resolve().parent / name
        if external.is_dir():
            return external
    return SOURCE_ROOT / name


def default_database_path():
    if getattr(sys, 'frozen', False):
        local = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local'))
        return local / 'PAT Library Manager' / 'data' / 'library.db'
    return SOURCE_ROOT / 'data' / 'library.db'
