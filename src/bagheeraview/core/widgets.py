"""
Custom Widgets for the Bagheera Image Viewer.

This module provides specialized Qt widgets used throughout the Bagheera UI,
including:
- TagTreeView: A tree view with custom click handling for tag management.
- TagEditWidget: A comprehensive widget for viewing and editing file tags,
  integrating with Baloo for available tags.
- LayoutsWidget: A widget to manage, save, and load window layouts.
- HistoryWidget: A widget to display and manage search/view history.
"""
import errno
import os
import glob
import shutil
import json
import lmdb
import logging
import re
import time
from datetime import datetime
from collections import Counter, deque
from itertools import chain

from PySide6.QtWidgets import (
    QApplication, QWidget,  QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton,
    QMessageBox, QSizePolicy, QInputDialog, QTableWidget, QTableWidgetItem,
    QMenu, QHeaderView, QAbstractItemView, QTreeView, QLabel, QTextEdit,
    QComboBox, QCompleter, QToolBar, QDialog, QDialogButtonBox,
    QProgressBar, QFormLayout, QCheckBox, QTreeWidget, QTreeWidgetItem
)
from PySide6.QtGui import (
    QIcon, QStandardItemModel, QStandardItem, QColor, QPainter, QPen,
    QPalette, QAction, QKeySequence
)
from PySide6.QtCore import (
    Signal, QSortFilterProxyModel, Slot, QStringListModel, Qt, QTimer, QEvent,
    QModelIndex, QProcess
)

from bagheerainfo.core.aliases import AliasIndex, normalize_name, tag_name
from bagheerainfo.core.files import replace_file
from bagheerainfo.core.programs import suite_command
from bagheerainfo.core.store import get_tag_information_store
from bagheerainfo.core.tagrenames import (
    change_config_file, note_tag_rename, renamed_tag_list, renamed_tag_value,
    tag_renames)
from bagheerainfo.gui.aliasui import (
    AliasDelegate, NormalizedFilterProxyModel, alias_brush,
    alias_display_names, alias_tooltip, ask_alias, is_real_name,
    stored_alias_index, style_alias_font)
from bagheerasearch.core.savedsearches import (
    SearchRenamer, rename_tag_in_settings)
from bagheerasearch.tools.baloo_tools import get_original_tags
from bagheerasearch.tools.baloo_tools import list_tags as list_baloo_tags

from .bookmarks import FOLDER_KEY, folder_path, is_folder_record
from .constants import (
    LAYOUTS_DIR, RATING_XATTR_NAME, XATTR_COMMENT_NAME, XATTR_NAME,
    FACES_MENU_MAX_ITEMS_DEFAULT, APP_CONFIG, BOOKMARKS_PATH, HISTORY_PATH,
    PROG_FILE_NAME, DIRECTORY_TAG_INFO, TAG_INFO_TEMPLATE, TAG_INFO_DB_PATH,
    APP_DATA_DIR, PERSON_RECOGNITION_PATH, NAME_HISTORY_KEYS, change_saved_config,
    SEARCH_CONFIG_PATH, follow_saved_tag_renames, rename_tag_in_config,
    ALIAS_OF_ROLE, NORMALIZED_TEXT_ROLE, REAL_NAME_ROLE
)
from .imagelibrary import visible_tag_filters
from .i18n import i18nc, i18ncp
from .xattrmanager import XattrManager, split_tags

# Bagheera Tags opens this module each time it starts: what is only used by a
# function and is slow to load (the information editor, the search engine,
# exiv2...) is imported there. See tests/test_bagheeratags_start.py.

logger = logging.getLogger(__name__)


def read_available_baloo_tags():
    try:
        return list_baloo_tags()
    except (lmdb.Error, OSError, UnicodeError) as error:
        logger.warning("Failed to load Baloo tags: %s", error)
        return None


def _load_available_baloo_tags(widget):
    tags = read_available_baloo_tags()
    if tags is None:
        return
    if set(tags) != set(widget.available_tags):
        widget._load_all = True
    widget.available_tags = tags


def clean_tag(text):
    """Return a tag as written by the user without empty levels.

    Args:
        text (str): The tag; "Person//Ana/ " gives "Person/Ana".

    Returns:
        str: The tag, or "" if nothing is left. It can have a comma, which no
        tag can have: it separates the tags in the files.
    """
    levels = (level.strip() for level in text.split("/"))
    return "/".join(level for level in levels if level)


def warn_tag_with_comma(parent, title):
    """Tell that a tag cannot have a comma."""
    QMessageBox.warning(parent, title, i18nc(
        "@info", "A tag cannot contain a comma."))


