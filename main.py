from __future__ import annotations
from core.i18n import tr, available_languages, set_language, current_language, configure_qt_language, DEFAULT_LANGUAGE
import sys, os
import math
import sqlite3
from collections import OrderedDict
from pathlib import Path
from PySide6.QtCore import Qt, Signal, QTimer, QSize, QProcess
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QSplitter,
    QListWidget, QListWidgetItem, QLabel, QPushButton, QFileDialog, QLineEdit,
    QCheckBox, QComboBox, QFormLayout, QPlainTextEdit, QMessageBox,
    QSlider, QDoubleSpinBox, QSizePolicy, QTreeWidget, QTreeWidgetItem,
    QStackedWidget, QStyle, QDialog, QDialogButtonBox, QInputDialog, QListView, QMenu,
    QHeaderView, QButtonGroup, QGridLayout, QFrame
)
from core.cad_resources import SUPPORTED_EXTENSIONS, read_resource_file, bind_shape_files, Linetype, Shape, read_text
from core.cad_geometry import ShapeError, shape_segments
from core.resource_renderer import render_resource as render_pattern
from core.file_operations import move_pat_files
from core.app_info import APP_NAME, APP_VERSION, APP_AUTHOR, APP_ICONS_URL
from core.ui_assets import IconLibrary
from core.resource_editor import ResourceEditor, save_compiled_shx
from core.shx_writer import CompileError, compile_shp_text
from database.database import Database


PREVIEW_SIZES = {
    'small': (104, 68),
    'medium': (152, 100),
    'large': (232, 152),
}


def file_size_info(source):
    if not source:
        return "—", tr('Size unavailable')
    try:
        size = Path(source).stat().st_size
    except OSError:
        return "—", tr('Size unavailable: file missing or access denied')
    value = float(size)
    for unit in (tr('B'), tr('KB'), tr('MB'), tr('GB'), tr('TB')):
        if value < 1024 or unit == tr('TB'):
            text = tr('{0} B', size) if unit == tr('B') else f"{value:.1f} {unit}"
            return text, tr('{0:,} bytes', size).replace(",", " ")
        value /= 1024


class LibrarySplitter(QSplitter):
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.count() == 3:
            available = self.width() - 2 * self.handleWidth()
            left = self.sizes()[0]
            right = round(self.window().width() * .25)
            self.setSizes([left, max(0, available - left - right), right])


class PatternPreview(QLabel):
    zoomRequested = Signal(float)
    resized = Signal()

    def __init__(self, text):
        super().__init__(text)
        # A rendered pixmap must not dictate the next layout's size.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:
            self.zoomRequested.emit(1.2 ** (delta / 120.0))
            event.accept()
        else:
            super().wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()


class CategoryDialog(QDialog):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        icons = parent.icons if parent is not None and hasattr(parent, 'icons') else IconLibrary()
        self.setWindowIcon(icons.icon('app'))
        self.setWindowTitle(tr('Library categories'))
        self.resize(420, 340)
        layout = QVBoxLayout(self)
        self.items = QListWidget()
        layout.addWidget(self.items)
        buttons = QHBoxLayout()
        self.add_button = QPushButton(tr('Add'))
        self.rename_button = QPushButton(tr('Rename'))
        self.delete_button = QPushButton(tr('Delete'))
        for button in (self.add_button, self.rename_button, self.delete_button):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        hint = QLabel(tr('Deleting a category removes its assignments. The resources are kept.'))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        icons.apply(close.button(QDialogButtonBox.StandardButton.Close), 'close', size=16)
        close.rejected.connect(self.accept)
        layout.addWidget(close)
        self.add_button.clicked.connect(self.add_category)
        self.rename_button.clicked.connect(self.rename_category)
        self.delete_button.clicked.connect(self.delete_category)
        self.items.currentItemChanged.connect(self.update_buttons)
        self.reload()

    def reload(self, selected=None):
        self.items.clear()
        self.items.addItems(self.db.categories())
        matches = self.items.findItems(selected or "", Qt.MatchFlag.MatchExactly)
        if matches:
            self.items.setCurrentItem(matches[0])
        elif self.items.count():
            self.items.setCurrentRow(0)
        self.update_buttons()

    def update_buttons(self, *_):
        enabled = self.items.currentItem() is not None
        self.rename_button.setEnabled(enabled)
        self.delete_button.setEnabled(enabled)

    def add_category(self):
        name, accepted = QInputDialog.getText(self, tr('Add category'), tr('Name:'))
        if accepted:
            try:
                self.reload(self.db.add_category(name))
            except ValueError as exc:
                QMessageBox.information(self, tr('Categories'), str(exc))

    def rename_category(self):
        item = self.items.currentItem()
        if item is None:
            return
        previous = item.text()
        name, accepted = QInputDialog.getText(self, tr('Rename category'), tr('Name:'), text=previous)
        if accepted:
            try:
                self.reload(self.db.rename_category(previous, name))
            except ValueError as exc:
                QMessageBox.information(self, tr('Categories'), str(exc))

    def delete_category(self):
        item = self.items.currentItem()
        if item:
            self.db.delete_category(item.text())
            self.reload()


