# Third-party notices / Сторонние компоненты

PAT Library Manager's original application code is licensed under the MIT
License in `LICENSE`. Third-party libraries, artwork and resource collections
retain their own copyrights and licenses. The MIT license does not relicense
them. Build-specific versions and files are recorded in
`licenses/BUILD_COMPONENTS.json` when a Windows distribution is built.

Собственный код приложения распространяется по MIT. Сторонние библиотеки,
иконки и коллекции ресурсов сохраняют собственные лицензии. Версии компонентов
конкретной сборки записываются в `licenses/BUILD_COMPONENTS.json`.

## Qt, PySide6 and Shiboken

Copyright (C) The Qt Company Ltd. and other contributors.

This application uses Qt through the PySide6 Python bindings and Shiboken.
The LGPL-eligible libraries used here are distributed under the GNU Lesser
General Public License, version 3 (LGPLv3). Their use is covered by that license.
Copies of LGPLv3 and the GPLv3 terms it incorporates are in
`licenses/LGPL-3.0.txt` and `licenses/GPL-3.0.txt`.

- Qt: https://www.qt.io/ and https://code.qt.io/cgit/qt/
- PySide6 / Shiboken: https://code.qt.io/cgit/pyside/pyside-setup.git/
- Qt licensing: https://www.qt.io/licensing/open-source-lgpl-obligations
- Source access and replacement instructions: `SOURCE_CODE.md`.

The project does not intentionally modify the Qt, PySide6 or Shiboken libraries.
The Windows build uses separate DLL/PYD files. You may modify the LGPL-covered
libraries, replace them with interface-compatible versions, and reverse engineer
the application to debug those modifications. Nothing in this application's
terms restricts these rights. Keep replacement libraries compatible with the
Python version, architecture and Qt/PySide ABI recorded for the build.

The build excludes Qt Virtual Keyboard and its plugin. It also excludes the
unused PDF image plugin and nonessential platform/image plugins. This selection
does not remove the license obligations of the remaining libraries or the
third-party code inside Qt. Preserve the component-specific notices from the
matching Qt source distribution; see `licenses/README.md`.

## Python

Copyright (c) 2001 Python Software Foundation; All Rights Reserved.
Python and its bundled code are distributed under the Python license terms
and the additional notices reproduced in `licenses/PYTHON-LICENSE.txt`.

https://www.python.org/

## SQLite

SQLite is in the public domain. The Python sqlite3 wrapper is included in
Python's license notices. No SQLite extensions are intentionally added.

https://www.sqlite.org/copyright.html

## PyInstaller bootloader and runtime hooks

Copyright (c) PyInstaller Development Team and contributors.
PyInstaller uses GPLv2-or-later with its bootloader exception, which permits
distribution of applications under other licenses. The full license and
exception are reproduced in `licenses/PYINSTALLER-COPYING.txt`.

https://pyinstaller.org/en/stable/license.html

## Microsoft Visual C++ runtime

Windows packages may contain Microsoft Visual C++ runtime DLLs supplied with
Python or PySide6. These remain Microsoft components, subject to the applicable
Microsoft redistribution terms, and are not licensed under MIT or LGPL.

https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files

## Icons and artwork

The application credits Magnific on Flaticon for the downloaded interface
icons: https://www.flaticon.com/ru/authors/magnific

This credit identifies the recorded source; it is not a grant of redistribution
rights and is not a substitute for each icon's license. The repository currently
does not contain the original download/license records for those icons.
Before publishing them, obtain and retain the applicable license and attribution
records, or replace them with artwork whose redistribution rights are known.
The original SVG icons `hatch.svg`, `linetype.svg` and `shape.svg` created for
this application are covered by the project MIT license.

## CAD resource files

User-loaded PAT, LIN, SHP and SHX files retain their owners' rights. Loading a
file does not change its license. The project MIT license does not grant rights
to third-party resource collections. The Windows build does not automatically
include the workspace's `std`, resource collections, or user database.