class MiddleElidedLabel(QLabel):
    """A label that keeps its full text while fitting its available width."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full_text = ""
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text):
        self._full_text = text
        self._update_elision()

    def text(self):
        return self._full_text

    def _update_elision(self):
        width = max(0, self.contentsRect().width() - 2 * self.margin())
        text = self.fontMetrics().elidedText(self._full_text, Qt.ElideMiddle, width)
        super().setText(text)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_elision()

    def changeEvent(self, event):
        super().changeEvent(event)
        if (event.type() in (QEvent.FontChange, QEvent.StyleChange)
                and hasattr(self, "_full_text")):
            self._update_elision()


def _rename_tag_info_entries(old_tag, new_tag, store=None, keep_old_name=False,
                             information=None):
    """Rename the information and aliases of a tag without changing shared records.

    Renaming onto a tag that has information merges both tags (see
    TagInformationStore.merge_tag).

    Args:
        old_tag (str): The tag renamed.
        new_tag (str): Its new name.
        store (TagInformationStore | None): The store; the shared one by
            default.
        keep_old_name (bool): Keep the old name as an alias of the tag.
        information (str | None): Which document to keep when both tags
            have different ones (see merge_tag).

    Raises:
        TagInformationConflict: When both tags have different documents and
            ``information`` is None.
    """
    store = store or get_tag_information_store(TAG_INFO_DB_PATH)
    if store.has_info(new_tag):
        return store.merge_tag(old_tag, new_tag, information=information,
                               keep_source_name=keep_old_name)
    return store.rename_tag_prefix(old_tag, new_tag,
                                   keep_old_name=keep_old_name)


# Most recently used tags listed first in the grouped quick-tags menus
QUICK_TAGS_RECENT_COUNT = 5


def plain_quick_tags():
    """Whether the quick-tags menus list unassigned tags by full name."""
    return bool(APP_CONFIG.get("plain_tags", True))


def quick_tag_sort_key(name):
    """Alphabetical order of tags, ignoring case."""
    return (name.casefold(), name)


def menu_label(text):
    """``text`` as a menu entry: an ``&`` is shown, not a mnemonic."""
    return text.replace("&", "&&")


def mnemonic_key(text):
    """The key of the mnemonic of ``text``, upper case, or None."""
    match = re.search(r"&([^&\s])", text.replace("&&", ""))
    return match.group(1).upper() if match else None


def with_mnemonic_hint(text):
    """``text`` with the key of its mnemonic in the shortcut column.

    Styles such as Breeze underline mnemonics only while Alt is held, so
    a mnemonic that works without Alt (in a menu) is shown as a shortcut.
    """
    key = mnemonic_key(text)
    return f"{text}\t{key}" if key else text


# Property of a menu entry: the digit key that selects it
NUMBER_KEY_PROPERTY = "bagheera_number_key"


def set_number_key(action, number):
    """Make the key ``number`` select ``action`` in a :class:`NumberKeyMenu`.

    The number is shown in the shortcut column of the entry. It is not a
    mnemonic: Breeze draws that column as is, so an ``&`` would be shown.
    """
    action.setText(f"{action.text()}\t{number}")
    action.setProperty(NUMBER_KEY_PROPERTY, str(number))


def number_key_action(menu, event):
    """The entry of ``menu`` whose number key (main row or keypad) is pressed."""
    if event.modifiers() & ~(Qt.KeypadModifier | Qt.AltModifier):
        return None
    text = event.text()
    if len(text) != 1 or not text.isdigit():
        return None
    for action in menu.actions():
        if (action.property(NUMBER_KEY_PROPERTY) == text
                and action.isVisible() and action.isEnabled()):
            return action
    return None


def hide_menu_chain(menu):
    """Hide ``menu`` and the menus it is a submenu of, as Qt does when an
    entry is chosen."""
    while isinstance(menu, QMenu):
        menu.hide()
        menu = menu.parentWidget()


class NumberKeyMenu(QMenu):
    """A menu whose entries marked by :func:`set_number_key` are chosen
    with their digit key."""

    def keyPressEvent(self, event):
        action = number_key_action(self, event)
        if action is None:
            super().keyPressEvent(event)
            return
        event.accept()
        hide_menu_chain(self)
        # Toggles a checkable entry and emits triggered(checked)
        action.trigger()


def add_quick_tag_tree(menu, tags, add_tag_action, add_submenu=None):
    """Add ``tags`` to ``menu`` grouped in submenus by their path levels.

    ``tag1/a/c`` and ``tag1/b`` give one ``tag1`` submenu holding an ``a``
    submenu (with the ``c`` entry) and a ``b`` entry. A tag that is also
    the parent of others (``tag1`` with ``tag1/a``) is the first entry of
    its own submenu. Each level is in alphabetical order, ignoring case.
    Labels and titles are given escaped with :func:`menu_label`.

    Args:
        menu (QMenu): Menu to fill.
        tags (iterable[str]): Full tag names.
        add_tag_action (callable): ``add_tag_action(menu, label, tag)`` adds
            the entry ``label`` for the full ``tag`` and returns its action.
        add_submenu (callable, optional): ``add_submenu(menu, title)`` adds
            and returns a submenu; ``menu.addMenu(title)`` by default.
    """
    root = {}
    for tag in tags:
        parts = [part for part in tag.split("/") if part]
        if not parts:
            continue
        children = root
        for part in parts[:-1]:
            children = children.setdefault(part, [None, {}])[1]
        children.setdefault(parts[-1], [None, {}])[0] = tag

    def fill(target, children):
        for name in sorted(children, key=quick_tag_sort_key):
            tag, sub_children = children[name]
            label = menu_label(name)
            if not sub_children:
                add_tag_action(target, label, tag)
                continue
            submenu = add_submenu(target, label) if add_submenu \
                else target.addMenu(label)
            if tag is not None:
                add_tag_action(submenu, label, tag)
                submenu.addSeparator()
            fill(submenu, sub_children)

    fill(menu, root)


def _rename_tag_in_window(main_win, old_tag, new_tag):
    """Rename a tag in the values that the main window keeps of its own."""
    for attribute in NAME_HISTORY_KEYS:
        values = getattr(main_win, attribute, None)
        if isinstance(values, list):
            setattr(main_win, attribute,
                    renamed_tag_list(values, old_tag, new_tag))

    session_tags = getattr(main_win, "session_tags", None)
    if isinstance(session_tags, set) and session_tags:
        renamed_session_tags = set(renamed_tag_list(
            session_tags, old_tag, new_tag))
        session_tags.clear()
        session_tags.update(renamed_session_tags)

    if hasattr(main_win, "mru_tags"):
        main_win.mru_tags = deque(
            renamed_tag_list(main_win.mru_tags, old_tag, new_tag),
            maxlen=main_win.mru_tags.maxlen)

    rename_in_searches = getattr(main_win, "rename_tag_in_searches", None)
    if callable(rename_in_searches):
        rename_in_searches(old_tag, new_tag)

    _rename_tag_in_views(main_win, old_tag, new_tag)


def _rename_tag_in_views(main_win, old_tag, new_tag):
    """Rename a tag in the grouping of the main window and in its bookmarks.

    The thumbnails are not regrouped: their files may still have the old
    name (see MainWindow._schedule_tag_regroup).
    """
    combo = getattr(main_win, "view_mode_combo", None)
    for index in range(combo.count() if combo is not None else 0):
        mode = combo.itemData(index)
        renamed = renamed_group_mode(mode, old_tag, new_tag)
        if renamed != mode:
            view_mode_index(combo, renamed)  # In the same entry.

    # The views to go back to and the bookmarks with a shortcut.
    shortcuts = getattr(main_win, "shortcut_controller", None)
    _rename_tag_in_records(
        (*getattr(main_win, "_navigation_states", ()),
         *getattr(shortcuts, "_bookmark_shortcuts", {}).values()),
        old_tag, new_tag)

    # The file of bookmarks already has the new name.
    bookmarks = getattr(main_win, "_sidebar_content", {}).get(
        getattr(main_win, "bookmarks_tab", None))
    if bookmarks is not None:
        bookmarks.rename_tag(old_tag, new_tag)


def _rename_tag_in_records(records, old_tag, new_tag):
    """Rename a tag in the searches and groupings of some bookmarks.

    Args:
        records (Iterable[dict]): The bookmarks, changed in place, or other
            records with a "query" or a "group". What is not a record is
            left out.
        old_tag (str): The tag renamed.
        new_tag (str): Its new name.

    Returns:
        bool: Whether any of them has changed.
    """
    searches = SearchRenamer(old_tag, new_tag)
    changed = False
    for record in records:
        if not isinstance(record, dict):
            continue
        renamed = {
            "query": searches.rename(record.get("query")),
            "group": renamed_group_mode(record.get("group"), old_tag, new_tag)}
        for key, value in renamed.items():
            if value != record.get(key):
                record[key] = value
                changed = True
    return changed


def _change_saved_data(path, change, keep_date=False):
    """Change what a JSON file has, written only if it is something else.

    If the file cannot be read or written (logged), it is as it was.

    Args:
        path (str): The file.
        change (Callable): Gets the data and returns what to save, or None
            to leave the file as it is.
        keep_date (bool): Leave the file with its modification time.
    """
    try:
        with open(path, "r", encoding="utf-8") as file:
            stat = os.fstat(file.fileno())
            changed = change(json.load(file))
        if changed is not None:
            with replace_file(path) as file:
                json.dump(changed, file, indent=4)
            if keep_date:
                os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    except FileNotFoundError:
        pass
    except Exception:  # noqa: BLE001 - the tag is renamed anyway
        logger.warning("Could not rename a tag in %s", path, exc_info=True)


def rename_tag_in_bookmarks(old_tag, new_tag):
    """Rename a tag in the searches and groupings of the saved bookmarks.

    Args:
        old_tag (str): The tag renamed.
        new_tag (str): Its new name.
    """
    _change_saved_data(BOOKMARKS_PATH, lambda bookmarks: bookmarks if
                       _rename_tag_in_records(bookmarks, old_tag, new_tag) else None)


def renamed_history(history, old_tag, new_tag):
    """Return the history after renaming a tag, or None if nothing changes.

    Two searches that become the same one are left once, with the date of
    the last one.

    Args:
        history (list[dict]): The entries, the newest first.
        old_tag (str): The tag renamed.
        new_tag (str): Its new name.
    """
    searches = SearchRenamer(old_tag, new_tag)
    entries = []
    changed = set()
    for entry in history:
        term = entry.get("path") if isinstance(entry, dict) else None
        renamed = searches.rename(term)
        if renamed != term:
            entry = {**entry, "path": renamed}
            changed.add(renamed)
        entries.append(entry)
    if not changed:
        return None
    kept = []
    seen = set()
    for entry in entries:
        term = entry.get("path") if isinstance(entry, dict) else None
        if term not in changed or term not in seen:
            kept.append(entry)
        seen.add(term)
    return kept


def rename_tag_in_history(old_tag, new_tag):
    """Rename a tag in the searches of the saved history.

    Args:
        old_tag (str): The tag renamed.
        new_tag (str): Its new name.
    """
    _change_saved_data(HISTORY_PATH, lambda history: renamed_history(
        history, old_tag, new_tag))


def rename_tag_in_layouts(old_tag, new_tag):
    """Rename a tag in the text of the search bar of the saved layouts.

    Their list shows the date of each file, which is kept.

    Args:
        old_tag (str): The tag renamed.
        new_tag (str): Its new name.
    """
    searches = SearchRenamer(old_tag, new_tag)

    def rename(layout):
        window = layout.get("main_window") if isinstance(layout, dict) else None
        text = window.get("search_text") if isinstance(window, dict) else None
        renamed = searches.rename(text)
        if renamed == text:
            return None
        window["search_text"] = renamed
        return layout

    for path in glob.glob(os.path.join(glob.escape(LAYOUTS_DIR), "*.layout")):
        _change_saved_data(path, rename, keep_date=True)


def rename_tag_in_search_config(old_tag, new_tag, number=None):
    """Rename a tag in the saved settings of Bagheera Search.

    It is also noted there: if Bagheera Search is open, it follows it.

    Args:
        old_tag (str): The tag renamed.
        new_tag (str): Its new name.
        number (int | None): The number of the rename in the settings of the
            viewer.
    """
    def rename(settings):
        rename_tag_in_settings(settings, old_tag, new_tag)
        note_tag_rename(settings, old_tag, new_tag, number)

    change_config_file(SEARCH_CONFIG_PATH, rename)


def follow_tag_renames(main_win=None):
    """Apply the tags renamed meanwhile in other applications.

    Their old names are still in the configuration in memory and in the
    main window, which would save them again.

    Args:
        main_win (MainWindow | None): The main window of the viewer. Its
            ``last_tag_rename`` is the number of the last one it knows.
    """
    follow_saved_tag_renames(APP_CONFIG)
    if main_win is None:
        return
    renames = tag_renames(APP_CONFIG, getattr(main_win, "last_tag_rename", 0))
    for number, old_tag, new_tag in renames:
        _rename_tag_in_window(main_win, old_tag, new_tag)
        main_win.last_tag_rename = number
    if renames:
        _regroup_by_tags(main_win)


def _regroup_by_tags(main_win):
    """Group the thumbnails again if they are grouped by tags."""
    regroup = getattr(main_win, "_schedule_tag_regroup", None)
    if callable(regroup):
        regroup()


def _update_config_for_tag_rename(old_tag, new_tag, main_win):
    """Keep tag-valued configuration and in-memory quick tags in sync.

    Returns:
        int: The number of the rename in the configuration.
    """
    follow_tag_renames(main_win)  # In the order in which they were made.
    number = rename_tag_in_config(APP_CONFIG, old_tag, new_tag)
    if main_win is not None:
        _rename_tag_in_window(main_win, old_tag, new_tag)
        main_win.last_tag_rename = number
    return number


# Grouping combo values that group by the tags below one chosen tag, which
# acts as the only root: "tag:Person/Family".
TAG_GROUP_MODE_PREFIX = "tag:"


def tag_group_mode(tag):
    """Return the grouping combo value that groups by the tags below `tag`."""
    return f"{TAG_GROUP_MODE_PREFIX}{tag}"


def tag_group_mode_root(mode):
    """Return the root tag of a grouping combo value, or None for other modes."""
    if isinstance(mode, str) and mode.startswith(TAG_GROUP_MODE_PREFIX):
        return mode[len(TAG_GROUP_MODE_PREFIX):] or None
    return None


def renamed_group_mode(mode, old_tag, new_tag):
    """Return a grouping combo value after renaming ``old_tag``."""
    root = tag_group_mode_root(mode)
    if root is None:
        return mode
    return tag_group_mode(renamed_tag_value(root, old_tag, new_tag))


def tag_group_mode_text(tag):
    """Return the grouping combo text of the mode that groups below `tag`."""
    return i18nc("@item:inlistbox", "Separate by Tag '%1'", tag)


def view_mode_index(combo, mode):
    """Return the index of a grouping mode in the grouping combo.

    The combo holds at most one entry that groups below a chosen tag: a new
    tag reuses that entry, and it is added the first time it is needed.

    Args:
        combo (QComboBox): The main window grouping combo.
        mode (str): The grouping value (e.g. "folder" or "tag:Person").

    Returns:
        int: The index of the mode, or -1 if it is unknown.
    """
    tag = tag_group_mode_root(mode)
    if tag is None:
        return combo.findData(mode)
    text = tag_group_mode_text(tag)
    index = next((i for i in range(combo.count())
                  if tag_group_mode_root(combo.itemData(i)) is not None), -1)
    if index < 0:
        combo.addItem(text, mode)
        index = combo.count() - 1
    else:
        combo.setItemText(index, text)
        combo.setItemData(index, mode)
    combo.setItemData(index, text, Qt.ToolTipRole)
    return index


def select_view_mode(main_win, mode):
    """Select a grouping mode in the main window, regrouping the thumbnails.

    Reusing the current tag entry for another tag keeps the combo index, so
    no change signal fires; the regrouping is requested directly then.

    Returns:
        bool: Whether the mode is known.
    """
    combo = main_win.view_mode_combo
    previous = combo.currentData()
    index = view_mode_index(combo, mode)
    if index < 0:
        return False
    if combo.currentIndex() != index:
        combo.setCurrentIndex(index)
    elif previous != mode:
        main_win.on_view_mode_changed(index)
    return True


def _tag_of_item(item):
    """Return the full tag of an item of a tag tree.

    Args:
        item (QStandardItem): The item; that of an alias gives the tag it
            belongs to.

    Returns:
        str: The tag, or "" for a root ("USED TAGS", "ALL TAGS").
    """
    alias_of = item.data(ALIAS_OF_ROLE)
    if alias_of:
        return alias_of
    parts = []
    while item.parent():
        parts.append(item.text())
        item = item.parent()
    return "/".join(reversed(parts))


class TagTreeView(QTreeView):
    """Custom TreeView supporting Ctrl+Click to force-mark changes.

    This class extends QTreeView to implement a special handling for Ctrl+Click
    events on checkable items, allowing users to forcefully toggle their state.
    """

    # Entries of the menus. They carry the tag of the item and, for an alias,
    # its text ("" for the tag itself), never its index: the tree may be
    # rebuilt while the menu is open (another selection, a search that
    # ends...) and using an index of the old one crashes the application.
    search_requested = Signal(str, str)
    search_on_new_session_requested = Signal(str, str)
    add_and_requested = Signal(str, str)
    add_or_requested = Signal(str, str)
    rename_all_requested = Signal(str, str)
    rename_viewed_requested = Signal(str, str)
    add_to_quick_tags_requested = Signal(str, str)
    remove_from_quick_tags_requested = Signal(str, str)
    tag_info_requested = Signal(str, str)
    group_by_tag_requested = Signal(str, str)
    manager_requested = Signal(str, str)
    # Tag aliases (see aliasui).
    add_alias_requested = Signal(str, str)
    convert_to_alias_requested = Signal(str, str)
    real_name_requested = Signal(str, str)
    rename_alias_requested = Signal(str, str)
    delete_alias_requested = Signal(str, str)
    alias_as_tag_name_requested = Signal(str, str)

    # Outside the viewer (Bagheera Tags) there is no search, grouping nor
    # quick tags: their menu entries are hidden, and the partial rename
    # acts on the selected files instead of the viewed ones.
    standalone = False
    # Browsing the tags without files (Bagheera Manager): there is no
    # partial rename either.
    browse = False
    # Function adding entries to the menu of a tag: called with the menu
    # and the proxy index of the tag (see TagEditWidget, browse mode).
    menu_extender = None

    def mousePressEvent(self, event):
        """Handles mouse press events to implement Ctrl+Click toggling.

        If Ctrl is held down while clicking a checkable item, its check state
        is toggled directly, bypassing the default model behavior. This is used
        to "force" a change state on a tag.

        Args:
            event (QMouseEvent): The mouse press event.
        """
        index = self.indexAt(event.position().toPoint())
        if (index.isValid() and event.button() == Qt.LeftButton
                and event.modifiers() == Qt.ControlModifier):
            # When Ctrl is pressed, we manually toggle the check state
            # of the item. This allows forcing a "changed" state even if
            # the tag is already applied to all/no files.
            model = self.model()
            source_index = (model.mapToSource(index)
                            if isinstance(model, QSortFilterProxyModel)
                            else index)
            item = model.sourceModel().itemFromIndex(source_index)
            if item and item.isCheckable():
                # Toggle check state manually
                new_state = (Qt.Unchecked if item.checkState() == Qt.Checked
                             else Qt.Checked)
                item.setCheckState(new_state)
                return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        """Shows a context menu to trigger a search for the selected tag."""
        index = self.indexAt(event.pos())
        if index.isValid():
            model = self.model()
            source_index = (model.mapToSource(index)
                            if isinstance(model, QSortFilterProxyModel)
                            else index)
            item = model.sourceModel().itemFromIndex(source_index)
            if item and item.data(ALIAS_OF_ROLE):
                self._alias_context_menu(event, item)
                return
            # Don't show menu for the root items "USED TAGS", "ALL TAGS"
            tag = _tag_of_item(item) if item else ""
            if tag:
                menu = QMenu(self)
                search_action = add_and_action = add_or_action = None
                search_on_new_session_action = group_by_tag_action = None
                add_to_quick_tags_action = remove_from_quick_tags_action = None
                if not self.standalone:
                    search_action = menu.addAction(
                        QIcon.fromTheme("system-search"), i18nc("@action:inmenu", "Search by this tag"))
                    add_and_action = menu.addAction(
                        QIcon.fromTheme("add"), i18nc("@action:inmenu", "Add AND this tag to search"))
                    add_or_action = menu.addAction(
                        QIcon.fromTheme("add"), i18nc("@action:inmenu", "Add OR this tag to search"))

                    menu.addSeparator()

                    search_on_new_session_action = menu.addAction(
                        QIcon.fromTheme("system-search"),
                        i18nc("@action:inmenu", "Search by this tag on a new session"))

                    menu.addSeparator()

                    group_by_tag_action = menu.addAction(
                        QIcon.fromTheme("view-group"), i18nc("@action:inmenu", "Separate by this tag"))

                    menu.addSeparator()

                    add_to_quick_tags_action = menu.addAction(
                        QIcon.fromTheme("bookmark-new"), i18nc("@action:inmenu", "Add tag to quick tags"))
                    remove_from_quick_tags_action = menu.addAction(
                        QIcon.fromTheme("bookmark-remove"), i18nc("@action:inmenu", "Remove tag from quick tags"))

                    menu.addSeparator()

                rename_all_action = menu.addAction(
                    QIcon.fromTheme("edit-rename"), i18nc("@action:inmenu", "Rename tag in all files"))
                rename_viewed_action = None
                if not self.browse:
                    rename_viewed_action = menu.addAction(
                        QIcon.fromTheme("edit-rename"),
                        i18nc("@action:inmenu", "Rename tag in selected files only") if self.standalone
                        else i18nc("@action:inmenu", "Rename tag in viewed files only"))

                menu.addSeparator()
                add_alias_action = menu.addAction(
                    QIcon.fromTheme("list-add"), i18nc("@action:inmenu", "Add alias..."))
                real_name_action = None
                if any(item.child(row, 0).data(ALIAS_OF_ROLE)
                       for row in range(item.rowCount())):
                    real_name_action = menu.addAction(
                        QIcon.fromTheme("starred-symbolic"),
                        i18nc("@action:inmenu", "Unmark as real name")
                        if item.data(REAL_NAME_ROLE)
                        else i18nc("@action:inmenu", "Mark as real name"))
                convert_action = menu.addAction(
                    QIcon.fromTheme("merge"), i18nc("@action:inmenu", "Convert into alias of..."))

                menu.addSeparator()
                tag_info_action = menu.addAction(
                    QIcon.fromTheme("tag-edit"), i18nc("@action:inmenu", "Edit tag information"))
                manager_action = self._add_manager_action(menu)
                if self.menu_extender is not None:
                    menu.addSeparator()
                    # Its entries do their work through their own signals.
                    self.menu_extender(menu, index)

                action = menu.exec(event.globalPos())
                menu.deleteLater()  # The view, its parent, lives on.
                if action is None:
                    return
                if action == add_alias_action:
                    self.add_alias_requested.emit(tag, "")
                    return
                if action == real_name_action:
                    self.real_name_requested.emit(tag, "")
                    return
                if action == convert_action:
                    self.convert_to_alias_requested.emit(tag, "")
                    return
                if action == search_action:
                    self.search_requested.emit(tag, "")
                elif action == search_on_new_session_action:
                    self.search_on_new_session_requested.emit(tag, "")
                elif action == add_and_action:
                    self.add_and_requested.emit(tag, "")
                elif action == add_or_action:
                    self.add_or_requested.emit(tag, "")
                elif action == add_to_quick_tags_action:
                    self.add_to_quick_tags_requested.emit(tag, "")
                elif action == remove_from_quick_tags_action:
                    self.remove_from_quick_tags_requested.emit(tag, "")
                elif action == rename_all_action:
                    self.rename_all_requested.emit(tag, "")
                elif action == rename_viewed_action:
                    self.rename_viewed_requested.emit(tag, "")
                elif action == tag_info_action:
                    self.tag_info_requested.emit(tag, "")
                elif action == manager_action:
                    self.manager_requested.emit(tag, "")
                elif action == group_by_tag_action:
                    self.group_by_tag_requested.emit(tag, "")
                else:
                    super().contextMenuEvent(event)

    def _add_manager_action(self, menu):
        """Add the entry that opens Bagheera Manager, except in itself.

        Returns:
            QAction | None: The entry.
        """
        if self.browse:
            return None
        return menu.addAction(
            QIcon.fromTheme("bagheeramanager", QIcon.fromTheme("im-user")),
            i18nc("@action:inmenu", "Show in Bagheera Manager"))

    def _alias_context_menu(self, event, item):
        """Show the menu of an alias: the searches act on its tag."""
        tag, alias = _tag_of_item(item), item.text()
        menu = QMenu(self)
        search_action = add_and_action = add_or_action = None
        if not self.standalone:
            search_action = menu.addAction(
                QIcon.fromTheme("system-search"), i18nc("@action:inmenu", "Search by this tag"))
            add_and_action = menu.addAction(
                QIcon.fromTheme("add"), i18nc("@action:inmenu", "Add AND this tag to search"))
            add_or_action = menu.addAction(
                QIcon.fromTheme("add"), i18nc("@action:inmenu", "Add OR this tag to search"))

            menu.addSeparator()
        rename_action = menu.addAction(
            QIcon.fromTheme("edit-rename"), i18nc("@action:inmenu", "Rename alias..."))
        delete_action = menu.addAction(
            QIcon.fromTheme("list-remove"), i18nc("@action:inmenu", "Delete alias"))
        real_name_action = menu.addAction(
            QIcon.fromTheme("starred-symbolic"),
            i18nc("@action:inmenu", "Unmark as real name") if item.data(REAL_NAME_ROLE)
            else i18nc("@action:inmenu", "Mark as real name"))
        tag_name_action = menu.addAction(
            QIcon.fromTheme("edit-rename"), i18nc("@action:inmenu", "Use as tag name..."))

        menu.addSeparator()
        tag_info_action = menu.addAction(
            QIcon.fromTheme("tag-edit"), i18nc("@action:inmenu", "Edit tag information"))
        manager_action = self._add_manager_action(menu)

        signals = {
            rename_action: self.rename_alias_requested,
            delete_action: self.delete_alias_requested,
            real_name_action: self.real_name_requested,
            tag_name_action: self.alias_as_tag_name_requested,
            tag_info_action: self.tag_info_requested,
        }
        if not self.standalone:
            signals.update({
                search_action: self.search_requested,
                add_and_action: self.add_and_requested,
                add_or_action: self.add_or_requested,
            })
        if manager_action is not None:
            signals[manager_action] = self.manager_requested
        action = menu.exec(event.globalPos())
        menu.deleteLater()  # The view, its parent, lives on.
        if action in signals:
            signals[action].emit(tag, alias)


class TagRenameDialog(QDialog):
    """Dialog for renaming a tag, updating matching files and regions with progress tracking.

    Renaming onto an existing tag merges both tags. The old name can be kept
    as an alias of the tag (see tag_information), which also makes the
    dialog convert a tag into an alias of another one.
    """

    def __init__(self, tag_path: str, main_win=None, tag_edit_widget=None, parent=None, all_files: bool = True,
                 new_tag=None, keep_old_name=False, title=None):
        """Initialize the dialog.

        Args:
            tag_path (str): The tag renamed.
            main_win (MainWindow | None): The main window.
            tag_edit_widget (TagEditWidget | None): The tag tree.
            parent (QWidget | None): Parent widget.
            all_files (bool): Rename in every file with the tag, not only in
                the viewed ones.
            new_tag (str | None): Initial new name; the current one by
                default.
            keep_old_name (bool): Initial state of the option that keeps the
                old name as an alias.
            title (str | None): Window title; "Rename Tag" by default.
        """
        super().__init__(parent)
        self.main_win = main_win
        self.tag_path = tag_path
        self.tag_edit_widget = tag_edit_widget
        self.all_files = all_files
        self.found_files = []

        self.setWindowTitle(title or i18nc("@title:window", "Rename Tag"))
        self.setMinimumWidth(450)

        layout = QVBoxLayout(self)

        lbl_path = QLabel(i18nc("@label", "Tag path:"), self)
        self.edit_path = QLineEdit(self.tag_path if new_tag is None else new_tag, self)
        self.edit_path.setClearButtonEnabled(True)
        known_tags = sorted(getattr(tag_edit_widget, "available_tags", None) or [])
        if known_tags:
            completer = QCompleter(known_tags, self)
            completer.setCaseSensitivity(Qt.CaseInsensitive)
            completer.setFilterMode(Qt.MatchContains)
            self.edit_path.setCompleter(completer)

        layout.addWidget(lbl_path)
        layout.addWidget(self.edit_path)

        self.keep_alias_check = QCheckBox(
            i18nc("@option:check", "Keep the old name as an alias"), self)
        self.keep_alias_check.setChecked(keep_old_name)
        layout.addWidget(self.keep_alias_check)

        self.lbl_count = QLabel(i18nc("@label", "Number of elements with this tag: %1", 0), self)
        layout.addWidget(self.lbl_count)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self.btn_accept = QPushButton(i18nc("@action:button", "Accept"), self)
        self.btn_cancel = QPushButton(i18nc("@action:button", "Cancel"), self)

        btn_layout.addWidget(self.btn_accept)
        btn_layout.addWidget(self.btn_cancel)
        layout.addLayout(btn_layout)

        self.btn_accept.clicked.connect(self.accept_rename)
        self.btn_cancel.clicked.connect(self.reject)

        self.load_matching_files()

    def load_matching_files(self):
        """Searches for all files containing the target tag."""
        words = self.tag_path.replace('/', ' ').split()
        # Double quotes unless the word has one: "O'Brien" broke 'O'Brien'.
        search_terms = [f"tags='{word}'" if '"' in word else f'tags="{word}"'
                        for word in words if word != '-']
        search_string = " ".join(search_terms)

        files = []
        seen = set()
        searched = not self.all_files
        if self.all_files:
            try:
                from bagheerasearch.core.search_lib import BagheeraSearcher
            except ImportError:
                BagheeraSearcher = None
            if BagheeraSearcher and search_string:
                try:
                    searcher = BagheeraSearcher()
                    main_opts = {}
                    other_opts = {
                        "having": None, "id": False, "konsole": False,
                        "limit": 99999999999, "offset": 0,
                        "sort": None, "verbose": False
                    }
                    for item in searcher.search(search_string, main_opts, other_opts):
                        searched = True
                        p = item.get("path")
                        if p and self._may_have_tag(item.get("id")):
                            p = p.strip()
                            if p and p not in seen and os.path.exists(os.path.expanduser(p)):
                                seen.add(p)
                                files.append(p)
                    # Without a result the search may have failed: it does
                    # not tell when the index cannot be read.
                    searched = searched or not self._is_tag_indexed()
                except Exception as e:
                    searched = False
                    logger.error(f"Error searching files with BagheeraSearcher: {e}")

        elif self.main_win is not None:
            # Without a main window (Bagheera Tags) the partial rename acts
            # on the files of the tag editor, added below.
            model = self.main_win.proxy_model
            if model and hasattr(model, '_name_filter_active'):
                if model._name_filter_active:
                    for path in model._name_matching_paths if hasattr(model, '_name_matching_paths') else []:
                        files.append(path)

            if model and hasattr(model, '_tag_filter_active'):
                if model._tag_filter_active:
                    for path in model._tag_matching_paths if hasattr(model, '_tag_matching_paths') else []:
                        files.append(path)

            if len(files) == 0:
                for path in model._all_paths if hasattr(model, '_all_paths') else []:
                    files.append(path)

        if self.tag_edit_widget and hasattr(self.tag_edit_widget, 'original_tags_per_file'):
            seen = set(files)
            for path, tags in self.tag_edit_widget.original_tags_per_file.items():
                if any(t == self.tag_path or t.startswith(self.tag_path + "/") for t in tags):
                    if path not in seen and os.path.exists(path):
                        seen.add(path)
                        files.append(path)

        self.found_files = files
        self.lbl_count.setText(i18nc("@label", "Number of elements with this tag: %1", len(self.found_files)))
        self.progress_bar.setRange(0, max(len(self.found_files), 1))
        self.progress_bar.setValue(0)
        if not searched:
            # The aliases and the settings would change, but not the files.
            self.lbl_count.setWordWrap(True)
            self.lbl_count.setText(i18nc(
                "@info", "The files with this tag could not be searched, so it cannot be renamed in all of them."))
            self.btn_accept.setEnabled(False)

    def _is_tag_indexed(self):
        """Return whether some file has the tag in the index, or one below it.

        Returns:
            bool: Also True when the index cannot be read.
        """
        tags = read_available_baloo_tags()
        return tags is None or any(
            tag == self.tag_path or tag.startswith(self.tag_path + "/")
            for tag in tags)

    def _may_have_tag(self, file_id):
        """Return whether a file found has the tag, or one below it.

        The search finds the files with all its words, in the same tag or in
        several: "Person/Ana" is also found in "Person/Ana María". The files
        that have other tags in the index are left out without opening them.

        Args:
            file_id (str | None): Its id in the index, in hexadecimal.
        """
        if not file_id:
            return True
        tags = get_original_tags(int(file_id, 16))
        return not tags or any(
            tag == self.tag_path or tag.startswith(self.tag_path + "/")
            for tag in tags)

    @staticmethod
    def _read_tags(path):
        """Return the tags of a file; raise an error if they cannot be read."""
        try:
            return split_tags(XattrManager.read_attribute(path, XATTR_NAME))
        except OSError as error:
            if error.errno == errno.ENOTSUP:
                return set()  # Its file system has no tags.
            raise

    def _ask_information_choice(self, old_tag, new_tag):
        """Ask which information to keep when merging two documented tags.

        Returns:
            str | None | bool: ``"destination"``, ``"source"`` or ``"join"``
            (see TagInformationStore.merge_tag); ``None`` when there is no
            choice to make; ``False`` when the user cancels.
        """
        store = get_tag_information_store(TAG_INFO_DB_PATH)
        old_key = store.get_info_key(old_tag)
        new_key = store.get_info_key(new_tag)
        if old_key is None or new_key is None or old_key == new_key:
            return None
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(self.windowTitle())
        box.setText(i18nc(
            "@info", "'%1' and '%2' have different information. Which one do you want to keep?",
            old_tag, new_tag))
        keep_new = box.addButton(
            i18nc("@action:button", "Keep '%1'", tag_name(new_tag)), QMessageBox.AcceptRole)
        keep_old = box.addButton(
            i18nc("@action:button", "Keep '%1'", tag_name(old_tag)), QMessageBox.AcceptRole)
        join = box.addButton(i18nc("@action:button", "Join Both"), QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(keep_new)
        box.exec()
        return {keep_new: "destination", keep_old: "source", join: "join"}.get(
            box.clickedButton(), False)

    def get_matched_region_types(self, tag_path: str) -> set:
        """Determines which region types correspond to the given tag path based on APP_CONFIG."""
        matched = set()
        mappings = [
            ("person_tags", "Person", "Face"),
            ("pet_tags", "Pet", "Pet"),
            ("body_tags", "Body", "Body"),
            ("object_tags", "Object", "Object"),
            ("landmark_tags", "Landmark", "Landmark"),
        ]
        for config_key, default_val, region_type in mappings:
            config_val = APP_CONFIG.get(config_key, default_val)
            if not config_val or not config_val.strip():
                config_val = default_val
            prefixes = [p.strip() for p in config_val.split(',') if p.strip()]
            for prefix in prefixes:
                if tag_path == prefix or tag_path.startswith(prefix + "/"):
                    matched.add(region_type)
                    if region_type == "Face":
                        matched.add("Person")
                    break
        return matched

    def accept_rename(self):
        """Performs the tag and region renaming process across all matching files."""
        old_tag = self.tag_path
        new_tag = self.edit_path.text().strip()
        if new_tag != old_tag:  # An old tag may have a name not tidied.
            new_tag = clean_tag(new_tag)
            self.edit_path.setText(new_tag)  # The one that is written.

        if "," in new_tag:
            warn_tag_with_comma(self, self.windowTitle())
            return

        if not new_tag:
            QMessageBox.warning(self, i18nc("@title:window", "Warning"),
                                i18nc("@info", "Tag path cannot be empty."))
            return

        if new_tag == old_tag:
            self.accept()
            return

        information = self._ask_information_choice(old_tag, new_tag)
        if information is False:
            return

        person_db = None
        matching_person_records = []
        try:
            from .personrecognition import PersonRecognitionDB
            person_db = PersonRecognitionDB._instance
            if person_db is None and os.path.isdir(PERSON_RECOGNITION_PATH):
                person_db = PersonRecognitionDB.get_instance()
            if person_db is not None:
                for record in person_db.get_all_faces():
                    tag = record.get("tag") or ""
                    if tag == old_tag or tag.startswith(old_tag + "/"):
                        matching_person_records.append(record)
        except Exception as e:
            logger.exception("Could not inspect person recognition records")
            QMessageBox.critical(self, i18nc("@title:window", "Error"), str(e))
            return

        if matching_person_records and not self.all_files:
            answer = QMessageBox.question(
                self, i18nc("@title:window", "Rename Tag"),
                i18nc(
                    "@info",
                    "This partial rename will update %1 person recognition record(s) for '%2' to '%3'. Records outside the "
                    "selected files are also affected, which may affect person recognition. Continue?",
                    len(matching_person_records),
                    old_tag,
                    new_tag),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                self.reject()
                return

        matched_region_types = self.get_matched_region_types(old_tag)
        self.btn_accept.setEnabled(False)
        self.btn_cancel.setEnabled(False)
        self.edit_path.setEnabled(False)

        old_last_term = old_tag.split('/')[-1]
        new_last_term = new_tag.split('/')[-1]

        total_files = len(self.found_files)
        self.progress_bar.setRange(0, max(total_files, 1))

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            try:
                _rename_tag_info_entries(
                    old_tag, new_tag,
                    get_tag_information_store(TAG_INFO_DB_PATH),
                    keep_old_name=self.keep_alias_check.isChecked(),
                    information=information)
                if person_db is not None and matching_person_records:
                    person_db.rename_tag(old_tag, new_tag)
                # Before the rename is noted: an open viewer reads them then.
                rename_tag_in_bookmarks(old_tag, new_tag)
                rename_tag_in_layouts(old_tag, new_tag)
                number = _update_config_for_tag_rename(
                    old_tag, new_tag, self.main_win)
                rename_tag_in_search_config(old_tag, new_tag, number)
                if self.main_win and hasattr(self.main_win, "save_config"):
                    self.main_win.save_config()
                else:
                    rename_tag_in_history(old_tag, new_tag)
                    # Only the tags: the viewer may be open and have saved
                    # its settings since APP_CONFIG was read. It follows the
                    # rename noted there (see follow_tag_renames).
                    change_saved_config(lambda config: rename_tag_in_config(
                        config, old_tag, new_tag, number))
            except Exception as e:
                logger.exception("Error updating data during tag rename")
                QMessageBox.critical(self, i18nc("@title:window", "Error"), str(e))
                self.btn_accept.setEnabled(True)
                self.btn_cancel.setEnabled(True)
                self.edit_path.setEnabled(True)
                return

            changed_paths = []
            failed = []
            for idx, file_path in enumerate(self.found_files):
                self.progress_bar.setValue(idx)
                QApplication.processEvents()

                try:
                    file_tags = self._read_tags(file_path)
                    updated_tags = set(renamed_tag_list(file_tags, old_tag, new_tag))
                    if updated_tags != file_tags:
                        XattrManager.set_attribute(
                            file_path, XATTR_NAME, ",".join(sorted(updated_tags)))
                        changed_paths.append(file_path)

                    # A region only has the last level of its tag: without
                    # the tag, the name is that of somebody else.
                    if (old_tag in file_tags and matched_region_types
                            and old_last_term != new_last_term):
                        from .xmpmanager import XmpManager
                        faces = XmpManager.load_regions(file_path)
                        if faces:
                            region_changed = False
                            for face in faces:
                                r_type = face.get('type', 'Face')
                                if r_type in matched_region_types and face.get('name') == old_last_term:
                                    face['name'] = new_last_term
                                    region_changed = True
                            if region_changed:
                                XmpManager.save_regions(file_path, faces)
                except Exception as e:
                    logger.error("Error updating file %r during tag rename: %s", file_path, e)
                    failed.append(file_path)

            self.progress_bar.setValue(total_files)
            QApplication.processEvents()

            # Update the loaded images whose tags changed, not only the
            # selected ones: their thumbnails and the region names resolved
            # against their tags would be stale otherwise.
            update = getattr(self.main_win, "update_metadata_for_path", None)
            if changed_paths and callable(update):
                try:
                    for file_path in changed_paths:
                        update(file_path, refresh=False)
                    refresh = getattr(self.main_win,
                                      "_refresh_after_metadata_change", None)
                    if callable(refresh):
                        refresh()
                except Exception:
                    logger.exception("Error refreshing renamed tags")
            _regroup_by_tags(self.main_win)
        finally:
            QApplication.restoreOverrideCursor()

        if failed:
            QMessageBox.warning(
                self, i18nc("@title:window", "Error"),
                i18ncp("@info", "The tag could not be renamed in %1 file:\n%2",
                       "The tag could not be renamed in %1 files:\n%2",
                       len(failed), "\n".join(failed[:20])))
        self.accept()


class TagEditWidget(QWidget):
    """A widget for editing tags associated with one or more files.

    In browse mode (Bagheera Manager) there are no files: the tree has no
    check boxes, no USED TAGS branch and no buttons to add a tag or to
    apply the changes, and the tag information is shown by the window
    (tag_activated) instead of a dialog.

    Signals:
        tags_updated(object): The changes were saved; a dict that maps each
            edited file to its sorted list of tags. (As a dict, Qt would
            change the paths that are not UTF-8.)
        tags_renamed(str, str): A tag was renamed, possibly in files that
            are not being edited: its old name and the new one.
        current_tag_changed(str): The current tag of the tree changed (the
            tag of an alias for an alias; empty for none).
        tag_activated(str): The information of a tag was asked for, in
            browse mode.
    """
    tags_updated = Signal(object)
    tags_renamed = Signal(str, str)
    current_tag_changed = Signal(str)
    tag_activated = Signal(str)

    #: Asked before renaming a tag, which does not go on if it returns False
    #: (Callable[[], bool] | None).
    before_rename = None

    def __init__(self, main_win=None, parent=None, standalone=False,
                 browse=False):
        """Initializes the tag editing widget and its UI components.

        Args:
            main_win (MainWindow | None): The viewer's main window.
            parent (QWidget | None): The parent widget.
            standalone (bool): Used outside the viewer (Bagheera Tags): the
                tree hides the actions that need the viewer.
            browse (bool): Browse the tags without files (Bagheera
                Manager); implies standalone.
        """
        super().__init__(parent)
        self.main_win = main_win
        self.browse = browse
        standalone = standalone or browse
        self.standalone = standalone
        self.file_paths = []  # Paths of the files being edited
        self.initial_states = {}
        self.original_tags_per_file = {}
        self.manually_changed = set()
        self.forced_sync_tags = set()
        # The tags to be removed while there are no files, which do not show
        # that they had them.
        self._pending_removals = set()
        # The nodes of each tag under ALL TAGS and under USED TAGS (None if
        # it is not there), also of the tags that are only the parent of
        # others: they can be checked and saved like any other.
        self.item_mapping = {}
        # The same nodes by branch: looking for each one among its siblings
        # took over a second with 2,000 tags.
        self._branch_nodes = ({}, {})
        # The tags whose node under ALL TAGS may be checked, in italics or
        # colored: the only ones to clear when other files are selected.
        self._marked_tags = set()
        self.available_tags = []
        self._is_updating = False
        self.root_favs = None
        self.root_all = None
        self._load_all = True
        self._visible_tag_whitelist = []
        self._visible_tag_blacklist = []
        self._visible_tag_filter_config = None
        # Whether each tag passes those filters, once it is known.
        self._visible_tags = {}
        self.tag_info_store = get_tag_information_store(TAG_INFO_DB_PATH)
        # Tag aliases, shown as children of their tags (see aliasui).
        self.alias_index = AliasIndex()
        self._load_visible_tag_filters()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Search bar and add button
        search_layout = QHBoxLayout()
        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText(i18nc("@info:placeholder", "Search tags..."))
        # Get the preferred height of the QLineEdit to use it for the buttons
        line_edit_height = self.search_bar.sizeHint().height()
        self.search_bar.setClearButtonEnabled(True)
        self.btn_add_tag = QPushButton("+")
        self.btn_add_tag.setFixedSize(30, line_edit_height)
        self.btn_add_tag.setToolTip(i18nc("@info:tooltip", "Create a new tag"))
        self.btn_refresh_tags = QPushButton()
        self.btn_refresh_tags.setIcon(QIcon.fromTheme("view-refresh"))
        self.btn_refresh_tags.setFixedSize(30, line_edit_height)
        self.btn_refresh_tags.setToolTip(i18nc("@info:tooltip", "Refresh available tags from Baloo database"))
        search_layout.addWidget(self.search_bar)
        search_layout.addWidget(self.btn_add_tag)
        search_layout.addWidget(self.btn_refresh_tags)
        layout.addLayout(search_layout)

        # Tag tree view setup. The filter ignores case, accents and
        # katakana versus hiragana, and also finds the aliases.
        self.source_model = QStandardItemModel()
        self.proxy_model = NormalizedFilterProxyModel()
        self.proxy_model.setSourceModel(self.source_model)

        self.tree_view = TagTreeView()
        self.tree_view.standalone = standalone
        self.tree_view.browse = browse
        self.tree_view.setModel(self.proxy_model)
        self.tree_view.setItemDelegate(AliasDelegate(self.tree_view))
        self.tree_view.setHeaderHidden(True)
        self.tree_view.setExpandsOnDoubleClick(False)
        self.tree_view.setEditTriggers(QTreeView.NoEditTriggers)
        self.tree_view.doubleClicked.connect(
            self.on_tag_info_double_clicked)
        layout.addWidget(self.tree_view)

        # Apply button
        self.btn_apply = QPushButton(i18nc("@action:button", "Apply Changes"))
        layout.addWidget(self.btn_apply)
        if browse:
            self.btn_add_tag.hide()
            self.btn_apply.hide()

        self.load_available_tags()
        self._migrate_legacy_tag_information()
        self._load_all = True

        # Connect signals to slots
        self.btn_apply.clicked.connect(self.save_changes)
        self.btn_add_tag.clicked.connect(self.create_new_tag)
        self.btn_refresh_tags.clicked.connect(self.refresh_available_tags)
        self.search_bar.textChanged.connect(self.handle_search)
        self.source_model.itemChanged.connect(self.sync_tags)
        self.tree_view.search_requested.connect(self.on_search_requested)
        self.tree_view.search_on_new_session_requested.connect(self.on_search_on_new_session_requested)
        self.tree_view.add_and_requested.connect(self.on_add_and_requested)
        self.tree_view.add_or_requested.connect(self.on_add_or_requested)
        self.tree_view.rename_all_requested.connect(self.on_rename_all_requested)
        self.tree_view.rename_viewed_requested.connect(self.on_rename_viewed_requested)
        self.tree_view.add_to_quick_tags_requested.connect(self.on_add_to_quick_tags_requested)
        self.tree_view.remove_from_quick_tags_requested.connect(self.on_remove_from_quick_tags_requested)
        self.tree_view.tag_info_requested.connect(self.on_tag_info_requested)
        self.tree_view.manager_requested.connect(self.show_in_manager)
        self.tree_view.group_by_tag_requested.connect(self.on_group_by_tag_requested)
        self.tree_view.add_alias_requested.connect(self.on_add_alias_requested)
        self.tree_view.convert_to_alias_requested.connect(self.on_convert_to_alias_requested)
        self.tree_view.real_name_requested.connect(self.on_real_name_requested)
        self.tree_view.rename_alias_requested.connect(self.on_rename_alias_requested)
        self.tree_view.delete_alias_requested.connect(self.on_delete_alias_requested)
        self.tree_view.alias_as_tag_name_requested.connect(self.on_alias_as_tag_name_requested)
        self.tree_view.selectionModel().currentChanged.connect(
            self._on_current_changed)

    @Slot(object, object)
    def _on_current_changed(self, current, _previous):
        tag = self._get_tag_path_from_proxy_index(current) \
            if current.isValid() else ""
        self.current_tag_changed.emit(tag or "")

    def current_tag(self):
        """Return the tag of the current item of the tree, or ""."""
        index = self.tree_view.currentIndex()
        if not index.isValid():
            return ""
        return self._get_tag_path_from_proxy_index(index) or ""

    def select_tag(self, tag):
        """Make a tag the current item of the tree (under ALL TAGS).

        Returns:
            bool: Whether the tag is in the tree.
        """
        node = next((node for node in self.item_mapping.get(tag, ()) if node),
                    None)
        if node is None:
            return False
        index = self.proxy_model.mapFromSource(node.index())
        if not index.isValid():
            return False
        self.tree_view.setCurrentIndex(index)
        self.tree_view.scrollTo(index)
        return True

    def set_files_data(self, files_data, keep_pending=False):
        """Sets the files whose tags are to be edited.

        Args:
            files_data (dict): A dictionary mapping file paths to a list of
                               their current tags.
            keep_pending (bool): Keep the changes not applied yet, so they
                apply to the new files. They are always kept if the files are
                the same: the viewer sets them again when a scan ends.
        """
        if self.file_paths and set(files_data) == set(self.file_paths):
            keep_pending = True
        pending = self.pending_changes() if keep_pending else {}
        forced = set(self.forced_sync_tags) if keep_pending else set()
        self.file_paths = list(files_data.keys())
        # Handle None tags safely to avoid crashes during selection changes
        self.original_tags_per_file = {
            path: set(tags) if tags is not None else set()
            for path, tags in files_data.items()
        }
        self.refresh_ui()
        self._restore_pending_changes(pending, forced)

    def pending_changes(self):
        """Return the tag changes not applied yet.

        Returns:
            dict[str, bool]: Whether each changed tag is to be added (True)
            or removed (False).
        """
        changes = dict.fromkeys(self._pending_removals, False)
        for tag in self.manually_changed:
            node = next((node for node in self.item_mapping.get(tag, ()) if node), None)
            if node is not None:
                changes[tag] = node.checkState() == Qt.Checked
        return changes

    def _restore_pending_changes(self, changes, forced):
        """Mark again the changes kept when the tree is shown anew.

        A change that the new files already have (a tag added to files that
        all have it) is no longer a change, unless it was forced. A tag
        added that only some of them have is still one: it is forced.

        Args:
            changes (dict[str, bool]): The changes, from pending_changes().
            forced (set[str]): The tags forced with Ctrl+click.
        """
        self._pending_removals = set() if self.file_paths else {
            tag for tag, checked in changes.items() if not checked}
        if not changes:
            return
        used = self._used_tags()
        for tag, checked in changes.items():
            if tag in forced or (checked and used.get(tag)):
                self.forced_sync_tags.add(tag)
            node = next((node for node in self.item_mapping.get(tag, ()) if node), None)
            if node is None:
                if not checked:
                    continue  # None of the files has it.
                root = self.root_all if self._is_tag_visible_in_all(tag) else self.root_favs
                self.get_or_create_node(tag, root, False, False)
                node = next(node for node in self.item_mapping[tag] if node)
            state = Qt.Checked if checked else Qt.Unchecked
            if node.checkState() != state:
                node.setCheckState(state)  # sync_tags tracks the change.
            else:
                self.sync_tags(node)
        self.reset_expansion()

    def _expanded_tags(self):
        """Return the tags of the tree that are expanded, parents first."""
        tags = []

        def walk(parent):
            for row in range(self.proxy_model.rowCount(parent)):
                index = self.proxy_model.index(row, 0, parent)
                if not self.tree_view.isExpanded(index):
                    continue
                tag = self._get_tag_path_from_proxy_index(index)
                if tag:
                    tags.append(tag)
                walk(index)

        walk(QModelIndex())
        return tags

    def _expand_tags(self, tags):
        """Expand some tags of ALL TAGS, those that are still in it."""
        for tag in tags:
            node = self._branch_nodes[0].get(tag)
            if node is not None:
                index = self.proxy_model.mapFromSource(node.index())
                if index.isValid():
                    self.tree_view.expand(index)

    def refresh_available_tags(self):
        """Manual refresh of available tags from Baloo.

        The changes not applied yet are kept. In browse mode the search and
        the expanded tags are kept too: the tags are also read when nobody
        asked for it.
        """
        self._read_tags_again(self.pending_changes(), set(self.forced_sync_tags))

    def _read_tags_again(self, changes, forced):
        """Read the tags of Baloo and show them with some pending changes.

        Args:
            changes (dict[str, bool]): The changes, from pending_changes().
            forced (set[str]): The tags forced with Ctrl+click.
        """
        search = self.search_bar.text() if self.browse else ""
        expanded = self._expanded_tags() if self.browse and not search else ()
        self.search_bar.clear()
        self.initial_states = {}
        self.manually_changed = set()
        self.forced_sync_tags = set()
        self.load_available_tags()
        self._migrate_legacy_tag_information()
        self._load_all = True
        self.init_data()
        self._restore_pending_changes(changes, forced)
        self._expand_tags(expanded)
        if search:
            self.search_bar.setText(search)

    def load_available_tags(self):
        """Loads all known tags from the Baloo index database."""
        _load_available_baloo_tags(self)

    def _migrate_legacy_tag_information(self):
        template_path = os.path.join(APP_DATA_DIR, TAG_INFO_TEMPLATE)
        imported, unresolved = self.tag_info_store.migrate_legacy(
            DIRECTORY_TAG_INFO, template_path, self.available_tags
        )
        if imported:
            logger.info("Imported tag information for %d tags", len(imported))
        if unresolved:
            logger.warning(
                "Could not safely associate %d legacy tag-information files",
                len(unresolved),
            )

    def _load_visible_tag_filters(self):
        """Compiles the configured regular expressions for the ALL TAGS tree.

        The filters are those of the active library scope (see
        imagelibrary.visible_tag_filters).
        """
        whitelist, blacklist = visible_tag_filters()
        config = (whitelist, blacklist)
        if config == self._visible_tag_filter_config:
            return False

        def compiled(patterns):
            result = []
            for pattern in filter(str.strip, patterns):
                try:
                    result.append(re.compile(pattern))
                except re.error as error:
                    # Written by hand: the settings dialog checks them.
                    logger.warning(
                        "Ignored the visible tag filter %r: %s", pattern, error)
            return result

        self._visible_tag_whitelist = compiled(whitelist)
        self._visible_tag_blacklist = compiled(blacklist)
        self._visible_tag_filter_config = config
        self._visible_tags = {}
        return True

    def _is_tag_visible_in_all(self, full_path):
        """Checks the tag and every ancestor against the configured filters."""
        visible = self._visible_tags.get(full_path)
        if visible is None:
            parent, slash, _name = full_path.rpartition("/")
            visible = self._visible_tags[full_path] = (
                (not slash or self._is_tag_visible_in_all(parent))
                and (not self._visible_tag_whitelist
                     or any(pattern.search(full_path)
                            for pattern in self._visible_tag_whitelist))
                and not any(pattern.search(full_path)
                            for pattern in self._visible_tag_blacklist))
        return visible

    def refresh_visible_tag_filters(self):
        """Rebuilds ALL TAGS with current filters without dropping pending edits."""
        if not self._load_visible_tag_filters() or not self.root_all:
            return

        current_states = {}
        for tag, nodes in self.item_mapping.items():
            node = nodes[0] or nodes[1]
            if node:
                current_states[tag] = node.checkState() == Qt.Checked

        self.tree_view.setUpdatesEnabled(False)
        self._is_updating = True
        try:
            self.root_all.removeRows(0, self.root_all.rowCount())
            self._branch_nodes[0].clear()
            for nodes in self.item_mapping.values():
                nodes[0] = None

            used = self._used_tags()
            documented = self.tag_info_store.documented_tags()
            for tag in sorted({*self.available_tags, *used, *self.manually_changed}):
                if self._is_tag_visible_in_all(tag):
                    self._put_tag(tag, 0, current_states.get(tag, tag in used),
                                  used.get(tag, False), documented)

            self.reset_expansion()
        finally:
            self._is_updating = False
            self.tree_view.setUpdatesEnabled(True)

    def _used_tags(self):
        """Return the tags of the edited files, sorted.

        Returns:
            dict[str, bool]: Whether each tag is only in some of the files.
        """
        counts = Counter(chain.from_iterable(
            self.original_tags_per_file.get(path, ()) for path in self.file_paths))
        total = len(self.file_paths)
        return {tag: counts[tag] < total for tag in sorted(counts)}

    def init_data(self):
        """Initializes or updates the tag tree model based on current files."""
        self.tree_view.setUpdatesEnabled(False)
        self._is_updating = True
        try:
            # Recovery: a full load too if the roots are missing or ALL TAGS
            # was never populated.
            if self._load_all or not self.root_all or (
                    self.root_all.rowCount() == 0
                    and any(self._is_tag_visible_in_all(tag)
                            for tag in self.available_tags)):
                self._build_tree()
            else:
                self._update_tree()
            self.reset_expansion()
        finally:
            self._is_updating = False
            self.tree_view.setUpdatesEnabled(True)

    def _build_tree(self):
        """Build the whole tree: the tags of the files and those of Baloo."""
        self.alias_index = self.tag_info_store.alias_index()
        self.source_model.clear()
        self.item_mapping = {}
        self._branch_nodes = ({}, {})
        self._marked_tags = set()
        self.root_favs = QStandardItem(i18nc("@label", "⭐ USED TAGS"))
        self.root_all = QStandardItem(i18nc("@label", "📂 ALL TAGS"))
        for root in (self.root_favs, self.root_all):
            root.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            root.setData(normalize_name(root.text()), NORMALIZED_TEXT_ROLE)

        used = self._used_tags()
        self.initial_states = dict.fromkeys(used, True)
        documented = self.tag_info_store.documented_tags()
        # Update internal list for external consumers (e.g. FaceNameInputWidget)
        self.available_tags = sorted({*self.available_tags, *used})
        for tag in self.available_tags:
            if self._is_tag_visible_in_all(tag):
                self._put_tag(tag, 0, tag in used, used.get(tag, False), documented)
        for tag, partial in used.items():
            self._put_tag(tag, 1, True, partial, documented)

        # Last: the model and the views would be told of each node.
        if not self.browse:
            # Without files no tag is used: the branch is kept out of the tree.
            self.source_model.appendRow([self.root_favs])
        self.source_model.appendRow([self.root_all])
        self._load_all = False

    def _update_tree(self):
        """Show the tags of other files in the tree already built.

        Only the nodes that change are visited: the viewer does it for each
        image selected.
        """
        used = self._used_tags()
        self.initial_states = dict.fromkeys(used, True)
        documented = self.tag_info_store.documented_tags()

        if self.root_favs.hasChildren():
            self.root_favs.removeRows(0, self.root_favs.rowCount())
        for tag in self._branch_nodes[1]:
            self.item_mapping[tag][1] = None  # Deleted with its row.
        self._branch_nodes[1].clear()

        marked, self._marked_tags = self._marked_tags, set()
        for tag in marked:
            node = self._branch_nodes[0].get(tag)
            if node is not None and tag not in used:
                self._mark_node(node, tag, False, False, documented)
        for tag, partial in used.items():
            self._put_tag(tag, 1, True, partial, documented)
            if self._is_tag_visible_in_all(tag):
                self._put_tag(tag, 0, True, partial, documented)

        # Discovered tags are also available for autocompletion.
        known = set(self.available_tags)
        discovered = [tag for tag in used if tag not in known]
        if discovered:
            self.available_tags.extend(discovered)
            self.available_tags.sort()

    def get_or_create_node(self, full_path, root, checked, italic):
        """Finds or creates a hierarchical node in the tree for a given tag path.

        Args:
            full_path (str): The full hierarchical tag (e.g., "Photos/Family").
            root (QStandardItem): The root item to build under (e.g., "All Tags").
            checked (bool): The initial check state of the final node.
            italic (bool): Whether the node font should be italic.
        """
        self._put_tag(full_path, 0 if root is self.root_all else 1,
                      checked, italic)

    def _put_tag(self, tag, branch, checked, italic, documented=None):
        """Show a tag in a branch, creating its node and those above it.

        Args:
            tag (str): The full tag.
            branch (int): 0 for ALL TAGS and 1 for USED TAGS.
            checked (bool): Whether the tag is checked.
            italic (bool): Whether only some of the files have it.
            documented (set[str] | None): The tags with information, when
                many tags are shown; they are looked up if not given.
        """
        nodes = self._branch_nodes[branch]
        node = nodes.get(tag)
        if node is not None:
            self._mark_node(node, tag, checked, italic, documented)
            return
        # Up to the deepest level that is already in the branch.
        parent = self.root_all if branch == 0 else self.root_favs
        missing = [tag]
        path, slash, _name = tag.rpartition("/")
        while slash:
            if path in nodes:
                parent = nodes[path]
                break
            missing.append(path)
            path, slash, _name = path.rpartition("/")
        # The new nodes enter the tree together and finished, so the model
        # does not tell each change.
        first = node = None
        for path in reversed(missing):
            child = self._new_node(path, branch, documented)
            if first is None:
                first = child
            else:
                node.appendRow([child])
            node = child
        if checked or italic or tag in self.manually_changed:
            self._mark_node(node, tag, checked, italic, documented)
        parent.appendRow([first])

    def _new_node(self, path, branch, documented=None):
        """Return a new node, not checked and still out of the tree."""
        name = tag_name(path)
        node = QStandardItem(name)
        node.setData(normalize_name(name), NORMALIZED_TEXT_ROLE)
        node.setCheckable(not self.browse)
        if (self.tag_info_store.has_info(path) if documented is None
                else path in documented):
            font = node.font()
            font.setUnderline(True)
            node.setFont(font)
        if self.alias_index.aliases(path) or self.alias_index.real_name(path):
            self._update_alias_children(node, path)
        self.item_mapping.setdefault(path, [None, None])[branch] = node
        self._branch_nodes[branch][path] = node
        return node

    def _mark_node(self, node, tag, checked, italic, documented=None):
        """Show whether a tag is checked, partial or changed in its node."""
        if not self.browse:
            state = Qt.Checked if checked else Qt.Unchecked
            node.setCheckState(state)
            self._set_alias_children_state(node, state)
        self._style_node(node, tag, checked, italic, documented)
        if checked or italic or tag in self.manually_changed:
            self._marked_tags.add(tag)

    def _update_alias_children(self, node, tag):
        """Show the aliases of a tag as children of its node.

        The aliases go first, before the sub-tags; they share the check
        state of their tag, and checking one applies the tag (see sync_tags).
        """
        was_updating = self._is_updating
        self._is_updating = True
        try:
            for row in reversed(range(node.rowCount())):
                if node.child(row, 0).data(ALIAS_OF_ROLE) is not None:
                    node.removeRow(row)
            aliases = self.alias_index.aliases(tag)
            real_name = self.alias_index.real_name(tag)
            node.setData(True if is_real_name(self.alias_index, tag, tag_name(tag)) else None,
                         REAL_NAME_ROLE)
            node.setToolTip(alias_tooltip(self.alias_index, tag) if aliases or real_name else "")
            for position, alias in enumerate(aliases):
                child = QStandardItem(alias)
                child.setData(tag, ALIAS_OF_ROLE)
                child.setData(normalize_name(alias), NORMALIZED_TEXT_ROLE)
                child.setData(True if is_real_name(self.alias_index, tag, alias) else None,
                              REAL_NAME_ROLE)
                child.setCheckable(not self.browse)
                if not self.browse:
                    child.setCheckState(node.checkState())
                child.setFont(style_alias_font(child.font()))
                child.setForeground(alias_brush())
                child.setToolTip(alias_tooltip(self.alias_index, tag))
                # The list overload hands the item over to its parent; with a
                # single item PySide6 lets Python delete it.
                node.insertRow(position, [child])
        finally:
            self._is_updating = was_updating

    def _set_alias_children_state(self, node, state):
        """Give the aliases of a tag node the check state of the tag."""
        was_updating = self._is_updating
        self._is_updating = True
        try:
            for row in range(node.rowCount()):
                child = node.child(row, 0)
                if child.data(ALIAS_OF_ROLE) is None:
                    break  # The aliases go before the sub-tags.
                if child.checkState() != state:
                    child.setCheckState(state)
        finally:
            self._is_updating = was_updating

    def refresh_aliases(self):
        """Reload the aliases of every tag (changed by another window)."""
        self._refresh_aliases()

    def _refresh_aliases(self, tags=None):
        """Reload the aliases and show them again under their tags.

        Args:
            tags (Iterable[str] | None): The tags whose aliases changed;
                every tag in the tree by default.
        """
        self.alias_index = self.tag_info_store.alias_index()
        for tag in (self.item_mapping if tags is None else tags):
            for node in self.item_mapping.get(tag, ()):
                if node is not None:
                    try:
                        self._update_alias_children(node, tag)
                    except RuntimeError:
                        pass  # The node was deleted with its tree.

    def _style_node(self, node, path, current_checked, italic, documented=None):
        """Applies visual styling (font, color) to a tag node."""
        font = node.font()
        # Use italic for partially applied tags, unless forced
        italic = italic and path not in self.forced_sync_tags
        underline = self.tag_info_store.has_info(path) if documented is None \
            else path in documented
        if font.italic() != italic or font.underline() != underline:
            font.setItalic(italic)
            font.setUnderline(underline)
            node.setFont(font)
        self._set_changed_color(node, path in self.manually_changed)

    @staticmethod
    def _set_changed_color(node, changed):
        """Highlight a manually changed tag; the others have no color of
        their own, so the view paints them with the text color of the theme.
        """
        if changed:
            node.setForeground(QColor("#569cd6"))
        elif node.data(Qt.ForegroundRole) is not None:
            # Only if there is one: setting no color always emits itemChanged.
            node.setData(None, Qt.ForegroundRole)

    def _refresh_tag_info_style(self, tag):
        """Refresh the underlining on displayed copies of a tag."""
        for node in self.item_mapping.get(tag, []):
            if node is not None:
                self._style_node(node, tag, node.checkState() == Qt.Checked,
                                 node.font().italic())

    def reconstruct_path(self, item):
        """Builds the full hierarchical tag path from a model item.

        The path of an alias is the tag it belongs to.
        """
        return (_tag_of_item(item) or None) if item is not None else None

    def sync_tags(self, item):
        """Synchronizes the state of a tag between the 'Used' and 'All' trees.

        Triggered when a tag's check state changes. It also tracks manual
        changes to highlight them and prepare for saving.
        """
        if self._is_updating:
            return
        if not item:
            return
        path = self.reconstruct_path(item)
        if not path or path not in self.item_mapping:
            return
        self._marked_tags.add(path)

        new_state = (item.checkState() == Qt.Checked)
        if new_state:  # and self.item_mapping[path][1] is None:
            # If a tag is checked, ensure it appears in the "Used Tags" list.
            # An alias is always italic: the tag node tells whether the tag
            # is applied to only some of the files.
            tag_node = next((node for node in self.item_mapping[path] if node), item)
            self.get_or_create_node(path, self.root_favs, True, tag_node.font().italic())
            self.reset_expansion()

        if QApplication.keyboardModifiers() == Qt.ControlModifier:
            # Ctrl+Click forces a tag to be considered "changed"
            self.forced_sync_tags.add(path)

        # Track if the state differs from the initial state
        if (new_state != self.initial_states.get(path, False)
                or path in self.forced_sync_tags):
            self.manually_changed.add(path)
        else:
            self.manually_changed.discard(path)

        # Update the corresponding node in the other tree to match
        self._is_updating = True
        try:
            for node in self.item_mapping[path]:
                if node:
                    try:
                        node.setCheckState(item.checkState())
                        self._style_node(node, path, new_state, node.font().italic())
                        self._set_alias_children_state(node, item.checkState())
                    except RuntimeError:
                        pass
        finally:
            self._is_updating = False

    @staticmethod
    def _get_tag_search_string(tag, split: bool = False):
        """Generates the search string for a tag.

        Args:
            tag (str): The full tag.
            split: If True, each path component becomes a separate
                ``tags="..."`` term. If False, the whole tag (keeping
                its ``/`` separators) is used as a single term.
        """
        if not tag:
            return ""
        if not split:
            return f"tags=\"{tag}\""
        words = tag.split('/')
        search_terms = [f"tags=\"{word}\"" for word in words if word not in ('-')]
        return " ".join(search_terms)

    def _get_current_query_text(self):
        """Extracts the effective query text from the main window search input."""
        if not self.main_win:
            return ""
        text = self.main_win.search_input.currentText().strip()

        if text.startswith("search:/"):
            return text[8:]

        if text.startswith("file:/") or text.startswith("/") or os.path.exists(text):
            return ""
        return text

    @Slot(str)
    def on_search_requested(self, tag):
        """Handles the request to search for a tag from the context menu."""
        search_string = self._get_tag_search_string(tag)

        if search_string:
            self.main_win.process_term(f"search:/{search_string}")

    @Slot(str)
    def on_search_on_new_session_requested(self, tag):
        """Handles the request to search for a tag in a new session."""
        search_string = self._get_tag_search_string(tag)

        if search_string:
            import subprocess
            subprocess.Popen([PROG_FILE_NAME, f"search:/{search_string}"])

    @Slot(str)
    def on_add_and_requested(self, tag):
        """Handles request to add a tag with AND to the current search."""
        if not self.main_win:
            return
        new_term = self._get_tag_search_string(tag)
        if not new_term:
            return

        current_query = self._get_current_query_text()

        if current_query:
            final_query = f"({current_query}) AND ({new_term})"
        else:
            final_query = new_term

        self.main_win.process_term(f"search:/{final_query}")

    @Slot(str)
    def on_add_or_requested(self, tag):
        """Handles request to add a tag with OR to the current search."""
        if not self.main_win:
            return
        new_term = self._get_tag_search_string(tag)
        if not new_term:
            return

        current_query = self._get_current_query_text()

        if current_query:
            final_query = f"({current_query}) OR ({new_term})"
        else:
            final_query = new_term

        self.main_win.process_term(f"search:/{final_query}")

    def _rename_tag(self, full_path, all_files=True, new_tag=None,
                    keep_old_name=False, title=None):
        """Rename a tag (or merge it into another one) with TagRenameDialog.

        Args:
            full_path (str): The tag renamed.
            all_files (bool): Rename it in every file, not only in the
                viewed ones.
            new_tag (str | None): Proposed new name.
            keep_old_name (bool): Propose keeping the old name as an alias.
            title (str | None): Title of the dialog.
        """
        if self.before_rename is not None and not self.before_rename():
            return
        # The viewer shows the files again before the dialog is closed.
        pending, forced = self.pending_changes(), set(self.forced_sync_tags)
        dialog = TagRenameDialog(full_path, self.main_win, tag_edit_widget=self, parent=self, all_files=all_files,
                                 new_tag=new_tag, keep_old_name=keep_old_name, title=title)
        accepted = dialog.exec() == QDialog.Accepted
        dialog.deleteLater()  # The editor, its parent, lives on.
        if accepted:
            new_tag = dialog.edit_path.text().strip()
            old_tag = full_path

            # 1. Update internal available_tags list to replace old tag & child tags
            if new_tag and new_tag != old_tag:
                updated_available = []
                for t in self.available_tags:
                    if t == old_tag:
                        updated_available.append(new_tag)
                    elif t.startswith(old_tag + "/"):
                        updated_available.append(new_tag + t[len(old_tag):])
                    else:
                        updated_available.append(t)
                self.available_tags = sorted(list(set(updated_available)))

            # 2. Refresh tags from xattrs for all currently loaded files
            for path in list(self.original_tags_per_file.keys()):
                raw_tags = XattrManager.get_attribute(path, XATTR_NAME)
                if raw_tags:
                    self.original_tags_per_file[path] = set(
                        t.strip() for t in raw_tags.split(',') if t.strip()
                    )
                else:
                    self.original_tags_per_file[path] = set()

            # 3. Refresh available tags and rebuild TagTreeView. If the tag
            # is joined with one that is to be added, it is added.
            changes = {}
            for tag, checked in pending.items():
                tag = renamed_tag_value(tag, old_tag, new_tag)
                changes[tag] = checked or changes.get(tag, False)
            self._read_tags_again(
                changes, set(renamed_tag_list(forced, old_tag, new_tag)))
            self.tags_renamed.emit(old_tag, new_tag)

            # 4. Notify main window components if available
            if self.main_win:
                if hasattr(self.main_win, 'on_tags_edited'):
                    try:
                        self.main_win.on_tags_edited()
                    except Exception:
                        pass
                if hasattr(self.main_win, 'update_tag_list'):
                    try:
                        self.main_win.update_tag_list()
                    except Exception:
                        pass
                if hasattr(self.main_win, 'update_tag_edit_widget'):
                    try:
                        self.main_win.update_tag_edit_widget()
                    except Exception:
                        pass
                if hasattr(self.main_win, 'refresh_current_view'):
                    try:
                        self.main_win.refresh_current_view()
                    except Exception:
                        pass

    # --- Tag aliases ---

    def _store_aliases(self, tag, aliases, **real_name):
        """Store the aliases of a tag and show them in the tree.

        Args:
            tag (str): The full tag.
            aliases (list[str]): Its aliases.
            **real_name: ``real_name=`` to change the real name.
        """
        try:
            self.tag_info_store.set_aliases(tag, aliases, **real_name)
        except Exception as exc:  # noqa: BLE001 - reported to the user
            logger.exception("Could not save the aliases of %s", tag)
            QMessageBox.warning(
                self, i18nc("@title:window", "Aliases"),
                i18nc("@info", "Could not save the aliases of '%1': %2", tag, str(exc)))
            return
        self._refresh_aliases([tag])

    def _read_aliases(self):
        """Read the aliases again before changing those of a tag.

        Another window may have changed them since they were shown: those of
        a person linked to the tag are also its aliases.
        """
        try:
            self.alias_index = self.tag_info_store.alias_index()
        except Exception:  # noqa: BLE001 - saving them tells the user
            logger.warning("Could not read the tag aliases", exc_info=True)

    @Slot(str)
    def on_add_alias_requested(self, tag):
        """Ask for a new alias of a tag."""
        alias = ask_alias(self, i18nc("@title:window", "Add Alias"),
                          i18nc("@label", "Another name of '%1':", tag_name(tag)))
        if alias is not None:
            self._read_aliases()
            self._store_aliases(tag, [*self.alias_index.aliases(tag), alias])

    @Slot(str, str)
    def on_rename_alias_requested(self, tag, alias):
        """Ask for the new text of an alias."""
        new_alias = ask_alias(self, i18nc("@title:window", "Rename Alias"),
                              i18nc("@label", "Alias of '%1':", tag_name(tag)), alias)
        if new_alias is None or new_alias == alias:
            return
        self._read_aliases()
        aliases = [new_alias if name == alias else name
                   for name in self.alias_index.aliases(tag)]
        real_name = ({"real_name": new_alias}
                     if is_real_name(self.alias_index, tag, alias) else {})
        self._store_aliases(tag, aliases, **real_name)

    @Slot(str, str)
    def on_delete_alias_requested(self, tag, alias):
        """Delete an alias (and the real name mark it may carry)."""
        self._read_aliases()
        self._store_aliases(tag, [name for name in self.alias_index.aliases(tag)
                                  if name != alias])

    @Slot(str, str)
    def on_real_name_requested(self, tag, alias):
        """Mark a tag or one of its aliases as the real name, or unmark it."""
        name = alias or tag_name(tag)
        # As it was shown, whatever is stored now.
        real_name = None if is_real_name(self.alias_index, tag, name) else name
        self._read_aliases()
        self._store_aliases(tag, self.alias_index.aliases(tag), real_name=real_name)

    @Slot(str, str)
    def on_alias_as_tag_name_requested(self, tag, alias):
        """Rename a tag to one of its aliases, keeping its name as an alias."""
        parent = tag.rsplit("/", 1)[0] if "/" in tag else ""
        self._rename_tag(tag, new_tag=f"{parent}/{alias}" if parent else alias,
                         keep_old_name=True)

    @Slot(str)
    def on_convert_to_alias_requested(self, tag):
        """Merge a tag into another one, keeping its name as an alias."""
        self._rename_tag(tag, new_tag="", keep_old_name=True,
                         title=i18nc("@title:window", "Convert into Alias"))

    @Slot(str)
    def on_rename_all_requested(self, tag):
        """Rename a tag in every file."""
        self._rename_tag(tag, all_files=True)

    @Slot(str)
    def on_rename_viewed_requested(self, tag):
        """Rename a tag in the viewed files only."""
        self._rename_tag(tag, all_files=False)

    @Slot(str)
    def on_tag_info_requested(self, tag):
        """Handles request to edit tag information."""
        if self.browse:
            self.tag_activated.emit(tag)
            return

        from bagheerainfo.gui.card import TagInformationEditor
        dialog = TagInformationEditor(
            tag, self.tag_info_store, parent=self
        )
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.information_changed.connect(
            lambda changed_tag, _has_info:
                self._refresh_tag_info_style(changed_tag)
        )
        dialog.aliases_changed.connect(
            lambda changed_tag: self._refresh_aliases([changed_tag]))
        self.markdown_editor = dialog.editor
        dialog.show()

    @Slot(str)
    def on_group_by_tag_requested(self, tag):
        """Groups the thumbnails by the tags below the chosen tag.

        The chosen tag acts as the only root of a region type: each image
        goes to the group of its deepest tags below it.
        """
        if self.main_win:
            select_view_mode(self.main_win, tag_group_mode(tag))

    @Slot(object)
    def on_tag_info_double_clicked(self, proxy_index):
        """Opens the tag information editor when an existing file is available."""
        tag = self._get_tag_path_from_proxy_index(proxy_index)
        if tag and (self.browse or self.tag_info_store.has_info(tag)):
            self.on_tag_info_requested(tag)

    @Slot(str)
    def show_in_manager(self, tag):
        """Open Bagheera Manager at a tag, or at the person linked to it."""
        program, arguments = suite_command("bagheeramanager")
        # Together: a tag may start with a dash.
        started, _pid = QProcess.startDetached(
            program, [*arguments, f"--tag={tag}"])
        if not started:
            QMessageBox.warning(
                self, i18nc("@title:window", "Error"),
                i18nc("@info", "Bagheera Manager could not be started."))

    def _get_tag_path_from_proxy_index(self, proxy_index):
        """Reconstructs the full tag path from a proxy model index."""
        source_index = self.proxy_model.mapToSource(proxy_index)
        item = self.source_model.itemFromIndex(source_index)
        if not item:
            return ""
        return self.reconstruct_path(item)

    @Slot(str)
    def on_add_to_quick_tags_requested(self, tag):
        """Handles request to add a tag to the quick tags (mru_tags) list."""
        if not self.main_win:
            return
        self.main_win.add_to_mru_tags(tag)
        if hasattr(self.main_win, 'status_lbl'):
            self.main_win.status_lbl.setText(i18nc("@label", "Tag '%1' added to quick tags.", tag))

    @Slot(str)
    def on_remove_from_quick_tags_requested(self, tag):
        """Handles request to remove a tag from the quick tags (mru_tags) list."""
        if not self.main_win:
            return
        if not hasattr(self.main_win, 'mru_tags'):
            return
        if tag in self.main_win.mru_tags:
            self.main_win.mru_tags.remove(tag)
            self.main_win.save_config()
            if hasattr(self.main_win, 'status_lbl'):
                self.main_win.status_lbl.setText(i18nc("@label", "Tag '%1' removed from quick tags.", tag))
        else:
            if hasattr(self.main_win, 'status_lbl'):
                self.main_win.status_lbl.setText(i18nc("@info", "Tag '%1' was not in quick tags.", tag))

    def save_changes(self):
        """Apply the tracked tag changes to the selected files' xattrs.

        The changes apply to the tags each file has when it is saved, read
        again just before writing: the tags another program (Bagheera Tags,
        Dolphin...) saved since the files were selected are kept.

        A file whose tags do not change is not written, but it is reported
        in tags_updated like the others. Writing it would change its ctime,
        which invalidates its metadata cache, makes Baloo index it again and
        makes it match ``changed`` in HAVING.

        The files that cannot be saved are left out of tags_updated and
        logged; in the viewer they are also listed in a message (Bagheera
        Tags shows its own). The changes are then kept as not applied, so
        saving again tries them again.
        """
        changes = self.pending_changes()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        all_newly_added_tags = set()
        updated_files_tags = {}
        failed = []
        try:
            for path in self.file_paths:
                try:
                    file_tags = split_tags(
                        XattrManager.read_attribute(path, XATTR_NAME))

                    original_file_tags = set(file_tags)

                    for t, checked in changes.items():
                        if checked:
                            file_tags.add(t)
                        else:
                            file_tags.discard(t)

                    # Filter out any empty or whitespace-only tags before saving.
                    # The use of a set already handles duplicates.
                    final_tags = {tag.strip() for tag in file_tags if tag.strip()}

                    newly_added_tags = final_tags - original_file_tags
                    all_newly_added_tags.update(newly_added_tags)

                    if final_tags != original_file_tags:
                        tags_str = ",".join(sorted(final_tags)) or None
                        XattrManager.set_attribute(path, XATTR_NAME, tags_str)

                    self.original_tags_per_file[path] = final_tags
                    updated_files_tags[path] = sorted(list(final_tags))
                except Exception as error:
                    logger.warning("Could not save the tags of %s: %s",
                                   path, error)
                    failed.append(path)

            if self.main_win:
                for tag in sorted(list(all_newly_added_tags)):
                    self.main_win.add_to_mru_tags(tag)

            self.load_available_tags()
            self._load_all = False
            self.refresh_ui()
            if failed:
                # Forced: the files that were saved have them already.
                self._restore_pending_changes(changes, set(changes))
            self.tags_updated.emit(updated_files_tags)
        except Exception as e:
            QMessageBox.critical(self, i18nc("@title:window", "Error"), str(e))
        finally:
            QApplication.restoreOverrideCursor()
        if failed and not self.standalone:
            QMessageBox.warning(
                self, i18nc("@title:window", "Error"),
                i18ncp("@info", "The tags of %1 file could not be saved:\n%2",
                       "The tags of %1 files could not be saved:\n%2",
                       len(failed), "\n".join(failed[:20])))

    def create_new_tag(self):
        """Opens a dialog to create a new tag and adds it to the trees."""
        current_index = self.tree_view.currentIndex()
        selected_tag = None
        if current_index.isValid():
            source_index = self.proxy_model.mapToSource(current_index)
            item = self.source_model.itemFromIndex(source_index)
            if item:
                selected_tag = self.reconstruct_path(item)

        prefix = f"{selected_tag}/" if selected_tag else ""
        title = i18nc("@title:window", "New Tag")
        text = prefix
        while True:  # Until the tag is valid or the user cancels.
            dialog = QInputDialog(self)
            dialog.setWindowTitle(title)
            dialog.setLabelText(i18nc("@label", "Enter tag name (use / for hierarchy):"))
            dialog.setInputMode(QInputDialog.TextInput)
            dialog.setTextValue(text)
            dialog.findChild(QLineEdit).setCursorPosition(len(text))
            ok = dialog.exec() == QDialog.DialogCode.Accepted
            text = dialog.textValue()
            dialog.deleteLater()
            if not ok or text.strip() == prefix:  # Nothing was added to it.
                return
            tag_path = clean_tag(text)
            if "," not in tag_path:
                break
            warn_tag_with_comma(self, title)
        if tag_path:
            # Mark it as a forced, manual change to ensure it gets saved
            self.forced_sync_tags.add(tag_path)
            self.manually_changed.add(tag_path)
            # Add the new tag to both trees, checked by default
            self.get_or_create_node(tag_path, self.root_all, True, False)
            self.get_or_create_node(tag_path, self.root_favs, True, False)
            self.reset_expansion()

    def handle_search(self, text):
        """Filters the tag tree based on the search bar text.

        Case, accents and katakana versus hiragana are ignored, and a person
        is also found by any of their aliases.
        """
        self.proxy_model.set_filter_text(text)
        if text:
            self.tree_view.expandAll()
        else:
            self.reset_expansion(True)

    def reset_expansion(self, handling_search=False):
        """Resets the tree expansion to a default state."""
        if handling_search:
            self.tree_view.collapseAll()

        # Safety check to ensure model is populated. "All Tags" is the last
        # root; in browse mode there is no "Used Tags".
        all_row = 0 if self.browse else 1
        if self.source_model.rowCount() <= all_row:
            return

        # Map source roots to proxy indices to expand correctly even when
        # the "Used Tags" root is filtered out or hidden.
        if not self.browse:
            fav_idx = self.proxy_model.mapFromSource(self.source_model.index(0, 0))
            if fav_idx.isValid():
                self._expand_recursive(fav_idx)

        all_idx = self.proxy_model.mapFromSource(self.source_model.index(all_row, 0))
        if all_idx.isValid():
            # Expand only the top level of the "All Tags" section
            self.tree_view.expand(all_idx)

    def _expand_recursive(self, proxy_idx):
        """Recursively expands an item and all its children."""
        self.tree_view.expand(proxy_idx)
        for i in range(self.proxy_model.rowCount(proxy_idx)):
            child = self.proxy_model.index(i, 0, proxy_idx)
            if child.isValid():
                self._expand_recursive(child)

    def refresh_ui(self):
        """Resets the widget's state and re-initializes the data."""
        self.initial_states = {}
        self.manually_changed = set()
        self.forced_sync_tags = set()
        self.init_data()


