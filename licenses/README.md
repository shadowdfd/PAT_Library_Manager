# License files / Файлы лицензий

- `../LICENSE`: MIT license for original application code.
- `LGPL-3.0.txt`, `GPL-3.0.txt`: unmodified GNU license texts.
- `PYTHON-LICENSE.txt`: copied from the Python installation used for the build;
  includes its bundled third-party notices.
- `PYINSTALLER-COPYING.txt`: PyInstaller license and bootloader exception.
- `BUILD_COMPONENTS.json`: generated inventory of versions and bundled binaries.

`scripts/package_release.py` copies these materials and the project notices into
the distribution. It records actual build versions and checks that excluded
plugins and Qt Virtual Keyboard are absent. Build inventory is descriptive;
it does not certify license compliance.

Before publishing a binary release, also supply the matching Qt/PySide/Shiboken
source as described in `../SOURCE_CODE.md`, and carry over the third-party
copyright/license notices from that exact Qt build. Those component-specific
notices are not replaced by the LGPL/GPL text. Obtain the original license
records for Flaticon artwork or replace it before redistributing it.

Перед публикацией нужны исходники библиотек точных версий и уведомления о
стороннем коде из соответствующей сборки Qt. Общие тексты LGPL/GPL их не заменяют.
Права на скачанные иконки Flaticon нужно подтвердить отдельно либо заменить иконки.
`BUILD_COMPONENTS.json` — перечень компонентов, а не заключение о соответствии
всей сборки лицензиям.
