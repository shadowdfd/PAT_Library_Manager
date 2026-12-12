# Языковые файлы

`ru.json` — русский, `en.json` — английский. Файлы имеют кодировку UTF-8.
Открывайте их любым текстовым редактором. Изменения загружаются при следующем
запуске приложения или переключении на этот язык.

Структура файла:

```json
{
  "name": "English",
  "messages": {
    "Add folder": "Add folder",
    "Saved: {0}": "Saved: {0}"
  }
}
```

`name` — название языка в переключателе. В `messages` слева находятся ключи
сообщений на английском, справа — переводы. В `en.json` ключи и значения
совпадают. В `ru.json`, например, `"Size unavailable": "Размер недоступен"`.
Исходные строки в коде также английские. Меняйте правую часть; ключи используются в коде.
Сохраняйте параметры `{0}`, `{1}` и спецификаторы, например `{0:,}` или `{0:.1f}`.
Порядок параметров можно менять, но количество и формат каждого должны совпадать.
Не удаляйте HTML-теги, ссылки, расширения файлов и управляющие последовательности
`\n`, если они нужны сообщению. JSON не допускает запятые после последнего элемента.

Для нового языка скопируйте `en.json`, например в `de.json`, задайте `name` и
переведите значения. Приложение автоматически добавит корректный JSON в список.
Идентификатор языка — имя файла без расширения. Выбор сохраняется в настройке
`language` базы библиотеки.

Основной язык — английский: он включается при первом запуске и используется,
если сообщение отсутствует в выбранном переводе. Сохранённый выбор имеет приоритет.
Файлы с ошибками JSON или несовпадающими параметрами не добавляются в список;
при недоступности сохранённого языка включается английский.

Локализуются подписи, меню, подсказки, диалоги и сообщения диагностики приложения.
Имена и описания загруженных ресурсов, пути, категории и пользовательские теги
сохраняются в исходном виде. Диалоги выбора файлов Windows могут использовать
системный язык для собственных элементов операционной системы.

# Language files

`ru.json` contains Russian translations; `en.json` contains English messages.
The files use UTF-8 encoding. Open them in any text editor. Changes take effect
the next time you start the application or switch to that language.

File structure:

```json
{
  "name": "English",
  "messages": {
    "Add folder": "Add folder",
    "Saved: {0}": "Saved: {0}"
  }
}
```

`name` is the language name shown in the language selector. In `messages`, the
keys on the left are the original English messages, and the values on the right
are their translations. In `en.json`, keys and values are identical. For example,
`ru.json` contains `"Size unavailable": "Размер недоступен"`.
The source strings in the code are also English. Edit the values on the right;
the keys are used by the code.

Keep placeholders such as `{0}` and `{1}`, including format specifiers such as
`{0:,}` or `{0:.1f}`. You may reorder placeholders, but the number of occurrences
and the format of each placeholder must match the original message. Preserve
HTML tags, links, file extensions, and escape sequences such as `\n` when the
message needs them. JSON does not allow a trailing comma after the last entry.

To add a language, copy `en.json` to a new file, such as `de.json`, set `name`,
and translate the values. The application automatically adds valid language
files to the selector. The language ID is the filename without its extension.
The selected language is saved in the library database's `language` setting.

English is the default language: it is used on the first launch and as a fallback
when a message is missing from the selected translation. A saved language choice
takes priority. Files with invalid JSON or mismatched placeholders are excluded
from the selector. If the saved language is unavailable, the application uses
English.

Application labels, menus, tooltips, dialogs, and diagnostic messages are
translated. Loaded resource names and descriptions, paths, categories, and
user-defined tags remain in their original form. Windows file dialogs may use
the system language for their operating system controls.