class LayoutsWidget(QWidget):
    """A widget for managing saved window and viewer layouts."""
    def __init__(self, main_win):
        """Initializes the layouts widget and its UI.

        Args:
            main_win (MainWindow): Reference to the main application window.
        """
        super().__init__()
        self.main_win = main_win
        layout = QVBoxLayout(self)

        # Table to display saved layouts
        self.table = QTableWidget()
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels([i18nc("@title:column", "Name"), i18nc("@title:column", "Last Modified")])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setSortingEnabled(True)
        self.table.doubleClicked.connect(self.load_selected)
        layout.addWidget(self.table)

        toolbar = QToolBar()
        layout.addWidget(toolbar)

        load_action = QAction(QIcon.fromTheme("document-open"), i18nc("@action:inmenu", "Load"), self)
        load_action.triggered.connect(self.load_selected)
        toolbar.addAction(load_action)

        create_action = QAction(
            QIcon.fromTheme("document-new"), i18nc("@action:inmenu", "Create"), self)
        create_action.triggered.connect(self.create_layout)
        toolbar.addAction(create_action)

        save_action = QAction(
            QIcon.fromTheme("document-save"), i18nc("@action:inmenu", "Save"), self)
        save_action.triggered.connect(self.save_selected_layout)
        toolbar.addAction(save_action)

        rename_action = QAction(
            QIcon.fromTheme("edit-rename"),
            i18nc("@action:inmenu", "Edit layout name"), self)
        rename_action.triggered.connect(self.rename_layout)
        toolbar.addAction(rename_action)

        copy_action = QAction(
            QIcon.fromTheme("edit-copy"), i18nc("@action:inmenu", "Copy"), self)
        copy_action.triggered.connect(self.copy_layout)
        toolbar.addAction(copy_action)

        delete_action = QAction(
            QIcon.fromTheme("edit-delete"), i18nc("@action:inmenu", "Delete"), self)
        delete_action.triggered.connect(self.delete_layout)
        toolbar.addAction(delete_action)

        self.refresh_list()

    def resizeEvent(self, event):
        """Adjusts column widths on resize."""
        width = self.table.viewport().width()
        self.table.setColumnWidth(0, int(width * 0.80))
        super().resizeEvent(event)

    def refresh_list(self):
        """Reloads the list of saved layouts from the layouts directory."""
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        if not os.path.exists(LAYOUTS_DIR):
            return

        # Find all .layout files
        files = glob.glob(os.path.join(LAYOUTS_DIR, "*.layout"))
        files.sort(key=os.path.getmtime, reverse=True)

        self.table.setRowCount(len(files))
        for i, f_path in enumerate(files):
            name = os.path.basename(f_path).replace(".layout", "")
            mtime = os.path.getmtime(f_path)
            dt = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")

            item_name = QTableWidgetItem(name)
            item_name.setData(Qt.UserRole, f_path)
            item_date = QTableWidgetItem(dt)

            self.table.setItem(i, 0, item_name)
            self.table.setItem(i, 1, item_date)
        self.table.setSortingEnabled(True)

    def get_selected_path(self):
        """Gets the file path of the currently selected layout in the table.

        Returns:
            str or None: The full path to the selected .layout file, or None.
        """
        row = self.table.currentRow()
        if row >= 0:
            return self.table.item(row, 0).data(Qt.UserRole)
        return None

    def load_selected(self):
        """Loads the currently selected layout."""
        path = self.get_selected_path()
        if path:
            self.main_win.restore_layout(path)

    def create_layout(self):
        """Saves the current session as a new layout."""
        self.main_win.save_layout()
        self.refresh_list()

    def save_selected_layout(self):
        """Opens the layout name selector to save or overwrite a layout."""
        self.main_win.save_layout()

    def delete_layout(self):
        """Deletes the selected layout file after confirmation."""
        path = self.get_selected_path()
        if path:
            if QMessageBox.question(self,
                                    i18nc("@title:window", "Confirm Delete"),
                                    i18nc("@info", "Delete layout '%1'?", os.path.basename(path)), QMessageBox.Yes
                                    | QMessageBox.No) == QMessageBox.Yes:
                os.remove(path)
                self.refresh_list()

    def rename_layout(self):
        """Renames the selected layout file."""
        path = self.get_selected_path()
        if not path:
            return
        old_name = os.path.basename(path).replace(".layout", "")
        new_name, ok = QInputDialog.getText(self,
                                            i18nc("@title:window", "Rename Layout"),
                                            i18nc("@label:textbox", "Edit layout name"),
                                            text=old_name)
        if ok and new_name:
            new_path = os.path.join(os.path.dirname(path), new_name + ".layout")
            if not os.path.exists(new_path):
                os.rename(path, new_path)
                self.refresh_list()
            else:
                QMessageBox.warning(self, i18nc("@title:window", "Error"), i18nc("@info", "Layout already exists."))

    def copy_layout(self):
        """Creates a copy of the selected layout with a new name."""
        path = self.get_selected_path()
        if not path:
            return
        old_name = os.path.basename(path).replace(".layout", "")
        new_name, ok = QInputDialog.getText(self,
                                            i18nc("@title:window", "Copy Layout"),
                                            i18nc("@label:textbox", "New Name:"),
                                            text=old_name + "_copy")
        if ok and new_name:
            new_path = os.path.join(os.path.dirname(path), new_name + ".layout")
            if not os.path.exists(new_path):
                try:
                    shutil.copy(path, new_path)
                    with open(new_path, encoding="utf-8") as file_obj:
                        data = json.load(file_obj)
                    if not isinstance(data, dict):
                        raise ValueError("Layout data must be a JSON object")
                    data["created_at"] = time.time()
                    data.pop("last_used_at", None)
                    with replace_file(new_path) as file_obj:
                        json.dump(data, file_obj, indent=4)
                except (OSError, ValueError, TypeError) as exc:
                    QMessageBox.warning(
                        self, i18nc("@title:window", "Error"),
                        i18nc("@info", "Could not save layout: %1", exc))
                    return
                self.refresh_list()
            else:
                QMessageBox.warning(self, i18nc("@title:window", "Error"), i18nc("@info", "Layout already exists."))


