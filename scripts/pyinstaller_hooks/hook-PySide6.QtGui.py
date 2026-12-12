"""Collect desktop GUI plugins without unused Virtual Keyboard/PDF plugins."""

from PyInstaller.utils.hooks.qt import add_qt6_dependencies


hiddenimports, binaries, datas = add_qt6_dependencies(__file__)

# Keep the Windows desktop/offscreen platform backends and formats used by the
# app. Filtering before PyInstaller's binary dependency scan prevents unused
# plugins from pulling QtVirtualKeyboard, QtPdf and QtQuick into the package.
ALLOWED_PLUGINS = {
    'qwindows.dll', 'qoffscreen.dll', 'qminimal.dll',
    'qmodernwindowsstyle.dll', 'qsvgicon.dll', 'qsvg.dll',
    'qgif.dll', 'qico.dll', 'qjpeg.dll',
}
binaries = [(source, destination) for source, destination in binaries
            if source.replace('\\', '/').rsplit('/', 1)[-1].lower() in ALLOWED_PLUGINS]
