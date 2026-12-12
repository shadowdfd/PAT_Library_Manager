"""Copy release documentation and record the actual Windows binary inventory."""

import hashlib
from importlib.metadata import distribution, version
import json
from pathlib import Path
import platform
import shutil
import sys

from PySide6.QtCore import qVersion


ROOT = Path(__file__).resolve().parents[1]


def package_release(destination):
    destination = Path(destination).resolve()
    executable = destination / 'PAT_Library_Manager.exe'
    if not executable.is_file():
        raise FileNotFoundError(executable)
    binaries = sorted(p for p in destination.rglob('*')
                      if p.suffix.lower() in ('.dll', '.pyd', '.exe'))
    forbidden = [p for p in binaries if 'virtualkeyboard' in p.name.lower()
                 or p.name.lower() in ('qpdf.dll', 'qt6pdf.dll')]
    if forbidden:
        raise RuntimeError(f'Unexpected excluded components: {forbidden}')
    license_dir = ROOT / 'licenses'
    for name in ('LGPL-3.0.txt', 'GPL-3.0.txt'):
        if not (license_dir / name).is_file():
            raise FileNotFoundError(license_dir / name)

    python_license = Path(sys.base_prefix) / 'LICENSE.txt'
    shutil.copy2(python_license, license_dir / 'PYTHON-LICENSE.txt')
    pyinstaller = distribution('pyinstaller')
    copying = next(p for p in pyinstaller.files
                   if p.as_posix().endswith('/licenses/COPYING.txt'))
    shutil.copy2(pyinstaller.locate_file(copying), license_dir / 'PYINSTALLER-COPYING.txt')
    for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'SOURCE_CODE.md', 'README.md'):
        shutil.copy2(ROOT / name, destination / name)
    for name in ('licenses', 'languages', 'assets'):
        shutil.copytree(ROOT / name, destination / name, dirs_exist_ok=True)

    inventory = {
        'application_license': 'MIT (original code only)',
        'python': platform.python_version(),
        'architecture': platform.machine(),
        'qt': qVersion(),
        'packages': {name: version(name) for name in
                     ('PySide6', 'PySide6_Essentials', 'PySide6_Addons', 'shiboken6', 'pyinstaller')},
        'library_modifications': 'No intentional modifications by this project',
        'source_archives_included': False,
        'release_requirements': [
            'Supply complete corresponding library sources; see SOURCE_CODE.md',
            'Include matching Qt third-party component notices',
            'Verify Flaticon artwork redistribution permissions or replace artwork',
        ],
        'binaries': [{'path': p.relative_to(destination).as_posix(),
                      'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
                     for p in binaries],
    }
    (destination / 'licenses' / 'BUILD_COMPONENTS.json').write_text(
        json.dumps(inventory, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Packaged notices and inventory: {destination}')


if __name__ == '__main__':
    package_release(sys.argv[1] if len(sys.argv) > 1 else ROOT / 'dist' / 'PAT_Library_Manager')