class LayoutSelectionDialog(QDialog):
    """Dialog for selecting a layout with configurable ordering."""

    def __init__(self, layout_files, parent=None):
        super().__init__(parent)
        self.setWindowTitle(i18nc("@title:window", "Load Layout"))
        self.resize(620, 420)

        self._layouts = []
        for path in layout_files:
            modified_at = os.path.getmtime(path)
            created_at = modified_at
            last_used_at = modified_at
            try:
                with open(path, "r", encoding="utf-8") as file_obj:
                    data = json.load(file_obj)
                created_at = float(data.get("created_at", modified_at))
                last_used_at = float(
                    data.get("last_used_at", created_at))
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                logger.warning(
                    "Could not read layout dates from %s: %s", path, exc)
            self._layouts.append({
                "path": path,
                "name": os.path.splitext(os.path.basename(path))[0],
                "created_at": created_at,
                "last_used_at": last_used_at,
            })

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(i18nc("@label", "Select layout:"), self))

        sort_layout = QHBoxLayout()
        sort_layout.addWidget(QLabel(i18nc("@label", "Sort by:"), self))
        self.sort_field_combo = QComboBox(self)
        self.sort_field_combo.addItem(
            i18nc("@item:inlistbox", "Last used"), "last_used_at")
        self.sort_field_combo.addItem(i18nc("@item:inlistbox", "Name"), "name")
        self.sort_field_combo.addItem(
            i18nc("@item:inlistbox", "Creation date"), "created_at")
        sort_layout.addWidget(self.sort_field_combo)

        sort_layout.addWidget(QLabel(i18nc("@label", "Order:"), self))
        self.sort_order_combo = QComboBox(self)
        self.sort_order_combo.addItem(
            i18nc("@item:inlistbox", "Descending"), "descending")
        self.sort_order_combo.addItem(
            i18nc("@item:inlistbox", "Ascending"), "ascending")
        sort_layout.addWidget(self.sort_order_combo)
        layout.addLayout(sort_layout)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels([
            i18nc("@title:column", "Name"), i18nc("@title:column", "Last used"),
            i18nc("@title:column", "Created")])
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.doubleClicked.connect(self.accept)
        layout.addWidget(self.table)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Open | QDialogButtonBox.Cancel, parent=self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.sort_field_combo.currentIndexChanged.connect(self._sort_layouts)
        self.sort_order_combo.currentIndexChanged.connect(self._sort_layouts)
        self._sort_layouts()

        self.table.setFocus()

    def _sort_layouts(self):
        """Sorts and displays layouts according to the selected criteria."""
        current_path = self.selected_path()
        key = self.sort_field_combo.currentData()
        descending = self.sort_order_combo.currentData() == "descending"
        layouts = sorted(
            self._layouts,
            key=lambda item: (
                item[key].casefold() if key == "name" else item[key]),
            reverse=descending)

        self.table.setRowCount(len(layouts))
        selected_row = 0
        for row, item in enumerate(layouts):
            name_item = QTableWidgetItem(item["name"])
            name_item.setData(Qt.UserRole, item["path"])
            last_used_item = QTableWidgetItem(datetime.fromtimestamp(
                item["last_used_at"]).strftime("%Y-%m-%d %H:%M:%S"))
            created_item = QTableWidgetItem(datetime.fromtimestamp(
                item["created_at"]).strftime("%Y-%m-%d %H:%M:%S"))
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, last_used_item)
            self.table.setItem(row, 2, created_item)
            if item["path"] == current_path:
                selected_row = row

        if layouts:
            self.table.selectRow(selected_row)
            self.table.setCurrentCell(selected_row, 0)

    def selected_path(self):
        """Returns the selected layout's path, or None if no row is selected."""
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.UserRole) if item else None


