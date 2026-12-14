"""Live text editor for PAT/LIN/SHP with shared library shape resolution."""
from __future__ import annotations
from .i18n import tr

from pathlib import Path
import re

from PySide6.QtCore import Qt, QTimer, Signal, QSaveFile, QIODevice, QRect, QSize
from PySide6.QtGui import QFontDatabase, QKeySequence, QPixmap, QShortcut, QTextCursor, QPainter, QPalette
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QHBoxLayout,
    QLabel, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QSizePolicy, QSplitter, QVBoxLayout, QWidget,
)

from .cad_geometry import ShapeError, shape_segments
from .cad_resources import (Linetype, Shape, bind_shape_files, parse_lin_text,
                            parse_shp_text, read_resource_file)
from .pat_parser import parse_pat_text
from .resource_renderer import render_resource
from .shx_writer import CompileError, compile_shp_text


TEMPLATES = {
    'pat': '*NEW_HATCH, New hatch\n0,0,0,0,1\n',
    'lin': '*NEW_LINE, New linetype\nA,1,-0.5\n',
    'shp': '*1,5,NEW_SHAPE\n010,014,018,01C,0\n',
}
PARSERS = {'pat': parse_pat_text, 'lin': parse_lin_text, 'shp': parse_shp_text}
FILE_FILTER = 'AutoCAD resources (*.pat *.lin *.shp);;All files (*)'


def save_compiled_shx(parent, data, suggestion):
    """Choose an SHX destination and atomically save compiled bytes."""
    filename, _ = QFileDialog.getSaveFileName(parent, tr('Compile shapes to SHX'),
                                            str(suggestion), tr('Compiled shapes (*.shx)'))
    if not filename:
        return None
    path = Path(filename).resolve()
    if not path.suffix:
        path = path.with_suffix('.shx')
    if path.suffix.lower() != '.shx':
        QMessageBox.warning(parent, tr('File format'), tr('Use the .shx extension for compiled shapes.'))
        return None
    output = QSaveFile(str(path))
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        QMessageBox.warning(parent, tr('Could not write SHX'), output.errorString())
        return None
    if output.write(data) != len(data):
        output.cancelWriting()
        QMessageBox.warning(parent, tr('Could not write SHX'), output.errorString())
        return None
    if not output.commit():
        QMessageBox.warning(parent, tr('Could not write SHX'), output.errorString())
        return None
    return path


class LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setAccessibleName(tr('Line numbers'))

    def sizeHint(self):
        return QSize(self.editor.line_number_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_line_numbers(event)


class NumberedTextEdit(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.line_numbers = LineNumberArea(self)
        self.blockCountChanged.connect(self.update_number_margin)
        self.updateRequest.connect(self.update_number_area)
        self.update_number_margin()

    def line_number_width(self):
        digits = len(str(max(1, self.blockCount())))
        return 12 + self.fontMetrics().horizontalAdvance('9') * digits

    def update_number_margin(self, *_):
        self.setViewportMargins(self.line_number_width(), 0, 0, 0)
        rect = self.contentsRect()
        self.line_numbers.setGeometry(QRect(rect.left(), rect.top(), self.line_number_width(), rect.height()))
        self.line_numbers.update()

    def update_number_area(self, rect, dy):
        if dy:
            self.line_numbers.scroll(0, dy)
        else:
            self.line_numbers.update(0, rect.y(), self.line_numbers.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self.update_number_margin()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_number_margin()

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, 'line_numbers'):
            self.update_number_margin()

    def paint_line_numbers(self, event):
        painter = QPainter(self.line_numbers)
        painter.fillRect(event.rect(), self.palette().color(QPalette.ColorRole.AlternateBase))
        painter.setPen(self.palette().color(QPalette.ColorRole.Text))
        painter.setFont(self.font())
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid() and top <= event.rect().bottom():
            height = self.blockBoundingRect(block).height()
            if block.isVisible() and top + height >= event.rect().top():
                painter.drawText(0, round(top), self.line_numbers.width() - 6,
                                 self.fontMetrics().height(), Qt.AlignmentFlag.AlignRight,
                                 str(block.blockNumber() + 1))
            block = block.next()
            top += height
        painter.end()


class EditorPreview(QLabel):
    zoomRequested = Signal(float)
    resized = Signal()

    def __init__(self):
        super().__init__(tr('Preview'))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(240, 150)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setStyleSheet('background: white; border: 1px solid #aaa;')
        self.setToolTip(tr('Mouse wheel — change zoom'))

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:
            self.zoomRequested.emit(1.2 ** (delta / 120))
            event.accept()
        else:
            super().wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()


class ResourceEditor(QDialog):
    fileSaved = Signal(str)

    def __init__(self, parent=None, *, working_directory=None, roots=(), source=None,
                 selected_name=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(1000, 850)
        self.working_directory = Path(working_directory or Path.cwd()).resolve()
        self.roots = [Path(p).resolve() for p in roots]
        self.path = None
        self.encoding = 'utf-8'
        self.original_bytes = None
        self.resources = []
        self.header_lines = []
        self.dependency_cache = {}
        self.preferred_name = selected_name
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(250)
        self.preview_timer.timeout.connect(self.rebuild)
        self.paint_timer = QTimer(self)
        self.paint_timer.setSingleShot(True)
        self.paint_timer.setInterval(40)
        self.paint_timer.timeout.connect(self.render_preview)

        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.format = QComboBox()
        for label, kind in ((tr('PAT hatch'), 'pat'), (tr('LIN linetype'), 'lin'), (tr('SHP shape'), 'shp')):
            self.format.addItem(label, kind)
        self.format.setToolTip(tr('Text format for a new document'))
        self.new_button = QPushButton(tr('New'))
        self.open_button = QPushButton(tr('Open…'))
        self.save_button = QPushButton(tr('Save'))
        self.save_as_button = QPushButton(tr('Save as…'))
        self.compile_button = QPushButton(tr('Compile SHX…'))
        self.compile_button.setToolTip(tr('Create SHX from all shapes in the current SHP text'))
        self.compile_button.setEnabled(False)
        for widget in (self.format, self.new_button, self.open_button, self.save_button,
                       self.save_as_button, self.compile_button):
            toolbar.addWidget(widget)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        self.location = QLabel()
        self.location.setWordWrap(True)
        layout.addWidget(self.location)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        top = QWidget()
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        controls = QHBoxLayout()
        controls.addWidget(QLabel(tr('Definition:')))
        self.definitions = QComboBox()
        self.definitions.setMinimumContentsLength(12)
        self.definitions.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        controls.addWidget(self.definitions, 1)
        self.fit = QCheckBox(tr('Fit'))
        self.fit.setChecked(True)
        controls.addWidget(self.fit)
        self.zoom = QDoubleSpinBox()
        self.zoom.setRange(10, 10000)
        self.zoom.setDecimals(1)
        self.zoom.setSuffix(' %')
        self.zoom.setValue(100)
        self.zoom.setKeyboardTracking(False)
        minus, plus, reset = QPushButton('−'), QPushButton('+'), QPushButton(tr('Reset'))
        minus.setFixedWidth(30)
        plus.setFixedWidth(30)
        for widget in (minus, self.zoom, plus, reset):
            controls.addWidget(widget)
        controls.addWidget(QLabel(tr('Line width:')))
        self.line_width = QDoubleSpinBox()
        self.line_width.setRange(0.1, 10.0)
        self.line_width.setDecimals(1)
        self.line_width.setSingleStep(0.1)
        self.line_width.setSuffix(' px')
        self.line_width.setValue(1.0)
        self.line_width.setKeyboardTracking(False)
        self.line_width.setToolTip(tr('Preview stroke width; does not change the definition text'))
        controls.addWidget(self.line_width)
        top_layout.addLayout(controls)
        self.preview = EditorPreview()
        top_layout.addWidget(self.preview, 1)
        self.splitter.addWidget(top)
        bottom = QWidget()
        bottom_layout = QVBoxLayout(bottom)
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        self.cursor_status = QLabel()
        bottom_layout.addWidget(self.cursor_status)
        self.text = NumberedTextEdit()
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        bottom_layout.addWidget(self.text, 1)
        self.splitter.addWidget(bottom)
        self.splitter.setSizes([370, 300])
        layout.addWidget(self.splitter, 1)
        self.summary = QLabel()
        layout.addWidget(self.summary)
        self.diagnostics = QListWidget()
        self.diagnostics.setMaximumHeight(135)
        self.diagnostics.setToolTip(tr('Click a message to go to its line'))
        layout.addWidget(self.diagnostics)
        self.new_button.clicked.connect(self.new_document)
        self.open_button.clicked.connect(self.open_document)
        self.save_button.clicked.connect(self.save)
        self.save_as_button.clicked.connect(self.save_as)
        self.compile_button.clicked.connect(self.compile_shx)
        self.format.currentIndexChanged.connect(self.schedule_rebuild)
        self.text.textChanged.connect(self.schedule_rebuild)
        self.text.cursorPositionChanged.connect(self.update_cursor)
        self.text.document().modificationChanged.connect(self.update_title)
        self.definitions.currentIndexChanged.connect(self.select_definition)
        self.fit.toggled.connect(lambda: self.paint_timer.start())
        self.zoom.valueChanged.connect(lambda: self.paint_timer.start())
        self.line_width.valueChanged.connect(lambda: self.paint_timer.start())
        self.preview.resized.connect(lambda: self.paint_timer.start())
        self.preview.zoomRequested.connect(self.change_zoom)
        minus.clicked.connect(lambda: self.change_zoom(1 / 1.2))
        plus.clicked.connect(lambda: self.change_zoom(1.2))
        reset.clicked.connect(lambda: self.zoom.setValue(100))
        self.diagnostics.itemClicked.connect(self.go_to_diagnostic)
        QShortcut(QKeySequence.StandardKey.Save, self, activated=self.save)
        QShortcut(QKeySequence.StandardKey.Open, self, activated=self.open_document)
        QShortcut(QKeySequence.StandardKey.SaveAs, self, activated=self.save_as)
        if source:
            if not self.load_file(source):
                self.set_document(tr(TEMPLATES['pat']))
        else:
            self.set_document(tr(TEMPLATES['pat']))

    def set_document(self, text):
        self.text.setPlainText(text)
        self.text.document().setModified(False)
        self.rebuild()
        self.update_cursor()
        self.update_title()

    def update_title(self, *_):
        name = self.path.name if self.path else tr('New document')
        mark = ' *' if self.text.document().isModified() else ''
        self.setWindowTitle(tr('{0}{1} — Interactive editor', name, mark))
        self.location.setText(str(self.path) if self.path else tr('Working folder: {0}', self.working_directory))

    def update_cursor(self):
        cursor = self.text.textCursor()
        self.cursor_status.setText(tr('Line {0}, column {1}', cursor.blockNumber() + 1, cursor.positionInBlock() + 1))

    def schedule_rebuild(self, *_):
        if self.sender() is self.format:
            self.text.document().setModified(True)
        self.preview_timer.start()

    def change_zoom(self, factor):
        self.zoom.setValue(self.zoom.value() * factor)

    def _dependencies(self, resources):
        wanted = set()
        for resource in resources:
            if isinstance(resource, Linetype):
                for element in resource.elements:
                    if element.shape is not None:
                        reference = Path(element.style.replace('\\', '/'))
                        wanted.update(reference.with_suffix(ext).name.casefold() for ext in ('.shp', '.shx'))
        if not wanted:
            return [], []
        # Active folder first, then connected roots. Resolve only referenced files.
        folder = self.path.parent if self.path else self.working_directory
        directories = [folder, self.working_directory, *self.roots]
        covered, found, messages = [], {}, []
        for directory in directories:
            if any(directory.is_relative_to(parent) for parent in covered):
                continue
            covered.append(directory)
            try:
                for path in directory.rglob('*'):
                    if path.is_file() and path.name.casefold() in wanted:
                        path = path.resolve()
                        stat = path.stat()
                        stamp = stat.st_mtime_ns, stat.st_size
                        cached = self.dependency_cache.get(path)
                        if cached is None or cached[0] != stamp:
                            cached = stamp, read_resource_file(path)
                            self.dependency_cache[path] = cached
                        found[path] = cached[1]
            except OSError as exc:
                messages.append(tr('Could not read shape folder {0}: {1}', directory, exc))
        return [r for values in found.values() for r in values], messages

    def rebuild(self):
        self.preview_timer.stop()
        self.compile_button.setEnabled(self.format.currentData() == 'shp')
        old = self.preferred_name or self.definitions.currentText()
        self.preferred_name = None
        text = self.text.toPlainText()
        self.header_lines = [i for i, line in enumerate(text.splitlines(), 1) if line.strip().startswith('*')]
        suffix = self.format.currentData()
        source = self.path or self.working_directory / f'untitled.{suffix}'
        self.resources = PARSERS[suffix](text, str(source))
        dependencies, dependency_messages = self._dependencies(self.resources)
        for shape in (r for r in [*self.resources, *dependencies] if isinstance(r, Shape) and not r.errors):
            try:
                shape_segments(shape)
            except ShapeError as exc:
                shape.errors.append(str(exc))
        bind_shape_files([*self.resources, *dependencies], preferred_directory=self.working_directory)
        self.definitions.blockSignals(True)
        self.definitions.clear()
        self.definitions.addItems([r.name for r in self.resources])
        self.definitions.setCurrentIndex(max(0, self.definitions.findText(old)))
        self.definitions.blockSignals(False)
        self.diagnostics.clear()
        errors = warnings = 0
        if not self.resources:
            self.add_diagnostic(tr('Error'), 1, tr('No definition header starting with * was found.'))
            errors += 1
        for index, resource in enumerate(self.resources):
            header = self.header_lines[index] if index < len(self.header_lines) else 1
            for level, messages in ((tr('Error'), resource.errors), (tr('Warning'), resource.warnings)):
                for message in messages:
                    match = re.search(re.escape(tr('Line')) + r' (\d+)', message)
                    line = int(match[1]) if match else header
                    self.add_diagnostic(level, line, f'{resource.name}: {message}')
                    errors += level == tr('Error')
                    warnings += level != tr('Error')
        for message in dependency_messages:
            self.add_diagnostic(tr('Warning'), 1, message)
            warnings += 1
        self.summary.setText(tr('Definitions: {0} · Errors: {1} · Warnings: {2}', len(self.resources), errors, warnings))
        if not errors and not warnings:
            self.add_diagnostic(tr('Done'), 1, tr('No basic validation errors found.'))
        self.render_preview()

    def add_diagnostic(self, level, line, message):
        item = QListWidgetItem(tr('{0} · line {1}: {2}', level, line, message))
        item.setData(Qt.ItemDataRole.UserRole, line)
        self.diagnostics.addItem(item)

    def go_to_diagnostic(self, item):
        line = item.data(Qt.ItemDataRole.UserRole)
        block = self.text.document().findBlockByNumber(max(0, line - 1))
        if block.isValid():
            self.text.setTextCursor(QTextCursor(block))
            self.text.centerCursor()
            self.text.setFocus()

    def select_definition(self, *_):
        self.render_preview()

    def render_preview(self):
        self.paint_timer.stop()
        index = self.definitions.currentIndex()
        if not 0 <= index < len(self.resources):
            self.preview.setText(tr('No definition to preview'))
            return
        resource = self.resources[index]
        if resource.errors:
            self.preview.setText(tr('Fix the definition errors — see messages below'))
            return
        size = self.preview.contentsRect().size()
        try:
            # Keep pathological PAT repeats from blocking typing in the GUI thread.
            if not isinstance(resource, (Shape, Linetype)):
                spacings = [abs(f.dy) for f in resource.families if abs(f.dy) > 1e-9]
                scale = 24 / (sum(spacings) / len(spacings)) if self.fit.isChecked() and spacings else 1
                scale *= self.zoom.value() / 100
                span = (size.width() + size.height()) / scale
                work = sum(1 + span / max(abs(f.dy), 1e-9) for f in resource.families)
                work += sum((1 + span / max(abs(f.dy), 1e-9)) *
                            (1 + span / max(sum(abs(d) for d in f.dashes), 1e-9)) * len(f.dashes)
                            for f in resource.families if f.dashes)
                if work > 100000:
                    self.preview.setText(tr('Definition is too dense for interactive preview. Increase the zoom.'))
                    return
            image = render_resource(resource, width=max(1, size.width()), height=max(1, size.height()),
                                    fit_density=self.fit.isChecked(), zoom=self.zoom.value() / 100,
                                    line_width=self.line_width.value())
            self.preview.setPixmap(QPixmap.fromImage(image))
        except (ValueError, OverflowError) as exc:
            self.preview.setText(tr('Could not render preview: {0}', exc))

    def confirm_discard(self):
        if not self.text.document().isModified():
            return True
        choice = QMessageBox.question(self, tr('Unsaved changes'), tr('Save document changes?'),
                                      QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                                      QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Save)
        if choice == QMessageBox.StandardButton.Save:
            return self.save()
        return choice == QMessageBox.StandardButton.Discard

    def new_document(self):
        if not self.confirm_discard():
            return
        self.path, self.original_bytes, self.encoding = None, None, 'utf-8'
        self.set_document(tr(TEMPLATES[self.format.currentData()]))
        self.text.document().setModified(True)

    def open_document(self):
        if not self.confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, tr('Open resource'), str(self.working_directory), tr(FILE_FILTER))
        if path:
            self.load_file(path)

    def load_file(self, path):
        path = Path(path).resolve()
        kind = path.suffix.lower().lstrip('.')
        if kind not in PARSERS:
            QMessageBox.warning(self, tr('Editor'), tr('The editor supports text PAT, LIN and SHP files. SHX requires its source SHP.'))
            return False
        try:
            data = path.read_bytes()
            for encoding in ('utf-8-sig', 'cp1251', 'latin-1'):
                try:
                    text = data.decode(encoding)
                    break
                except UnicodeDecodeError:
                    continue
        except OSError as exc:
            QMessageBox.warning(self, tr('Could not open file'), str(exc))
            return False
        self.path, self.original_bytes = path, data
        self.encoding = 'utf-8' if encoding == 'utf-8-sig' and not data.startswith(b'\xef\xbb\xbf') else encoding
        self.format.blockSignals(True)
        self.format.setCurrentIndex(self.format.findData(kind))
        self.format.blockSignals(False)
        self.set_document(text)
        return True

    def save(self):
        if self.path is None:
            return self.save_as()
        return self.write_file(self.path)

    def compile_shx(self):
        if self.format.currentData() != 'shp':
            return False
        self.rebuild()
        try:
            data = compile_shp_text(self.text.toPlainText())
        except CompileError as exc:
            self.add_diagnostic(tr('Compilation error'), 1, str(exc))
            self.summary.setText(tr('Compilation failed — fix the errors below.'))
            QMessageBox.warning(self, tr('Could not compile SHX'), str(exc))
            return False
        suggestion = self.path.with_suffix('.shx') if self.path else self.working_directory / 'new.shx'
        path = save_compiled_shx(self, data, suggestion)
        if path is None:
            return False
        self.add_diagnostic(tr('Done'), 1, tr('Shapes compiled: {0}. File: {1}', len(self.resources), path))
        self.fileSaved.emit(str(path))
        return True

    def save_as(self):
        kind = self.format.currentData()
        suggestion = self.path.with_suffix('.' + kind) if self.path else self.working_directory / f'new.{kind}'
        path, _ = QFileDialog.getSaveFileName(self, tr('Save resource'), str(suggestion),
                                            f'{kind.upper()} (*.{kind})')
        if not path:
            return False
        path = Path(path)
        if not path.suffix:
            path = path.with_suffix('.' + kind)
        if path.suffix.lower() != '.' + kind:
            QMessageBox.warning(self, tr('File format'), tr('Use the .{0} extension for the current format.', kind))
            return False
        return self.write_file(path, save_as=True)

    def write_file(self, path, save_as=False):
        path = Path(path).resolve()
        kind = self.format.currentData()
        if path.suffix.lower() != '.' + kind:
            return self.save_as()
        try:
            if path == self.path and self.original_bytes is not None:
                if not path.exists() or path.read_bytes() != self.original_bytes:
                    answer = QMessageBox.question(self, tr('File changed'),
                                                  tr('The file was changed or deleted by another application. Overwrite it?'),
                                                  QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                                  QMessageBox.StandardButton.No)
                    if answer != QMessageBox.StandardButton.Yes:
                        return False
            encoding = 'utf-8' if save_as and path != self.path else self.encoding
            text = self.text.toPlainText()
            # AutoCAD text resources with Cyrillic must use Windows-1251,
            # including new copies and files originally opened as UTF-8.
            if kind in ('pat', 'lin') and re.search(r'[\u0400-\u052f]', text):
                encoding = 'cp1251'
            # Preserve CRLF when editing an existing Windows resource file.
            if self.original_bytes and b'\r\n' in self.original_bytes:
                text = text.replace('\n', '\r\n')
            data = text.encode(encoding)
            output = QSaveFile(str(path))
            if not output.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(output.errorString())
            if output.write(data) != len(data):
                output.cancelWriting()
                raise OSError(output.errorString())
            if not output.commit():
                raise OSError(output.errorString())
        except (OSError, UnicodeError) as exc:
            if isinstance(exc, UnicodeError) and encoding == 'cp1251':
                message = tr('{0}\nWindows-1251 cannot encode some characters. Replace unsupported characters and try again.', exc)
            else:
                message = tr('{0}\nIf the encoding fails, save a copy using “Save as…”.', exc)
            QMessageBox.warning(self, tr('Could not save file'), message)
            return False
        self.path, self.original_bytes, self.encoding = path, data, encoding
        self.text.document().setModified(False)
        self.update_title()
        self.rebuild()
        self.fileSaved.emit(str(path))
        return True

    def reject(self):
        if self.confirm_discard():
            self.preview_timer.stop()
            self.paint_timer.stop()
            super().reject()

    def closeEvent(self, event):
        if self.confirm_discard():
            self.preview_timer.stop()
            self.paint_timer.stop()
            self.done(QDialog.DialogCode.Rejected)
            event.accept()
        else:
            event.ignore()
