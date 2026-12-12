"""UTF-8 JSON language catalogs keyed by the original English messages."""
from collections import Counter
import json
from pathlib import Path
from string import Formatter
from .runtime_paths import resource_directory

LANGUAGES_DIR = resource_directory('languages')
DEFAULT_LANGUAGE = 'en'
_language = DEFAULT_LANGUAGE
_messages = {}
_fallback_messages = {}


def _fields(text):
    return Counter((name, spec, conversion) for _, name, spec, conversion in Formatter().parse(text)
                   if name is not None)


def load_catalog(path):
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or not isinstance(data.get('name'), str):
        raise ValueError('Language catalog needs a name and messages object')
    messages = data.get('messages')
    if not isinstance(messages, dict):
        raise ValueError('Language catalog needs a messages object')
    for key, value in messages.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError('Translations must be strings')
        if _fields(key) != _fields(value):
            raise ValueError(f'Translation placeholders differ: {key}')
    return data


def available_languages(directory=LANGUAGES_DIR):
    languages = []
    for path in sorted(Path(directory).glob('*.json')):
        try:
            catalog = load_catalog(path)
            languages.append((path.stem, catalog['name']))
        except (OSError, ValueError):
            continue
    return languages


def set_language(code, directory=LANGUAGES_DIR):
    global _language, _messages, _fallback_messages
    try:
        _fallback_messages = load_catalog(Path(directory) / f'{DEFAULT_LANGUAGE}.json')['messages']
    except (OSError, ValueError):
        try:
            _fallback_messages = load_catalog(LANGUAGES_DIR / f'{DEFAULT_LANGUAGE}.json')['messages']
        except (OSError, ValueError):
            _fallback_messages = {}  # English source strings work without catalogs.
    # Select only catalog IDs discovered inside the language directory.
    codes = dict(available_languages(directory))
    code = code if code in codes else DEFAULT_LANGUAGE
    try:
        catalog = load_catalog(Path(directory) / f'{code}.json')
    except (OSError, ValueError):
        _language, _messages = DEFAULT_LANGUAGE, _fallback_messages
    else:
        _language, _messages = code, catalog['messages']
    return _language


def current_language():
    return _language


def tr(source, *args):
    text = _messages.get(source, _fallback_messages.get(source, source))
    return text.format(*args) if args else text


def configure_qt_language(app):
    """Translate Qt standard dialog buttons as well as our own labels."""
    from PySide6.QtCore import QTranslator, QLocale

    class StandardButtons(QTranslator):
        def isEmpty(self):
            return False

        def translate(self, context, sourceText, disambiguation=None, n=-1):
            keys = {'Close': 'Close', 'Cancel': 'Cancel', 'Apply': 'Apply',
                    'Save': 'Save', 'Save All': 'Save', 'Discard': 'Discard',
                    'Yes': 'Yes', 'No': 'No', 'Open': 'Open…', 'Reset': 'Reset',
                    'Help': 'Help', 'OK': 'OK'}
            key = keys.get(sourceText.replace('&', ''))
            return tr(key) if key else ''

    previous = getattr(app, '_language_translator', None)
    if previous:
        app.removeTranslator(previous)
    QLocale.setDefault(QLocale(_language))
    app._language_translator = StandardButtons(app)
    app.installTranslator(app._language_translator)


set_language(DEFAULT_LANGUAGE)