class HistoryWidget(QWidget):
    """A widget to display and manage the application's browsing history."""
    def __init__(self, main_win):
        """Initializes the history widget and its UI.

        Args:
            main_win (MainWindow): Reference to the main application window.
        """
        super().__init__()
        self.main_win = main_win
        layout = QVBoxLayout(self)

        # Table to display history entries
        self.table = QTableWidget()
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels([i18nc("@title:column", "Name"), i18nc("@title:column", "Date")])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setSortingEnabled(True)
        self.table.doubleClicked.connect(self.open_selected)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_context_menu)
        layout.addWidget(self.table)

        toolbar = QToolBar()
        layout.addWidget(toolbar)

        clear_action = QAction(QIcon.fromTheme("user-trash"),
                               i18nc("@action:inmenu", "Clear All"), self)
        clear_action.triggered.connect(self.clear_all)
        toolbar.addAction(clear_action)

        delete_action = QAction(QIcon.fromTheme("edit-delete"),
                                i18nc("@action:inmenu", "Delete Selected"), self)
        delete_action.triggered.connect(self.delete_selected)
        toolbar.addAction(delete_action)

        delete_older_action = QAction(QIcon.fromTheme("edit-clear"),
                                      i18nc("@action:inmenu", "Delete Older"), self)
        delete_older_action.triggered.connect(self.delete_older)
        toolbar.addAction(delete_older_action)

        self.refresh_list()

    def resizeEvent(self, event):
        """Adjusts column widths on resize."""
        width = self.table.viewport().width()
        self.table.setColumnWidth(0, int(width * 0.80))
        super().resizeEvent(event)

    def refresh_list(self):
        """Reloads the history from the main window's data."""
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)

        # Filter invalid items to avoid crashes and empty rows
        history = [e for e in self.main_win.full_history
                   if isinstance(e, dict) and e.get('path')]

        self.table.setRowCount(len(history))
        for i, entry in enumerate(history):
            raw_path = entry.get('path', '')
            text = raw_path.replace("search:/", "").replace("file:/", "")
            icon_name = "system-search"

            if raw_path.startswith("file:/"):
                path = raw_path[6:]
                if os.path.isdir(os.path.expanduser(path)):
                    icon_name = "folder"
                else:
                    icon_name = "image-x-generic"
            elif raw_path.startswith("layout:/"):
                icon_name = "view-grid"
                text = text.replace("layout:/", "")
            elif raw_path.startswith("search:/"):
                icon_name = "system-search"

            item_name = QTableWidgetItem(text)
            item_name.setIcon(QIcon.fromTheme(icon_name))
            item_name.setToolTip(text)
            item_name.setData(Qt.UserRole, raw_path)
            item_date = QTableWidgetItem(entry.get('date', ''))
            self.table.setItem(i, 0, item_name)
            self.table.setItem(i, 1, item_date)
        self.table.setSortingEnabled(True)

    def open_selected(self):
        """Opens the path/search from the selected history item."""
        row = self.table.currentRow()
        if row >= 0:
            # Use UserRole if available (contains full raw path), else fallback to text
            path = self.table.item(row, 0).data(Qt.UserRole)
            if not path:
                path = self.table.item(row, 0).text()
            self.main_win.process_term(path)

    def show_context_menu(self, pos):
        """Shows a context menu for the history table."""
        item = self.table.itemAt(pos)
        if not item:
            return

        menu = QMenu(self)
        delete_action = menu.addAction(QIcon.fromTheme("edit-delete"),
                                       i18nc("@action:inmenu", "Delete"))
        action = menu.exec(self.table.mapToGlobal(pos))
        menu.deleteLater()

        if action == delete_action:
            self.table.setCurrentItem(item)
            self.delete_selected()

    def clear_all(self):
        """Clears the entire history after confirmation."""
        if QMessageBox.question(self,
                                i18nc("@title:window", "Confirm"),
                                i18nc("@info", "Clear entire history?"), QMessageBox.Yes
                                | QMessageBox.No) == QMessageBox.Yes:
            self.main_win.full_history = []
            self.main_win.save_full_history()
            self.refresh_list()

    def delete_selected(self):
        """Deletes the currently selected entry from the history."""
        row = self.table.currentRow()
        if row >= 0:
            item = self.table.item(row, 0)
            path = item.data(Qt.UserRole)
            if not path:
                path = item.text()

            # Safely filter history handling potentially corrupted items
            self.main_win.load_full_history()
            self.main_win.full_history = [
                x for x in self.main_win.full_history
                if isinstance(x, dict) and x.get('path') != path]
            self.main_win.save_full_history()
            self.refresh_list()

    def delete_older(self):
        """Deletes the selected history entry and all entries older than it."""
        row = self.table.currentRow()
        if row >= 0:
            # The visual row might not match the list index if sorted
            item = self.table.item(row, 0)
            path = item.data(Qt.UserRole)
            if not path:
                path = item.text()
            idx = -1
            # Find the actual index in the unsorted full_history list
            self.main_win.load_full_history()
            for i, entry in enumerate(self.main_win.full_history):
                if isinstance(entry, dict) and entry.get('path') == path:
                    idx = i
                    break

            if idx != -1:
                # Delete from this index to the end (older entries)
                del self.main_win.full_history[idx:]
                self.main_win.save_full_history()
                self.refresh_list()


