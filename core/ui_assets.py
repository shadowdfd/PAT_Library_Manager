"""Named interface icons, configured by assets/icons.json."""

import json
from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from .runtime_paths import resource_directory


ASSETS_DIR = resource_directory('assets')


class IconLibrary:
    def __init__(self, directory=ASSETS_DIR):
        self.directory = Path(directory).resolve()
        try:
            mapping = json.loads((self.directory / 'icons.json').read_text(encoding='utf-8-sig'))
            self.mapping = mapping if isinstance(mapping, dict) else {}
        except (OSError, ValueError):
            self.mapping = {}

    def icon(self, name):
        filename = self.mapping.get(name)
        if not isinstance(filename, str) or not filename:
            return QIcon()
        path = (self.directory / filename).resolve()
        if not path.is_relative_to(self.directory) or not path.is_file():
            return QIcon()
        return QIcon(str(path))

    def apply(self, target, name, size=20, icon_only=False):
        """Supports buttons, actions and other Qt objects exposing setIcon."""
        icon = self.icon(name)
        if icon.isNull():
            return False
        target.setIcon(icon)
        if hasattr(target, 'setIconSize'):
            target.setIconSize(QSize(size, size))
        if icon_only:
            target.setAccessibleName(target.text())
            target.setText('')
        return True