class BatchMetadataDialog(QDialog):
    def __init__(self, categories, count, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Assign category and tags'))
        self.resize(440, 300)
        icons = parent.icons if parent is not None and hasattr(parent, 'icons') else IconLibrary()
        self.setWindowIcon(icons.icon('app'))
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr('Selected resources: {0}', count)))
        self.change_category = QCheckBox(tr('Assign category'))
        self.category = QComboBox()
        self.category.addItem(tr('Uncategorized'), "")
        for name in categories:
            self.category.addItem(name, name)
        layout.addWidget(self.change_category)
        layout.addWidget(self.category)
        self.change_tags = QCheckBox(tr('Assign tags'))
        self.tags = QLineEdit()
        self.tags.setPlaceholderText(tr('Comma-separated tags'))
        self.tag_mode = QComboBox()
        self.tag_mode.addItem(tr('Append to existing'), True)
        self.tag_mode.addItem(tr('Replace existing'), False)
        layout.addWidget(self.change_tags)
        layout.addWidget(self.tags)
        layout.addWidget(self.tag_mode)
        hint = QLabel(tr('Only checked fields are changed. To remove tags, choose replacement and leave the field empty.'))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply |
                                       QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        icons.apply(self.buttons.button(QDialogButtonBox.StandardButton.Cancel), 'cancel', size=16)
        layout.addWidget(self.buttons)
        self.change_category.toggled.connect(self.update_fields)
        self.change_tags.toggled.connect(self.update_fields)
        self.update_fields()

    def update_fields(self, *_):
        self.category.setEnabled(self.change_category.isChecked())
        self.tags.setEnabled(self.change_tags.isChecked())
        self.tag_mode.setEnabled(self.change_tags.isChecked())
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).setEnabled(
            self.change_category.isChecked() or self.change_tags.isChecked())


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — {APP_VERSION}")
        self.resize(1480, 850)
        self.db = Database()
        set_language(self.db.setting('language', DEFAULT_LANGUAGE))
        configure_qt_language(QApplication.instance())
        self.icons = IconLibrary()
        self.setWindowIcon(self.icons.icon('app'))
        self.patterns = []
        self.roots = []
        self.selected = None
        self.active_category = None
        self.category_expansion = {}
        self.folder_expansion = {}
        self.thumbnail_cache = OrderedDict()
        self.thumbnail_queue = []
        self.hatch_icon = self.icons.icon('hatch')

        central = QWidget()
        outer = QVBoxLayout(central)
        toolbar = QHBoxLayout()
        self.add_btn = QPushButton(tr('Add folder'))
        self.scan_btn = QPushButton(tr('Rescan'))
        self.close_folders = QPushButton(tr('Close all folders'))
        self.close_folders.setToolTip(tr('Remove all connected folders from the explorer'))
        self.close_folders.setEnabled(False)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr('Search by name, description and tags…'))
        self.scale_mode = QComboBox()
        self.scale_mode.addItems([tr('Comparative scale'), tr('Actual scale')])
        self.resource_type = QComboBox()
        self.resource_type.addItem(tr('All resources'), '')
        self.resource_type.addItem(tr('Hatches (PAT)'), 'pat')
        self.resource_type.addItem(tr('Shapes (SHP / SHX)'), 'shp')
        self.resource_type.addItem(tr('Linetypes (LIN)'), 'lin')
        self.about_btn = QPushButton(tr('About'))
        self.editor_btn = QPushButton(tr('Editor'))
        self.editor_btn.setToolTip(tr('Interactive PAT, LIN and SHP editor'))
        self.editor_windows = []
        self.language = QComboBox()
        for code, name in available_languages():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(self.language.findData(current_language()))
        self.language.setToolTip(tr('Language:'))
        toolbar.addWidget(self.add_btn)
        toolbar.addWidget(self.scan_btn)
        toolbar.addWidget(self.close_folders)
        toolbar.addWidget(self.search, 1)
        toolbar.addWidget(self.resource_type)
        toolbar.addWidget(self.scale_mode)
        toolbar.addWidget(self.editor_btn)
        toolbar.addWidget(self.about_btn)
        toolbar.addWidget(self.language)
        outer.addLayout(toolbar)

        splitter = LibrarySplitter()
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        explorer_header = QHBoxLayout()
        # self.close_folders.setEnabled(False)
        # explorer_header.addWidget(self.close_folders)
        left_layout.addLayout(explorer_header)
        self.list = QListWidget()
        self.list.setSelectionMode(QListView.SelectionMode.ExtendedSelection)
        self.tree = QTreeWidget()
        self.tree.setSelectionMode(QListView.SelectionMode.ExtendedSelection)
        self.tree.setHeaderLabels([tr('Title'), tr('Size')])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setUniformRowHeights(True)
        self.tree.setAnimated(False)
        self.library_views = QStackedWidget()
        self.library_views.addWidget(self.list)
        self.library_views.addWidget(self.tree)
        self.library_views.setMinimumWidth(300)
        left_layout.addWidget(self.library_views)        
        left_layout_check = QHBoxLayout()
        self.folder_view = QCheckBox(tr('Folder hierarchy'))
        self.folder_view.setToolTip(tr('Show hierarchy: folder → PAT/SHP/SHX/LIN file → definition'))
        left_layout_check.addWidget(self.folder_view)
        self.favorites_only = QCheckBox(tr('Favorites'))
        self.favorites_only.setToolTip(tr('Show favorites only'))                
        left_layout_check.addWidget(self.favorites_only)
        left_layout.addLayout(left_layout_check)        
        categories_panel = QWidget()
        categories_layout = QVBoxLayout(categories_panel)
        categories_layout.setContentsMargins(0, 0, 0, 0)
        categories_header = QHBoxLayout()
        categories_header_label = QLabel(tr('Categories'))
        categories_header_label.setStyleSheet("font-size: 18px; font-weight: 600;")        
        categories_header.addWidget(categories_header_label, 1)
        self.category_settings = QPushButton(tr('Configure…'))
        categories_header.addWidget(self.category_settings)
        categories_layout.addLayout(categories_header)
        self.category_tree = QTreeWidget()
        self.category_tree.setHeaderHidden(True)
        self.category_tree.setUniformRowHeights(True)
        categories_layout.addWidget(self.category_tree)
        self.left_splitter = QSplitter(Qt.Orientation.Vertical)
        self.left_splitter.addWidget(left)
        self.left_splitter.addWidget(categories_panel)
        self.left_splitter.setSizes([480, 280])
        splitter.addWidget(self.left_splitter)

        gallery_panel = QWidget()
        gallery_layout = QVBoxLayout(gallery_panel)
        gallery_layout.setContentsMargins(0, 0, 0, 0)
        gallery_header = QHBoxLayout()
        self.gallery_title = QLabel(tr('Resources'))
        self.gallery_title.setWordWrap(True)
        self.gallery_title.setMinimumWidth(200)
        gallery_header.addWidget(self.gallery_title)
        size_bar = QHBoxLayout()
        saved_size = self.db.setting('preview_size', 'medium')
        if saved_size not in PREVIEW_SIZES:
            saved_size = 'medium'
        self.preview_size = saved_size
        self.preview_size_group = QButtonGroup(self)
        self.preview_size_group.setExclusive(True)
        self.preview_size_buttons = {}
        for label, key, icon_name, tooltip in (
            (tr('Small'), 'small', 'small', tr('Small thumbnails')),
            (tr('Medium'), 'medium', 'mid', tr('Medium thumbnails')),
            (tr('Large'), 'large', 'big', tr('Large thumbnails')),
        ):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setProperty('preview_size', key)
            self.icons.apply(button, icon_name, size=20, icon_only=True)
            button.setAccessibleName(tooltip)
            button.setToolTip(tooltip)
            self.preview_size_group.addButton(button)
            self.preview_size_buttons[key] = button
            button.setChecked(key == saved_size)
            button.setMaximumWidth(40)  # Keep thumbnail size controls compact.
            size_bar.addWidget(button, 1)
        gallery_header.addLayout(size_bar)
        batch_bar = QHBoxLayout()
        self.selection_count = QLabel(tr('Selected: 0'))
        self.selection_count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.batch_assign = QPushButton(tr('Assign category and tags…'))
        self.batch_assign.setMaximumWidth(300)
        self.batch_assign.setMinimumWidth(200)
        self.batch_assign.setEnabled(False)
        batch_bar.addWidget(self.selection_count)
        batch_bar.addWidget(self.batch_assign, 1)
        gallery_header.addLayout(batch_bar)
        gallery_layout.addLayout(gallery_header)
        self.gallery = QListWidget()
        self.gallery.setSelectionMode(QListView.SelectionMode.ExtendedSelection)
        self.gallery.setToolTip(tr('Ctrl — select multiple tiles; Shift — select a range; Ctrl+A — select all'))
        self.gallery.setViewMode(QListView.ViewMode.IconMode)
        self.gallery.setResizeMode(QListView.ResizeMode.Adjust)
        self.gallery.setMovement(QListView.Movement.Static)
        width, height = PREVIEW_SIZES[self.preview_size]
        self.gallery.setIconSize(QSize(width, height))
        self.gallery.setGridSize(QSize(width + 22, height + 40))
        self.gallery.setSpacing(6)
        self.gallery.setWordWrap(True)
        self.gallery.setMinimumWidth(210)
        self.gallery.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        gallery_layout.addWidget(self.gallery, 1)
        splitter.addWidget(gallery_panel)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        self.title = QLabel(tr('Select a resource'))
        self.title.setWordWrap(True)
        self.preview = PatternPreview(tr('Preview'))
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(200, 200)
        self.preview.setStyleSheet("background: white; border: 1px solid #aaa;")
        self.preview.setToolTip(tr('Mouse wheel — zoom in or out'))
        zoom_bar = QHBoxLayout()
        self.zoom_out = QPushButton("−")
        self.zoom_in = QPushButton("+")
        self.zoom_out.setFixedWidth(32)
        self.zoom_in.setFixedWidth(32)
        self.zoom_out.setToolTip(tr('Zoom out'))
        self.zoom_in.setToolTip(tr('Zoom in'))
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setTracking(False)
        # Logarithmic travel gives equal room to small and large scales.
        self.zoom_slider.setRange(0, 300)
        self.zoom_slider.setValue(100)
        self.zoom_slider.setToolTip(tr('Zoom from 10% to 10,000%'))
        self.zoom_percent = QDoubleSpinBox()
        self.zoom_percent.setRange(10.0, 10000.0)
        self.zoom_percent.setDecimals(1)
        self.zoom_percent.setSingleStep(10.0)
        self.zoom_percent.setSuffix(" %")
        self.zoom_percent.setValue(100.0)
        self.zoom_percent.setKeyboardTracking(False)
        self.zoom_percent.setToolTip(tr('Zoom relative to the selected scale mode'))
        self.zoom_reset = QPushButton(tr('Reset'))
        self.zoom_reset.setToolTip(tr('Reset zoom to 100%'))
        zoom_bar.addWidget(QLabel(tr('Zoom:')))
        zoom_bar.addWidget(self.zoom_out)
        zoom_bar.addWidget(self.zoom_slider, 1)
        zoom_bar.addWidget(self.zoom_in)
        zoom_controls = QHBoxLayout()
        zoom_controls.addWidget(self.zoom_percent, 1)
        zoom_controls.addWidget(self.zoom_reset)
        self.description = QLabel("")
        self.source = QLabel("")
        self.file_size = QLabel("")
        for label in (self.title, self.description, self.source, self.file_size):
            label.setWordWrap(True)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.favorite = QCheckBox(tr('Favorite'))
        self.category = QComboBox()
        self.category.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.reload_categories()
        self.manage_categories = QPushButton(tr('Configure…'))
        self.tags = QLineEdit()
        self.tags.setPlaceholderText(tr('Comma-separated tags'))

        # Scope borders to the cells and draw shared edges only once.
        properties = QWidget()
        property_grid = QGridLayout(properties)
        property_grid.setContentsMargins(0, 0, 0, 0)
        property_grid.setHorizontalSpacing(0)
        property_grid.setVerticalSpacing(0)
        property_grid.setColumnStretch(0, 0)
        property_grid.setColumnStretch(1, 1)

        def make_property_cell(row, column):
            cell = QFrame()
            cell.setFrameShape(QFrame.Shape.NoFrame)
            cell.setObjectName(f"propertyCell_{row}_{column}")
            borders = "border: 0; border-right: 1px solid #aaa; border-bottom: 1px solid #aaa;"
            if row == 0:
                borders += " border-top: 1px solid #aaa;"
            if column == 0:
                borders += " border-left: 1px solid #aaa;"
            cell.setStyleSheet(f"QFrame#{cell.objectName()} {{ {borders} }}")
            return cell

        def add_property_row(row, name, value, value_layout=False):
            label_cell = make_property_cell(row, 0)
            label_layout = QHBoxLayout(label_cell)
            label_layout.setContentsMargins(6, 2, 6, 2)
            label_layout.addWidget(QLabel(name))

            value_cell = make_property_cell(row, 1)
            if value_layout:
                cell_layout = QHBoxLayout(value_cell)
                cell_layout.setContentsMargins(6, 2, 6, 2)
                cell_layout.addLayout(value)
            else:
                cell_layout = QHBoxLayout(value_cell)
                cell_layout.setContentsMargins(6, 2, 6, 2)
                cell_layout.addWidget(value)
            property_grid.addWidget(label_cell, row, 0)
            property_grid.addWidget(value_cell, row, 1)

        category_value = QHBoxLayout()
        category_value.setContentsMargins(0, 0, 0, 0)
        category_value.addWidget(self.category, 1)
        category_value.addWidget(self.manage_categories)
        add_property_row(0, tr('Name'), self.title)
        add_property_row(1, tr('Description'), self.description)
        add_property_row(2, tr('File'), self.source)
        add_property_row(3, tr('Size'), self.file_size)
        add_property_row(4, tr('Category'), category_value, value_layout=True)
        add_property_row(5, tr('Tags'), self.tags)
        add_property_row(6, tr('Favorites'), self.favorite)

        self.raw = QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.raw.setMaximumHeight(130)
        self.status = QLabel(tr('Add a folder containing PAT, SHP, SHX or LIN files.'))
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        right_layout.addWidget(self.preview, 1)
        right_layout.addLayout(zoom_bar)
        right_layout.addLayout(zoom_controls)
        right_layout.addWidget(properties)
        raw_label = QLabel(tr('Source definition:'))
        raw_label.setWordWrap(True)
        right_layout.addWidget(raw_label)
        right_layout.addWidget(self.raw)
        right_layout.addWidget(self.status)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([300, 750, 370])
        outer.addWidget(splitter, 1)
        self.setCentralWidget(central)

        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(40)
        self.preview_timer.timeout.connect(self.refresh_preview)
        self.thumbnail_timer = QTimer(self)
        self.thumbnail_timer.setSingleShot(True)
        self.thumbnail_timer.timeout.connect(self.render_next_thumbnail)
        self.preview_size_group.buttonClicked.connect(
            lambda button: self.change_preview_size(button.property('preview_size')))
        self.gallery.currentItemChanged.connect(self.select_tile)
        self.gallery.itemSelectionChanged.connect(self.update_batch_selection)
        self.batch_assign.clicked.connect(self.assign_batch_metadata)
        self.preview.resized.connect(self.schedule_preview)
        self.preview.zoomRequested.connect(self.change_zoom)
        self.zoom_out.clicked.connect(lambda: self.change_zoom(1 / 1.2))
        self.zoom_in.clicked.connect(lambda: self.change_zoom(1.2))
        self.zoom_reset.clicked.connect(lambda: self.zoom_percent.setValue(100.0))
        self.zoom_slider.valueChanged.connect(self.set_slider_zoom)
        self.zoom_percent.valueChanged.connect(self.update_zoom)
        self.add_btn.clicked.connect(self.add_folder)
        self.close_folders.clicked.connect(self.close_all_folders)
        self.scan_btn.clicked.connect(self.scan)
        self.about_btn.clicked.connect(self.show_about)
        self.editor_btn.clicked.connect(lambda: self.open_resource_editor())
        self.language.currentIndexChanged.connect(self.change_language)
        self.search.textChanged.connect(self.populate)
        self.resource_type.currentIndexChanged.connect(self.populate)
        self.list.currentItemChanged.connect(self.select_item)
        self.tree.currentItemChanged.connect(self.select_item)
        self.tree.itemClicked.connect(self.activate_explorer)
        self.list.itemClicked.connect(self.activate_explorer)
        self.category_tree.currentItemChanged.connect(self.select_category)
        self.category_tree.itemExpanded.connect(lambda item: self.remember_category(item, True))
        self.category_tree.itemCollapsed.connect(lambda item: self.remember_category(item, False))
        self.category_settings.clicked.connect(self.edit_categories)
        self.folder_view.toggled.connect(self.toggle_folder_view)
        self.favorites_only.toggled.connect(self.populate)
        self.tree.itemExpanded.connect(lambda item: self.remember_folder(item, True))
        self.tree.itemCollapsed.connect(lambda item: self.remember_folder(item, False))
        self.scale_mode.currentIndexChanged.connect(self.refresh_preview)
        self.favorite.toggled.connect(self.save_meta)
        self.category.currentIndexChanged.connect(self.save_meta)
        self.manage_categories.clicked.connect(self.edit_categories)
        self.tags.editingFinished.connect(self.save_meta)
        for view in (self.list, self.tree, self.category_tree, self.gallery):
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            view.customContextMenuRequested.connect(
                lambda pos, view=view: self.show_pattern_menu(view, pos))
        self.folder_view.setChecked(True)
        for button, name in ((self.add_btn, 'add_folder'), (self.scan_btn, 'refresh'),
                             (self.about_btn, 'about'), (self.close_folders, 'close_folders'),
                             (self.category_settings, 'settings'), (self.manage_categories, 'settings'),
                             (self.batch_assign, 'assign_metadata'), (self.zoom_reset, 'zoom_reset')):
            self.icons.apply(button, name, size=16)
        self.icons.apply(self.zoom_in, 'zoom_in', size=16, icon_only=True)
        self.icons.apply(self.zoom_out, 'zoom_out', size=16, icon_only=True)

    def show_about(self):
        library_notice = tr('Qt / PySide6 / Shiboken are used under LGPLv3. See THIRD_PARTY_NOTICES.md, SOURCE_CODE.md and the licenses folder beside the application.')
        QMessageBox.about(
            self, tr('About'),
            tr('<h3>{0}</h3><p>Version {1}</p><p>Browse and organize AutoCAD PAT hatches, SHP/SHX shapes and LIN linetypes.</p><p>Preview, search, categories, tags, favorites and bulk property assignment.</p><p>Python · PySide6 · SQLite</p><p>Author: {2}</p><p>This application uses icons from: <a href="{3}">Flaticon</a></p>', APP_NAME, APP_VERSION, APP_AUTHOR, APP_ICONS_URL)
            + f'<p>{library_notice}</p>'
        )

    def show_pattern_menu(self, view, pos):
        item = view.itemAt(pos)
        if item is None:
            return
        targets = []
        if isinstance(item, QTreeWidgetItem):
            pattern = item.data(0, Qt.ItemDataRole.UserRole)
            if pattern is not None:
                source = pattern.source
                targets = [pattern]
            elif (view is self.tree and item.childCount()
                  and item.child(0).data(0, Qt.ItemDataRole.UserRole) is not None):
                source = item.data(0, Qt.ItemDataRole.UserRole + 1)
                targets = [item.child(i).data(0, Qt.ItemDataRole.UserRole)
                           for i in range(item.childCount())]
                pattern_order = {self.pattern_key(p): index
                                 for index, p in enumerate(self.patterns)}
                targets.sort(key=lambda p: pattern_order.get(
                    self.pattern_key(p), len(pattern_order)))
            else:
                return
        else:
            pattern = item.data(Qt.ItemDataRole.UserRole)
            source = pattern.source if pattern is not None else None
            if pattern is not None:
                targets = ([selected.data(Qt.ItemDataRole.UserRole) for selected in view.selectedItems()]
                           if view is self.gallery and item.isSelected() else [pattern])
        if not source and not targets:
            return
        menu = QMenu(self)
        if source:
            edit = menu.addAction(tr('Edit'))
            edit.setEnabled(len(view.selectedItems()) <= 1 and Path(source).suffix.lower() != '.shx')
            if Path(source).suffix.lower() == '.shx':
                edit.setToolTip(tr('SHX is a binary file. Edit the source SHP.'))
            self.icons.apply(edit, 'edit')
            edit.triggered.connect(lambda: self.edit_pattern_file(source))
            reveal = menu.addAction(tr('Show in Explorer'))
            self.icons.apply(reveal, 'show_in_explorer')
            reveal.triggered.connect(lambda: self.show_in_explorer(source))
            live_edit = menu.addAction(tr('Interactive editor…'))
            live_edit.setEnabled(len(view.selectedItems()) <= 1 and Path(source).suffix.lower() != '.shx')
            live_edit.triggered.connect(lambda: self.open_resource_editor(source, pattern.name if pattern else None))
        if targets:
            assign = menu.addAction(tr('Assign category and tags…'))
            self.icons.apply(assign, 'assign_metadata')
            assign.triggered.connect(lambda: self.assign_batch_metadata(patterns=targets))
            if view is self.gallery:
                refresh = menu.addAction(tr('Refresh'))
                refresh.triggered.connect(
                    lambda: self.refresh_selected_previews(targets))
        if view in (self.tree, self.list):
            sources = self.explorer_move_sources(view, item)
            if sources:
                move = menu.addAction(tr('Move to subfolder'))
                self.icons.apply(move, 'move_to_folder')
                move.triggered.connect(lambda: self.move_explorer_files(sources))
            is_file = (view is self.list or
                       item.data(0, Qt.ItemDataRole.UserRole + 2) == 'file')
            if is_file and source and Path(source).suffix.lower() == '.shp':
                compile_action = menu.addAction(tr('Compile to SHX…'))
                compile_action.setEnabled(len(view.selectedItems()) <= 1)
                compile_action.triggered.connect(lambda: self.compile_shape_file(source))
        menu.exec(view.viewport().mapToGlobal(pos))

    def compile_shape_file(self, source):
        path = Path(source).resolve()
        if path.suffix.lower() != '.shp':
            return False
        try:
            data = compile_shp_text(read_text(path))
        except (OSError, CompileError) as exc:
            QMessageBox.warning(self, tr('Could not compile SHX'), str(exc))
            return False
        target = save_compiled_shx(self, data, path.with_suffix('.shx'))
        if target is None:
            return False
        self.editor_file_saved(str(target))
        self.status.setText(tr('Compiled to SHX: {0}', target))
        return True

    def explorer_move_sources(self, view, clicked):
        items = view.selectedItems() if clicked.isSelected() else [clicked]
        sources = []
        for item in items:
            if isinstance(item, QTreeWidgetItem):
                # Move file rows only; selecting a folder never moves its contents.
                if item.data(0, Qt.ItemDataRole.UserRole + 2) != 'file':
                    continue
                source = item.data(0, Qt.ItemDataRole.UserRole + 1)
            else:
                pattern = item.data(Qt.ItemDataRole.UserRole)
                source = pattern.source if pattern is not None else None
            if source:
                sources.append(str(Path(source).resolve()))
        return list(dict.fromkeys(sources))

    def move_explorer_files(self, sources):
        parents = [Path(source).resolve().parent for source in sources]
        try:
            common = Path(os.path.commonpath(parents))
        except ValueError:
            QMessageBox.warning(self, tr('Move to subfolder'), tr('Select files within a single connected folder.'))
            return
        destination = QFileDialog.getExistingDirectory(
            self, tr('Select a subfolder (you can create one in this dialog)'), str(common))
        if not destination:
            return
        try:
            moved = move_pat_files(sources, destination, self.roots)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, tr('Move to subfolder'), str(exc))
            self.scan()
            return
        for pattern in self.patterns:
            if pattern.source:
                target = moved.get(Path(pattern.source).resolve())
                if target is not None:
                    pattern.source = str(target)
        self.scan()
        self.status.setText(tr('Files moved: {0}. Folder: {1}', len(moved), Path(destination).resolve()))

    def show_in_explorer(self, source):
        path = Path(source).resolve()
        if not path.is_file():
            QMessageBox.warning(self, tr('Show in Explorer'), tr('File not found:\n{0}', path))
            return
        explorer = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "explorer.exe")
        started, _ = QProcess.startDetached(explorer, ["/select,", str(path)])
        if not started:
            QMessageBox.warning(self, tr('Show in Explorer'), tr('Could not open Windows Explorer.'))

    def edit_pattern_file(self, source):
        path = Path(source).resolve()
        if path.suffix.lower() == '.shx':
            QMessageBox.information(self, tr('Compiled shape'),
                                    tr('SHX is a binary file. Editing requires the source SHP.'))
            return
        if not path.is_file():
            QMessageBox.warning(self, tr('Edit resource'), tr('File not found:\n{0}', path))
            return
        # PAT may be associated with CAD software; launch a text editor
        # explicitly and pass the filename separately (including spaces).
        editor = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "notepad.exe")
        started, _ = QProcess.startDetached(editor, [str(path)])
        if not started:
            QMessageBox.warning(self, tr('Edit resource'), tr('Could not open the file in Notepad.'))

    def change_language(self, *_):
        code = self.language.currentData()
        if not code or code == current_language():
            return
        # closeEvent handles unsaved editor documents before rebuilding the UI.
        geometry = self.saveGeometry()
        roots = list(self.roots)
        patterns = list(self.patterns)
        selected_key = self.pattern_key(self.selected) if self.selected else None
        folder_view = self.folder_view.isChecked()
        resource_type = self.resource_type.currentData()
        query = self.search.text()
        favorites = self.favorites_only.isChecked()
        app = QApplication.instance()
        quit_on_close = app.quitOnLastWindowClosed()
        app.setQuitOnLastWindowClosed(False)
        if not self.close():
            app.setQuitOnLastWindowClosed(quit_on_close)
            self.language.blockSignals(True)
            self.language.setCurrentIndex(self.language.findData(current_language()))
            self.language.blockSignals(False)
            return
        self.db.set_setting('language', code)
        set_language(code)
        replacement = MainWindow()
        replacement.roots = roots
        replacement.folder_expansion = dict(self.folder_expansion)
        replacement.category_expansion = dict(self.category_expansion)
        replacement.resource_type.setCurrentIndex(replacement.resource_type.findData(resource_type))
        replacement.search.setText(query)
        replacement.favorites_only.setChecked(favorites)
        replacement.folder_view.setChecked(folder_view)
        if roots:
            replacement.scan()
        else:
            replacement.patterns = patterns
            replacement.populate()
        if selected_key:
            selected = next((p for p in replacement.patterns if replacement.pattern_key(p) == selected_key), None)
            if selected:
                replacement.selected = selected
                replacement.populate()
        replacement.restoreGeometry(geometry)
        replacement.show()
        app.setQuitOnLastWindowClosed(quit_on_close)
        QApplication.instance()._main_window = replacement
        self._language_replacement = replacement
        self.preview_timer.stop()
        self.thumbnail_timer.stop()

    def editor_working_directory(self):
        item = self.tree.currentItem() if self.folder_view.isChecked() else self.list.currentItem()
        if isinstance(item, QTreeWidgetItem):
            value = item.data(0, Qt.ItemDataRole.UserRole + 1)
            if value:
                path = Path(value).resolve()
                return path if path.is_dir() else path.parent
        if self.selected and self.selected.source:
            return Path(self.selected.source).resolve().parent
        return Path(self.roots[0]).resolve() if self.roots else Path.cwd()

    def open_resource_editor(self, source=None, selected_name=None):
        editor = ResourceEditor(self, working_directory=self.editor_working_directory(),
                                roots=self.roots, source=source, selected_name=selected_name)
        self.editor_windows.append(editor)
        editor.finished.connect(lambda: self.editor_windows.remove(editor) if editor in self.editor_windows else None)
        editor.fileSaved.connect(self.editor_file_saved)
        editor.show()
        return editor

    def editor_file_saved(self, path):
        if self.roots:
            self.scan()
        self.status.setText(tr('Saved: {0}', path))

    def closeEvent(self, event):
        for editor in list(self.editor_windows):
            if not editor.confirm_discard():
                event.ignore()
                return
        for editor in list(self.editor_windows):
            editor.preview_timer.stop()
            editor.paint_timer.stop()
            editor.done(QDialog.DialogCode.Rejected)
        super().closeEvent(event)

    def close_all_folders(self):
        self.preview_timer.stop()
        self.thumbnail_timer.stop()
        self.roots.clear()
        self.patterns.clear()
        self.selected = None
        self.active_category = None
        self.folder_expansion.clear()
        self.thumbnail_cache.clear()
        self.populate()
        self.gallery_title.setText(tr('Resources'))
        self.title.setText(tr('Select a resource'))
        self.preview.setText(tr('Add a folder containing PAT, SHP, SHX or LIN files'))
        self.status.setText(tr('All folders closed. Add a folder containing PAT, SHP, SHX or LIN files.'))

    def add_folder(self):
        initial = self.db.setting("last_open_folder")
        if initial:
            path = Path(initial)
            initial = next((str(candidate) for candidate in (path, *path.parents)
                            if candidate.is_dir()), "")
        folder = QFileDialog.getExistingDirectory(self, tr('Select a folder containing PAT, SHP, SHX or LIN files'), initial)
        if folder:
            self.db.set_setting("last_open_folder", str(Path(folder).resolve()))
        if folder and folder not in self.roots:
            self.roots.append(folder)
            root = Path(folder).resolve()
            for key in list(self.folder_expansion):
                if Path(key).is_relative_to(root):
                    del self.folder_expansion[key]
            self.scan()
            if self.folder_view.isChecked():
                for index in range(self.tree.topLevelItemCount()):
                    item = self.tree.topLevelItem(index)
                    if item.data(0, Qt.ItemDataRole.UserRole + 1) == str(root):
                        item.setExpanded(True)
                        for child_index in range(item.childCount()):
                            item.child(child_index).setExpanded(False)
                        target = item.child(0) if item.childCount() else item
                        self.tree.setCurrentItem(target)
                        self.tree.scrollToItem(target)
                        break

    def reload_categories(self):
        current = self.category.currentData() or ""
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem(tr('Uncategorized'), "")
        for name in self.db.categories():
            self.category.addItem(name, name)
        self.category.setCurrentIndex(max(0, self.category.findData(current)))
        self.category.blockSignals(False)

    def edit_categories(self):
        CategoryDialog(self.db, self).exec()
        if self.active_category not in (None, "") and self.active_category not in self.db.categories():
            self.active_category = self.db.metadata(self.selected.fingerprint)[1] if self.selected else ""
        self.reload_categories()
        self.populate()

    def scan(self):
        if not self.roots:
            self.add_folder()
            return
        found = []
        visited = set()
        self.thumbnail_cache.clear()
        changed_files = 0
        for root in self.roots:
            for path in Path(root).rglob('*'):
                if not path.is_file() or path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                    continue
                path = path.resolve()
                if path in visited:
                    continue
                visited.add(path)
                try:
                    stat = path.stat()
                    old = self.db.file_state(str(path))
                    if old is None or old != (stat.st_mtime, stat.st_size):
                        changed_files += 1
                    self.db.set_file_state(str(path), stat.st_mtime, stat.st_size)
                    found.extend(read_resource_file(path))
                except Exception as exc:
                    print(tr('Could not read {0}: {1}', path, exc))
        for shape in (r for r in found if isinstance(r, Shape) and not r.errors):
            try:
                shape_segments(shape)
            except ShapeError as exc:
                shape.errors.append(str(exc))
        bind_shape_files(found)
        self.patterns = found
        self.populate()
        self.status.setText(
            tr('Definitions found: {0} | New/modified files: {1}', len(found), changed_files)
        )

    @staticmethod
    def pattern_key(pattern):
        # Identical definitions in different files are separate library entries.
        return pattern.source, pattern.name, pattern.fingerprint

    def folder_chain(self, source):
        if not source:
            return []
        parent = Path(source).resolve().parent
        roots = [Path(root).resolve() for root in self.roots]
        matches = [root for root in roots if parent.is_relative_to(root)]
        root = max(matches, key=lambda path: len(path.parts)) if matches else parent
        chain = [root]
        for part in parent.relative_to(root).parts:
            chain.append(chain[-1] / part)
        return chain

    def toggle_folder_view(self, enabled):
        self.library_views.setCurrentWidget(self.tree if enabled else self.list)
        self.populate()
        if enabled and self.tree.currentItem():
            parent = self.tree.currentItem().parent()
            while parent:
                parent.setExpanded(True)
                parent = parent.parent()
            self.tree.scrollToItem(self.tree.currentItem())

    def remember_folder(self, item, expanded):
        # Search opens matching branches temporarily; keep the browsing state.
        if not self.search.text().strip():
            key = item.data(0, Qt.ItemDataRole.UserRole + 1)
            if key:
                self.folder_expansion[key] = expanded

    def populate(self):
        self.close_folders.setEnabled(bool(self.roots))
        query = self.search.text().strip().lower()
        current_key = self.pattern_key(self.selected) if self.selected else None
        current_branch = None
        current_item = self.tree.currentItem()
        if (self.folder_view.isChecked() and current_item is not None
                and current_item.data(0, Qt.ItemDataRole.UserRole) is None
                and current_item.childCount()):
            current_branch = current_item.data(0, Qt.ItemDataRole.UserRole + 1)
        self.list.blockSignals(True)
        self.tree.blockSignals(True)
        self.list.clear()
        self.tree.clear()
        folders = {}
        files = {}
        leaves = []
        selected_pair = None
        for p in self.patterns:
            kind = getattr(p, 'kind', 'pat')
            if self.resource_type.currentData() and ('shp' if kind == 'shx' else kind) != self.resource_type.currentData():
                continue
            fav, category, tags = self.db.metadata(p.fingerprint)
            if query and not any(query in text.lower() for text in (p.name, p.description, tags)):
                continue
            if self.favorites_only.isChecked() and not fav:
                continue
            label = ("★ " if fav else "") + p.name
            if p.errors:
                label = "⚠ " + label
            item = QListWidgetItem(label)
            item.setIcon(self.resource_icon(p))
            item.setData(Qt.ItemDataRole.UserRole, p)
            item.setToolTip(f"{p.description}\n{p.source}")
            self.list.addItem(item)
            parent = None
            for folder in self.folder_chain(p.source):
                key = str(folder)
                if key not in folders:
                    folder_item = QTreeWidgetItem([folder.name or key])
                    folder_item.setData(0, Qt.ItemDataRole.UserRole + 1, key)
                    folder_item.setData(0, Qt.ItemDataRole.UserRole + 2, 'folder')
                    folder_item.setToolTip(0, key)
                    icon = self.icons.icon('folder')
                    folder_item.setIcon(0, icon if not icon.isNull() else self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon))
                    if parent is None:
                        self.tree.addTopLevelItem(folder_item)
                    else:
                        parent.addChild(folder_item)
                    folders[key] = folder_item
                parent = folders[key]
            if p.source:
                path = Path(p.source).resolve()
                key = str(path)
                if key not in files:
                    size_text, size_tooltip = file_size_info(path)
                    file_item = QTreeWidgetItem([path.name, size_text])
                    file_item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    file_item.setToolTip(1, size_tooltip)
                    file_item.setData(0, Qt.ItemDataRole.UserRole + 1, key)
                    file_item.setData(0, Qt.ItemDataRole.UserRole + 2, 'file')
                    file_item.setToolTip(0, key)
                    icon = self.icons.icon('pat_file')
                    file_item.setIcon(0, icon if not icon.isNull() else self.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon))
                    parent.addChild(file_item)
                    files[key] = file_item
                parent = files[key]
            tree_item = QTreeWidgetItem([label])
            tree_item.setIcon(0, self.resource_icon(p))
            tree_item.setData(0, Qt.ItemDataRole.UserRole, p)
            tree_item.setData(0, Qt.ItemDataRole.UserRole + 2, 'definition')
            tree_item.setData(0, Qt.ItemDataRole.UserRole + 3, p.name.casefold())
            tree_item.setToolTip(0, f"{p.description}\n{p.source}")
            if parent is None:
                self.tree.addTopLevelItem(tree_item)
            else:
                parent.addChild(tree_item)
            leaves.append((item, tree_item))
            if self.pattern_key(p) == current_key and selected_pair is None:
                selected_pair = (item, tree_item)
        self.sort_explorer()
        for key, branch in (*folders.items(), *files.items()):
            branch.setExpanded(bool(query) or self.folder_expansion.get(key, branch.parent() is None))
        selected_pair = selected_pair or (leaves[0] if leaves else None)
        if selected_pair:
            self.list.setCurrentItem(selected_pair[0])
            branches = {**folders, **files}
            self.tree.setCurrentItem(branches.get(current_branch, selected_pair[1]))
        self.list.blockSignals(False)
        self.tree.blockSignals(False)
        self.populate_categories()
        if self.active_category is not None:
            self.select_category(self.category_tree.currentItem(), preserve=True)
            return
        if selected_pair:
            self.select_item(self.tree.currentItem() if self.folder_view.isChecked() else selected_pair[0],
                             preserve=True)
        else:
            self.fill_gallery([], tr('No matches'))
            self.clear_properties()

    def clear_properties(self):
        self.selected = None
        self.title.setText(tr('Nothing found'))
        self.description.clear()
        self.source.clear()
        self.file_size.clear()
        self.raw.clear()
        for widget in (self.favorite, self.category, self.tags):
            widget.blockSignals(True)
        self.favorite.setChecked(False)
        self.category.setCurrentIndex(0)
        self.tags.clear()
        for widget in (self.favorite, self.category, self.tags):
            widget.blockSignals(False)
        self.preview.setText(tr('No matches'))

    def resource_icon(self, pattern):
        kind = getattr(pattern, 'kind', 'pat')
        name = {'lin': 'linetype', 'shp': 'shape', 'shx': 'shape'}.get(kind, 'hatch')
        icon = self.icons.icon(name)
        return icon if not icon.isNull() else self.hatch_icon

    def sort_explorer(self):
        """Sort each folder with subfolders first, then files and definitions."""
        order = {'folder': 0, 'file': 1, 'definition': 2}

        def sort_children(parent):
            children = [parent.takeChild(0) for _ in range(parent.childCount())]
            children.sort(key=lambda item: (
                order.get(item.data(0, Qt.ItemDataRole.UserRole + 2), 2),
                item.data(0, Qt.ItemDataRole.UserRole + 3) or item.text(0).casefold(),
            ))
            for child in children:
                parent.addChild(child)
                sort_children(child)

        roots = [self.tree.takeTopLevelItem(0)
                 for _ in range(self.tree.topLevelItemCount())]
        roots.sort(key=lambda item: item.text(0).casefold())
        for root in roots:
            self.tree.addTopLevelItem(root)
            sort_children(root)

    def remember_category(self, item, expanded):
        if item.parent() is None and not self.search.text().strip():
            self.category_expansion[item.data(0, Qt.ItemDataRole.UserRole + 1)] = expanded

    def populate_categories(self):
        current = self.category_tree.currentItem()
        leaf_key = (self.pattern_key(current.data(0, Qt.ItemDataRole.UserRole))
                    if current and current.parent() is not None else None)
        self.category_tree.blockSignals(True)
        self.category_tree.clear()
        groups = {}
        for name in [*self.db.categories(), ""]:
            group = QTreeWidgetItem([name or tr('Uncategorized')])
            group.setData(0, Qt.ItemDataRole.UserRole + 1, name)
            icon = self.icons.icon('category')
            group.setIcon(0, icon if not icon.isNull() else self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon))
            self.category_tree.addTopLevelItem(group)
            groups[name] = group
        target = groups.get(self.active_category)
        for index in range(self.list.count()):
            source_item = self.list.item(index)
            pattern = source_item.data(Qt.ItemDataRole.UserRole)
            name = self.db.metadata(pattern.fingerprint)[1]
            group = groups.get(name, groups[""])
            item = QTreeWidgetItem([source_item.text()])
            item.setData(0, Qt.ItemDataRole.UserRole, pattern)
            item.setIcon(0, self.resource_icon(pattern))
            item.setToolTip(0, source_item.toolTip())
            group.addChild(item)
            if name == self.active_category and self.pattern_key(pattern) == leaf_key:
                target = item
        for name, group in groups.items():
            group.setExpanded(bool(self.search.text().strip()) or self.category_expansion.get(name, False))
        if target is not None:
            self.category_tree.setCurrentItem(target)
        self.category_tree.blockSignals(False)

    def select_category(self, current, previous=None, preserve=False):
        if current is None:
            return
        group = current.parent() if current.parent() is not None else current
        self.active_category = group.data(0, Qt.ItemDataRole.UserRole + 1)
        patterns = [group.child(i).data(0, Qt.ItemDataRole.UserRole)
                    for i in range(group.childCount())]
        pattern = current.data(0, Qt.ItemDataRole.UserRole)
        if pattern is None and patterns:
            key = self.pattern_key(self.selected) if preserve and self.selected else None
            pattern = next((p for p in patterns if self.pattern_key(p) == key), patterns[0])
        self.fill_gallery(patterns, tr('Category: {0}', group.text(0)), pattern)
        if pattern is None:
            self.clear_properties()
        else:
            self.show_pattern(pattern)

    def select_item(self, current, previous=None, preserve=False):
        if not current:
            return
        self.active_category = None
        self.category_tree.blockSignals(True)
        self.category_tree.setCurrentItem(None)
        self.category_tree.blockSignals(False)
        pattern = (current.data(0, Qt.ItemDataRole.UserRole)
                   if isinstance(current, QTreeWidgetItem) else current.data(Qt.ItemDataRole.UserRole))
        if isinstance(current, QTreeWidgetItem):
            context = current.parent() if pattern is not None else current
            items = []
            pending = [context] if context is not None else [current]
            while pending:
                node = pending.pop()
                value = node.data(0, Qt.ItemDataRole.UserRole)
                if value is not None:
                    items.append(value)
                else:
                    pending.extend(node.child(i) for i in reversed(range(node.childCount())))
            heading = context.text(0) if context is not None else tr('Resources')
        else:
            items = [self.list.item(i).data(Qt.ItemDataRole.UserRole)
                     for i in range(self.list.count())]
            items = [p for p in items if p.source == pattern.source]
            heading = Path(pattern.source).name if pattern.source else tr('Resources')
        if not items:
            return
        # Explorer rows have their own folder-first alphabetical order; keep
        # the gallery's established library order independent of that tree.
        pattern_order = {self.pattern_key(p): index for index, p in enumerate(self.patterns)}
        items.sort(key=lambda p: pattern_order.get(self.pattern_key(p), len(pattern_order)))
        if pattern is None:
            key = self.pattern_key(self.selected) if preserve and self.selected else None
            pattern = next((p for p in items if self.pattern_key(p) == key), items[0])
        self.fill_gallery(items, heading, pattern)
        self.show_pattern(pattern)

    def activate_explorer(self, item, *_):
        # A click on the previously selected explorer row must also switch
        # back from category browsing (currentItemChanged would not fire).
        if self.active_category is not None:
            self.select_item(item)

    def fill_gallery(self, patterns, heading, selected=None):
        self.thumbnail_timer.stop()
        self.thumbnail_queue.clear()
        self.gallery.blockSignals(True)
        self.gallery.clear()
        self.gallery_title.setText(f"{heading} — {len(patterns)}")
        self.gallery_title.setToolTip(heading)
        for pattern in patterns:
            favorite, _, _ = self.db.metadata(pattern.fingerprint)
            label = ("★ " if favorite else "") + pattern.name
            if pattern.errors:
                label = "⚠ " + label
            item = QListWidgetItem(label)
            # Keep tile geometry independent of placeholder/thumbnail icon sizes.
            # Async icon updates otherwise leave stale positions in IconMode.
            item.setSizeHint(self.gallery.gridSize())
            item.setData(Qt.ItemDataRole.UserRole, pattern)
            tooltip = f"{pattern.name}\n{pattern.description}\n{pattern.source}"
            if pattern.errors:
                tooltip += tr('\n\nErrors:\n') + "\n".join(pattern.errors)
            item.setToolTip(tooltip)
            icon = self.thumbnail_cache.get(self.thumbnail_key(pattern))
            item.setIcon(icon if icon is not None else self.resource_icon(pattern))
            self.gallery.addItem(item)
            if icon is None:
                self.thumbnail_queue.append(item)
            if selected is not None and self.pattern_key(pattern) == self.pattern_key(selected):
                self.gallery.setCurrentItem(item)
        self.gallery.blockSignals(False)
        self.update_batch_selection()
        if self.thumbnail_queue:
            self.thumbnail_timer.start(0)

    def update_batch_selection(self):
        count = len(self.gallery.selectedItems())
        self.selection_count.setText(tr('Selected: {0}', count))
        self.batch_assign.setEnabled(count > 0)
        # The property form describes the current tile; multi-selection uses
        # an explicit batch dialog so heterogeneous metadata isn't overwritten.
        for widget in (self.favorite, self.category, self.tags):
            widget.setEnabled(count <= 1)

    def thumbnail_key(self, pattern):
        # LIN and SHP may reference different local definitions in different files.
        if isinstance(pattern, (Linetype, Shape)):
            return pattern.source, pattern.fingerprint, self.preview_size
        return pattern.fingerprint, self.preview_size

    def change_preview_size(self, key):
        if key == self.preview_size:
            return
        self.preview_size = key
        self.preview_size_buttons[key].setChecked(True)
        self.db.set_setting('preview_size', key)
        width, height = PREVIEW_SIZES[key]
        self.gallery.setIconSize(QSize(width, height))
        self.gallery.setGridSize(QSize(width + 22, height + 40))
        self.thumbnail_timer.stop()
        self.thumbnail_queue.clear()
        for index in range(self.gallery.count()):
            item = self.gallery.item(index)
            item.setSizeHint(self.gallery.gridSize())
            pattern = item.data(Qt.ItemDataRole.UserRole)
            icon = self.thumbnail_cache.get(self.thumbnail_key(pattern))
            item.setIcon(icon if icon is not None else self.resource_icon(pattern))
            if icon is None:
                self.thumbnail_queue.append(item)
        if self.thumbnail_queue:
            self.thumbnail_timer.start(0)
        if self.gallery.currentItem() is not None:
            self.gallery.scrollToItem(self.gallery.currentItem())

    def assign_batch_metadata(self, checked=False, *, patterns=None):
        selected = (patterns if patterns is not None else
                    [item.data(Qt.ItemDataRole.UserRole) for item in self.gallery.selectedItems()])
        if not selected:
            return
        dialog = BatchMetadataDialog(self.db.categories(), len(selected), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        category = dialog.category.currentData() if dialog.change_category.isChecked() else None
        tags = dialog.tags.text() if dialog.change_tags.isChecked() else None
        if category is None and tags is None:
            return
        try:
            self.db.update_metadata_batch([pattern.fingerprint for pattern in selected],
                                          category=category, tags=tags,
                                          append_tags=dialog.tag_mode.currentData())
        except (ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, tr('Bulk assignment'), str(exc))
            return
        keys = {self.pattern_key(pattern) for pattern in selected}
        self.populate()
        self.gallery.blockSignals(True)
        self.gallery.clearSelection()
        for index in range(self.gallery.count()):
            item = self.gallery.item(index)
            if self.pattern_key(item.data(Qt.ItemDataRole.UserRole)) in keys:
                item.setSelected(True)
        self.gallery.blockSignals(False)
        self.update_batch_selection()

    def render_next_thumbnail(self):
        if not self.thumbnail_queue:
            return
        item = self.thumbnail_queue.pop(0)
        pattern = item.data(Qt.ItemDataRole.UserRole)
        key = self.thumbnail_key(pattern)
        icon = self.thumbnail_cache.get(key)
        if icon is None:
            width, height = PREVIEW_SIZES[self.preview_size]
            image = render_pattern(pattern, width=width, height=height)
            painter = QPainter(image)
            painter.setPen(QPen(QColor("#aab2bc"), 1))
            painter.drawRect(0, 0, image.width() - 1, image.height() - 1)
            painter.end()
            icon = QIcon(QPixmap.fromImage(image))
            self.thumbnail_cache[key] = icon
            if len(self.thumbnail_cache) > 512:
                self.thumbnail_cache.popitem(last=False)
        item.setIcon(icon)
        if self.thumbnail_queue:
            self.thumbnail_timer.start(0)

    def refresh_selected_previews(self, patterns):
        """Read selected definitions from disk again, then rebuild their previews."""
        selected_keys = {self.pattern_key(pattern) for pattern in patterns}
        if not selected_keys:
            return
        loaded = {}
        failures = []
        for source in dict.fromkeys(pattern.source for pattern in patterns):
            try:
                loaded[source] = read_resource_file(Path(source))
            except Exception as exc:
                failures.append(tr('Could not read {0}: {1}', source, exc))

        replacements = {}
        for pattern in patterns:
            if pattern.source not in loaded:
                continue
            definitions = loaded[pattern.source]
            replacement = next((p for p in definitions if p.name == pattern.name), None)
            if replacement is None:
                # A renamed definition can still be identified by its geometry.
                replacement = next((p for p in definitions
                                    if p.fingerprint == pattern.fingerprint), None)
            replacements[self.pattern_key(pattern)] = replacement
            if isinstance(replacement, Shape) and not replacement.errors:
                try:
                    shape_segments(replacement)
                except ShapeError as exc:
                    replacement.errors.append(str(exc))
            if replacement is not None and replacement.fingerprint != pattern.fingerprint:
                metadata = self.db.metadata(pattern.fingerprint)
                if metadata != (0, '', '') and self.db.metadata(replacement.fingerprint) == (0, '', ''):
                    self.db.save_metadata(replacement.fingerprint, *metadata)

        if replacements:
            # LIN definitions need the same local SHP/SHX bindings as a full scan.
            fresh = [p for p in replacements.values() if p is not None]
            shape_context = [p for p in self.patterns if isinstance(p, Shape)
                             and p.source not in loaded]
            shape_context.extend(p for group in loaded.values() for p in group
                                 if isinstance(p, Shape))
            bind_shape_files([*shape_context, *fresh])
            invalid = {self.thumbnail_key(p)[:-1] for p in [*patterns, *fresh]}
            for key in list(self.thumbnail_cache):
                if key[:-1] in invalid:
                    del self.thumbnail_cache[key]
            self.patterns = [replacement for p in self.patterns
                             if (replacement := replacements.get(self.pattern_key(p), p)) is not None]
            if self.selected is not None:
                self.selected = replacements.get(self.pattern_key(self.selected), self.selected)
            self.populate()

        # Restore multi-selection using the new fingerprints after rereading.
        restored_keys = {self.pattern_key(p) for key in selected_keys
                         if (p := replacements.get(key)) is not None}
        restored_keys.update(selected_keys - replacements.keys())
        self.gallery.blockSignals(True)
        self.gallery.clearSelection()
        for index in range(self.gallery.count()):
            item = self.gallery.item(index)
            item.setSelected(self.pattern_key(item.data(Qt.ItemDataRole.UserRole)) in restored_keys)
        self.gallery.blockSignals(False)
        self.update_batch_selection()
        if failures:
            QMessageBox.warning(self, tr('Refresh'), '\n'.join(failures))

    def select_tile(self, current, previous=None):
        if current is None:
            return
        pattern = current.data(Qt.ItemDataRole.UserRole)
        if self.active_category is not None:
            current_category = self.category_tree.currentItem()
            if current_category is not None and current_category.parent() is not None:
                group = current_category.parent()
                for index in range(group.childCount()):
                    child = group.child(index)
                    if self.pattern_key(child.data(0, Qt.ItemDataRole.UserRole)) == self.pattern_key(pattern):
                        self.category_tree.blockSignals(True)
                        self.category_tree.setCurrentItem(child)
                        self.category_tree.blockSignals(False)
                        break
            self.show_pattern(pattern)
            return
        # Keep folder/file selection so choosing a tile doesn't narrow its grid.
        tree_item = self.tree.currentItem()
        if tree_item is not None and tree_item.data(0, Qt.ItemDataRole.UserRole) is not None:
            parent = tree_item.parent()
            if parent is not None:
                for index in range(parent.childCount()):
                    child = parent.child(index)
                    value = child.data(0, Qt.ItemDataRole.UserRole)
                    if value is not None and self.pattern_key(value) == self.pattern_key(pattern):
                        self.tree.blockSignals(True)
                        self.tree.setCurrentItem(child)
                        self.tree.blockSignals(False)
                        break
        self.list.blockSignals(True)
        for index in range(self.list.count()):
            item = self.list.item(index)
            if self.pattern_key(item.data(Qt.ItemDataRole.UserRole)) == self.pattern_key(pattern):
                self.list.setCurrentItem(item)
                break
        self.list.blockSignals(False)
        self.show_pattern(pattern)

    def show_pattern(self, pattern):
        self.selected = pattern
        p = self.selected
        self.title.setText(p.name)
        self.description.setText(p.description)
        self.source.setText(p.source)
        size_text, size_tooltip = file_size_info(p.source)
        self.file_size.setText(size_text)
        self.file_size.setToolTip(size_tooltip)
        self.raw.setPlainText(p.raw)
        fav, category, tags = self.db.metadata(p.fingerprint)
        for widget in (self.favorite, self.category, self.tags):
            widget.blockSignals(True)
        self.favorite.setChecked(bool(fav))
        self.category.setCurrentIndex(max(0, self.category.findData(category)))
        self.tags.setText(tags)
        for widget in (self.favorite, self.category, self.tags):
            widget.blockSignals(False)
        diagnostics = p.errors + p.warnings
        self.status.setText(" | ".join(diagnostics) if diagnostics else tr('No basic validation errors found.'))
        self.refresh_preview()

    def change_zoom(self, factor):
        self.zoom_percent.setValue(self.zoom_percent.value() * factor)

    def set_slider_zoom(self, value):
        self.zoom_percent.setValue(10.0 * 10 ** (value / 100.0))

    def update_zoom(self, percent):
        self.zoom_slider.blockSignals(True)
        self.zoom_slider.setValue(round(100 * math.log10(percent / 10.0)))
        self.zoom_slider.blockSignals(False)
        self.schedule_preview()

    def schedule_preview(self):
        self.preview_timer.start()

    def refresh_preview(self):
        self.preview_timer.stop()
        if not self.selected:
            return
        fit = self.scale_mode.currentIndex() == 0
        size = self.preview.contentsRect().size()
        image = render_pattern(self.selected, width=max(1, size.width()),
                               height=max(1, size.height()), fit_density=fit,
                               zoom=self.zoom_percent.value() / 100.0)
        self.preview.setPixmap(QPixmap.fromImage(image))

    def save_meta(self, *_):
        if not self.selected or len(self.gallery.selectedItems()) > 1:
            return
        self.db.save_metadata(
            self.selected.fingerprint,
            self.favorite.isChecked(),
            self.category.currentData() or "",
            self.tags.text().strip()
        )
        self.populate()

def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setStyle("Fusion")
    window = MainWindow()
    app._main_window = window
    window.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