def run_bookmark(main_win, bookmark):
    def apply_options():
        for key, combo in (("group", main_win.view_mode_combo),
                           ("sort", main_win.sort_combo)):
            value = bookmark.get(key)
            if value is None or value == "":
                continue
            if key == "group":
                if not select_view_mode(main_win, value):
                    logger.warning("Unknown bookmark %s: %r", key, value)
                continue
            index = combo.findData(value)
            if index < 0:
                logger.warning("Unknown bookmark %s: %r", key, value)
                continue
            combo.setCurrentIndex(index)

    query = bookmark.get("query", "")
    if not query.startswith("layout:/"):
        # Keep the grouping and sort order of the entry being left.
        main_win._remember_navigation_state()
        apply_options()
    # A grouping saved with the bookmark wins over Flat for folder searches.
    main_win.process_term(query, flat_for_folder=not bookmark.get("group"))
    if query.startswith("layout:/"):
        apply_options()


class BookmarksTree(QTreeWidget):
    """Tree of bookmarks and folders, which can be dragged to other folders.

    Signals:
        dropped: An item was dragged to another place of the tree.
    """
    dropped = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setAutoExpandDelay(700)

    def mousePressEvent(self, event):
        """Select nothing with a click outside the items.

        What is added next goes then to the top level.
        """
        super().mousePressEvent(event)
        if self.itemAt(event.position().toPoint()) is None:
            self.setCurrentItem(None)
            self.clearSelection()

    def dropEvent(self, event):
        """Move the dragged item and tell it."""
        items = self.selectedItems()
        super().dropEvent(event)
        if event.isAccepted() and items:
            # Qt leaves selected the item that takes the old place.
            self.setCurrentItem(items[0])
            self.dropped.emit()


