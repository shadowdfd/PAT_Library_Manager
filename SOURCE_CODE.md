# Library source code and replacement / Исходники библиотек и замена

## Source distribution for a binary release

`LICENSE` covers the application's original code. Qt/PySide6/Shiboken source
availability is a separate obligation when distributing their binaries.

For each public binary release, provide the complete corresponding source of
the LGPL libraries actually shipped, including required build scripts, patches,
and the third-party source incorporated in those libraries. One practical route
for a GitHub release is to upload these archives alongside the binary with
equivalent access and identify them in the release description. Preserve the
upstream license/attribution files. Record archive names, exact upstream tags
or commits, and SHA-256 hashes. Do not substitute sources of a different version.

Official starting points (these are not a claim that source archives have
already been uploaded for this application's releases):

- Qt source archives: https://download.qt.io/official_releases/qt/
- Qt source repositories: https://code.qt.io/cgit/qt/
- Qt for Python sources: https://download.qt.io/official_releases/QtForPython/
- PySide6 and Shiboken repository: https://code.qt.io/cgit/pyside/pyside-setup.git/
- Qt build instructions: https://doc.qt.io/qt-6/build-sources.html
- PySide build instructions: https://doc.qt.io/qtforpython-6/building_from_source/index.html

Check the actual Qt version and binary inventory in
`licenses/BUILD_COMPONENTS.json`. Core/Gui/Widgets/Network are in qtbase; SVG is
in qtsvg. Any additional shipped modules must have their corresponding source
included as well. PySide6 and Shiboken are built from pyside-setup. Versions can
differ between Qt, Python and the bindings, so use the recorded versions.

The files in this repository are not a written source offer under GPL section
6(b). No contact address, future hosting commitment or already available source
release is implied. Before publishing binaries, attach the required source
archives or implement another applicable GPLv3 section 6 distribution method.

## Replacing libraries on Windows

1. Keep a backup of the application directory and your library database.
2. Build compatible replacement Qt/PySide6/Shiboken libraries from their source.
   Match the build's architecture, Python ABI and Qt/PySide ABI. Keep the same
   library names and expected interfaces.
3. Close the application. Replace the relevant DLL/PYD files and, if needed,
   plugins in `_internal/PySide6` and `_internal/shiboken6`. Keep compatible
   dependencies together. The build inventory lists their relative paths.
4. Run `PAT_Library_Manager.exe`. The application has no intentional signature
   or checksum restriction on these replacements. This is not a guarantee that
   arbitrary incompatible builds will work.

Application source can also be run using Python: install `requirements.txt`
in an environment with compatible replacement libraries and run `python main.py`.
To rebuild the executable, install `requirements-build.txt` and run `build.ps1`.

Modification of LGPL library portions and reverse engineering to debug those
modifications are permitted. Keep the LGPL/GPL notices with redistributed copies.

## По-русски

Перед публикацией EXE приложите к тому же GitHub Release полные исходники
распространяемых LGPL-библиотек точных версий со скриптами сборки, изменениями
и включённым сторонним кодом. Укажите имена архивов, версии/коммиты и SHA-256.
Ссылки выше помогают найти исходники, но сами по себе не означают, что обязательство
по их предоставлению уже выполнено. Этот документ не является письменным
предложением предоставить исходники в будущем.

Для замены библиотек закройте приложение и замените совместимые DLL/PYD и плагины
в `_internal/PySide6` и `_internal/shiboken6`. Версии и пути указаны в
`licenses/BUILD_COMPONENTS.json`. Изменение LGPL-библиотек и обратная разработка
для отладки таких изменений разрешены.