class BookmarksWidget(QWidget):
    """A widget for managing bookmarked search queries, grouped in folders."""
    bookmarks_changed = Signal()

    # Type of the items that are folders.
    _FOLDER_TYPE = QTreeWidgetItem.UserType + 1
    # Whether a folder is collapsed. The item keeps it because the view
    # forgets it when the item is moved, and a search expands the folders.
    _COLLAPSED_ROLE = Qt.UserRole + 1
    _COLLAPSED_CONFIG_KEY = "bookmarks_collapsed_folders"

    def __init__(self, main_win):
        super().__init__()
        self.main_win = main_win
        layout = QVBoxLayout(self)

        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText(i18nc("@info:placeholder", "Search bookmarks..."))
        self.search_bar.setClearButtonEnabled(True)
        self.search_bar.textChanged.connect(self.filter_bookmarks)
        layout.addWidget(self.search_bar)

        self.tree = BookmarksTree()
        self.tree.setColumnCount(5)
        self.tree.setHeaderLabels([
            i18nc("@title:column", "Comment"), i18nc("@title:column", "Query"),
            i18nc("@title:column", "Shortcut"), i18nc("@title:column", "Group"),
            i18nc("@title:column", "Sort")])
        self.tree.header().setSectionResizeMode(QHeaderView.Interactive)
        self.tree.header().setStretchLastSection(True)
        self.tree.header().setSectionsMovable(False)
        self.tree.setColumnWidth(0, 250)
        self.tree.header().sectionResized.connect(self._enforce_comment_width)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tree.setUniformRowHeights(True)
        self.tree.doubleClicked.connect(self.load_selected)
        self.tree.itemExpanded.connect(
            lambda item: self._on_folder_toggled(item, False))
        self.tree.itemCollapsed.connect(
            lambda item: self._on_folder_toggled(item, True))
        self.tree.itemSelectionChanged.connect(self._update_actions)
        self.tree.dropped.connect(self._on_dropped)
        self._updating_expansion = False
        layout.addWidget(self.tree)

        toolbar = QToolBar()
        layout.addWidget(toolbar)

        load_action = QAction(QIcon.fromTheme("system-run"), i18nc("@action:inmenu", "Load Bookmark"), self)
        load_action.setToolTip(i18nc("@info:tooltip", "Load bookmark"))
        load_action.triggered.connect(self.load_selected)
        toolbar.addAction(load_action)

        add_action = QAction(QIcon.fromTheme("list-add"), i18nc("@action:inmenu", "Add Bookmark"), self)
        add_action.setToolTip(i18nc("@info:tooltip", "Add current search to bookmarks"))
        add_action.triggered.connect(self.add_bookmark)
        toolbar.addAction(add_action)

        folder_action = QAction(QIcon.fromTheme("folder-new"), i18nc("@action:inmenu", "New Folder"), self)
        folder_action.setToolTip(i18nc("@info:tooltip", "Create a folder of bookmarks inside the selected one"))
        folder_action.triggered.connect(self.add_folder)
        toolbar.addAction(folder_action)

        overwrite_action = QAction(QIcon.fromTheme("document-save"), i18nc("@action:inmenu", "Overwrite Bookmark"), self)
        overwrite_action.setToolTip(i18nc("@info:tooltip", "Overwrite bookmark with current search"))
        overwrite_action.triggered.connect(self.overwrite_bookmark)
        toolbar.addAction(overwrite_action)

        edit_action = QAction(
            QIcon.fromTheme("edit-rename"), i18nc("@action:inmenu", "Edit Bookmark"), self)
        edit_action.setToolTip(i18nc("@info:tooltip", "Edit bookmark comment, query, group and sort, or rename folder"))
        edit_action.triggered.connect(self.edit_bookmark)
        toolbar.addAction(edit_action)

        shortcut_action = QAction(
            QIcon.fromTheme("preferences-desktop-keyboard-shortcuts"),
            i18nc("@action:inmenu", "Bookmark Shortcut"), self)
        shortcut_action.setToolTip(i18nc("@info:tooltip", "Assign a shortcut to this bookmark"))
        shortcut_action.triggered.connect(self.edit_shortcut)
        toolbar.addAction(shortcut_action)

        delete_action = QAction(QIcon.fromTheme("edit-delete"), i18nc("@action:inmenu", "Delete Bookmark"), self)
        delete_action.setToolTip(i18nc("@info:tooltip", "Delete bookmark or folder"))
        delete_action.triggered.connect(self.delete_bookmark)
        toolbar.addAction(delete_action)

        toolbar.addSeparator()

        up_action = QAction(QIcon.fromTheme("go-up"), i18nc("@action:inmenu", "Move Bookmark Up"), self)
        up_action.setToolTip(i18nc("@info:tooltip", "Move bookmark or folder up"))
        up_action.triggered.connect(self.move_up)
        toolbar.addAction(up_action)

        down_action = QAction(QIcon.fromTheme("go-down"), i18nc("@action:inmenu", "Move Bookmark Down"), self)
        down_action.setToolTip(i18nc("@info:tooltip", "Move bookmark or folder down"))
        down_action.triggered.connect(self.move_down)
        toolbar.addAction(down_action)

        self._bookmark_actions = (load_action, overwrite_action, shortcut_action)
        self._item_actions = (edit_action, delete_action, up_action, down_action)
        self._update_actions()
        self.refresh_list()

    def resizeEvent(self, event):
        width = self.tree.viewport().width()
        self.tree.setColumnWidth(0, max(250, int(width * 0.30)))
        for col, fraction in enumerate((0.25, 0.15, 0.15), start=1):
            self.tree.setColumnWidth(col, int(width * fraction))
        super().resizeEvent(event)

    def _enforce_comment_width(self, column, old_width, new_width):
        if column == 0 and new_width < 250:
            self.tree.setColumnWidth(column, 250)

    def _selected_item(self):
        items = self.tree.selectedItems()
        return items[0] if items else None

    def _selected_bookmark(self):
        """Return the selected item if it is a bookmark, or None."""
        item = self._selected_item()
        return None if item is None or self._is_folder(item) else item

    def _is_folder(self, item):
        return item.type() == self._FOLDER_TYPE

    def _parent_of(self, item):
        return item.parent() or self.tree.invisibleRootItem()

    def _target_folder(self):
        """Return the folder where something new goes: the selected one, or
        that of the selected bookmark."""
        item = self._selected_item()
        if item is None:
            return self.tree.invisibleRootItem()
        return item if self._is_folder(item) else self._parent_of(item)

    def _update_actions(self):
        for action in self._bookmark_actions:
            action.setEnabled(self._selected_bookmark() is not None)
        for action in self._item_actions:
            action.setEnabled(self._selected_item() is not None)

    def _walk(self, parent=None, path=()):
        """Yield every item, in the order of the tree, with the path of the
        folder that it is or that holds it."""
        parent = parent or self.tree.invisibleRootItem()
        for index in range(parent.childCount()):
            item = parent.child(index)
            if self._is_folder(item):
                own_path = (*path, item.text(0))
                yield item, own_path
                yield from self._walk(item, own_path)
            else:
                yield item, path

    def _find_folder(self, parent, name, ignored=None):
        """Return the folder with a name directly inside another, or None."""
        for index in range(parent.childCount()):
            item = parent.child(index)
            if (item is not ignored and self._is_folder(item)
                    and item.text(0) == name):
                return item
        return None

    def _new_folder_item(self, parent, name):
        item = QTreeWidgetItem(parent, [name], self._FOLDER_TYPE)
        item.setToolTip(0, name)
        item.setIcon(0, QIcon.fromTheme("folder"))
        return item

    def _new_bookmark_item(self, parent, bookmark):
        item = QTreeWidgetItem(parent)
        # Only folders can hold other items.
        item.setFlags(item.flags() & ~Qt.ItemIsDropEnabled)
        self._set_text(item, 0, bookmark.get("comment", ""))
        self._set_text(item, 1, bookmark.get("query", ""))
        item.setText(2, bookmark.get("shortcut", ""))
        self._set_option(item, 3, bookmark.get("group"),
                         self.main_win.view_mode_combo)
        self._set_option(item, 4, bookmark.get("sort"),
                         self.main_win.sort_combo)
        return item

    @staticmethod
    def _read_file():
        """Return what the file of bookmarks has, or None if it is unreadable."""
        try:
            with open(BOOKMARKS_PATH, 'r', encoding='utf-8') as f:
                bookmarks = json.load(f)
        except (OSError, ValueError):
            return None
        return bookmarks if isinstance(bookmarks, list) else None

    def refresh_list(self):
        """Show what the file of bookmarks has."""
        self.tree.clear()
        self._saved_file = self._read_file()

        collapsed = {tuple(path) for path in
                     APP_CONFIG.get(self._COLLAPSED_CONFIG_KEY, [])}
        for bookmark in self._saved_file or ():
            path = folder_path(bookmark)
            if path is None:
                logger.warning("Invalid bookmark folder: %r", bookmark)
                path = ()
            parent = self.tree.invisibleRootItem()
            for depth, name in enumerate(path, start=1):
                folder = self._find_folder(parent, name)
                if folder is None:
                    folder = self._new_folder_item(parent, name)
                    folder.setData(0, self._COLLAPSED_ROLE,
                                   path[:depth] in collapsed)
                parent = folder
            if not is_folder_record(bookmark):
                self._new_bookmark_item(parent, bookmark)
        self._saved_records = [record for _item, record in self._records()]
        self.filter_bookmarks(self.search_bar.text())

    def _set_text(self, item, column, text):
        item.setText(column, text)
        item.setToolTip(column, text)

    def _set_option(self, item, column, value, combo):
        index = combo.findData(value) if value is not None else -1
        tag = tag_group_mode_root(value)
        if value is not None and index < 0 and tag is None:
            logger.warning("Unknown bookmark option: %r", value)
        if index >= 0:
            text = combo.itemText(index)
        elif tag is not None:
            text = tag_group_mode_text(tag)
        else:
            text = str(value or "")
        self._set_text(item, column, text)
        item.setData(column, Qt.UserRole, value)

    def rename_tag(self, old_tag, new_tag):
        """Show the new name of a tag, already saved in the bookmarks."""
        combo = self.main_win.view_mode_combo
        searches = SearchRenamer(old_tag, new_tag)
        for item, _path in self._walk():
            query = searches.rename(item.text(1))
            if query != item.text(1):
                self._set_text(item, 1, query)
            mode = item.data(3, Qt.UserRole)
            renamed = renamed_group_mode(mode, old_tag, new_tag)
            if renamed != mode:
                self._set_option(item, 3, renamed, combo)

    def _bookmark_of(self, item):
        bookmark = {
            "comment": item.text(0),
            "query": item.text(1),
            "shortcut": item.text(2),
        }
        for column, key in ((3, "group"), (4, "sort")):
            value = item.data(column, Qt.UserRole)
            if value is not None and value != "":
                bookmark[key] = value
        return bookmark

    def filter_bookmarks(self, text):
        """Show the items with a text in their name, with their folders.

        Everything in a folder that has the text is shown too.
        """
        search_text = text.lower()

        def update(item, shown):
            shown = shown or search_text in item.text(0).lower()
            visible = shown
            for index in range(item.childCount()):
                visible = update(item.child(index), shown) or visible
            item.setHidden(not visible)
            return visible

        for index in range(self.tree.topLevelItemCount()):
            update(self.tree.topLevelItem(index), False)
        self._update_expansion()

    def _update_expansion(self):
        """Expand the folders as they were left, or all in a search."""
        searching = bool(self.search_bar.text())
        self._updating_expansion = True
        try:
            for item, _path in self._walk():
                if self._is_folder(item):
                    item.setExpanded(
                        searching or not item.data(0, self._COLLAPSED_ROLE))
        finally:
            self._updating_expansion = False

    def _on_folder_toggled(self, item, collapsed):
        if self._updating_expansion or self.search_bar.text():
            return
        item.setData(0, self._COLLAPSED_ROLE, collapsed)
        self._remember_collapsed()

    def _remember_collapsed(self):
        """Keep the collapsed folders in the settings, saved on exit."""
        APP_CONFIG[self._COLLAPSED_CONFIG_KEY] = [
            list(path) for item, path in self._walk()
            if self._is_folder(item) and item.data(0, self._COLLAPSED_ROLE)]

    def _on_dropped(self):
        item = self._selected_item()
        repeated = (
            item is not None and self._is_folder(item) and self._find_folder(
                self._parent_of(item), item.text(0), ignored=item))
        self.save_bookmarks()
        if repeated:
            # Reading them again joins the folders with the same name.
            self.refresh_list()
            self.save_bookmarks()
        else:
            self._update_expansion()

    def _records(self):
        """Yield every item with what is saved of it."""
        for item, path in self._walk():
            record = {} if self._is_folder(item) else self._bookmark_of(item)
            if path:
                record[FOLDER_KEY] = list(path)
            yield item, record

    def save_bookmarks(self):
        """Save the bookmarks, with what another window has changed in them.

        In that case the list is read again: its items are other ones when
        this returns.
        """
        records = list(self._records())
        bookmarks = [record for _item, record in records]
        self._remember_collapsed()
        in_file = self._read_file()
        joined = in_file is not None and in_file != self._saved_file
        if joined:
            current = self._selected_item()
            selected = next((record for item, record in records
                             if item is current), None)
            bookmarks = self._join_changes(bookmarks)

        try:
            with replace_file(BOOKMARKS_PATH) as f:
                json.dump(bookmarks, f, indent=4)
        except OSError:
            logger.exception("Could not save bookmarks to %s", BOOKMARKS_PATH)
            return
        self._saved_file = self._saved_records = bookmarks
        if joined:
            self.refresh_list()
            self._select_record(selected)
        self.bookmarks_changed.emit()

    def _join_changes(self, bookmarks):
        """Join the changes of this list with those that another window saved.

        A bookmark changed in both is left twice: nothing is lost. The list
        is left with what the file has.

        Args:
            bookmarks (list[dict]): What this list had.

        Returns:
            list[dict]: What to save: without what was deleted in either of
            the two, and with what is new in the file at the end.
        """
        before = self._saved_records
        self.refresh_list()
        in_file = self._saved_records
        return [
            *(bookmark for bookmark in bookmarks
              if bookmark in in_file or bookmark not in before),
            *(bookmark for bookmark in in_file
              if bookmark not in before and bookmark not in bookmarks)]

    def _select_record(self, wanted):
        """Select the first item with a record, if there is any."""
        for item, record in self._records():
            if record == wanted:
                self.tree.setCurrentItem(item)
                return

    def run_bookmark(self, bookmark):
        run_bookmark(self.main_win, bookmark)

    def load_selected(self):
        item = self._selected_bookmark()
        if item is not None:
            self.run_bookmark(self._bookmark_of(item))

    def add_bookmark(self):
        query = self.main_win.search_input.currentText().strip()
        if not query:
            return

        # Ask for a comment before adding the bookmark
        new_comment, ok = QInputDialog.getText(
            self, i18nc("@title:window", "Edit Comment"),
            i18nc("@label:textbox", "Comment for '%1':", query),
            QLineEdit.Normal, "")

        if not ok:
            return

        folder = self._target_folder()
        item = self._new_bookmark_item(folder, {
            "comment": new_comment, "query": query,
            "group": self.main_win.view_mode_combo.currentData(),
            "sort": self.main_win.sort_combo.currentData()})
        self._select_new(item)
        self.save_bookmarks()

    def _select_new(self, item):
        """Select an item just added and open the folder that holds it."""
        parent = item.parent()
        if parent is not None:
            parent.setData(0, self._COLLAPSED_ROLE, False)
            parent.setExpanded(True)
        self.tree.setCurrentItem(item)

    def _ask_folder_name(self, title, parent, item=None):
        """Ask for the name of a folder.

        Args:
            title (str): The title of the dialog.
            parent (QTreeWidgetItem): Where the folder is, or will be.
            item (QTreeWidgetItem | None): The folder to rename, if any.

        Returns:
            str: The name, or an empty text if there is nothing to do.
        """
        name, ok = QInputDialog.getText(
            self, title, i18nc("@label:textbox", "Name of the folder:"),
            QLineEdit.Normal, item.text(0) if item else "")
        name = name.strip()
        if not ok or not name:
            return ""
        if self._find_folder(parent, name, ignored=item):
            QMessageBox.warning(
                self, title,
                i18nc("@info", "There is already a folder named '%1' there.",
                      name))
            return ""
        return name

    def add_folder(self):
        """Create a folder inside the selected one."""
        parent = self._target_folder()
        name = self._ask_folder_name(
            i18nc("@title:window", "New Folder"), parent)
        if name:
            self._select_new(self._new_folder_item(parent, name))
            self.save_bookmarks()

    def overwrite_bookmark(self):
        item = self._selected_bookmark()
        if item is None:
            return
        query = self.main_win.search_input.currentText().strip()
        if not query:
            return

        # Ask for a comment before overwriting the bookmark
        new_comment, ok = QInputDialog.getText(
            self, i18nc("@title:window", "Edit Comment"),
            i18nc("@label:textbox", "Comment for '%1':", query),
            QLineEdit.Normal, item.text(0))

        if not ok:
            return

        self._set_text(item, 0, new_comment)
        self._set_text(item, 1, query)
        self._set_option(item, 3, self.main_win.view_mode_combo.currentData(),
                         self.main_win.view_mode_combo)
        self._set_option(item, 4, self.main_win.sort_combo.currentData(),
                         self.main_win.sort_combo)
        self.save_bookmarks()

    def edit_bookmark(self):
        item = self._selected_item()
        if item is None:
            return
        if self._is_folder(item):
            self._rename_folder(item)
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(i18nc("@title:window", "Edit Bookmark"))
        dialog.setMinimumWidth(500)
        form = QFormLayout(dialog)
        comment_edit = QLineEdit(item.text(0), dialog)
        query_edit = QLineEdit(item.text(1), dialog)
        from bagheerainfo.gui.querycompleter import QueryCompleter
        # Here: imagescanner imports this module.
        from .imagescanner import uses_bagheera_engine
        QueryCompleter(query_edit, clauses=True, engine=uses_bagheera_engine)
        form.addRow(i18nc("@label", "Comment:"), comment_edit)
        form.addRow(i18nc("@label", "Query:"), query_edit)

        option_edits = []
        for column, label, source in (
                (3, i18nc("@label", "Group:"), self.main_win.view_mode_combo),
                (4, i18nc("@label", "Sort:"), self.main_win.sort_combo)):
            combo = QComboBox(dialog)
            combo.addItem(i18nc("@item:inlistbox", "(Keep current)"), None)
            for index in range(source.count()):
                combo.addItem(source.itemText(index), source.itemData(index))
            value = item.data(column, Qt.UserRole)
            index = combo.findData(value)
            if index < 0:
                tag = tag_group_mode_root(value)
                combo.addItem(str(value) if tag is None
                              else tag_group_mode_text(tag), value)
                index = combo.count() - 1
            combo.setCurrentIndex(index)
            form.addRow(label, combo)
            option_edits.append((column, combo, source))

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=dialog)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        if dialog.exec() != QDialog.Accepted:
            return

        self._set_text(item, 0, comment_edit.text())
        self._set_text(item, 1, query_edit.text())
        for column, combo, source in option_edits:
            self._set_option(item, column, combo.currentData(), source)
        self.save_bookmarks()

    def _rename_folder(self, item):
        name = self._ask_folder_name(
            i18nc("@title:window", "Rename Folder"), self._parent_of(item),
            item)
        if name:
            self._set_text(item, 0, name)
            self.save_bookmarks()

    def edit_shortcut(self):
        item = self._selected_bookmark()
        if item is None:
            return
        query = item.text(1)
        current_sc = item.text(2)

        dialog = QDialog(self)
        dialog.setWindowTitle(i18nc("@title:window", "Assign Shortcut"))
        dlg_layout = QVBoxLayout(dialog)
        dlg_layout.addWidget(QLabel(i18nc("@label", "Press keys for '%1':", query)))

        from PySide6.QtWidgets import QKeySequenceEdit, QDialogButtonBox
        key_edit = QKeySequenceEdit(QKeySequence(current_sc))
        dlg_layout.addWidget(key_edit)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.Reset)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        buttons.button(QDialogButtonBox.Reset).clicked.connect(
            lambda: key_edit.setKeySequence(QKeySequence()))
        dlg_layout.addWidget(buttons)

        if dialog.exec() == QDialog.Accepted:
            new_sequence = key_edit.keySequence()
            new_sc_str = new_sequence.toString(QKeySequence.NativeText)
            if not new_sequence.isEmpty():
                new_key_combo = new_sequence[0]
                new_key = new_key_combo.key()
                new_mods = new_key_combo.keyboardModifiers()

                conflict_desc = self.main_win.shortcut_controller.check_conflict(
                    new_key, new_mods)
                if conflict_desc and new_sc_str != current_sc:
                    res = QMessageBox.question(self, i18nc("@title:window", "Shortcut Conflict"),
                                               i18nc(
                                                   "@info",
                                                   "The shortcut '%1' is already assigned to '%2'.",
                                                   new_sc_str,
                                                   conflict_desc) +
                                               "\n\n" +
                                               i18nc("@info", "Do you want to override it?"),
                                               QMessageBox.Yes | QMessageBox.No)
                    if res == QMessageBox.No:
                        return

            item.setText(2, new_sc_str)
            self.save_bookmarks()

    def delete_bookmark(self):
        """Delete the selected bookmark, or a folder with what it holds."""
        item = self._selected_item()
        if item is None:
            return
        if item.childCount() and QMessageBox.question(
                self, i18nc("@title:window", "Confirm"),
                i18nc("@info", "Delete the folder '%1' and everything in it?",
                      item.text(0)),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No) != QMessageBox.Yes:
            return
        self._parent_of(item).removeChild(item)
        self.save_bookmarks()

    def move_up(self):
        self._move_selected(-1)

    def move_down(self):
        self._move_selected(1)

    def _move_selected(self, offset):
        """Move the selected item among those of its folder."""
        item = self._selected_item()
        if item is None:
            return
        parent = self._parent_of(item)
        row = parent.indexOfChild(item)
        if not 0 <= row + offset < parent.childCount():
            return
        parent.takeChild(row)
        parent.insertChild(row + offset, item)
        # The view forgets the state of the folders that are moved.
        self._update_expansion()
        self.tree.setCurrentItem(item)
        self.save_bookmarks()


def rating_star_icons():
    """
    Returns the full, half and empty star icons.

    Most icon themes, such as Breeze, do not have them: unless the theme has
    the three, those of the application are used, so styles are never mixed.
    """
    names = ("rating_full", "rating_half", "rating_empty")
    if all(QIcon.hasThemeIcon(name) for name in names):
        return tuple(QIcon.fromTheme(name) for name in names)
    assets = os.path.join(os.path.dirname(__file__), "..", "assets")
    return tuple(QIcon(os.path.join(assets, f"{name}.svg")) for name in names)


class RatingStar(QLabel):
    """An individual star label for the rating widget."""
    # Emits the star index (1-5)
    clicked = Signal(int)

    def __init__(self, index, parent=None):
        super().__init__(parent)
        self.index = index
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        """Handles the click to emit its own index."""
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.index)
        super().mousePressEvent(event)


class RatingWidget(QWidget):
    """A widget to view and edit file ratings."""
    rating_updated = Signal(list)  # The edited paths.

    def __init__(self, parent=None):
        super().__init__(parent)
        self.file_paths = []
        self._current_rating = 0

        # Icons and colors
        self.star_full, self.star_half, self.star_empty = rating_star_icons()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(2)

        rating_layout = QHBoxLayout()
        self.rating_label = QLabel(i18nc("@label", "Rating:"))
        rating_layout.addWidget(self.rating_label)
        self.stars = []
        for i in range(1, 6):
            star_label = RatingStar(i, self)
            star_label.clicked.connect(self.on_star_clicked)
            self.stars.append(star_label)
            rating_layout.addWidget(star_label)
        rating_layout.addStretch()

        layout.addLayout(rating_layout)

        self.btn_apply = QPushButton(i18nc("@action:button", "Apply Changes"))
        self.btn_apply.clicked.connect(self.save_rating)
        self.btn_apply.hide()

        btn_container_layout = QHBoxLayout()
        btn_container_layout.addStretch()
        btn_container_layout.addWidget(self.btn_apply)
        layout.addLayout(btn_container_layout)

        self.update_stars()

    def set_files(self, file_paths):
        """Sets the current files and loads rating from the first one."""
        self.file_paths = file_paths if file_paths else []
        self.load_rating()
        self.btn_apply.setVisible(self._mixed_rating)

    def load_rating(self):
        """Loads the first selected rating and detects differing values."""
        self._current_rating = 0
        ratings = []
        if self.file_paths:
            for path in self.file_paths:
                rating_str = XattrManager.get_attribute(
                    path, RATING_XATTR_NAME, "0")
                try:
                    ratings.append(int(rating_str))
                except (ValueError, TypeError):
                    ratings.append(0)
        self._current_rating = ratings[0] if ratings else 0
        self._mixed_rating = len(set(ratings)) > 1
        self.rating_label.setStyleSheet(
            "color: #d32f2f;" if self._mixed_rating else "")
        self.rating_label.setToolTip(
            i18nc("@info:tooltip", "Selected files have different values.") if self._mixed_rating else "")
        self.update_stars()

    @Slot(int)
    def on_star_clicked(self, star_index):
        """
        Handles a click on a star to cycle its state and update the rating.
        The cycle is: OFF -> FULL -> HALF -> OFF.
        """
        rating_for_half = star_index * 2 - 1
        rating_for_full = star_index * 2
        rating_previous = (star_index - 1) * 2

        current_rating = self._current_rating

        if current_rating > rating_for_full:
            # If a higher star is active, clicking a lower one sets the rating
            # to "full" of the clicked star.
            self._current_rating = rating_for_full
        elif current_rating == rating_for_full:
            # The star is full: cycle to half.
            self._current_rating = rating_for_half
        elif current_rating == rating_for_half:
            # The star is half: cycle to off.
            self._current_rating = rating_previous
        else:  # current_rating < rating_for_half
            # The star is off: cycle to full.
            self._current_rating = rating_for_full

        self.update_stars()
        self.btn_apply.show()

    def update_stars(self):
        """Updates the appearance of the 5 stars according to the rating."""
        rating = self._current_rating
        pixmap_size = self.fontMetrics().height() + 8

        # Get base pixmaps from the theme
        full_pixmap = self.star_full.pixmap(pixmap_size, pixmap_size)
        half_pixmap = self.star_half.pixmap(pixmap_size, pixmap_size)
        empty_pixmap = self.star_empty.pixmap(pixmap_size, pixmap_size)

        for i, star_label in enumerate(self.stars):
            star_value = i * 2 + 2

            if rating >= star_value:
                star_label.setPixmap(full_pixmap)
            elif rating == star_value - 1:
                star_label.setPixmap(half_pixmap)
            else:
                star_label.setPixmap(empty_pixmap)

    def save_rating(self):
        """Saves the current rating using the XattrManager."""
        if not self.file_paths:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            value_to_set = str(self._current_rating) \
                if self._current_rating > 0 else None
            for path in self.file_paths:
                XattrManager.set_attribute(path, RATING_XATTR_NAME, value_to_set)
            self.load_rating()
            self.btn_apply.hide()
            self.rating_updated.emit(list(self.file_paths))
        except IOError as e:
            QMessageBox.critical(self, i18nc("@title:window", "Error"), str(e))
        finally:
            QApplication.restoreOverrideCursor()


class CircularProgressBar(QWidget):
    """A circular progress bar widget."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._value = 0
        self._min = 0
        self._max = 100
        self._custom_color = None
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._rotate)
        # Match the height of other status bar widgets like buttons
        self.setFixedSize(22, 22)
        self.setToolTip(f"{self._value}%")

    def _rotate(self):
        self._angle = (self._angle + 10) % 360
        self.update()

    def setRange(self, min_val, max_val):
        """Sets the progress range. Use (0, 0) for indeterminate mode."""
        self._min = min_val
        self._max = max_val
        if min_val == 0 and max_val == 0:
            if not self._timer.isActive():
                self._timer.start(50)
        else:
            self._timer.stop()
            self._angle = 0
        self.update()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        if self._min == 0 and self._max == 0:
            self._timer.start(50)
        super().showEvent(event)

    def setCustomColor(self, color):
        """Sets a custom color for the progress arc. Pass None to use default."""
        self._custom_color = color
        self.update()

    def setValue(self, value):
        """Sets the progress value (0-100)."""
        if self._min == 0 and self._max == 0:
            # Switching from indeterminate to normal
            self.setRange(0, 100)
        if self._value != value:
            self._value = max(0, min(100, value))
            self.setToolTip(f"{self._value}%")
            self.update()  # Trigger a repaint

    def value(self):
        """Returns the current progress value."""
        return self._value

    def paintEvent(self, event):
        """Paints the circular progress bar."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # Use the widget's rectangle, with a small margin
        rect = self.rect().adjusted(2, 2, -2, -2)

        # 1. Draw the background circle (the track)
        # Use a color from the palette for theme-awareness
        track_color = self.palette().color(self.backgroundRole()).darker(130)
        painter.setPen(QPen(track_color, 2))
        painter.drawEllipse(rect)

        # 2. Draw the foreground arc
        if self._min == 0 and self._max == 0:
            # Indeterminate mode (spinning animation)
            if self._custom_color:
                progress_color = self._custom_color
            else:
                progress_color = self.palette().color(QPalette.Highlight)
            pen = QPen(progress_color, 2)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            start_angle = (90 - self._angle) * 16
            span_angle = -120 * 16  # Fixed length arc for spinning
            painter.drawArc(rect, start_angle, span_angle)
        elif self._value > 0:
            # Use the palette's highlight color for the progress arc
            if self._custom_color:
                progress_color = self._custom_color
            else:
                progress_color = self.palette().color(QPalette.Highlight)
            pen = QPen(progress_color, 2)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)

            # Angles are in 1/16th of a degree.
            # 0 degrees is at the 3 o'clock position. We start at 12 o'clock (90 deg).
            start_angle = 90 * 16
            # Span is negative for clockwise. 360 degrees for 100%.
            span_angle = -int(self._value * 3.6 * 16)

            painter.drawArc(rect, start_angle, span_angle)


class FaceNameInputWidget(QWidget):
    """
    A widget for entering names that maintains a history of the last N used names.

    It features autocomplete and is sorted by recent usage (MRU).
    """
    name_accepted = Signal(str)

    def __init__(self, main_win, parent=None, region_type="Face"):
        """Initializes the widget with a history based on configuration."""
        super().__init__(parent)
        self.main_win = main_win
        self.region_type = region_type
        # Use deque to manage history efficiently with a configurable maximum
        # number of items.
        max_items = APP_CONFIG.get("faces_menu_max_items",
                                   FACES_MENU_MAX_ITEMS_DEFAULT)
        if self.region_type == "Pet":
            max_items = APP_CONFIG.get("pets_menu_max_items",
                                       FACES_MENU_MAX_ITEMS_DEFAULT)
        elif self.region_type == "Body":
            max_items = APP_CONFIG.get("body_menu_max_items",
                                       FACES_MENU_MAX_ITEMS_DEFAULT)
        elif self.region_type == "Object":
            max_items = APP_CONFIG.get("object_menu_max_items",
                                       FACES_MENU_MAX_ITEMS_DEFAULT)
        elif self.region_type == "Landmark":
            max_items = APP_CONFIG.get("landmark_menu_max_items",
                                       FACES_MENU_MAX_ITEMS_DEFAULT)
        self.history = deque(maxlen=max_items)
        self.name_to_tags_map = {}

        self._setup_ui()
        self._connect_signals()

    def _setup_ui(self):
        """Configures the user interface of the widget."""
        self.name_combo = QComboBox()
        self.name_combo.setEditable(True)
        self.name_combo.setInsertPolicy(QComboBox.NoInsert)
        self.name_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.name_combo.setToolTip(i18nc("@info:tooltip", "Type a name or select from history."))
        self.name_combo.lineEdit().setClearButtonEnabled(True)

        # 2. Completer for autocomplete functionality.
        self.completer = QCompleter(self)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchContains)
        self.completer.setCompletionMode(QCompleter.PopupCompletion)

        self.model = QStringListModel(self)
        self.completer.setModel(self.model)
        self.name_combo.setCompleter(self.completer)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        layout.addWidget(self.name_combo)

    def _connect_signals(self):
        """Connects signals to slots."""
        self.name_combo.lineEdit().returnPressed.connect(self._on_accept)
        self.name_combo.activated.connect(self._on_accept)

    def _on_accept(self):
        """
        Triggered when Enter is pressed or an item is selected.
        Emits the `name_accepted` signal.
        """
        entered_name = self.name_combo.currentText().strip()
        if not entered_name:
            return

        matches = self.name_to_tags_map.get(entered_name) or \
            getattr(self, "_normalized_names", {}).get(normalize_name(entered_name), [])
        final_tag = None

        if len(matches) == 0:
            reply = QMessageBox.question(
                self, i18nc("@title:window", "Create Tag"),
                i18nc("@info", "The tag for '%1' does not exist. Do you want to create a new one?", entered_name),
                QMessageBox.Yes | QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                if self.region_type == "Pet":
                    parent_tags_str = APP_CONFIG.get("pet_tags", "Pet")
                    if not parent_tags_str or not parent_tags_str.strip():
                        parent_tags_str = "Pet"
                    dialog_title = i18nc("@title:window", "New Pet Tag")
                    dialog_text = i18nc("@info", "Enter the full path for the tag:")
                elif self.region_type == "Body":
                    parent_tags_str = APP_CONFIG.get("body_tags", "Body")
                    if not parent_tags_str or not parent_tags_str.strip():
                        parent_tags_str = "Body"
                    dialog_title = i18nc("@title:window", "New Body Tag")
                    dialog_text = i18nc("@info", "Enter the full path for the tag:")
                elif self.region_type == "Object":
                    parent_tags_str = APP_CONFIG.get("object_tags", "Object")
                    if not parent_tags_str or not parent_tags_str.strip():
                        parent_tags_str = "Object"
                    dialog_title = i18nc("@title:window", "New Object Tag")
                    dialog_text = i18nc("@info", "Enter the full path for the tag:")
                elif self.region_type == "Landmark":
                    parent_tags_str = APP_CONFIG.get("landmark_tags", "Landmark")
                    if not parent_tags_str or not parent_tags_str.strip():
                        parent_tags_str = "Landmark"
                    dialog_title = i18nc("@title:window", "New Landmark Tag")
                    dialog_text = i18nc("@info", "Enter the full path for the tag:")
                else:
                    parent_tags_str = APP_CONFIG.get("person_tags", "Person")
                    if not parent_tags_str or not parent_tags_str.strip():
                        parent_tags_str = "Person"
                    dialog_title = i18nc("@title:window", "New Person Tag")
                    dialog_text = i18nc("@info", "Enter the full path for the tag:")

                default_parent = parent_tags_str.split(',')[0].strip()
                suggested_tag = f"{default_parent}/{entered_name}"

                new_full_tag, ok = QInputDialog.getText(
                    self, dialog_title, dialog_text, QLineEdit.Normal, suggested_tag)
                if ok and new_full_tag:
                    final_tag = new_full_tag.strip()
        elif len(matches) == 1:
            final_tag = matches[0]
        else:
            chosen_tag, ok = QInputDialog.getItem(
                self, i18nc("@title:window", "Select Tag"),
                i18nc("@label:listbox", "Multiple tags found for '%1'. Please select the correct one:", entered_name),
                matches, 0, False)
            if ok and chosen_tag:
                final_tag = chosen_tag

        if final_tag:
            self.update_history(final_tag)
            self.name_accepted.emit(final_tag)

    def update_history(self, full_tag_path: str):
        """
        Updates the history. Moves the used name to the top of the list (MRU -
        Most Recently Used).
        """
        if not full_tag_path:
            return

        if full_tag_path in self.history:
            self.history.remove(full_tag_path)
        self.history.appendleft(full_tag_path)
        session_tags = getattr(self.main_win, "session_tags", None)
        if isinstance(session_tags, set):
            session_tags.add(full_tag_path)

    def _update_models(self, display_names):
        """
        Updates the models of the QComboBox and QCompleter with the current history.
        """
        self.model.setStringList(display_names)

        self.name_combo.blockSignals(True)
        current_text = self.name_combo.currentText()
        self.name_combo.clear()
        self.name_combo.addItems(display_names)
        self.name_combo.setEditText(current_text)
        self.name_combo.blockSignals(False)

    def load_data(self, mru_history: list):
        """Loads person names from global tags and combines them with MRU history."""
        self.history.clear()
        all_tags = []
        if self.main_win and hasattr(self.main_win, 'get_available_tags'):
            all_tags = self.main_win.get_available_tags()
        elif self.main_win and hasattr(self.main_win, 'tag_edit_widget'):
            all_tags = self.main_win.tag_edit_widget.available_tags

        if mru_history:
            # Baloo indexes new tags with some delay, so a tag created in
            # this session may not be listed yet: keep it all the same.
            known_tags = set(all_tags) | set(
                getattr(self.main_win, "session_tags", None) or ())
            items_to_load = [
                tag for tag in mru_history
                if isinstance(tag, str) and tag in known_tags
            ]
            # Prevent MRU eviction if history is larger than maxlen.
            if self.history.maxlen is not None:
                items_to_load = items_to_load[:self.history.maxlen]
            for full_tag in items_to_load:
                if full_tag:
                    self.history.append(full_tag)

        if self.main_win:
            history_attributes = {
                "Face": ("face_names_history", "face_names_history"),
                "Pet": ("pet_names_history", "pet_names_history"),
                "Body": ("body_names_history", "body_names_history"),
                "Object": ("object_names_history", "object_names_history"),
                "Landmark": ("landmark_names_history", "landmark_names_history"),
            }
            attribute, config_key = history_attributes.get(
                self.region_type, history_attributes["Face"])
            cleaned_history = list(self.history)
            if list(mru_history or []) != cleaned_history:
                setattr(self.main_win, attribute, cleaned_history)
                APP_CONFIG[config_key] = cleaned_history
                save_config = getattr(self.main_win, "save_config", None)
                if callable(save_config):
                    save_config()

        if self.region_type == "Pet":
            parent_tags_str = APP_CONFIG.get("pet_tags", "Pet")
            if not parent_tags_str or not parent_tags_str.strip():
                parent_tags_str = "Pet"
        elif self.region_type == "Body":
            parent_tags_str = APP_CONFIG.get("body_tags", "Body")
            if not parent_tags_str or not parent_tags_str.strip():
                parent_tags_str = "Body"
        elif self.region_type == "Object":
            parent_tags_str = APP_CONFIG.get("object_tags", "Object")
            if not parent_tags_str or not parent_tags_str.strip():
                parent_tags_str = "Object"
        elif self.region_type == "Landmark":
            parent_tags_str = APP_CONFIG.get("landmark_tags", "Landmark")
            if not parent_tags_str or not parent_tags_str.strip():
                parent_tags_str = "Landmark"
        else:
            parent_tags_str = APP_CONFIG.get("person_tags", "Person")
            if not parent_tags_str or not parent_tags_str.strip():
                parent_tags_str = "Person"

        person_tag_parents = [p.strip() + '/' for p in parent_tags_str.split(',')
                              if p.strip()]

        self.name_to_tags_map.clear()
        all_person_short_names = set()

        # Combine all available tags with the user's history for a complete list
        tags_to_process = set(all_tags) | set(self.history)

        for tag in tags_to_process:
            is_valid = False
            # Always accept tags explicitly in history
            if tag in self.history:
                is_valid = True
            else:
                for parent in person_tag_parents:
                    if tag.startswith(parent):
                        is_valid = True
                        break

            if is_valid:
                short_name = tag.split('/')[-1]
                if short_name:
                    all_person_short_names.add(short_name)
                    if short_name not in self.name_to_tags_map:
                        self.name_to_tags_map[short_name] = []
                    # Ensure no duplicate full tags are added for a short name
                    if tag not in self.name_to_tags_map[short_name]:
                        self.name_to_tags_map[short_name].append(tag)

        # The display list is built from history first (for MRU order),
        # then supplemented with all other known person names.
        display_names = [tag.split('/')[-1] for tag in self.history]
        for short_name in sorted(list(all_person_short_names)):
            if short_name not in display_names:
                display_names.append(short_name)

        # Aliases name their tag too: "Anita" and "Anita → Ana García" (the
        # text offered by the completer) both give Person/Ana García.
        valid_tags = {tag for tags in self.name_to_tags_map.values() for tag in tags}
        alias_index = stored_alias_index()
        for tag in sorted(set(alias_index.tags()) & valid_tags):
            for text, alias in alias_display_names(alias_index, tag):
                for key in (text, alias):
                    tags = self.name_to_tags_map.setdefault(key, [])
                    if tag not in tags:
                        tags.append(tag)
                display_names.append(text)
        # The same names compared ignoring case, accents and katakana versus
        # hiragana, for names typed instead of chosen.
        self._normalized_names = {}
        for key, tags in self.name_to_tags_map.items():
            matches = self._normalized_names.setdefault(normalize_name(key), [])
            matches.extend(tag for tag in tags if tag not in matches)

        self._update_models(display_names)

    def get_history(self) -> list:
        """Returns the current history list, sorted by most recent."""
        return list(self.history)

    def clear(self):
        """Clears the editor text."""
        self.name_combo.clearEditText()


class CommentWidget(QWidget):
    """A widget to view and edit the 'user.comment' extended attribute."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.file_paths = []
        self._original_comment = ""
        self._mixed_comment = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)

        self.comment_label = QLabel(i18nc("@label", "Comment:"))
        layout.addWidget(self.comment_label)

        self.comment_edit = QTextEdit()
        self.comment_edit.setAcceptRichText(False)
        self.comment_edit.setPlaceholderText(i18nc("@info:placeholder", "Enter comment..."))
        self.comment_edit.textChanged.connect(self.on_text_changed)
        layout.addWidget(self.comment_edit)

        self.btn_apply = QPushButton(i18nc("@action:button", "Apply Changes"))
        self.btn_apply.clicked.connect(self.save_comment)
        self.btn_apply.hide()

        btn_container_layout = QHBoxLayout()
        btn_container_layout.addStretch()
        btn_container_layout.addWidget(self.btn_apply)
        layout.addLayout(btn_container_layout)

    def set_files(self, file_paths):
        """Sets the file paths and loads the comment from the first one."""
        self.file_paths = file_paths if file_paths else []
        self.load_comment()

    def load_comment(self):
        """Loads the first selected comment and detects differing values."""
        self.comment_edit.blockSignals(True)
        comments = [
            XattrManager.get_attribute(path, XATTR_COMMENT_NAME, "")
            for path in self.file_paths
        ]
        comment = comments[0] if comments else ""
        self._mixed_comment = len(set(comments)) > 1
        self._original_comment = comment
        self.comment_edit.setPlainText(comment)
        self.comment_edit.blockSignals(False)
        self.comment_edit.setStyleSheet(
            "QTextEdit { color: #d32f2f; }" if self._mixed_comment else "")
        self.comment_edit.setToolTip(
            i18nc("@info:tooltip", "Selected files have different values.") if self._mixed_comment else "")
        self.comment_label.setStyleSheet(
            "color: #d32f2f;" if self._mixed_comment else "")
        self.comment_label.setToolTip(
            i18nc("@info:tooltip", "Selected files have different values.") if self._mixed_comment else "")
        self.btn_apply.setVisible(self._mixed_comment)

    def on_text_changed(self):
        """Shows the apply button if the text has changed."""
        self.btn_apply.setVisible(
            self._mixed_comment
            or self.comment_edit.toPlainText() != self._original_comment)

    def save_comment(self):
        """Saves the comment using the XattrManager."""
        if not self.file_paths:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            new_comment = self.comment_edit.toPlainText()
            value_to_set = new_comment if new_comment.strip() else None
            for path in self.file_paths:
                XattrManager.set_attribute(path, XATTR_COMMENT_NAME, value_to_set)
            self.load_comment()
            self.btn_apply.hide()
        except IOError as e:
            QMessageBox.critical(self, i18nc("@title:window", "Error"), str(e))
        finally:
            QApplication.restoreOverrideCursor()


class TagFilterProxyModel(QSortFilterProxyModel):
    """Proxy model for hierarchical tag filtering supporting slash paths."""

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        """Determine if a row is accepted by the filter criteria."""
        model = self.sourceModel()
        index = model.index(source_row, 0, source_parent)
        if not index.isValid():
            return False

        path = index.data(Qt.UserRole) or ""
        filter_str = self.filterRegularExpression().pattern().strip().lower()

        if not filter_str:
            return True

        # Check if current path matches or contains the filter string
        if filter_str in path.lower():
            return True

        # Recursively check descendants so parent nodes remain visible if a child matches
        for i in range(model.rowCount(index)):
            if self.filterAcceptsRow(i, index):
                return True

        return False


class TagSelectorWidget(QWidget):
    """Widget containing a filter/input textbox, a tag treeview, and action buttons."""

    def __init__(self, parent: QWidget = None) -> None:
        """Initialize the tag selector widget by loading tags from the Baloo database."""
        super().__init__(parent)
        self.available_tags = []
        self._load_all = False
        self._tag_paths = set()

        self.load_available_tags()
        self._init_ui()
        self._populate_model()

    def load_available_tags(self) -> None:
        """Load all known tags from the Baloo index database."""
        _load_available_baloo_tags(self)

    def _init_ui(self) -> None:
        """Initialize user interface components and layouts."""
        main_layout = QVBoxLayout(self)

        # Textbox for filtering and input at the top
        self.line_edit = QLineEdit(self)
        self.line_edit.setPlaceholderText(i18nc(
            "@info:placeholder", "Filter or enter tag (e.g., Parent/Child)..."))
        self.line_edit.textChanged.connect(self._on_text_changed)
        main_layout.addWidget(self.line_edit)

        # TreeView for displaying hierarchical tags
        self.tree_view = QTreeView(self)
        self.tree_view.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree_view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tree_view.setHeaderHidden(True)

        self.source_model = QStandardItemModel(self)
        self.proxy_model = TagFilterProxyModel(self)
        self.proxy_model.setSourceModel(self.source_model)
        self.proxy_model.setRecursiveFilteringEnabled(True)

        self.tree_view.setModel(self.proxy_model)
        self.tree_view.clicked.connect(self._on_tree_item_clicked)
        main_layout.addWidget(self.tree_view)

        # Bottom buttons layout
        button_layout = QHBoxLayout()
        button_layout.addStretch()

        self.action_button = QPushButton("Create", self)
        button_layout.addWidget(self.action_button)

        self.cancel_button = QPushButton("Cancel", self)
        button_layout.addWidget(self.cancel_button)

        main_layout.addLayout(button_layout)

    def _populate_model(self) -> None:
        """Parse available tags and populate the standard item model."""
        self.source_model.clear()
        self._tag_paths.clear()

        root = self.source_model.invisibleRootItem()
        item_dict = {}

        for tag_line in self.available_tags:
            tag_line = tag_line.strip()
            if not tag_line:
                continue

            self._tag_paths.add(tag_line)
            parts = [p.strip() for p in tag_line.split("/") if p.strip()]
            current_path = ""
            parent = root

            for part in parts:
                current_path = f"{current_path}/{part}" if current_path else part
                if current_path not in item_dict:
                    item = QStandardItem(part)
                    item.setData(current_path, Qt.UserRole)
                    parent.appendRow([item])
                    item_dict[current_path] = item
                parent = item_dict[current_path]

        self.tree_view.expandAll()
        self._update_action_button()

    def _on_text_changed(self, text: str) -> None:
        """Handle text changes in the filter/input textbox."""
        self.proxy_model.setFilterRegularExpression(text)
        self.tree_view.expandAll()
        self._update_action_button()

    def _on_tree_item_clicked(self, proxy_index: QModelIndex) -> None:
        """Handle tree item selection to populate the textbox."""
        source_index = self.proxy_model.mapToSource(proxy_index)
        path = source_index.data(Qt.UserRole)
        if path:
            self.line_edit.setText(path)

    def _update_action_button(self) -> None:
        """Update action button text based on whether input matches an existing tag."""
        current_text = self.line_edit.text().strip()
        if current_text in self._tag_paths:
            self.action_button.setText(i18nc("@action:button", "Select"))
        else:
            self.action_button.setText(i18nc("@action:button", "Create"))

    def get_current_text(self) -> str:
        """Return the current text in the input textbox."""
        return self.line_edit.text().strip()

    def is_existing_tag(self) -> bool:
        """Check if current textbox content corresponds to an existing tag."""
        return self.get_current_text() in self._tag_paths


class TagSelectorDialog(QDialog):
    """Dialog wrapper for TagSelectorWidget providing standard dialog behavior."""

    def __init__(self, parent: QWidget = None) -> None:
        """Initialize the tag selector dialog."""
        super().__init__(parent)
        self.setWindowTitle(i18nc("@title:window", "Tag Selector"))
        self.resize(450, 550)

        layout = QVBoxLayout(self)
        self.selector_widget = TagSelectorWidget(self)
        layout.addWidget(self.selector_widget)

        # Connect dialog buttons
        self.selector_widget.cancel_button.clicked.connect(self.reject)
        self.selector_widget.action_button.clicked.connect(self.accept)

    def get_selected_tag(self) -> str:
        """Return the selected or entered tag path."""
        return self.selector_widget.get_current_text()
